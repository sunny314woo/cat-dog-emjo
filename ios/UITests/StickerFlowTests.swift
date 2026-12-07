import XCTest

final class StickerFlowTests: XCTestCase {
    private func openSample(in app: XCUIApplication, accountTitle: String) {
        app.tabBars.buttons[accountTitle].tap()
        let sample = app.buttons["studio-device-sample"]
        XCTAssertTrue(sample.waitForExistence(timeout: 6))
        sample.tap()
    }

    func testClaimReopenUnlockAndSwitchAccounts() {
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launchEnvironment["EMJO_UI_TEST_SUITE"] = UUID().uuidString
        app.launchEnvironment["EMJO_API_BASE_URL"] = "http://127.0.0.1:9/sticker/api"
        app.launch()
        openSample(in: app, accountTitle: "Account")
        let claim = app.buttons["claim"]
        XCTAssertTrue(claim.waitForExistence(timeout: 10))
        XCTAssertFalse(claim.isEnabled)
        app.buttons["cell-2"].tap()
        XCTAssertFalse(claim.isEnabled)
        app.buttons["cell-8"].tap()
        XCTAssertTrue(claim.isEnabled)
        claim.tap()
        XCTAssertTrue(app.staticTexts["2 ready in Messages"].waitForExistence(timeout: 5))
        app.terminate()
        app.launch()
        openSample(in: app, accountTitle: "Account")
        XCTAssertTrue(app.staticTexts["2 ready in Messages"].waitForExistence(timeout: 5))
        app.buttons["prototype-controls"].tap()
        app.buttons["Simulate full unlock"].tap()
        XCTAssertTrue(app.staticTexts["9 ready in Messages"].waitForExistence(timeout: 5))
        app.buttons["prototype-controls"].tap()
        app.buttons["Switch from account A"].tap()
        XCTAssertTrue(claim.waitForExistence(timeout: 5))
        XCTAssertFalse(claim.isEnabled)
        app.buttons["prototype-controls"].tap()
        app.buttons["Switch from account B"].tap()
        XCTAssertTrue(app.staticTexts["9 ready in Messages"].waitForExistence(timeout: 5))
    }

    func testChineseInterfacesCanClaimTwoStickers() {
        let cases = [
            ("zh-Hans", "zh_CN", "我的贴纸", "小猫眼里含着泪", "领取贴纸（已选 2/2 张）", "已有 2 张贴纸可在「信息」中使用"),
            ("zh-Hant", "zh_TW", "我的貼圖", "小貓眼裡含著淚", "領取貼圖（已選 2/2 張）", "已有 2 張貼圖可在「訊息」中使用")
        ]
        for (language, locale, title, caption, claimText, ready) in cases {
            let app = XCUIApplication()
            app.launchArguments = ["-AppleLanguages", "(\(language))", "-AppleLocale", locale]
            app.launchEnvironment["EMJO_UI_TEST_SUITE"] = UUID().uuidString
            app.launchEnvironment["EMJO_API_BASE_URL"] = "http://127.0.0.1:9/sticker/api"
            app.launch()
            openSample(in: app, accountTitle: language == "zh-Hans" ? "账户" : "帳戶")
            XCTAssertTrue(app.navigationBars[title].waitForExistence(timeout: 5))
            XCTAssertEqual(app.buttons["cell-5"].label, caption)
            app.buttons["cell-5"].tap()
            app.buttons["cell-6"].tap()
            XCTAssertEqual(app.buttons["claim"].label, claimText)
            app.buttons["claim"].tap()
            XCTAssertTrue(app.staticTexts[ready].waitForExistence(timeout: 5))
            app.terminate()
        }
    }

    func testClaimedStickersAppearInMessagesAndEnterAnUnsentDraft() throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false

