import XCTest

final class StudioCommerceTests: XCTestCase {
    private func item(_ id: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    private func tap(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        let ready = NSPredicate { _, _ in element.exists && element.isHittable && element.isEnabled }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: ready, object: nil)], timeout: 10),
                       .completed, file: file, line: line)
        element.tap()
    }

    func testWebsiteAPIIsRejectedInAllThreeLanguages() {
        let app = XCUIApplication()
        for (language, locale, title) in [
            ("en", "en_US", "Studio service is not connected"),
            ("zh-Hans", "zh_CN", "尚未连接贴纸服务"),
            ("zh-Hant", "zh_TW", "尚未連接貼圖服務")
        ] {
            app.launchArguments = ["-AppleLanguages", "(\(language))", "-AppleLocale", locale]
            app.launchEnvironment["EMJO_API_BASE_URL"] = "https://api.wisteriasoftware.uk/sticker/api"
            app.launch()
            XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", title)).firstMatch.waitForExistence(timeout: 8))
            XCTAssertFalse(item("studio-email", in: app).exists)
            app.terminate()
        }
    }

    @MainActor
    func testSimulatedOrdersAndAccountBalance() async throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let environment = ProcessInfo.processInfo.environment
        let raw = environment["EMJO_COMMERCE_UI_API_BASE_URL"] ?? environment["TEST_RUNNER_EMJO_COMMERCE_UI_API_BASE_URL"]
        guard let raw, let base = URL(string: raw), ["127.0.0.1","localhost","::1"].contains(base.host),
              ["http","https"].contains(base.scheme) else { throw XCTSkip("Requires an explicitly selected loopback demo service.") }
        let session = URLSession(configuration: .ephemeral)
        defer { session.invalidateAndCancel() }
        func fixture(_ path: String) async throws -> [String:Any] {
            var request = URLRequest(url: base.appendingPathComponent(path))
            request.setValue("ios", forHTTPHeaderField: "X-EMJO-Client")
            request.timeoutInterval = 8
            let (data, response) = try await session.data(for: request)
            XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 200)
            return try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String:Any])
        }
        let config = try await fixture("mobile/config")
        let me = try await fixture("me")
        try XCTSkipUnless(config["commerce_mode"] as? String == "simulation" && config["delivery_mode"] as? String == "simulated"
                          && me["demo"] as? Bool == true, "Requires simulated payments and simulated delivery.")
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launchEnvironment["EMJO_API_BASE_URL"] = base.absoluteString
        app.launch()
        let accountTab = app.tabBars.buttons["Account"]
        tap(accountTab)
        let email = item("studio-email", in: app)
        func signOut() {
            let row = item("studio-signout", in: app)
            if !row.isHittable { app.swipeUp() }
            tap(row)
            tap(app.buttons["Sign out of this account"])
        }
        if item("studio-pack-balance", in: app).waitForExistence(timeout: 3) { signOut() }
        XCTAssertTrue(email.waitForExistence(timeout: 8), "The Account tab must allow email sign-in.")
        let address = "qa-" + UUID().uuidString.lowercased().prefix(12) + "@example.invalid"
        tap(email); email.typeText(address)
        tap(item("studio-send-code", in: app))
        let notice = item("studio-notice", in: app)
        XCTAssertTrue(notice.waitForExistence(timeout: 10))
        let text = notice.label
        let range = try XCTUnwrap(text.range(of: "[0-9]{6}", options: .regularExpression))
        let digits = String(text[range])
        let field = item("studio-code", in: app)
        tap(field); field.typeText(digits)
        tap(item("studio-signin", in: app))

        func account() {
            tap(accountTab)
            for _ in 0..<4 where !item("studio-buy-credits", in: app).isHittable {
                let back = app.navigationBars.buttons.element(boundBy: 0)
                if back.exists { tap(back) }
            }
        }
        func buy(_ product: String) {
            account(); tap(item("studio-buy-credits", in: app)); tap(item("studio-order-product-" + product, in: app))
            XCTAssertTrue(item("studio-pay-order", in: app).waitForExistence(timeout: 10))
        }
        func done() { account() }
        func confirm() { tap(app.alerts.buttons["Confirm"]) }
        func state(_ label: String) {
            let status = item("studio-order-state", in: app)
            let match = NSPredicate { _, _ in status.exists && status.label.contains(label) }
            XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: match, object: nil)], timeout: 10), .completed)
        }

        tap(app.tabBars.buttons["My works"])
        XCTAssertTrue(app.tabBars.buttons["My works"].isSelected)
        tap(app.tabBars.buttons["Create"])
        XCTAssertTrue(app.tabBars.buttons["Create"].isSelected)
        buy("PACK_1")
        tap(item("studio-cancel-order", in: app)); confirm(); state("Cancelled"); done()
        buy("PACK_3"); done()
        // Reopen the unpaid order from the account, as after closing the purchasing screen.
        account(); tap(item("studio-orders", in: app))
        let pending = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND label CONTAINS %@",
                                                       "studio-order-", "Awaiting simulated payment")).firstMatch
        tap(pending); tap(item("studio-pay-order", in: app)); confirm()
        state("Simulated payment completed"); done()
        account()
        for (id, value) in [("studio-pack-total","3"),("studio-pack-balance","3"),("studio-pack-used","0")] {
            let element = item(id, in: app)
            XCTAssertTrue(element.waitForExistence(timeout: 5))
            XCTAssertEqual(element.value as? String, value)
        }
        signOut()
        XCTAssertTrue(item("studio-email", in: app).waitForExistence(timeout: 8))
        #else
        throw XCTSkip("Simulated checkout runs on an isolated simulator.")
        #endif
    }
}
