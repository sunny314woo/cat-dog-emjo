import UIKit
import XCTest

final class StudioAccountDeletionTests: XCTestCase {
    @MainActor
    func testCancelRejectCodeThenDeleteAccountAndLocalStickers() async throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let env = ProcessInfo.processInfo.environment
        let endpoint = env["EMJO_DELETION_UI_BASE_URL"] ?? env["TEST_RUNNER_EMJO_DELETION_UI_BASE_URL"]
        let isolated = "http://127.0.0.1:4197/sticker/api"
        guard endpoint == isolated else { throw XCTSkip("Requires the disposable loopback deletion fixture.") }
        let fixture = WorksFixture(base: try XCTUnwrap(URL(string: isolated)))
        defer { fixture.close() }
        let config = try await fixture.get("mobile/config")
        let initial = try await fixture.get("me")
        try XCTSkipUnless(config["ai_provider"] as? String == "demo" && config["commerce_mode"] as? String == "simulation"
                          && config["delivery_mode"] as? String == "simulated" && initial["demo"] as? Bool == true,
                          "Requires simulated images, email and orders.")
        XCTAssertEqual(config["account_deletion_enabled"] as? Bool, true)
        let owner = "deletion-" + UUID().uuidString.lowercased().prefix(12) + "@example.invalid"
        let otp = try await fixture.post("auth/code", ["email": owner])
        let nextCode = Date().addingTimeInterval(61)
        _ = try await fixture.post("auth/verify", ["email": owner, "code": try XCTUnwrap(otp["demo_code"] as? String)])
        let image = UIGraphicsImageRenderer(size: CGSize(width: 32, height: 32)).pngData { ctx in
            UIColor.systemTeal.setFill(); ctx.fill(CGRect(x: 0, y: 0, width: 32, height: 32))
        }
        let work = try await fixture.createPreview(consentVersion: try XCTUnwrap(config["consent_version"] as? String), image: image)
        _ = try await fixture.post("generations/\(work.id)/style", ["style": work.style])
        _ = try await fixture.waitForWork(work.id, state: "READY")
        let order = try await fixture.post("mobile/orders", ["request_id": UUID().uuidString, "product": "PACK_1"])
        _ = try await fixture.post("mobile/orders/\(try XCTUnwrap(order["id"] as? String))/pay")

        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launchEnvironment["EMJO_API_BASE_URL"] = isolated
        app.launch()
        func item(_ id: String) -> XCUIElement { app.descendants(matching: .any).matching(identifier: id).firstMatch }
        func tap(_ element: XCUIElement, scroll: Bool = false, file: StaticString = #filePath, line: UInt = #line) {
            if scroll { for _ in 0..<5 where !element.isHittable { app.swipeUp() } }
            let predicate = NSPredicate { _, _ in element.exists && element.isEnabled && element.isHittable }
            XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: nil)], timeout: 12),
                           .completed, file: file, line: line)
            element.tap()
        }
        func digits(_ element: XCUIElement) throws -> String {
            XCTAssertTrue(element.waitForExistence(timeout: 10))
            return String(element.label[try XCTUnwrap(element.label.range(of: "[0-9]{6}", options: .regularExpression))])
        }
        func keep(_ name: String) {
            let attachment = XCTAttachment(screenshot: app.screenshot())
            attachment.lifetime = .keepAlways
            attachment.name = name
            add(attachment)
        }

        let accountTab = app.tabBars.buttons["账户"]
        let worksTab = app.tabBars.buttons["作品"]
        tap(accountTab)
        let email = item("studio-email")
        XCTAssertTrue(email.waitForExistence(timeout: 6), "Requires a signed-out disposable simulator.")
        tap(email); email.typeText(owner)
        if nextCode.timeIntervalSinceNow > 0 { try await Task.sleep(for: .seconds(nextCode.timeIntervalSinceNow)) }
        tap(item("studio-send-code"))
        let loginCode = try digits(item("studio-notice"))
        tap(item("studio-code")); item("studio-code").typeText(loginCode)
        tap(item("studio-signin"))
        let balance = item("studio-pack-balance")
        XCTAssertTrue(balance.waitForExistence(timeout: 10))
        XCTAssertEqual(balance.value as? String, "1")
        tap(worksTab); tap(item("works-open-" + work.id))
        tap(item("studio-cell-1")); tap(item("studio-cell-2"))
        tap(item("studio-claim"), scroll: true); tap(app.alerts.buttons["确认"])
        XCTAssertTrue(item("studio-messages-ready").waitForExistence(timeout: 15))
        tap(worksTab)
        let local = item("works-offline-" + work.id)
        XCTAssertTrue(local.waitForExistence(timeout: 10))
        XCTAssertTrue(local.label.contains("2"))
        keep("01-注销前本机已保存两张")
        tap(accountTab)
        tap(item("studio-account-delete"), scroll: true)
        XCTAssertTrue(app.staticTexts[owner].waitForExistence(timeout: 5), "Verify the exact disposable account before deletion.")
        keep("02-注销影响与重新验证说明")
        tap(item("studio-deletion-send-code"), scroll: true)
        let token = try digits(item("studio-deletion-demo-code"))
        let field = item("studio-deletion-code")
        let submit = item("studio-deletion-submit")
        let wrong = token == "000000" ? "111111" : "000000"
        tap(field, scroll: true); field.typeText(wrong)
        tap(submit, scroll: true)
        tap(app.alerts.buttons["返回"])
        XCTAssertTrue(field.exists)
        tap(submit, scroll: true)
        tap(app.alerts.buttons["永久删除"])
        let failure = item("studio-account-error")
        XCTAssertTrue(failure.waitForExistence(timeout: 8))
        XCTAssertTrue(failure.label.contains("验证码不正确"))
        let stillActive = try await fixture.get("me")
        XCTAssertEqual(stillActive["email"] as? String, owner)
        XCTAssertEqual(stillActive["pack_balance"] as? Int, 1)
        let manifest = try await fixture.get("generations/\(work.id)/stickers")
        XCTAssertEqual((manifest["items"] as? [[String: Any]])?.count, 2)
        tap(field)
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 6))
        field.typeText(token)
        tap(submit, scroll: true); tap(app.alerts.buttons["永久删除"])
        XCTAssertTrue(email.waitForExistence(timeout: 12))
        let notice = item("studio-notice")
        XCTAssertTrue(notice.waitForExistence(timeout: 6))
        XCTAssertEqual(notice.label, "你的账户已删除。")
        keep("03-注销成功")
        tap(worksTab)
        XCTAssertFalse(local.exists)
        XCTAssertFalse(item("works-open-" + work.id).exists)
        app.terminate(); app.launch(); tap(accountTab)
        XCTAssertTrue(email.waitForExistence(timeout: 8))
        tap(worksTab)
        XCTAssertFalse(local.exists)
        XCTAssertFalse(item("works-open-" + work.id).exists)
        do {
            let previous = try await fixture.get("me")
            XCTAssertNil(previous["email"] as? String)
        } catch let error as NSError {
            XCTAssertEqual(error.code, 401)
        }
        do {
            _ = try await fixture.get("generations/" + work.id)
            XCTFail("Another session for the deleted account was still able to read its work.")
        } catch let error as NSError {
            XCTAssertTrue([401, 403, 404, 410].contains(error.code))
        }
        #else
        throw XCTSkip("Requires a disposable simulator.")
        #endif
    }
}