        let app = XCUIApplication()
        let messages = XCUIApplication(bundleIdentifier: "com.apple.MobileSMS")
        let language = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        messages.launchArguments = language
        if messages.state == .notRunning {
            messages.launch()
        } else {
            messages.activate()
        }
        if messages.buttons["ConversationTitle"].exists,
           messages.buttons["ConversationTitle"].label == "+1 (888) 555-1212" {
            messages.buttons["BackButton"].tap()
        }
        let sampleNumber = "+1 (888) 555-1212"
        let numbers = messages.cells.staticTexts
        let targetMatches = numbers.matching(NSPredicate(format: "label == %@", sampleNumber))
        let secondMatches = numbers.matching(NSPredicate(format: "label == %@", "+1 (555) 564-8583"))
        let recipient = targetMatches.firstMatch
        try XCTSkipUnless(recipient.waitForExistence(timeout: 5) && targetMatches.count == 1
                           && secondMatches.count == 1,
                          "The two distinct built-in simulator conversation labels are required.")
        app.launchArguments = language
        app.launchEnvironment["EMJO_UI_TEST_SUITE"] = UUID().uuidString
        app.launchEnvironment["EMJO_API_BASE_URL"] = "http://127.0.0.1:9/sticker/api"
        app.launch()
        openSample(in: app, accountTitle: "账户")
        app.buttons["cell-5"].tap()
        app.buttons["cell-6"].tap()
        app.buttons["claim"].tap()
        XCTAssertTrue(app.staticTexts["已有 2 张贴纸可在「信息」中使用"].waitForExistence(timeout: 5))
        // A previous simulator installation may still be registered in the running Messages host.
        messages.terminate()
        messages.launch()
        // Messages can present two one-time welcome sheets in sequence on a fresh simulator.
        for label in ["好", "继续", "OK", "Continue"] where !recipient.isHittable {
            let button = messages.buttons[label]
            if button.waitForExistence(timeout: 3), button.isHittable { button.tap() }
        }
        recipient.tap()
        let title = messages.buttons["ConversationTitle"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        XCTAssertEqual(title.label, sampleNumber)
        // Messages exposes the composer under either identifier on the same simulator.
        let entry = messages.descendants(matching: .any).matching(
            NSPredicate(format: "identifier IN %@", ["MessageEntryView", "entryView"])
        ).firstMatch
        let field = entry.textFields["messageBodyField"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        let removeAttachment = entry.buttons.matching(NSPredicate(format: "label IN[c] %@",
            ["从信息中移除App", "從訊息移除App", "Remove app from message"])).firstMatch
        let send = entry.buttons["sendButton"]
        let value = field.value as? String ?? ""
        let hasText = !value.isEmpty && value != field.placeholderValue
        try XCTSkipIf(removeAttachment.exists || send.exists || hasText,
                      "Keep an existing draft intact.")
        messages.buttons.matching(NSPredicate(format: "label IN[c] %@", ["添加", "加入", "add"])).firstMatch.tap()
        let extensionName = messages.descendants(matching: .any).matching(NSPredicate(format: "label IN %@", ["我的贴纸", "我的貼圖", "My Pet Stickers"])).firstMatch
        if !extensionName.isHittable {
            let start = messages.coordinate(withNormalizedOffset: CGVector(dx: 0.35, dy: 0.9))
            let end = messages.coordinate(withNormalizedOffset: CGVector(dx: 0.35, dy: 0.35))
            start.press(forDuration: 0.1, thenDragTo: end)
        }
        XCTAssertTrue(extensionName.waitForExistence(timeout: 5))
        extensionName.tap()
        let first = messages.descendants(matching: .any).matching(NSPredicate(format: "label IN %@",
            ["小猫眼里含着泪", "小貓眼裡含著淚", "Teary-eyed kitten"])).firstMatch
        let second = messages.descendants(matching: .any).matching(NSPredicate(format: "label IN %@",
            ["小猫举着爪子跃起", "小貓舉起前腳跳了起來", "Kitten leaping with paws up"])).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 5))
        XCTAssertTrue(second.exists)
        let caption = first.label
        first.tap()

        let draft = entry.descendants(matching: .any)["Sticker: \(caption)"]
        XCTAssertTrue(draft.waitForExistence(timeout: 5))
        XCTAssertTrue(draft.label.contains(caption))
        XCTAssertTrue(send.isEnabled)
        XCTAssertTrue(removeAttachment.isHittable)
        removeAttachment.tap()
        XCTAssertTrue(draft.waitForNonExistence(timeout: 5))
        messages.buttons["BackButton"].tap()
        XCTAssertTrue(recipient.waitForExistence(timeout: 5))
        #else
        throw XCTSkip("The native Messages test uses simulator-only sample conversations.")
        #endif
    }
}
