import Foundation
import PhotosUI
import SwiftUI

@MainActor
final class StudioModel: ObservableObject {
    typealias Publish = (String, String, [Int], [Int:Data], [Int:[String:String]]) throws -> Void
    @Published private(set) var account: StudioAccount?
    @Published private(set) var config: StudioConfig?
    @Published private(set) var history: [StudioWork] = []
    @Published private(set) var historyCursor: String?
    @Published private(set) var orders: [StudioOrder] = []
    @Published private(set) var orderCursor: String?
    @Published private(set) var work: StudioWork?
    @Published private(set) var busy = false
    @Published private(set) var pending: StudioDraft?
    @Published private(set) var images: [Data] = []
    @Published private(set) var notice: String?
    @Published private(set) var failure: String?
    @Published var subject = "pet"
    @Published var groupSize = 2
    @Published var options = StudioOptions()
    @Published var consent = false
    @Published var selected = Set<Int>()
    @Published var selectedStyle: String?
    @Published var email = ""
    @Published var code = ""
    @Published private var codeAddress: String?
    var requestedCode: Bool {
        codeAddress != nil && codeAddress == email.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }
    let api: StudioAPI
    private let resolveRoute: () async throws -> Void
    let applePurchases = StudioStoreKit()
    private let onPublish: Publish
    private let onClear: () throws -> Void
    private let onAccount: (String?) throws -> [String]
    private let onReconcile: (String, String, Set<Int>) throws -> Void
    private var refreshRequested = false
    private var inFlight = UUID()
    private var routeRevision = UUID()
    private let defaults = UserDefaults.standard
    private(set) var originals: [Data] = []
    private var scope: String { "studio.v1." + StudioAPI.hash(Data((api.route?.scope ?? "unconfigured").utf8)) }
    private var deletionCleanupKey: String { scope + ".deletionCleanup" }
    private var priorAccount: String? { defaults.string(forKey: scope + ".account") }
    private func identity(_ email: String) -> String { StudioAPI.hash(Data(email.lowercased().utf8)) }
    private func rememberedWork(_ email: String) -> String { scope + "." + identity(email) + ".work" }
    private var draftURL: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent(scope + ".pending")
    }

    init(api: StudioAPI, resolveRoute: @escaping () async throws -> Void, onPublish: @escaping Publish, onClear: @escaping () throws -> Void,
         onAccount: @escaping (String?) throws -> [String],
         onReconcile: @escaping (String, String, Set<Int>) throws -> Void) {
        self.api = api
        self.resolveRoute = resolveRoute
        self.onPublish = onPublish
        self.onClear = onClear
        self.onAccount = onAccount
        self.onReconcile = onReconcile
        do { try finishDeletionCleanupIfNeeded() }
        catch { failure = privacyText("privacy.cleanupPending") }
    }

    private func perform(preservingNotice: Bool = false, _ action: () async throws -> Void) async {
        guard !busy else { return }
        busy = true; failure = nil
        if !preservingNotice { notice = nil }
        defer {
            busy = false
            if refreshRequested {
                refreshRequested = false
                Task { await refresh() }
            }
        }
        do {
            try finishDeletionCleanupIfNeeded()
            try await action()
        }
        catch is CancellationError { }
        catch {
            if (error as? URLError)?.code == .cancelled { return }
            if (error as? StudioProblem)?.status == 401, account?.email != nil {
                api.clearMobileSession()
                do { try invalidate() } catch { failure = studioText("libraryError"); return }
            }
            failure = (error as? StudioProblem)?.localizedDescription
                ?? (error is URLError ? studioText("networkError") : studioText("localError"))
        }
    }

    private func clearDraft() throws {
        if FileManager.default.fileExists(atPath: draftURL.path) { try FileManager.default.removeItem(at: draftURL) }
        pending = nil
    }

    private func invalidate() throws {
        inFlight = UUID(); routeRevision = UUID()
        let departingAccount = account?.email.map(identity) ?? priorAccount
        if let token = account?.appAccountToken { applePurchases.clearAccountState(for: token) }
        work = nil; account = nil; history = []; historyCursor = nil; orders = []; orderCursor = nil
        images = []; originals = []
        consent = false; subject = "pet"; groupSize = 2; options = StudioOptions()
        selected = []; pending = nil; selectedStyle = nil
        code = ""; codeAddress = nil; email = ""; notice = nil
        if let departingAccount { clearAccountDefaults(departingAccount) }
        defaults.removeObject(forKey: scope + ".account")
        var localError: Error?
        do { try onClear() } catch { localError = error }
        do { try clearDraft() } catch { localError = localError ?? error }
        if let localError { throw localError }
    }

    @discardableResult
    private func apply(_ current: StudioAccount) throws -> [String] {
        let newKey = current.email.map(identity)
        if (priorAccount != nil && priorAccount != newKey) || (account?.email != nil && account?.email != current.email) {
            try invalidate()
        }
        let cached = try onAccount(current.email)
        account = current
        defaults.set(newKey, forKey: scope + ".account")
        return cached
    }

    private func reconcile(_ cached: [String], email: String) async throws -> Error? {
        let revision = inFlight
        var firstError: Error?
        for id in cached {
            try Task.checkCancellation()
            let cells: Set<Int>
            let confirmedWork: StudioWork?
            do {
                let item = try await api.work(id)
                guard item.id == id else { throw StudioProblem("invalidResponse") }
                switch item.state {
                case "READY": cells = Set(item.allowed)
                case "EXPIRED", "CANCELLED", "FAILED": cells = []
                default: continue
                }
                confirmedWork = item
            } catch let error as StudioProblem where [403, 404, 410].contains(error.status ?? 0) {
                cells = []
                confirmedWork = nil
            } catch let error as StudioProblem where error.status == 401 { throw error }
            catch is CancellationError { throw CancellationError() }
            catch {
                // Keep usable offline copies when the server cannot confirm an entitlement.
                firstError = firstError ?? error; continue
            }
            guard revision == inFlight, account?.email == email else { throw CancellationError() }
            if let confirmedWork {
                if work?.id == id { setWork(confirmedWork) }
            } else {
                removeWork(id, email: email)
            }
            try onReconcile(email, id, cells)
        }
        return firstError
    }

    func refresh() async {
        guard !busy else { refreshRequested = true; return }
        await perform(preservingNotice: true) {
            guard api.base != nil else { try await resolveRoute(); return }
            let attested = try await api.releaseConfigForRefresh()
            let cached = try apply(await api.account())
            var reconciliationError: Error?
            if let email = account?.email { reconciliationError = try await reconcile(cached, email: email) }
            // Existing works stay accessible if a server is being upgraded to the mobile workflow.
            if let email = account?.email { try await loadHistory(); try restoreDraft(for: email) }
            let fresh: StudioConfig
            if let attested { fresh = attested } else { fresh = try await api.config() }
            if config?.consentVersion != fresh.consentVersion || config?.aiProvider != fresh.aiProvider { consent = false }
            config = fresh
            if !fresh.available { throw StudioProblem("studioUnavailable") }
            if let draft = pending, let recovered = try await api.recover(draft.requestID) {
                try acceptUpload(recovered)
            } else if let email = account?.email, let id = work?.id ?? defaults.string(forKey: rememberedWork(email)) {
                do { setWork(try await api.work(id)) }
                catch let error as StudioProblem where [404,410].contains(error.status ?? 0) {
                    work = nil
                    defaults.removeObject(forKey: rememberedWork(email))
                }
            }
            if let reconciliationError { throw reconciliationError }
        }
    }

    func requestCode() async {
        await perform {
            let value = email.trimmingCharacters(in: .whitespacesAndNewlines)
            let demo = try await api.requestCode(email: value)
            codeAddress = value.lowercased()
            notice = demo.map { studioFormat("demoCode", $0) } ?? studioText("codeSent")
        }
    }

    func signIn() async {
        await perform {
            let current = try await api.verify(email: email.trimmingCharacters(in: .whitespacesAndNewlines), code: code)
            let cached = try apply(current)
            if let owner = current.email, let error = try await reconcile(cached, email: owner) { throw error }
            code = ""; email = ""; codeAddress = nil
            if let owner = current.email { try restoreDraft(for: owner) }
            try await loadHistory()
            if let currentConfig = try? await api.config() { config = currentConfig }
        }
    }

    func requestDeletionCode(for owner: String) async -> StudioAPI.DeletionChallenge? {
        var result: StudioAPI.DeletionChallenge?
        await perform {
            guard account?.email == owner else { throw StudioProblem("sessionExpired") }
            let session = inFlight
            let challenge = try await api.requestDeletionCode()
            guard inFlight == session, account?.email == owner else { return }
            result = challenge
        }
        return result
    }

    func deleteAccount(for owner: String, code: String) async {
        await perform {
            guard account?.email == owner else { throw StudioProblem("sessionExpired") }
            guard code.utf8.count == 6, code.utf8.allSatisfy({ (48...57).contains($0) })
            else { throw StudioProblem("privacy.invalidCode") }
            guard !applePurchases.buying else { throw StudioProblem("privacy.purchaseInProgress") }
            let session = inFlight
            try await api.deleteAccount(code: code)
            guard inFlight == session, account?.email == owner else { return }
            // A confirmed server deletion cannot be rolled back if local disk access fails.
            // Retry the account-specific cleanup on the next launch or account operation.
            defaults.set(identity(owner), forKey: deletionCleanupKey)
            try finishDeletionCleanupIfNeeded()
            notice = privacyText("privacy.deleted")
        }
    }

    private func clearAccountDefaults(_ accountID: String) {
        defaults.removeObject(forKey: scope + "." + accountID + ".work")
        let orderPrefix = scope + ".order." + accountID + "."
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix(orderPrefix) {
            defaults.removeObject(forKey: key)
        }
    }

    private func finishDeletionCleanupIfNeeded() throws {
        guard let accountID = defaults.string(forKey: deletionCleanupKey) else { return }
        api.clearMobileSession()
        clearAccountDefaults(accountID)
        do { try invalidate() } catch { throw StudioProblem("privacy.cleanupPending") }
        defaults.removeObject(forKey: deletionCleanupKey)
    }

    func signOut() async {
        await perform {
            let revoke = try api.signoutRequest()
            try invalidate()
            do { try await api.revokeSession(revoke) }
            catch { notice = studioText("localSignout") }
        }
    }

    func loadPhotos(_ items: [PhotosPickerItem]) async {
        await perform {
            images = []; originals = []; consent = false
            var loaded: [Data] = []
            for item in items.prefix(subject == "group" ? 1 : 3) {
                guard let data = try await item.loadTransferable(type: Data.self) else { throw StudioProblem("invalidPhoto") }
                loaded.append(try await Task.detached(priority: .userInitiated) { try StudioAPI.preparePhoto(data) }.value)
            }
            images = loaded; originals = loaded
        }
    }

    func makePrimary(_ index: Int) {
        guard images.indices.contains(index) else { return }
        let primary = images.remove(at: index)
        let source = originals.remove(at: index)
        images.insert(primary, at: 0)
        originals.insert(source, at: 0)
        consent = false
    }

    func removePhoto(_ index: Int) {
        guard images.indices.contains(index) else { return }
        images.remove(at: index); originals.remove(at: index)
        consent = false
    }

    func crop(_ index: Int, to data: Data) {
        guard images.indices.contains(index) else { return }
        images[index] = data; consent = false
    }

    func share(_ cell: Int) async -> Data? {
        guard let item = work, item.allowed.contains(cell), let owner = account?.email else { return nil }
        var result: Data?
        await perform {
            let manifest = try await api.manifest(item.id)
            guard manifest.workId == item.id, let asset = manifest.items.first(where: { $0.cell == cell }) else {
                throw StudioProblem("accessDenied")
            }
            let bytes = try await api.sticker(asset, work: item.id)
            try Task.checkCancellation()
            guard owner == account?.email, item.id == work?.id else { throw StudioProblem("workChanged") }
            result = bytes
        }
        return result
    }

    func downloadPack(_ id: String) async -> Data? {
        guard work?.id == id, work?.unlocked == true, let owner = account?.email else { return nil }
        var archive: Data?
        await perform {
            let bytes = try await api.packArchive(id)
            let latest = try await fetchWork(id)
            guard account?.email == owner, work?.id == id, latest.unlocked == true else {
                throw StudioProblem("accessDenied")
            }
            archive = bytes
        }
        return archive
    }

    private func restoreDraft(for account: String) throws {
        guard FileManager.default.fileExists(atPath: draftURL.path) else { pending = nil; return }
        let bytes = try Data(contentsOf: draftURL)
        guard let draft = try? PropertyListDecoder().decode(StudioDraft.self, from: bytes),
              draft.account == identity(account), Date().timeIntervalSince(draft.created) < 86400 else {
            try clearDraft(); return
        }
        pending = draft
    }

    func begin() async {
        await perform {
            guard let email = account?.email, let config, config.available else { throw StudioProblem("studioUnavailable") }
            let draft: StudioDraft
            if let previous = pending {
                if let saved = try await api.recover(previous.requestID) { try acceptUpload(saved); return }
                guard previous.account == identity(email), previous.provider == config.aiProvider,
                      previous.consentVersion == config.consentVersion else {
                    try clearDraft(); consent = false; throw StudioProblem("consentChanged")
                }
                draft = previous
            } else {
                guard config.imageGenerationReady != false else { throw StudioProblem("providerNotReady") }
                let group = subject == "group"
                let photoCountIsValid = group ? images.count == 1 && (2...4).contains(groupSize) : (1...3).contains(images.count)
                guard consent, config.subjectTypes.contains(subject), photoCountIsValid else { throw StudioProblem("consentRequired") }
                draft = StudioDraft(account: identity(email), requestID: UUID().uuidString, subject: subject,
                                    groupSize: group ? groupSize : nil,
                                    provider: config.aiProvider, consentVersion: config.consentVersion, images: images,
                                    created: Date(), options: options)
                try FileManager.default.createDirectory(at: draftURL.deletingLastPathComponent(), withIntermediateDirectories: true)
                let encoder = PropertyListEncoder(); encoder.outputFormat = .binary
                try encoder.encode(draft).write(to: draftURL, options: [.atomic, .completeFileProtection])
                var file = draftURL
                var values = URLResourceValues(); values.isExcludedFromBackup = true
                try file.setResourceValues(values)
                pending = draft
            }
            guard config.imageGenerationReady != false else { throw StudioProblem("providerNotReady") }
            do { try acceptUpload(await api.upload(draft)) }
            catch let issue as StudioProblem where (400..<500).contains(issue.status ?? 0) && issue.status != 429 {
                // The server may already have accepted a previous request with this ID.
                if let saved = try await api.recover(draft.requestID) { try acceptUpload(saved); return }
                try clearDraft(); consent = false
                if let newConfig = try? await api.config() { self.config = newConfig }
                throw issue
            }
        }
    }

    func discardDraft() async {
        await perform {
            if let draft = pending, let saved = try await api.recover(draft.requestID) { try acceptUpload(saved); return }
            try clearDraft(); images = []; originals = []; consent = false
        }
    }

    private func acceptUpload(_ item: StudioWork) throws {
        setWork(item); try clearDraft(); images = []; originals = []; consent = false; options = StudioOptions()
    }

    private func setWork(_ item: StudioWork) {
        if work?.id != item.id {
            routeRevision = UUID(); selected.removeAll(); selectedStyle = nil
        }
        work = item
        if let email = account?.email { defaults.set(item.id, forKey: rememberedWork(email)) }
        if let index = history.firstIndex(where: { $0.id == item.id }) { history[index] = item }
        else { history.insert(item, at: 0) }
        if !(item.selected ?? []).isEmpty { selected = Set(item.selected ?? []) }
    }

    private func loadHistory(cursor: String? = nil) async throws {
        let page = try await api.history(cursor: cursor)
        if cursor == nil { history = page.jobs }
        else {
            let existing = Set(history.map(\.id))
            history.append(contentsOf: page.jobs.filter { !existing.contains($0.id) })
        }
        historyCursor = page.nextCursor
    }

    func moreHistory() async {
        guard let historyCursor else { return }
        await perform { try await loadHistory(cursor: historyCursor) }
    }

    private func setOrder(_ value: StudioOrder) {
        if let index = orders.firstIndex(where: { $0.id == value.id }) { orders[index] = value }
        else { orders.insert(value, at: 0) }
    }

    func appleReceiptRecorded(_ receipt: StudioAppleReceipt, owner: UUID) async {
        guard appleAccountToken == owner else { return }
        setOrder(receipt.order)
        await refresh()
    }

    func reloadOrders(more: Bool = false) async {
        guard account?.email != nil, config?.simulatesOrders == true || config?.usesStoreKit == true else { return }
        await perform {
            let page = try await api.orders(cursor: more ? orderCursor : nil)
            if more {
                let loaded = Set(orders.map(\.id))
                orders += page.orders.filter { !loaded.contains($0.id) }
            } else { orders = page.orders }
            orderCursor = page.nextCursor
        }
    }

    func createTestOrder(product: StudioProduct, workID: String?) async -> StudioOrder? {
        guard let email = account?.email, config?.simulatesOrders == true,
              product.canPurchase, config?.availableSimulatedProducts.contains(product) == true else { return nil }
        var order: StudioOrder?
        await perform {
            // Keep the same idempotency key across a lost POST response or process restart.
            let key = scope + ".order." + identity(email) + "." + product.id + "." + (workID ?? "balance")
            let requestID = defaults.string(forKey: key) ?? UUID().uuidString
            defaults.set(requestID, forKey: key)
            let result = try await api.simulatedOrder(product.id, work: workID, requestID: requestID)
            defaults.removeObject(forKey: key)
            setOrder(result); order = result
        }
        return order
    }

    func reloadOrder(_ id: String) async {
        await perform { setOrder(try await api.order(id)) }
    }

    func changeTestOrder(_ order: StudioOrder, pay: Bool) async {
        guard order.channel == "simulation", config?.simulatesOrders == true else { return }
        await perform {
            if pay {
                let current = try await api.config()
                config = current
                guard current.simulatesOrders, order.canPaySimulation(using: current.availableSimulatedProducts)
                else { throw StudioProblem("retiredProduct") }
            }
            let result = try await api.updateOrder(order.id, pay: pay)
            setOrder(result)
            try apply(await api.account())
            try await loadHistory()
            if let id = result.generationId, work?.id == id {
                let item = try await api.work(id)
                setWork(item)
                if pay, result.state == "PAID", item.unlocked == true { try await publish(item) }
            }
        }
    }

    func delivery(_ id: String, retry: Bool = false) async -> StudioDelivery? {
        guard config?.showsDelivery == true else { return nil }
        var value: StudioDelivery?
        await perform { value = try await api.delivery(id, retry: retry) }
        return value
    }

    private func fetchWork(_ id: String) async throws -> StudioWork {
        do {
            let item = try await api.work(id)
            guard item.id == id else { throw StudioProblem("invalidResponse") }
            if work?.id == id { setWork(item) }
            if let owner = account?.email { try onReconcile(owner, id, Set(item.allowed)) }
            return item
        } catch let error as StudioProblem where [403, 404, 410].contains(error.status ?? 0) {
            if let owner = account?.email {
                removeWork(id, email: owner)
                try onReconcile(owner, id, [])
            }
            throw error
        }
    }

    private func removeWork(_ id: String, email: String) {
        if work?.id == id { work = nil }
        if defaults.string(forKey: rememberedWork(email)) == id {
            defaults.removeObject(forKey: rememberedWork(email))
        }
        history.removeAll { $0.id == id }
    }

    func open(_ id: String) async {
        await perform {
            let item = try await fetchWork(id)
            if work?.id != id { setWork(item) }
        }
    }
    func showMaker() {
        guard !busy else { return }
        routeRevision = UUID(); work = nil; selected.removeAll(); selectedStyle = nil; failure = nil; notice = nil
        if let email = account?.email { defaults.removeObject(forKey: rememberedWork(email)) }
    }

    func poll(_ id: String) async {
        let revision = routeRevision
        while work?.id == id && work?.polling == true && !Task.isCancelled {
            do {
                try await Task.sleep(for: .seconds(2))
                if busy { continue }
                let value = try await api.work(id)
                try Task.checkCancellation()
                guard revision == routeRevision, work?.id == id, !busy else { continue }
                if !value.polling, let current = try? await api.account() {
                    guard !busy, revision == routeRevision, !Task.isCancelled else { continue }
                    try apply(current)
                }
                guard revision == routeRevision, work?.id == id, !busy else { continue }
                setWork(value); failure = nil
            } catch is CancellationError { return }
            catch {
                guard !Task.isCancelled, revision == routeRevision else { return }
                if (error as? StudioProblem)?.status == 401 {
                    api.clearMobileSession()
                    do { try invalidate() } catch { failure = studioText("libraryError"); return }
                    failure = studioText("sessionExpired"); return
                }
                if let issue = error as? StudioProblem, [403, 404, 410].contains(issue.status ?? 0) {
                    do { if let owner = account?.email { try onReconcile(owner, id, []) } }
                    catch { failure = studioText("libraryError"); return }
                    showMaker(); failure = issue.localizedDescription; return
                }
                failure = error is URLError ? studioText("networkError") : studioText("serviceError")
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }

    func chooseStyle() async {
        guard let work, let style = selectedStyle else { return }
        await perform {
            let latest = try await api.config()
            config = latest
            guard latest.imageGenerationReady != false else { throw StudioProblem("providerNotReady") }
            setWork(try await api.choose(work.id, style: style))
        }
    }

    func cancelPreview() async {
        guard let work else { return }
        await perform {
            try await api.cancel(work.id)
            setWork(try await api.work(work.id))
            try apply(await api.account())
        }
    }

    func claim() async {
        guard let work, selected.count == 2 else { return }
        await perform {
            let claimed = try await api.claim(work.id, cells: selected)
            setWork(claimed)
            try await publish(claimed)
        }
    }

    func unlock() async {
        guard let work, config?.balanceUnlockEnabled == true else { return }
        await perform {
            let unlocked = try await api.unlock(work.id)
            setWork(unlocked)
            try apply(await api.account())
            try await publish(unlocked)
        }
    }

    func sendFeedback(workID: String, category: String, description: String) async -> Bool {
        guard let item = work, item.id == workID, category.count <= 80, description.unicodeScalars.count <= 1000 else { return false }
        var sent = false
        await perform {
            try await api.feedback(item.id, category: category, description: description)
            notice = studioText("feedbackSent"); sent = true
        }
        return sent
    }

    func addToMessages() async -> Bool {
        guard let work else { return false }
        var synced = false
        await perform {
            let latest = try await fetchWork(work.id)
            try await publish(latest)
            synced = true
        }
        return synced
    }

    private func publish(_ item: StudioWork) async throws {
        guard let email = account?.email, !item.allowed.isEmpty else { throw StudioProblem("accessDenied") }
        let revision = inFlight
        let manifest = try await api.manifest(item.id)
        let cells = manifest.items.map(\.cell).sorted()
        guard manifest.workId == item.id, cells == item.allowed, Set(cells).count == cells.count,
              cells.allSatisfy({ (1...9).contains($0) }) else { throw StudioProblem("workChanged") }
        var pngs: [Int:Data] = [:]; var labels: [Int:[String:String]] = [:]
        for asset in manifest.items {
            guard ["en", "zh-Hans", "zh-Hant"].allSatisfy({ !(asset.descriptions[$0] ?? "").isEmpty }) else { throw StudioProblem("invalidSticker") }
            pngs[asset.cell] = try await api.sticker(asset, work: item.id)
            labels[asset.cell] = asset.descriptions
        }
        let current = try await api.manifest(item.id)
        let sessionOwner = try await api.account()
        guard sessionOwner.email == email else {
            try apply(sessionOwner)
            throw StudioProblem("sessionExpired")
        }
        try Task.checkCancellation()
        guard current.entitlementRevision == manifest.entitlementRevision, current.assetVersion == manifest.assetVersion,
              revision == inFlight, account?.email == email, work?.id == item.id else { throw StudioProblem("workChanged") }
        do { try onPublish(email, item.id, cells, pngs, labels) } catch { throw StudioProblem("libraryError") }
    }
}
