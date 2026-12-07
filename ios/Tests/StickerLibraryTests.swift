import Messages
import XCTest
@testable import MyPetStickers

final class StickerLibraryTests: XCTestCase {
    private var root: URL!
    private var library: StickerLibrary!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        library = StickerLibrary(root: root)
    }

    override func tearDownWithError() throws {
        if FileManager.default.fileExists(atPath: root.path) { try FileManager.default.removeItem(at: root) }
    }

    private func bytes(_ cell: Int) throws -> Data {
        try Data(contentsOf: XCTUnwrap(Bundle.main.url(forResource: "cat-\(cell)", withExtension: "png", subdirectory: "DemoCat")))
    }

    func testUnlockPreservesBothFilesAndNativeStickerDescriptions() throws {
        XCTAssertNil(try library.snapshot())
        try library.publish(account: "A", cells: [8, 2], source: bytes)
        let free = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(free.entries.map(\.cell), [2, 8])
        try library.publish(account: "A", cells: Array(1...9), source: bytes)
        let full = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(full.entries.map(\.cell), Array(1...9))
        XCTAssertEqual(full.entries.filter { [2, 8].contains($0.cell) }, free.entries)
        for entry in full.entries {
            let path = try XCTUnwrap(library.verifiedURL(for: entry, revision: full.revision))
            let image = try XCTUnwrap(UIImage(contentsOfFile: path.path)?.cgImage)
            XCTAssertEqual(image.width, 408)
            XCTAssertEqual(image.height, 408)
            let sticker = try MSSticker(contentsOfFileURL: path, localizedDescription: entry.label)
            XCTAssertEqual(sticker.localizedDescription, entry.label)
        }
    }

    func testInterruptedWriteAndInvalidClaimsKeepPublishedRevision() throws {
        try library.publish(account: "A", cells: [2, 8], source: bytes)
        let saved = try XCTUnwrap(library.snapshot())
        XCTAssertThrowsError(try library.publish(account: "A", cells: Array(1...9)) { cell in
            if cell == 4 { throw CocoaError(.fileWriteOutOfSpace) }
            return try self.bytes(cell)
        })
        for invalid in [[1], [2, 2], [1, 10]] {
            XCTAssertThrowsError(try library.publish(account: "A", cells: invalid, source: bytes))
        }
        let state = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(state.revision, saved.revision)
        XCTAssertTrue(state.entries.allSatisfy { library.verifiedURL(for: $0, revision: state.revision) != nil })
        let versions = try FileManager.default.contentsOfDirectory(atPath: root.appendingPathComponent("versions").path)
        XCTAssertEqual(versions, [saved.revision.uuidString])
    }

    func testRemoteWorksStaySeparateAndRevokedCellsLeaveMessages() throws {
        let account = "studio:qa:alice"
        let all = Array(1...9)
        let captions = Dictionary(uniqueKeysWithValues: all.map { ($0, ["en":"Reaction \($0)", "zh-Hans":"表情 \($0)"]) })
        try library.publish(account: account, cells: all, workID: "first", descriptions: captions, source: bytes)
        let before = try XCTUnwrap(library.snapshot())
        try library.publish(account: account, cells: [2, 4], workID: "second", descriptions: captions, source: bytes)
        XCTAssertEqual(try library.snapshot()?.works.map(\.id), ["second", "first"])
        XCTAssertFalse(try library.activate(account: "studio:prod:alice", workID: "first", cells: all))
        XCTAssertFalse(try library.activate(account: account, workID: "first", cells: [3, 6]))
        XCTAssertTrue(try library.activate(account: account, workID: "first", cells: all))
        let switched = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(switched.works.map(\.id), ["first", "second"])
        XCTAssertEqual(switched.revision, before.revision)
        XCTAssertTrue(try library.activate(account: account, workID: "second", cells: [2, 4]))
        try library.reconcile(account: "studio:prod:alice", workID: "first", allowed: [])
        XCTAssertEqual(try library.snapshot()?.works.last?.entries.count, 9)
        try library.reconcile(account: account, workID: "first", allowed: [3, 6])
        let reduced = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(reduced.workID, "second")
        XCTAssertEqual(reduced.works.first { $0.id == "first" }?.entries.map(\.cell), [3, 6])
        XCTAssertEqual(reduced.works.first { $0.id == "second" }?.entries.map(\.cell), [2, 4])
        XCTAssertFalse(FileManager.default.fileExists(atPath: library.file(1, in: before.revision).path))
        try library.reconcile(account: account, workID: "first", allowed: [])
        XCTAssertEqual(try library.snapshot()?.works.map(\.id), ["second"])
        try library.publish(account: "studio:qa:bob", cells: [1, 5], workID: "third", descriptions: captions, source: bytes)
        XCTAssertEqual(try library.snapshot()?.works.map(\.id), ["third"])
        let active = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(active.entries.first?.descriptions?["en"], "Reaction 1")
        try library.reconcile(account: "studio:qa:bob", workID: "third", allowed: [])
        XCTAssertEqual(try library.snapshot()?.entries.count, 0)
    }

    func testErasureRemovesEveryPrivateRevisionAndRetriesAfterDiskFailure() throws {
        let labels = [1: ["en": "One"], 2: ["en": "Two"]]
        for id in ["first", "second"] {
            try library.publish(account: "studio:fixture", cells: [1, 2], workID: id,
                                descriptions: labels, source: bytes)
        }
        let previous = try XCTUnwrap(library.snapshot())
        try library.clearStudioAccount()
        let cleared = try XCTUnwrap(library.snapshot())
        XCTAssertEqual(cleared.account, "signed-out")
        XCTAssertTrue(cleared.entries.isEmpty)
        for work in previous.works {
            XCTAssertFalse(FileManager.default.fileExists(atPath: library.file(1, in: work.revision).path))
        }
        let versions = library.file(1, in: cleared.revision).deletingLastPathComponent().deletingLastPathComponent()
        try FileManager.default.removeItem(at: versions)
        try Data().write(to: versions)
        XCTAssertThrowsError(try library.clearStudioAccount())
        try FileManager.default.removeItem(at: versions)
        let orphan = library.file(1, in: UUID())
        try FileManager.default.createDirectory(at: orphan.deletingLastPathComponent(), withIntermediateDirectories: true)
        try bytes(1).write(to: orphan)
        try library.clearStudioAccount()
        XCTAssertFalse(FileManager.default.fileExists(atPath: orphan.path))

        try library.publish(account: "sample", cells: [1, 2], source: bytes)
        let sample = try XCTUnwrap(library.snapshot())
        try library.clearStudioAccount()
        XCTAssertEqual(try library.snapshot()?.revision, sample.revision)
        XCTAssertTrue(FileManager.default.fileExists(atPath: library.file(1, in: sample.revision).path))
    }

    func testMissingDamagedAndOrphanFilesDoNotGrantAccess() throws {
        try library.publish(account: "A", cells: [2, 8], source: bytes)
        let saved = try XCTUnwrap(library.snapshot())
        try bytes(9).write(to: library.file(9, in: saved.revision))
        try FileManager.default.removeItem(at: library.file(2, in: saved.revision))
        try bytes(1).write(to: library.file(8, in: saved.revision))
        XCTAssertEqual(try library.snapshot()?.entries.map(\.cell), [2, 8])
        XCTAssertTrue(saved.entries.allSatisfy { library.verifiedURL(for: $0, revision: saved.revision) == nil })
        try Data("invalid".utf8).write(to: root.appendingPathComponent("active.json"))
        XCTAssertThrowsError(try library.snapshot())
    }

    @MainActor
    func testAppRepairsItsSharedContainerAndSwitchesAccounts() throws {
        let suite = try XCTUnwrap(UserDefaults(suiteName: UUID().uuidString))
        let group = try StickerLibrary.shared()
        let shared = StickerLibrary(root: group.root.appendingPathComponent("test-" + UUID().uuidString))
        defer { try? FileManager.default.removeItem(at: shared.root) }
        let work = SampleWork(defaults: suite, openLibrary: { shared })
        work.claim([2, 8])
        work.claim([1, 9])
        XCTAssertEqual(work.cells, [2, 8])
        let state = try XCTUnwrap(shared.snapshot())
        try FileManager.default.removeItem(at: shared.file(2, in: state.revision))
        work.sync()
        let restored = try XCTUnwrap(shared.snapshot())
        XCTAssertEqual(restored.entries, state.entries)
        XCTAssertNotEqual(restored.revision, state.revision)
        try Data("bad-index".utf8).write(to: shared.root.appendingPathComponent("active.json"))
        work.sync()
        XCTAssertEqual(try shared.snapshot()?.entries, state.entries)
        #if DEBUG
        work.unlockSample()
        let again = SampleWork(defaults: suite, openLibrary: { shared })
        XCTAssertEqual(again.cells, Array(1...9))
        again.switchAccount()
        XCTAssertEqual(try shared.snapshot()?.account, "B")
        XCTAssertEqual(try shared.snapshot()?.entries.count, 0)
        again.switchAccount()
        XCTAssertEqual(try shared.snapshot()?.entries.map(\.cell), Array(1...9))
        #endif
    }

    func testAppAndMessagesShipTheSameLocalizedStickerLibrary() throws {
        let plugin = try XCTUnwrap(Bundle.main.builtInPlugInsURL).appendingPathComponent("PetMessages.appex")
        let bundles = [Bundle.main, try XCTUnwrap(Bundle(url: plugin))]
        let cases = [
            ("en", "My Pet Stickers", "Teary-eyed kitten", "Open My Pet Stickers to sync the sticker library."),
            ("zh-Hans", "我的贴纸", "小猫眼里含着泪", "请打开「我的贴纸」同步贴纸。"),
            ("zh-Hant", "我的貼圖", "小貓眼裡含著淚", "請打開「我的貼圖」同步貼圖。")
        ]
        for bundle in bundles {
            let englishURL = try XCTUnwrap(bundle.url(forResource: "Localizable", withExtension: "strings", subdirectory: nil, localization: "en"))
            let decoder = PropertyListDecoder()
            let english = try decoder.decode([String: String].self, from: Data(contentsOf: englishURL))
            for (language, name, caption, repair) in cases {
                let folder = try XCTUnwrap(bundle.url(forResource: language, withExtension: "lproj"))
                let localized = try XCTUnwrap(Bundle(url: folder))
                let strings = try decoder.decode([String: String].self, from: Data(contentsOf: folder.appendingPathComponent("Localizable.strings")))
                XCTAssertEqual(Set(strings.keys), Set(english.keys), "Missing translations in \(bundle.bundleIdentifier ?? "") / \(language)")
                XCTAssertTrue(strings.values.allSatisfy { !$0.isEmpty })
                XCTAssertEqual(localized.localizedString(forKey: "CFBundleDisplayName", value: nil, table: "InfoPlist"), name)
                XCTAssertEqual(localized.localizedString(forKey: StickerLibrary.labels[4], value: nil, table: nil), caption)
                XCTAssertEqual(localized.localizedString(forKey: "Open My Pet Stickers to sync the sticker library.", value: nil, table: nil), repair)
                for label in StickerLibrary.labels {
                    XCTAssertNotEqual(localized.localizedString(forKey: label, value: "MISSING", table: nil), "MISSING")
                }
            }
        }
    }
}
