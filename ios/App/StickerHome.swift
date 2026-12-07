import SwiftUI

enum StudioTheme {
    private static func adaptive(_ light: (CGFloat, CGFloat, CGFloat), _ dark: (CGFloat, CGFloat, CGFloat)) -> Color {
        Color(uiColor: UIColor { traits in
            let rgb = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: rgb.0, green: rgb.1, blue: rgb.2, alpha: 1)
        })
    }

    static let accent = adaptive((0.65, 0.25, 0.13), (1, 0.63, 0.47))
    static let canvas = adaptive((0.975, 0.965, 0.945), (0.11, 0.105, 0.10))
    static let card = adaptive((1, 1, 0.995), (0.16, 0.15, 0.14))
    static let ink = adaptive((0.16, 0.14, 0.13), (0.97, 0.95, 0.92))
}

func shellText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "Shell", bundle: .main, comment: "")
}

struct StickerHome: View {
    private enum Tab { case create, works, account }
    @State private var tab: Tab = .create
    @StateObject private var model: StudioModel
    let offlineScope: String?

    init(route: StudioRoute?, offlineScope: String?, resolveRoute: @escaping () async throws -> Void) {
        self.offlineScope = offlineScope
        let scope = Self.scopePrefix(route?.scope)
        _model = StateObject(wrappedValue: StudioModel(api: StudioAPI(route: route), resolveRoute: resolveRoute,
            onPublish: { try Self.publish(scope: scope, account: $0, workID: $1, cells: $2, pngs: $3, labels: $4) },
            onClear: Self.clearStudio, onAccount: { try Self.cachedWorks($0, scope: scope) },
            onReconcile: { try Self.reconcile(scope: scope, account: $0, workID: $1, allowed: $2) }))
    }
    @State private var snapshot: StickerSnapshot?
    @State private var libraryError: String?
    @State private var showSample = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        TabView(selection: $tab) {
            StudioView(model: model, cachedWork: currentWorkCopy,
                       activateCachedWork: activateCachedWork,
                       openWorks: { tab = .works }, openAccount: { tab = .account })
                .tabItem { Label(shellText("createTab"), systemImage: "wand.and.stars") }.tag(Tab.create)
            StudioWorksView(model: model, snapshot: snapshot, libraryError: libraryError,
                            onCreate: beginWork, onOpenWork: { tab = .create },
                            cachedDestination: { cached in
                                SavedWorkView(work: cached, title: model.history.first { $0.id == cached.id }?.title)
                            })
                .tabItem { Label(shellText("worksTab"), systemImage: "square.grid.2x2") }.tag(Tab.works)
            accountTab
                .tabItem { Label(studioText("account"), systemImage: "person.crop.circle") }.tag(Tab.account)
        }
        .tint(StudioTheme.accent)
        .onAppear(perform: refreshLibrary)
        .onChange(of: offlineScope) { _, _ in refreshLibrary() }
        .task { await model.refresh() }
        .task { await model.listenForAppleTransactions() }
        .task(id: model.appleAccountToken) { await model.recoverAppleTransactions() }
        .task(id: model.work?.polling == true ? model.work?.id : nil) {
            if let work = model.work, work.polling { await model.poll(work.id) }
        }
        .onChange(of: scenePhase) { previous, next in
            if previous != .active && next == .active {
                refreshLibrary()
                Task {
                    await model.refresh()
                    await model.recoverAppleTransactions()
                }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .stickerLibraryPublished)) { _ in refreshLibrary() }
        .sheet(isPresented: $showSample) { SampleWorkView() }
    }

    private var currentWorkCopy: CachedStickerWork? {
        guard let email = model.account?.email, let id = model.work?.id,
              let snapshot, snapshot.account == Self.ownerID(email, scope: Self.scopePrefix(model.api.route?.scope)) else { return nil }
        return snapshot.works.first { $0.id == id }
    }

    private func activateCachedWork(_ work: StudioWork) -> Bool {
        guard let email = model.account?.email, model.work?.id == work.id,
              let library = try? StickerLibrary.shared() else { return false }
        return (try? library.activate(account: Self.ownerID(email, scope: Self.scopePrefix(model.api.route?.scope)), workID: work.id, cells: work.allowed)) == true
    }

    @ViewBuilder private var accountTab: some View {
        if model.account?.email != nil {
            StudioAccountCenter(model: model, start: .overview, openWork: { id in
                Task { await model.open(id); if model.work?.id == id { tab = .create } }
            }, newWork: beginWork, signOut: { Task { await model.signOut() } },
            showDone: false, openLibrary: { tab = .works }, openSample: { showSample = true })
        } else {
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        if model.api.base != nil {
                            StudioSignInForm(model: model).disabled(model.busy)
                        } else {
                            ContentUnavailableView {
                                Label(studioText("serviceDisconnected"), systemImage: "network.slash")
                            } description: { Text(studioText("noEndpoint")) }
                        }
                        if let notice = model.notice { Text(notice).accessibilityIdentifier("studio-notice") }
                        if let error = model.failure {
                            Text(error).foregroundStyle(.red).accessibilityIdentifier("studio-error")
                            Button(studioText("refresh")) { Task { await model.refresh() } }
                        }
                        if model.busy { ProgressView() }
                        #if DEBUG
                        Button { showSample = true } label: { Label(shellText("sample"), systemImage: "pawprint") }
                            .accessibilityIdentifier("studio-device-sample")
                        #endif
                    }.frame(maxWidth: 600, alignment: .leading).padding(20).frame(maxWidth: .infinity)
                }.background(StudioTheme.canvas).navigationTitle(studioText("account"))
            }
        }
    }

    private func beginWork() {
        guard !model.busy else { return }
        if model.work?.polling != true && model.work?.state != "STYLE_READY" { model.showMaker() }
        tab = .create
    }

    private func refreshLibrary() {
        do {
            let library = try StickerLibrary.shared()
            if let current = try library.snapshot(), current.isStudio, !current.account.hasPrefix(Self.scopePrefix(model.api.route?.scope ?? offlineScope)) {
                try Self.clearStudio()
            }
            snapshot = try library.snapshot()
            libraryError = nil
        } catch {
            snapshot = nil
            libraryError = error.localizedDescription
        }
    }

    private static func publish(scope: String, account: String, workID: String, cells: [Int], pngs: [Int: Data],
                         labels: [Int: [String: String]]) throws {
        let owner = ownerID(account, scope: scope)
        try StickerLibrary.shared().publish(account: owner, cells: cells, workID: workID, descriptions: labels) {
            guard let png = pngs[$0] else { throw StickerError.invalidSample }
            return png
        }
    }

    private static func scopePrefix(_ scope: String?) -> String {
        "studio:" + StickerLibrary.digest(Data((scope ?? "unconfigured").utf8)) + ":"
    }

    private static func ownerID(_ account: String, scope: String) -> String {
        scope + StickerLibrary.digest(Data(account.lowercased().utf8))
    }

    private static func cachedWorks(_ account: String?, scope: String) throws -> [String] {
        let library = try StickerLibrary.shared()
        guard let current = try library.snapshot(), current.isStudio else { return [] }
        guard let account, current.account == ownerID(account, scope: scope) else {
            try clearStudio()
            return []
        }
        return current.works.filter { !$0.entries.isEmpty }.map(\.id)
    }

    private static func reconcile(scope: String, account: String, workID: String, allowed: Set<Int>) throws {
        try StickerLibrary.shared().reconcile(account: ownerID(account, scope: scope), workID: workID, allowed: allowed)
    }

    private static func clearStudio() throws {
        let library = try StickerLibrary.shared()
        try library.clearStudioAccount()
    }
}

