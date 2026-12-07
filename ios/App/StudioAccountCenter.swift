import SwiftUI

enum StudioAccountPage: Hashable, Identifiable {
    case overview, orders, purchase(String?), order(String), delivery(String), works, deleteAccount(String)
    var id: Self { self }
}

struct StudioAccountCenter: View {
    @ObservedObject var model: StudioModel
    let start: StudioAccountPage
    let openWork: (String) -> Void
    let newWork: () -> Void
    let signOut: () -> Void
    var showDone = true
    var openLibrary: (() -> Void)?
    var openSample: (() -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var path: [StudioAccountPage] = []
    @State private var filter = "all"
    @State private var orderAction: OrderAction?
    @State private var confirmLogout = false

    private struct OrderAction: Identifiable {
        let order: StudioOrder
        let pay: Bool
        var id: String { order.id }
    }

    var body: some View {
        NavigationStack(path: $path) {
            page(start)
                .navigationDestination(for: StudioAccountPage.self) { page($0) }
        }
        .onChange(of: model.account?.email) { _, _ in
            path = []; confirmLogout = false; orderAction = nil
        }
        .confirmationDialog(studioText("confirmLogout"), isPresented: $confirmLogout, titleVisibility: .visible) {
            Button(shellText("confirmSignOut"), role: .destructive, action: signOut)
            Button(studioText("back"), role: .cancel) {}
        }
        .alert(item: $orderAction) { action in
            let text = action.pay ? studioFormat("confirmSimPay", action.order.price) : studioText("confirmSimCancel")
            return Alert(title: Text(text), primaryButton: .default(Text(studioText("confirm"))) {
                Task { await model.changeTestOrder(action.order, pay: action.pay) }
            }, secondaryButton: .cancel(Text(studioText("back"))))
        }
    }

    @ViewBuilder private func page(_ destination: StudioAccountPage) -> some View {
        List {
            switch destination {
            case .overview: overview
            case .orders: orderList
            case .purchase(let id): purchase(id)
            case .order(let id): orderDetail(id)
            case .works: works
            case .deleteAccount(let owner): StudioDeletionRows(model: model, owner: owner).id(owner)
            case .delivery(let id):
                if model.config?.showsDelivery == true { StudioDeliveryRows(model: model, workID: id) }
                else { Text(studioText("deliveryUnavailable")) }
            }
            if model.busy { ProgressView() }
            if let error = model.failure { Text(error).foregroundStyle(.red).accessibilityIdentifier("studio-account-error") }
        }
        .scrollContentBackground(.hidden)
        .background(StudioTheme.canvas)
        .navigationTitle(title(destination))
        .navigationBarTitleDisplayMode(destination == .overview && !showDone ? .large : .inline)
        .toolbar {
            if showDone { ToolbarItem(placement: .topBarTrailing) { Button(studioText("done")) { dismiss() } } }
        }
        .disabled(model.busy)
        .task(id: destination) {
            if destination == .orders { await model.reloadOrders() }
            if case .order(let id) = destination { await model.reloadOrder(id) }
        }
        .refreshable {
            switch destination {
            case .orders: await model.reloadOrders()
            case .order(let id): await model.reloadOrder(id)
            default: await model.refresh()
            }
        }
    }

    private func credits(_ amount: Int) -> String {
        amount == 1 ? studioText("oneSetCredit") : studioFormat("creditQuantity", amount)
    }

    private func title(_ page: StudioAccountPage) -> String {
        switch page {
        case .overview: return studioText("account")
        case .deleteAccount: return privacyText("privacy.title")
        case .orders, .order: return studioText("orders")
        case .works: return studioText("history")
        case .purchase: return model.config?.usesStoreKit == true ? purchaseText("buySets") : studioText("testPurchase")
        case .delivery: return studioText("emailDelivery")
        }
    }

    @ViewBuilder private var overview: some View {
        if let account = model.account {
            Section {
                if let email = account.email {
                    Label { Text(email).font(.headline).textSelection(.enabled) } icon: {
                        Image(systemName: "person.crop.circle.fill").font(.title).foregroundStyle(StudioTheme.accent)
                    }
                }
                HStack(alignment: .firstTextBaseline) {
                    Text(studioText("availableCredits")).font(.headline)
                    Spacer()
                    Text(String(account.packBalance)).font(.system(.largeTitle, design: .rounded, weight: .bold))
                        .foregroundStyle(StudioTheme.accent)
                }
                .accessibilityElement(children: .ignore).accessibilityLabel(studioText("availableCredits"))
                .accessibilityValue(String(account.packBalance)).accessibilityIdentifier("studio-pack-balance")
            } footer: { Text(studioText("creditMeaning")) }
            Section {
                LabeledContent(studioText("freeTrial"), value: studioText(account.trialAvailable ? "trialAvailable" : "trialUsed"))
                LabeledContent(studioText("totalCredits"), value: String(account.packTotal)).accessibilityValue(String(account.packTotal)).accessibilityIdentifier("studio-pack-total")
                LabeledContent(studioText("usedCredits"), value: String(account.packUsed)).accessibilityValue(String(account.packUsed)).accessibilityIdentifier("studio-pack-used")
                if account.packPending > 0 { LabeledContent(studioText("reservedCredits"), value: String(account.packPending)) }
            }
        }
        Section {
            Button(action: newWork) { Label(studioText("newWork"), systemImage: "photo.badge.plus") }
                .accessibilityIdentifier("studio-account-create")
            if let openLibrary {
                Button(action: openLibrary) { Label(shellText("worksTab"), systemImage: "square.grid.2x2") }
                    .accessibilityIdentifier("studio-account-works")
            } else {
                NavigationLink(value: StudioAccountPage.works) { Label(studioText("history"), systemImage: "rectangle.stack") }
                    .accessibilityIdentifier("studio-account-works")
            }
            if model.config?.simulatesOrders == true || model.config?.usesStoreKit == true {
                NavigationLink(value: StudioAccountPage.orders) { Label(studioText("orders"), systemImage: "list.bullet.rectangle") }
                    .accessibilityIdentifier("studio-orders")
                NavigationLink(value: StudioAccountPage.purchase(nil)) {
                    Label(model.config?.usesStoreKit == true ? purchaseText("buySets") : studioText("testPurchase"), systemImage: "cart")
                }
                    .accessibilityIdentifier("studio-buy-credits")
            }
        }
        #if DEBUG
        if let openSample {
            Section {
                Button(action: openSample) { Label(shellText("sample"), systemImage: "pawprint") }
                    .accessibilityIdentifier("studio-device-sample")
            }
        }
        #endif
        Section {
            StudioPrivacyLink()
            Button(studioText("logout"), role: .destructive) { confirmLogout = true }
                .accessibilityIdentifier("studio-signout")
            if let owner = model.account?.email {
                NavigationLink(value: StudioAccountPage.deleteAccount(owner)) {
                    Label(privacyText("privacy.title"), systemImage: "person.crop.circle.badge.minus")
                }.accessibilityIdentifier("studio-account-delete")
            }
        }
    }

    @ViewBuilder private func purchase(_ workID: String?) -> some View {
        if model.config?.usesStoreKit == true {
            StudioApplePurchaseRows(model: model, store: model.applePurchases, workID: workID, openWork: openWork)
        } else if model.config?.simulatesOrders == true {
            Section {
                Text(studioText("simulationOnly")).font(.headline).accessibilityIdentifier("studio-simulation-notice")
                Text(workID.map { studioFormat("workPurchaseHint", String($0.prefix(8))) } ?? studioText("balancePurchaseHint"))
                    .foregroundStyle(.secondary)
            }
            Section {
                let products = model.config?.availableSimulatedProducts ?? []
                StudioPackPicker(offers: products.map(StudioPackQuote.init), forWork: workID != nil,
                                 identifierPrefix: "studio-order-product-") { id in
                    guard let product = products.first(where: { $0.id == id }) else { return }
                    Task {
                        if let order = await model.createTestOrder(product: product, workID: workID) { path.append(.order(order.id)) }
                    }
                }
            } header: { Text(studioText("createTestOrder")) }
        } else { Text(studioText("simulationUnavailable")) }
    }

    @ViewBuilder private var orderList: some View {
        if model.orders.isEmpty && !model.busy { Text(studioText("noOrders")).foregroundStyle(.secondary) }
        ForEach(model.orders) { order in
            NavigationLink(value: StudioAccountPage.order(order.id)) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(order.title).font(.headline)
                    Text(studioFormat("orderSummary", credits(order.packs), order.price)).font(.subheadline)
                    Text(order.stateTitle).font(.subheadline).foregroundStyle(.secondary)
                }
            }.accessibilityLabel([order.title, credits(order.packs), order.price, order.stateTitle].joined(separator: ", "))
                .accessibilityIdentifier("studio-order-" + order.id)
        }
        if model.orderCursor != nil {
            Button(studioText("moreOrders")) { Task { await model.reloadOrders(more: true) } }
        }
        Button(studioText("refresh")) { Task { await model.reloadOrders() } }
    }

    @ViewBuilder private func orderDetail(_ id: String) -> some View {
        if let order = model.orders.first(where: { $0.id == id }) {
            Section {
                Text(order.title).font(.headline)
                Text(order.stateTitle).accessibilityIdentifier("studio-order-state")
                LabeledContent(studioText("orderAmount"), value: order.price)
                LabeledContent(studioText("creditQuantityLabel"), value: String(order.packs))
                LabeledContent(studioText("usedForWork"), value: String(order.packsUsedForWork))
                LabeledContent(studioText("orderDate")) {
                    Text(Date(timeIntervalSince1970: order.created), format: .dateTime.year().month().day().hour().minute())
                }
            } footer: {
                Text(order.channel == "simulation" ? studioText("simulationOnly") : purchaseText("appleOrder"))
            }
            if let grant = order.entitlement {
                Section(studioText("orderCredits")) {
                    LabeledContent(studioText("totalCredits"), value: String(grant.quantity))
                    LabeledContent(studioText("usedCredits"), value: String(grant.used))
                    LabeledContent(studioText("availableCredits"), value: String(grant.remaining))
                    if grant.pending > 0 { LabeledContent(studioText("reservedCredits"), value: String(grant.pending)) }
                }
            }
            if !order.relatedWorks.isEmpty {
                Section(studioText("linkedWorks")) {
                    ForEach(order.relatedWorks, id: \.self) { work in
                        Button(studioFormat("openOrderWork", String(work.prefix(8)))) { openWork(work) }
                            .accessibilityIdentifier("studio-order-work-" + work)
                    }
                }
            }
            if order.state == "PENDING", order.channel == "simulation", model.config?.simulatesOrders == true {
                Section {
                    if order.canPaySimulation(using: model.config?.availableSimulatedProducts ?? []) {
                        Button(studioText("confirmTestPayment")) { orderAction = OrderAction(order: order, pay: true) }
                            .accessibilityIdentifier("studio-pay-order")
                    } else {
                        Text(studioText("retiredProduct")).foregroundStyle(.secondary)
                        NavigationLink(value: StudioAccountPage.purchase(order.generationId)) {
                            Text(purchaseText("buySets"))
                        }
                    }
                    Button(studioText("cancelTestOrder"), role: .destructive) { orderAction = OrderAction(order: order, pay: false) }
                        .accessibilityIdentifier("studio-cancel-order")
                }
            } else if order.state == "PAID", model.config?.showsDelivery == true, let work = order.generationId {
                NavigationLink(value: StudioAccountPage.delivery(work)) { Text(studioText("emailDelivery")) }
            }
        }
        Button(studioText("refresh")) { Task { await model.reloadOrder(id) } }
    }

    @ViewBuilder private var works: some View {
        Picker(studioText("filterWorks"), selection: $filter) {
            Text(studioText("allWorks")).tag("all")
            Text(studioText("lockedWorks")).tag("locked")
            Text(studioText("unlockedWorks")).tag("unlocked")
        }.pickerStyle(.segmented).accessibilityIdentifier("studio-work-filter")
        let shown = model.history.filter {
            filter == "all" || ($0.state == "READY" && ($0.unlocked == true) == (filter == "unlocked"))
        }
        if shown.isEmpty { Text(studioText("noMatchingWorks")).foregroundStyle(.secondary) }
        ForEach(shown) { work in
            Button { openWork(work.id) } label: {
                VStack(alignment: .leading) {
                    Text(work.title)
                    Text(work.statusDescription).font(.caption).foregroundStyle(.secondary)
                }
            }.accessibilityIdentifier("studio-account-work-" + work.id)
        }
        if model.historyCursor != nil { Button(studioText("moreHistory")) { Task { await model.moreHistory() } } }
    }
}

