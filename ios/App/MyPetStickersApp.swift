import SwiftUI

@main
struct MyPetStickersApp: App {
    @StateObject private var routing = StudioRouting()
    var body: some Scene {
        WindowGroup {
            StickerHome(route: routing.route, offlineScope: routing.offlineScope, resolveRoute: routing.resolve)
                .id(routing.route)
        }
    }
}

private struct SampleRights: Codable {
    var account = "A"
    var cellsByAccount: [String: [Int]] = [:]
    var cells: [Int] { cellsByAccount[account] ?? [] }
}

@MainActor
final class SampleWork: ObservableObject {
    @Published private var rights = SampleRights()
    @Published private(set) var error: String?
    @Published private(set) var synced = false
    @Published private(set) var studioActive = false
    private let openLibrary: () throws -> StickerLibrary
    private let defaults: UserDefaults
    private let key = "prototype.sampleRights.v1"

    var cells: [Int] { rights.cells }
    var account: String { rights.account }

    init(defaults: UserDefaults = .standard, openLibrary: @escaping () throws -> StickerLibrary = StickerLibrary.shared) {
        self.openLibrary = openLibrary
        #if DEBUG
        if let suite = ProcessInfo.processInfo.environment["EMJO_UI_TEST_SUITE"], let testDefaults = UserDefaults(suiteName: suite) {
            self.defaults = testDefaults
        } else { self.defaults = defaults }
        #else
        self.defaults = defaults
        #endif
        if let bytes = self.defaults.data(forKey: key) {
            do { rights = try JSONDecoder().decode(SampleRights.self, from: bytes) }
            catch { self.error = String(localized: "The local sample record could not be read.") }
        }
        sync()
    }

    static func imageURL(_ cell: Int) throws -> URL {
        guard let url = Bundle.main.url(forResource: "cat-\(cell)", withExtension: "png", subdirectory: "DemoCat")
        else { throw StickerError.invalidSample }
        return url
    }

    private func save(_ next: SampleRights) throws {
        let bytes = try JSONEncoder().encode(next)
        defaults.set(bytes, forKey: key)
        rights = next
    }

    func sync() {
        do {
            let library = try openLibrary()
            let previous = try? library.snapshot()
            studioActive = previous?.isStudio == true
            if studioActive {
                synced = false
                error = nil
                return
            }
            if let previous, previous.account == account,
               previous.entries.map(\.cell) == cells,
               previous.entries.allSatisfy({ library.verifiedURL(for: $0, revision: previous.revision) != nil }) {
                synced = true
                error = nil
                return
            }
            try library.publish(account: account, cells: cells) { try Data(contentsOf: Self.imageURL($0)) }
            synced = true
            error = nil
        } catch { synced = false; self.error = error.localizedDescription }
    }

    func claim(_ choice: Set<Int>) {
        guard cells.isEmpty, choice.count == 2, choice.allSatisfy({ (1...9).contains($0) }) else { return }
        setCells(choice.sorted())
    }

    private func setCells(_ cells: [Int]) {
        var next = rights
        next.cellsByAccount[account] = cells
        do { try save(next); sync() }
        catch { synced = false; self.error = error.localizedDescription }
    }

    #if DEBUG
    func unlockSample() { setCells(Array(1...9)) }

    func switchAccount() {
        var next = rights
        next.account = account == "A" ? "B" : "A"
        do {
            if try openLibrary().snapshot()?.isStudio == true { return }
            // Invalidate the old account's extension content before displaying the new account.
            try openLibrary().publish(account: next.account, cells: []) { _ in throw StickerError.invalidSample }
            try save(next)
            sync()
        } catch { synced = false; self.error = error.localizedDescription }
    }
    #endif
}

struct SampleWorkView: View {
    @StateObject private var work = SampleWork()
    @State private var selected: Set<Int> = []
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dismiss) private var dismiss
    private let accent = StudioTheme.accent

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("Tabby reactions").font(.largeTitle.bold())
                    Text(work.studioActive ? String(localized: "Sample collection") : work.cells.isEmpty ? String(localized: "Pick two stickers to use in Messages.") : String(localized: "In Messages, tap + and open My Pet Stickers."))
                        .font(.body).foregroundStyle(.secondary)
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 3), spacing: 10) {
                        ForEach(1...9, id: \.self) { cell in tile(cell) }
                    }
                    if let error = work.error {
                        Text(error).foregroundStyle(.red)
                        Button("Retry sync") { work.sync() }
                    }
                }.padding(20)
            }
            .navigationTitle("My Pet Stickers")
            .navigationBarTitleDisplayMode(.inline)
            .safeAreaInset(edge: .bottom) {
                if work.cells.isEmpty && !work.studioActive {
                    Button("Claim \(selected.count) of 2") { work.claim(selected) }
                        .buttonStyle(.borderedProminent).controlSize(.large).tint(accent)
                        .disabled(selected.count != 2)
                        .accessibilityIdentifier("claim").padding()
                } else if work.synced {
                    Label("\(work.cells.count) ready in Messages", systemImage: "checkmark.circle.fill")
                        .font(.headline).accessibilityIdentifier("library-status").padding()
                }
            }
            #if DEBUG
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button(studioText("done")) { dismiss() } }
                if !work.studioActive {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            if work.cells.count < 9 {
                                Button("Simulate full unlock") { work.unlockSample(); selected = [] }
                            }
                            Button("Switch from account \(work.account)") { work.switchAccount(); selected = [] }
                        } label: {
                            Label("Prototype controls", systemImage: "ellipsis.circle")
                        }.accessibilityIdentifier("prototype-controls")
                    }
                }
            }
            #endif
        }
        .onAppear { work.sync() }
        .onChange(of: scenePhase) { _, phase in if phase == .active { work.sync() } }
    }

    @ViewBuilder
    private func tile(_ cell: Int) -> some View {
        let checked = !work.studioActive && (work.cells.contains(cell) || selected.contains(cell))
        let artwork = ZStack(alignment: .bottomTrailing) {
            RoundedRectangle(cornerRadius: 15).fill(Color(uiColor: .secondarySystemBackground))
            if let url = try? SampleWork.imageURL(cell), let uiImage = UIImage(contentsOfFile: url.path) {
                Image(uiImage: uiImage).resizable().scaledToFit().padding(5)
            }
            if checked {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.white, accent).padding(6)
            }
            RoundedRectangle(cornerRadius: 15).strokeBorder(checked ? accent : .clear, lineWidth: 2)
        }.aspectRatio(1, contentMode: .fit)
        if work.cells.isEmpty && !work.studioActive {
            Button {
                if selected.contains(cell) { selected.remove(cell) }
                else if selected.count < 2 { selected.insert(cell) }
            } label: { artwork }
            .buttonStyle(.plain)
            .accessibilityIdentifier("cell-\(cell)")
            .accessibilityLabel(Text(LocalizedStringKey(StickerLibrary.labels[cell - 1])))
            .accessibilityValue(checked ? String(localized: "Selected") : String(localized: "Not selected"))
        } else {
            artwork
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(LocalizedStringKey(StickerLibrary.labels[cell - 1])))
                .accessibilityValue(checked ? String(localized: "In your library") : String(localized: "Preview"))
        }
    }
}