private func workTitle(_ id: String) -> String {
    String(format: String(localized: "Work %@"), String(id.prefix(8)))
}

private struct SavedWorkView: View {
    let work: CachedStickerWork
    let title: String?
    @State private var selected: StickerEntry?
    @State private var dark = false

    var body: some View {
        ScrollView {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 3), spacing: 12) {
                ForEach(work.entries, id: \.cell) { entry in
                    if let url = try? StickerLibrary.shared().verifiedURL(for: entry, revision: work.revision),
                       let image = UIImage(contentsOfFile: url.path) {
                        Button { selected = entry } label: {
                            Image(uiImage: image).resizable().scaledToFit().padding(5)
                                .background(dark ? Color(white: 0.15) : Color(white: 0.95), in: RoundedRectangle(cornerRadius: 12))
                        }.accessibilityLabel(entry.localizedLabel)
                    }
                }
            }.padding()
        }
        .navigationTitle(work.id == "sample" ? String(localized: "Tabby reactions") : (title ?? workTitle(work.id)))
        .toolbar {
            Button { dark.toggle() } label: { Label("Switch preview background", systemImage: "circle.lefthalf.filled") }
        }
        .sheet(isPresented: Binding(get: { selected != nil }, set: { if !$0 { selected = nil } })) {
            if let entry = selected,
               let url = try? StickerLibrary.shared().verifiedURL(for: entry, revision: work.revision),
               let image = UIImage(contentsOfFile: url.path) {
                VStack(spacing: 18) {
                    Image(uiImage: image).resizable().scaledToFit().frame(maxHeight: 240)
                    Text(entry.localizedLabel)
                    ShareLink(item: url) { Label("Share PNG", systemImage: "square.and.arrow.up") }
                        .buttonStyle(.borderedProminent)
                }.padding().presentationDetents([.medium])
            }
        }
    }
}