func privacyText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "AccountPrivacy", bundle: .main, comment: "")
}

private struct StudioDeletionRows: View {
    @ObservedObject var model: StudioModel
    let owner: String
    @State private var code = ""
    @State private var challenge: StudioAPI.DeletionChallenge?
    @State private var confirm = false
    @FocusState private var typing: Bool

    var body: some View {
        Section {
            Text(owner).font(.headline).textSelection(.enabled)
            Text(privacyText("privacy.data"))
            Text(privacyText("privacy.copies"))
            Text(privacyText("privacy.records")).font(.footnote).foregroundStyle(.secondary)
        } header: { Text(privacyText("privacy.effects")) }
        Section {
            if model.config?.accountDeletionEnabled == false {
                Text(privacyText("privacy.unavailable")).foregroundStyle(.secondary)
            }
            Button(privacyText(challenge == nil ? "privacy.send" : "privacy.resend")) {
                typing = false
                Task {
                    if let fresh = await model.requestDeletionCode(for: owner) {
                        code = ""; challenge = fresh
                    }
                }
            }.disabled(model.config?.accountDeletionEnabled == false)
            .accessibilityIdentifier("studio-deletion-send-code")
            if let challenge {
                if let demo = challenge.demoCode {
                    Text(String(format: privacyText("privacy.demoCode"), demo))
                        .font(.footnote).accessibilityIdentifier("studio-deletion-demo-code")
                } else {
                    Text(privacyText("privacy.sent")).font(.footnote).foregroundStyle(.secondary)
                }
                TextField(privacyText("privacy.enterCode"), text: $code)
                    .textContentType(.oneTimeCode).keyboardType(.numberPad)
                    .focused($typing).accessibilityIdentifier("studio-deletion-code")
                Button(privacyText("privacy.deleteAction"), role: .destructive) {
                    typing = false; confirm = true
                }
                .disabled(code.utf8.count != 6 || !code.utf8.allSatisfy { (48...57).contains($0) })
                .accessibilityIdentifier("studio-deletion-submit")
            }
        } header: { Text(privacyText("privacy.verify")) }
        .alert(privacyText("privacy.confirmTitle"), isPresented: $confirm) {
            Button(studioText("back"), role: .cancel) {}
            Button(privacyText("privacy.confirmAction"), role: .destructive) {
                Task { await model.deleteAccount(for: owner, code: code) }
            }
        } message: { Text(String(format: privacyText("privacy.confirmMessage"), owner)) }
    }
}

