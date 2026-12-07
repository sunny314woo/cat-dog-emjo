import XCTest

final class StudioCreationTests: XCTestCase {
    private func element(_ id: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    private func show(_ element: XCUIElement, in app: XCUIApplication) {
        for _ in 0..<3 where !element.isHittable { app.swipeUp() }
        XCTAssertTrue(element.isHittable)
    }

    private func evidence(_ name: String, app: XCUIApplication) {
        let image = XCTAttachment(screenshot: app.screenshot())
        image.name = name
        image.lifetime = .keepAlways
        add(image)
    }

    @MainActor
    func testFirstVisitShowsNineSampleStickersAndPrivacyInAllLanguages() throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        for (language, region, sample, privacy, done) in [
            ("en", "en_US", "A set of nine stickers", "Photos and AI", "Done"),
            ("zh-Hans", "zh_CN", "一套九张贴纸", "照片与 AI", "完成"),
            ("zh-Hant", "zh_TW", "一套九張貼圖", "照片與 AI", "完成")
        ] {
            let app = XCUIApplication()
            app.launchArguments = ["-AppleLanguages", "(\(language))", "-AppleLocale", region]
            // Exercise both screens offline, without contact with any service or saved account.
            app.launchEnvironment["EMJO_API_BASE_URL"] = "offline:"
            app.launch()
            let sampleButton = element("studio-preview-example", in: app)
            XCTAssertTrue(sampleButton.waitForExistence(timeout: 8))
            sampleButton.tap()
            XCTAssertTrue(app.navigationBars[sample].waitForExistence(timeout: 5))
            XCTAssertEqual(app.images.matching(NSPredicate(format: "identifier BEGINSWITH %@", "studio-example-cell-")).count, 9)
            evidence("sample-set-" + language, app: app)
            app.navigationBars.buttons[done].tap()
            let policy = element("studio-privacy", in: app)
            show(policy, in: app)
            policy.tap()
            XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", privacy)).firstMatch.waitForExistence(timeout: 5))
            evidence("photo-privacy-" + language, app: app)
            app.navigationBars.buttons[done].tap()
            XCTAssertTrue(sampleButton.exists)
            app.terminate()
        }
        #else
        throw XCTSkip("Runs with a dedicated offline simulator configuration.")
        #endif
    }

    @MainActor
    func testCreateFourStylesMakeNineAndClaimTwo() async throws {
        try await createStickerPack(group: false)
    }

    @MainActor
    func testCreateGroupPhotoStickerPack() async throws {
        try await createStickerPack(group: true)
    }

