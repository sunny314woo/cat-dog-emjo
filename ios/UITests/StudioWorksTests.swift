import UIKit
import XCTest

final class WorksFixture: NSObject, URLSessionTaskDelegate {
    let base: URL

    init(base: URL = URL(string: "http://127.0.0.1:4192/sticker/api")!) {
        self.base = base
        super.init()
    }
    private lazy var session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: nil)

    func close() { session.invalidateAndCancel() }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    private func request(_ path: String, method: String, contentType: String?, body: Data?) async throws -> [String: Any] {
        var req = URLRequest(url: base.appendingPathComponent(path))
        req.httpMethod = method
        req.setValue("ios", forHTTPHeaderField: "X-EMJO-Client")
        req.setValue(contentType, forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 10
        let (data, response) = try await session.data(for: req)
        let http = try XCTUnwrap(response as? HTTPURLResponse)
        guard http.statusCode == 200 else {
            throw NSError(domain: "WorksFixture", code: http.statusCode,
                          userInfo: [NSLocalizedDescriptionKey: "\(method) \(path) returned HTTP \(http.statusCode)."])
        }
        return try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    func get(_ path: String) async throws -> [String: Any] {
        try await request(path, method: "GET", contentType: nil, body: nil)
    }

    func post(_ path: String, _ body: [String: String] = [:]) async throws -> [String: Any] {
        try await request(path, method: "POST", contentType: "application/json",
                          body: JSONSerialization.data(withJSONObject: body))
    }

    func createPreview(consentVersion: String, image: Data) async throws -> (id: String, style: String) {
        let boundary = UUID().uuidString
        var data = Data()
        func append(_ line: String) { data.append(contentsOf: (line + "\r\n").utf8) }
        for (field, value) in ["request_id": UUID().uuidString, "subject_type": "pet", "ai_consent": "true",
                               "ai_provider": "demo", "consent_version": consentVersion] {
            append("--" + boundary)
            append("Content-Disposition: form-data; name=\"\(field)\"")
            append(""); append(value)
        }
        append("--" + boundary)
        append("Content-Disposition: form-data; name=\"photos\"; filename=\"fixture.png\"")
        append("Content-Type: image/png"); append("")
        data.append(image); append(""); append("--" + boundary + "--")
        let work = try await request("style-previews", method: "POST",
                                     contentType: "multipart/form-data; boundary=" + boundary, body: data)
        let id = try XCTUnwrap(work["id"] as? String)
        let candidate = try await waitForWork(id, state: "STYLE_READY")
        XCTAssertEqual(candidate["demo"] as? Bool, true)
        let styles = try XCTUnwrap(candidate["preview_styles"] as? [[String: Any]])
        return (id, try XCTUnwrap(styles.first?["id"] as? String))
    }

    func waitForWork(_ id: String, state: String) async throws -> [String: Any] {
        let deadline = Date().addingTimeInterval(90)
        while Date() < deadline {
            let work = try await get("generations/" + id)
            if work["state"] as? String == state { return work }
            if ["FAILED", "CANCELLED", "EXPIRED"].contains(work["state"] as? String ?? "") { break }
            try await Task.sleep(for: .milliseconds(450))
        }
        throw NSError(domain: "WorksFixture", code: 1, userInfo: [NSLocalizedDescriptionKey: "Work did not reach \(state)."])
    }
}

final class StudioWorksTests: XCTestCase {
    @MainActor
    private func assertOffers(in app: XCUIApplication) {
        func item(_ id: String) -> XCUIElement {
            app.descendants(matching: .any).matching(identifier: id).firstMatch
        }
        XCTAssertFalse(item("studio-order-product-PACK_5").exists)
        for (sku, price) in [("PACK_3", "19.99"), ("PACK_2", "18.99"), ("PACK_1", "10.00")] {
            let offered = item("studio-order-product-" + sku)
            XCTAssertTrue(offered.waitForExistence(timeout: 6))
            XCTAssertTrue(offered.label.contains(price))
        }
        let recommended = item("studio-order-product-PACK_3")
        XCTAssertTrue(recommended.label.contains("推荐"))
        XCTAssertTrue(recommended.label.contains("1.00"))
        XCTAssertTrue(recommended.label.contains("还剩 2 套"))
        XCTAssertLessThan(recommended.frame.minY, item("studio-order-product-PACK_2").frame.minY)
        XCTAssertLessThan(item("studio-order-product-PACK_2").frame.minY, item("studio-order-product-PACK_1").frame.minY)
    }

    @MainActor
    func testRecommendedNativeOfferOrderForPreparedWork() async throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let environment = ProcessInfo.processInfo.environment
        func setting(_ key: String) -> String? { environment[key] ?? environment["TEST_RUNNER_" + key] }
        guard let endpoint = setting("EMJO_COMMERCE_UI_API_BASE_URL"), let base = URL(string: endpoint),
              base.scheme == "http", base.host == "127.0.0.1", base.path == "/sticker/api",
              let address = setting("EMJO_OFFER_FIXTURE_EMAIL"),
              address.range(of: #"^pricing-[a-f0-9]{12}@example\.invalid$"#, options: .regularExpression) != nil,
              let work = setting("EMJO_OFFER_FIXTURE_WORK"),
              work.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else {
            throw XCTSkip("Requires a prepared synthetic work on an isolated simulator.")
        }
        let fixture = WorksFixture(base: base)
        defer { fixture.close() }
        let config = try await fixture.get("mobile/config")
        let me = try await fixture.get("me")
        try XCTSkipUnless(config["commerce_mode"] as? String == "simulation" && config["ai_provider"] as? String == "demo"
                          && config["delivery_mode"] as? String == "simulated" && me["demo"] as? Bool == true,
                          "This screenshot test only accesses the local demo.")
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launchEnvironment["EMJO_API_BASE_URL"] = base.absoluteString
        app.launch()
        func item(_ id: String) -> XCUIElement {
            app.descendants(matching: .any).matching(identifier: id).firstMatch
        }
        func tap(_ element: XCUIElement) {
            XCTAssertTrue(element.waitForExistence(timeout: 8))
            element.tap()
        }
        tap(app.tabBars.buttons["账户"])
        let email = item("studio-email")
        try XCTSkipUnless(email.waitForExistence(timeout: 5), "Use a signed-out, dedicated test simulator.")
        tap(email)
        email.typeText(address)
        tap(item("studio-send-code"))
        let notice = item("studio-notice")
        XCTAssertTrue(notice.waitForExistence(timeout: 8))
        let range = try XCTUnwrap(notice.label.range(of: "[0-9]{6}", options: .regularExpression))
        let code = item("studio-code")
        tap(code)
        code.typeText(String(notice.label[range]))
        tap(item("studio-signin"))
        XCTAssertTrue(item("studio-pack-total").waitForExistence(timeout: 10))
        tap(app.tabBars.buttons["作品"])
        tap(item("works-open-" + work))
        let buy = item("studio-buy-for-work")
        for _ in 0..<5 where !buy.isHittable { app.swipeUp() }
        tap(buy)
        assertOffers(in: app)
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "10-推荐三套两套一套最终顺序"
        shot.lifetime = .keepAlways
        add(shot)
        #else
        throw XCTSkip("Use a dedicated simulator.")
        #endif
    }

    @MainActor
    func testResumeFilterClaimAndReopenSavedWork() async throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let env = ProcessInfo.processInfo.environment
        let endpoint = env["EMJO_COMMERCE_UI_API_BASE_URL"] ?? env["TEST_RUNNER_EMJO_COMMERCE_UI_API_BASE_URL"]
        guard let endpoint, let base = URL(string: endpoint), base.host == "127.0.0.1", base.scheme == "http",
              base.path == "/sticker/api", [4192, 4198].contains(base.port) else {
            throw XCTSkip("Select a disposable loopback demo service.")
        }
        let fixture = WorksFixture(base: base)
        defer { fixture.close() }
        let config = try await fixture.get("mobile/config")
        let account = try await fixture.get("me")
        try XCTSkipUnless(config["ai_provider"] as? String == "demo" && config["delivery_mode"] as? String == "simulated"
                          && config["commerce_mode"] as? String == "simulation" && account["demo"] as? Bool == true,
                          "Requires local fixture images, simulated inbox, and simulated transactions.")
        let consent = try XCTUnwrap(config["consent_version"] as? String)
        let address = "works-" + UUID().uuidString.lowercased().prefix(12) + "@example.invalid"
        let otp = try await fixture.post("auth/code", ["email": address])
        let nextCode = Date().addingTimeInterval(61)
        let digits = try XCTUnwrap(otp["demo_code"] as? String)
        _ = try await fixture.post("auth/verify", ["email": address, "code": digits])
        let frame = CGRect(x: 0, y: 0, width: 64, height: 64)
        let image = UIGraphicsImageRenderer(bounds: frame).pngData { ctx in
            UIColor.systemTeal.setFill()
            ctx.fill(frame)
            UIColor.white.setFill()
            ctx.cgContext.fillEllipse(in: frame.insetBy(dx: 12, dy: 12))
        }
        let ready = try await fixture.createPreview(consentVersion: consent, image: image)
        _ = try await fixture.post("generations/\(ready.id)/style", ["style": ready.style])
        let result = try await fixture.waitForWork(ready.id, state: "READY")
        XCTAssertEqual(result["free"] as? Bool, true)
        XCTAssertEqual(result["unlocked"] as? Bool, false)
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launchEnvironment["EMJO_API_BASE_URL"] = fixture.base.absoluteString
        app.launch()

        func item(_ id: String) -> XCUIElement { app.descendants(matching: .any).matching(identifier: id).firstMatch }
        func tap(_ element: XCUIElement, scroll: Bool = false, file: StaticString = #filePath, line: UInt = #line) {
            if scroll {
                for _ in 0..<5 where !element.isHittable { app.swipeUp() }
            }
            let predicate = NSPredicate { _, _ in element.exists && element.isHittable && element.isEnabled }
            XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: nil)], timeout: 12),
                           .completed, file: file, line: line)
            element.tap()
        }
        func screenshot(_ name: String) {
            let attachment = XCTAttachment(screenshot: app.screenshot())
            attachment.name = name
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        func signOut() {
            tap(item("studio-signout"), scroll: true)
            tap(app.buttons["退出当前账户"])
        }

        let worksTab = app.tabBars.buttons["作品"]
        let accountTab = app.tabBars.buttons["账户"]
        tap(accountTab)
        let emailField = item("studio-email")
        if !emailField.waitForExistence(timeout: 3) { signOut() }
        tap(emailField); emailField.typeText(address)
        // The API fixture and the app sign in independently. Respect the normal email resend limit.
        if nextCode.timeIntervalSinceNow > 0 { try await Task.sleep(for: .seconds(nextCode.timeIntervalSinceNow)) }
        tap(item("studio-send-code"))
        let notice = item("studio-notice")
        XCTAssertTrue(notice.waitForExistence(timeout: 10))
        let codeRange = try XCTUnwrap(notice.label.range(of: "[0-9]{6}", options: .regularExpression))
        let appCode = String(notice.label[codeRange])
        tap(item("studio-code")); item("studio-code").typeText(appCode)
        tap(item("studio-signin"))
        XCTAssertTrue(item("studio-pack-total").waitForExistence(timeout: 10))
        screenshot("账户-已登录")
        tap(app.tabBars.buttons["制作"])
        XCTAssertTrue(item("studio-photo-placeholder").waitForExistence(timeout: 10))
        screenshot("制作-选择照片")

        let resultRow = item("works-open-" + ready.id)
        tap(worksTab)
        tap(item("works-filter-locked"))
        XCTAssertTrue(resultRow.waitForExistence(timeout: 12))
        screenshot("02-待解锁作品")
        tap(resultRow)
        tap(item("studio-cell-1"))
        tap(item("studio-cell-2"))
        tap(item("studio-claim"), scroll: true)
        tap(app.alerts.buttons["确认"])
        XCTAssertTrue(item("studio-publish").waitForExistence(timeout: 12))
        tap(worksTab)
        let saved = item("works-offline-" + ready.id)
        XCTAssertTrue(saved.waitForExistence(timeout: 15))
        XCTAssertTrue(saved.label.contains("2"))
        screenshot("03-作品和本机保存入口")
        tap(saved)
        let manifest = try await fixture.get("generations/\(ready.id)/stickers")
        let entries = try XCTUnwrap(manifest["items"] as? [[String: Any]])
        XCTAssertEqual(entries.compactMap { $0["cell"] as? Int }.sorted(), [1, 2])
        for entry in entries {
            let descriptions = try XCTUnwrap(entry["descriptions"] as? [String: String])
            let label = try XCTUnwrap(descriptions["zh-Hans"])
            XCTAssertTrue(app.buttons[label].waitForExistence(timeout: 8), "Saved sticker must retain its Chinese label.")
        }
        screenshot("04-本机保存的两张贴纸")
        tap(app.navigationBars.buttons.element(boundBy: 0))
        XCTAssertTrue(saved.waitForExistence(timeout: 8))
        tap(item("works-filter-unlocked"))
        XCTAssertFalse(resultRow.exists)
        tap(item("works-filter-locked"))
        tap(resultRow)
        let buy = item("studio-buy-for-work")
        tap(buy, scroll: true)
        assertOffers(in: app)
        let recommended = item("studio-order-product-PACK_3")
        let beforeTap = try await fixture.get("mobile/orders")
        XCTAssertTrue((beforeTap["orders"] as? [[String: Any]])?.isEmpty == true)
        screenshot("07-推荐三套与同币种一美元差额")
        tap(recommended)
        tap(item("studio-pay-order"), scroll: true)
        tap(app.alerts.buttons["确认"])
        let state = item("studio-order-state")
        let paid = NSPredicate { _, _ in state.exists && state.label == "模拟付款已完成" }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: paid, object: nil)], timeout: 15), .completed)
        tap(app.navigationBars.buttons["完成"])
        XCTAssertTrue(item("studio-messages-ready").waitForExistence(timeout: 20))
        XCTAssertTrue(item("studio-cell-9").isEnabled)
        let unlockedManifest = try await fixture.get("generations/\(ready.id)/stickers")
        XCTAssertEqual((unlockedManifest["items"] as? [[String: Any]])?.count, 9)
        screenshot("05-九张已解锁并同步")
        tap(item("studio-work-delivery"), scroll: true)
        XCTAssertTrue(app.navigationBars["邮件交付状态"].waitForExistence(timeout: 8))
        XCTAssertTrue(item("studio-delivery-state").waitForExistence(timeout: 12))
        screenshot("06-邮件交付")
        tap(app.navigationBars.buttons["完成"])
        tap(accountTab)
        for (id, value) in [("studio-pack-total", "3"), ("studio-pack-used", "1"), ("studio-pack-balance", "2")] {
            let amount = item(id)
            XCTAssertTrue(amount.waitForExistence(timeout: 8))
            XCTAssertEqual(amount.value as? String, value)
        }
        screenshot("08-买三套解锁九张后还剩两套")
        tap(app.tabBars.buttons["制作"])
        tap(app.buttons["返回工坊"], scroll: true)
        let pending = try await fixture.createPreview(consentVersion: consent, image: image)
        let styleRow = item("works-open-" + pending.id)
        tap(worksTab)
        tap(item("works-filter-progress"))
        XCTAssertTrue(styleRow.waitForExistence(timeout: 12))
        XCTAssertFalse(resultRow.exists)
        tap(app.tabBars.buttons["制作"])
        tap(item("studio-resume-work"))
        XCTAssertTrue(item("studio-style-1").waitForExistence(timeout: 10))
        tap(worksTab)
        tap(styleRow)
        XCTAssertTrue(item("studio-style-1").waitForExistence(timeout: 12))
        screenshot("01-继续选择画风")
        tap(item("studio-style-1"))
        tap(item("studio-make-nine"), scroll: true)
        XCTAssertTrue(item("studio-cell-9").waitForExistence(timeout: 45))
        XCTAssertTrue(item("studio-cell-9").isEnabled)
        let updated = try await fixture.get("me")
        XCTAssertEqual(updated["pack_balance"] as? Int, 1)
        tap(accountTab)
        XCTAssertEqual(item("studio-pack-balance").value as? String, "1")
        screenshot("09-再制作一份后余额一套")
        signOut()
        XCTAssertTrue(emailField.waitForExistence(timeout: 8))
        #else
        throw XCTSkip("Uses only the isolated simulator and loopback fixture.")
        #endif
    }
}