private struct StudioDeliveryRows: View {
    @ObservedObject var model: StudioModel
    let workID: String
    @State private var receipt: StudioDelivery?

    var body: some View {
        Section {
            Text(studioFormat("workNumber", String(workID.prefix(8))))
            if let email = model.account?.email { LabeledContent(studioText("deliveryDestination"), value: email) }
            if let receipt {
                Text(receipt.stateTitle).accessibilityIdentifier("studio-delivery-state")
                if receipt.mode == "simulated" { Text(studioText("simulatedMail")).font(.footnote).foregroundStyle(.secondary) }
                LabeledContent(studioText("deliveryAttempts"), value: String(receipt.attempts))
                if receipt.canRetry {
                    Button(studioText("retryDelivery")) { Task { await load(retry: true) } }
                        .accessibilityIdentifier("studio-delivery-retry")
                }
            }
            Button(studioText("refresh")) { Task { await load() } }.accessibilityIdentifier("studio-delivery-refresh")
        }.task(id: workID) { await load() }
    }

    private func load(retry: Bool = false) async {
        if let next = await model.delivery(workID, retry: retry), next.workId == workID { receipt = next }
    }
}

extension StudioWork {
    var statusDescription: String {
        if state != "READY" { return stateTitle }
        return studioText(unlocked == true ? "unlockedWork" : (allowed.isEmpty ? "lockedWork" : "partlyClaimedWork"))
    }
}
