import CryptoKit
import Foundation

extension Notification.Name {
    static let stickerLibraryPublished = Notification.Name("StickerLibraryPublished")
}

enum StickerError: LocalizedError {
    case sharedContainerUnavailable, invalidSelection, invalidSample

    var errorDescription: String? {
        switch self {
        case .sharedContainerUnavailable: return String(localized: "The shared Messages library is unavailable. Check App Groups for both targets.")
        case .invalidSelection: return String(localized: "Choose two different stickers.")
        case .invalidSample: return String(localized: "The sticker library needs repair. Open My Pet Stickers to sync it.")
        }
    }
}

struct StickerEntry: Codable, Equatable {
    let cell: Int
    let label: String
    let sha256: String

    var descriptions: [String: String]? = nil

    // Existing manifests store the English caption. Resolve it when displayed
    // so a language change also applies to previously claimed stickers.
    var localizedLabel: String {
        if let descriptions, let language = Bundle.preferredLocalizations(
            from: Array(descriptions.keys), forPreferences: Bundle.main.preferredLocalizations
        ).first, let text = descriptions[language] { return text }
        return Bundle.main.localizedString(forKey: label, value: label, table: nil)
    }
}

struct CachedStickerWork: Codable, Identifiable {
    let id: String
    let revision: UUID
    let entries: [StickerEntry]
}

struct StickerSnapshot: Codable {
    let version: Int
    let account: String
    let revision: UUID
    let entries: [StickerEntry]
    var workID: String? = nil
    var olderWorks: [CachedStickerWork]? = nil

    var works: [CachedStickerWork] {
        [CachedStickerWork(id: workID ?? "sample", revision: revision, entries: entries)] + (olderWorks ?? [])
    }
    var isStudio: Bool { account.hasPrefix("studio:") }
}

struct StickerLibrary {
    static let labels = [
        "Tabby kitten waving hello", "Kitten holding up a paw", "Kitten sending a heart",
        "Grumpy kitten", "Teary-eyed kitten", "Kitten leaping with paws up",
        "Kitten rolling its eyes", "Sleeping kitten curled up", "Kitten showing its paw pads"
    ]
    let root: URL
    private let files = FileManager.default

    static var groupID: String {
        Bundle.main.object(forInfoDictionaryKey: "StickerAppGroup") as? String ?? ""
    }

    static var changeNotification: String { groupID + ".libraryChanged" }