    @MainActor
    private func createStickerPack(group: Bool) async throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let env = ProcessInfo.processInfo.environment
        let fixture = env["EMJO_CREATION_UI_FIXTURE"] ?? env["TEST_RUNNER_EMJO_CREATION_UI_FIXTURE"]
        let groupFixture = env["EMJO_GROUP_UI_FIXTURE"] ?? env["TEST_RUNNER_EMJO_GROUP_UI_FIXTURE"]
        try XCTSkipUnless(group ? groupFixture == "EMJO-QA-GROUP-0212" : fixture == "EMJO-QA-PI-20310314",
                          "Requires the selected synthetic image imported by simctl addmedia.")
        let base = try XCTUnwrap(URL(string: "http://127.0.0.1:4192/sticker/api"))
        var request = URLRequest(url: base.appendingPathComponent("mobile/config"))
        request.setValue("ios", forHTTPHeaderField: "X-EMJO-Client")
        request.timeoutInterval = 6
        let (data, response) = try await URLSession.shared.data(for: request)
        let config = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String:Any])
        try XCTSkipUnless((response as? HTTPURLResponse)?.statusCode == 200 && config["ai_provider"] as? String == "demo"
                          && config["delivery_mode"] as? String == "simulated", "Requires the local demo service.")

        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launchEnvironment["EMJO_API_BASE_URL"] = base.absoluteString
        app.launch()
        app.tabBars.buttons["Account"].tap()
        if element("studio-pack-balance", in: app).waitForExistence(timeout: 3) {
            let signOut = element("studio-signout", in: app)
            show(signOut, in: app); signOut.tap()
            app.buttons["Sign out of this account"].tap()
        }
        let address = "create-" + UUID().uuidString.lowercased().prefix(12) + "@example.invalid"
        let email = element("studio-email", in: app)
        XCTAssertTrue(email.waitForExistence(timeout: 8))
        email.tap(); email.typeText(address)
        element("studio-send-code", in: app).tap()
        let notice = element("studio-notice", in: app)
        XCTAssertTrue(notice.waitForExistence(timeout: 10))
        let codeText = notice.label
        let range = try XCTUnwrap(codeText.range(of: "[0-9]{6}", options: .regularExpression))
        let field = element("studio-code", in: app)
        field.tap(); field.typeText(String(codeText[range]))
        element("studio-signin", in: app).tap()
        XCTAssertTrue(element("studio-pack-balance", in: app).waitForExistence(timeout: 8))
        app.tabBars.buttons["Create"].tap()
        if group {
            let groupButton = app.buttons["Group photo"]
            XCTAssertTrue(groupButton.waitForExistence(timeout: 8))
            groupButton.tap()
            XCTAssertTrue(element("studio-group-size", in: app).exists)
            evidence("00-group-subject-and-member-count", app: app)
        }

        let picker = element("studio-photos", in: app)
        show(picker, in: app)
        let enabled = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == YES"), object: picker)
        XCTAssertEqual(XCTWaiter.wait(for: [enabled], timeout: 10), .completed)
        picker.tap()
        // Photos exposes the fixture's embedded TIFF ImageDescription in its image label.
        let label = group ? "EMJO QA GROUP 0212 synthetic reference" : "EMJO QA PI 20310314 synthetic reference"
        let syntheticPhotos = app.images.matching(NSPredicate(format: "label CONTAINS %@", label))
        let synthetic = syntheticPhotos.firstMatch
        XCTAssertTrue(synthetic.waitForExistence(timeout: 12))
        XCTAssertEqual(syntheticPhotos.count, 1, "Select only the uniquely tagged synthetic fixture.")
        // The remote Photos grid exposes images with frames but no accessibility hit point.
        let tile = synthetic.frame
        XCTAssertTrue(app.frame.contains(tile))
        app.coordinate(withNormalizedOffset: .zero)
            .withOffset(CGVector(dx: tile.midX - app.frame.minX, dy: tile.midY - app.frame.minY)).tap()
        let add = app.buttons.matching(NSPredicate(format: "label IN %@ OR label BEGINSWITH[c] %@",
                                                   ["Done", "完成", "添加"], "Add")).firstMatch
        if !group || add.waitForExistence(timeout: 3) {
            XCTAssertTrue(add.waitForExistence(timeout: 6))
            add.tap()
        }

        let edit = element("studio-edit-photo-1", in: app)
        XCTAssertTrue(edit.waitForExistence(timeout: 8))
        evidence("01-selected-synthetic-photo", app: app)
        let next = element("studio-review-photos", in: app)
        show(next, in: app); next.tap()
        let consent = element("studio-consent", in: app)
        let generate = element("studio-create", in: app)
        XCTAssertTrue(element("studio-creation-cost", in: app).exists)
        XCTAssertTrue(element("studio-privacy", in: app).exists)
        XCTAssertFalse(generate.isEnabled)
        show(consent, in: app); consent.tap()
        show(generate, in: app)
        XCTAssertTrue(generate.isEnabled)
        evidence("02-reviewed-photo-and-consent", app: app)
        generate.tap()

        let styles = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "studio-style-"))
        XCTAssertTrue(styles.firstMatch.waitForExistence(timeout: 45))
        XCTAssertEqual(styles.count, 4)
        let makeNine = element("studio-make-nine", in: app)
        XCTAssertFalse(makeNine.isEnabled)
        styles.element(boundBy: 0).tap()
        evidence("03-four-personal-style-options", app: app)
        show(makeNine, in: app); makeNine.tap()

        let cells = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "studio-cell-"))
        XCTAssertTrue(cells.firstMatch.waitForExistence(timeout: 60))
        XCTAssertEqual(cells.count, 9)
        if group { XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "Group stickers")).firstMatch.exists) }
        let claim = element("studio-claim", in: app)
        let first = element("studio-cell-2", in: app)
        let second = element("studio-cell-5", in: app)
        first.tap()
        XCTAssertFalse(claim.isEnabled)
        second.tap()
        XCTAssertTrue(claim.isEnabled)
        evidence("04-nine-stickers-two-selected", app: app)
        show(claim, in: app); claim.tap()
        app.alerts.buttons["Confirm"].tap()
        let publish = element("studio-publish", in: app)
        XCTAssertTrue(publish.waitForExistence(timeout: 20))
        XCTAssertTrue(element("studio-messages-ready", in: app).waitForExistence(timeout: 20))
        XCTAssertFalse(claim.exists)
        XCTAssertTrue(element("studio-cell-2", in: app).isEnabled)
        XCTAssertFalse(element("studio-cell-3", in: app).isEnabled)
        XCTAssertTrue(element("studio-cell-5", in: app).isEnabled)
        evidence("05-two-claimed-messages-ready", app: app)
        publish.tap()
        XCTAssertTrue(element("studio-messages-guide", in: app).waitForExistence(timeout: 8))
        evidence("06-messages-instructions", app: app)
        app.navigationBars.buttons["Done"].tap()
        let owned = element("studio-cell-2", in: app)
        show(owned, in: app); owned.tap()
        XCTAssertTrue(element("studio-export-share", in: app).waitForExistence(timeout: 10))
        XCTAssertTrue(element("studio-export-save", in: app).exists)
        evidence("07-export-owned-sticker", app: app)
        #else
        throw XCTSkip("The photo picker creation test uses an explicitly seeded simulator.")
        #endif
    }
}