    static func shared() throws -> Self {
        guard !groupID.isEmpty,
              let group = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: groupID)
        else { throw StickerError.sharedContainerUnavailable }
        return Self(root: group.appendingPathComponent("Library/Application Support/StickerLibrary"))
    }

    private var manifest: URL { root.appendingPathComponent("active.json") }
    private var versions: URL { root.appendingPathComponent("versions") }

    func file(_ cell: Int, in revision: UUID) -> URL {
        versions.appendingPathComponent(revision.uuidString).appendingPathComponent("cat-\(cell).png")
    }

    func snapshot() throws -> StickerSnapshot? {
        let data: Data
        do { data = try Data(contentsOf: manifest) }
        catch let error as NSError where error.domain == NSCocoaErrorDomain && error.code == NSFileReadNoSuchFileError { return nil }
        let state = try JSONDecoder().decode(StickerSnapshot.self, from: data)
        guard state.version == 1, Set(state.works.map(\.id)).count == state.works.count,
              state.works.allSatisfy({ work in
                  let cells = work.entries.map(\.cell)
                  return Self.valid(cells) && cells == cells.sorted()
              }) else { throw StickerError.invalidSample }
        return state
    }

    private static func valid(_ cells: [Int]) -> Bool {
        [0, 2, 9].contains(cells.count) && Set(cells).count == cells.count && cells.allSatisfy { (1...9).contains($0) }
    }

    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    // A single writer prepares a new revision. Readers can discover it only after the manifest commit.
    func publish(account: String, cells: [Int], workID: String? = nil,
                 descriptions: [Int: [String: String]] = [:], makeActive: Bool = true,
                 source: (Int) throws -> Data) throws {
        guard Self.valid(cells) else { throw StickerError.invalidSelection }
        let previous = try? snapshot()
        let compatibleWorks = previous?.account == account && previous?.workID != nil ? (previous?.works ?? []) : []
        let revision = UUID()
        let folder = versions.appendingPathComponent(revision.uuidString)
        try files.createDirectory(at: folder, withIntermediateDirectories: true)
        do {
            let entries = try cells.sorted().map { cell in
                let bytes = try source(cell)
                guard bytes.count < 500_000, bytes.starts(with: [137,80,78,71,13,10,26,10]) else { throw StickerError.invalidSample }
                try bytes.write(to: file(cell, in: revision), options: .atomic)
                let captions = descriptions[cell]
                if workID != nil && (captions?["en"] ?? "").isEmpty { throw StickerError.invalidSample }
                return StickerEntry(cell: cell, label: captions?["en"] ?? Self.labels[cell - 1],
                                    sha256: Self.digest(bytes), descriptions: captions)
            }
            let state: StickerSnapshot
            if let workID, let previous, !makeActive, compatibleWorks.dropFirst().contains(where: { $0.id == workID }) {
                let updated = CachedStickerWork(id: workID, revision: revision, entries: entries)
                state = StickerSnapshot(version: previous.version, account: account, revision: previous.revision,
                                        entries: previous.entries, workID: previous.workID,
                                        olderWorks: compatibleWorks.dropFirst().map { $0.id == workID ? updated : $0 })
            } else {
                let older = workID.map { id in compatibleWorks.filter { $0.id != id } } ?? []
                state = StickerSnapshot(version: 1, account: account, revision: revision, entries: entries,
                                        workID: workID, olderWorks: older.isEmpty ? nil : older)
            }
            try commit(state)
        } catch {
            try? files.removeItem(at: folder)
            throw error
        }
    }

    func activate(account: String, workID: String, cells: [Int]) throws -> Bool {
        guard let state = try snapshot(), state.isStudio, state.account == account,
              let work = state.works.first(where: { $0.id == workID }),
              !cells.isEmpty, work.entries.map(\.cell) == cells else { return false }
        if state.workID != workID {
            try commit(StickerSnapshot(version: state.version, account: account, revision: work.revision,
                                       entries: work.entries, workID: workID,
                                       olderWorks: state.works.filter { $0.id != workID }))
        }
        return true
    }

    // Revoke access from the manifest before removing obsolete files. Other works stay usable.
    func reconcile(account: String, workID: String, allowed: Set<Int>) throws {
        guard let state = try snapshot(), state.isStudio, state.account == account,
              let cached = state.works.first(where: { $0.id == workID }) else { return }
        let kept = cached.entries.filter { allowed.contains($0.cell) }
        guard kept.count != cached.entries.count else { return }
        if !kept.isEmpty, Self.valid(kept.map(\.cell)) {
            do {
                try publish(account: account, cells: kept.map(\.cell), workID: workID,
                            descriptions: Dictionary(uniqueKeysWithValues: kept.map { ($0.cell, $0.descriptions ?? ["en": $0.label]) }),
                            makeActive: false) { cell in
                    guard let entry = kept.first(where: { $0.cell == cell }),
                          let url = verifiedURL(for: entry, revision: cached.revision)
                    else { throw StickerError.invalidSample }
                    return try Data(contentsOf: url)
                }
                return
            } catch {
                // A damaged remaining file must not keep a revoked sticker available.
            }
        }
        let others = state.works.filter { $0.id != workID }
        if let active = others.first {
            try commit(StickerSnapshot(version: 1, account: account, revision: active.revision,
                                       entries: active.entries, workID: active.id, olderWorks: Array(others.dropFirst())))
        } else {
            try publish(account: account, cells: []) { _ in throw StickerError.invalidSample }
        }
    }

    // During account erasure, publish the signed-out manifest first, then ensure all
    // unreferenced PNGs are physically gone. A signed-out retry must repeat that sweep.
    func clearStudioAccount() throws {
        if let current = try? snapshot(), !current.isStudio {
            try removeUnusedVersions(keeping: current)
            return
        }
        try publish(account: "signed-out", cells: []) { _ in throw StickerError.invalidSample }
        guard let cleared = try snapshot() else { throw StickerError.invalidSample }
        try removeUnusedVersions(keeping: cleared)
    }

    private func commit(_ state: StickerSnapshot) throws {
        try JSONEncoder().encode(state).write(to: manifest, options: .atomic)
        notify_post(Self.changeNotification)
        NotificationCenter.default.post(name: .stickerLibraryPublished, object: nil)
        try? removeUnusedVersions(keeping: state)
    }

    private func removeUnusedVersions(keeping state: StickerSnapshot) throws {
        let retained = Set(state.works.map { $0.revision.uuidString })
        let previous = try files.contentsOfDirectory(at: versions, includingPropertiesForKeys: nil)
        for url in previous where !retained.contains(url.lastPathComponent) && UUID(uuidString: url.lastPathComponent) != nil {
            try files.removeItem(at: url)
        }
    }

    func verifiedURL(for entry: StickerEntry, revision: UUID) -> URL? {
        let url = file(entry.cell, in: revision)
        guard let bytes = try? Data(contentsOf: url), Self.digest(bytes) == entry.sha256 else { return nil }
        return url
    }
}
