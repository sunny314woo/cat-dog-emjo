import Foundation
import StoreKit
import SwiftUI

func purchaseText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "Purchases", bundle: .main, comment: "")
}

enum StudioPackCatalog {
    static let quantities = [1, 2, 3]
    static let appleCounts = Dictionary(uniqueKeysWithValues: quantities.map { ("uk.wisteriasoftware.emjo.pack." + String($0), $0) })
    static let minimumUSD = Decimal(10)

    static func advertisedAppleIDs(_ configured: [String]) -> [String] {
        Set(configured).intersection(appleCounts.keys).sorted()
    }

    static func creditedCount(_ id: String) -> Int? {
        // Five-credit receipts may still need settlement or a refund after removal from sale.
        id == "uk.wisteriasoftware.emjo.pack.5" ? 5 : appleCounts[id]
    }

    static func canOfferApple(id: String, price: Decimal, currency: String) -> Bool {
        guard appleCounts[id] != nil, price > 0, Locale.commonISOCurrencyCodes.contains(currency) else { return false }
        // StoreKit supplies a storefront price. Other currencies use their configured App Store price point.
        return currency != "USD" || price >= minimumUSD
    }

    static func canOfferApple(_ product: Product) -> Bool {
        product.type == .consumable && canOfferApple(id: product.id, price: product.price,
                                                     currency: product.priceFormatStyle.currencyCode)
    }

    static func canOfferSimulation(id: String, count: Int, amountMinor: Int?, currency: String?) -> Bool {
        guard quantities.contains(count), id == "PACK_" + String(count),
              currency == "USD", let amountMinor else { return false }
        return Decimal(amountMinor) / 100 >= minimumUSD
    }
}

@MainActor
final class StudioStoreKit: ObservableObject {
    struct Status {
        let owner: UUID
        let message: String
    }

    @Published private(set) var status: Status?
    @Published private(set) var buying = false
    private var submissions: Set<String> = []
    private var scheduledRetry: Task<Void, Never>?
    private var retryOwner: UUID?
    private var failures = 0

    func clearAccountState(for token: UUID) {
        if status?.owner == token { status = nil }
        if retryOwner == token {
            scheduledRetry?.cancel()
            scheduledRetry = nil
            retryOwner = nil
            failures = 0
        }
    }

    func buy(_ product: Product, model: StudioModel) async {
        guard !buying, let owner = model.appleAccountToken, StudioPackCatalog.canOfferApple(product),
              model.config?.storekitProductIds?.contains(product.id) == true else { return }
        buying = true
        status = nil
        defer { buying = false }
        do {
            if let fresh = try await model.api.releaseConfigForRefresh() {
                guard fresh.storekitProductIds?.contains(product.id) == true, model.appleAccountToken == owner
                else { throw StudioProblem("studioUnavailable") }
            }
            switch try await product.purchase(options: [.appAccountToken(owner)]) {
            case .success(let result):
                await deliver(result, model: model)
            case .pending:
                status = Status(owner: owner, message: "approvalPending")
            case .userCancelled:
                status = Status(owner: owner, message: "userCancelled")
            @unknown default:
                status = Status(owner: owner, message: "storeUnavailable")
            }
        } catch {
            status = Status(owner: owner, message: "storeUnavailable")
        }
    }

    func deliver(_ result: VerificationResult<StoreKit.Transaction>, model: StudioModel) async {
        guard let owner = model.appleAccountToken else { return }
        guard case .verified(let transaction) = result else {
            status = Status(owner: owner, message: "unverified")
            return
        }
        guard transaction.productType == .consumable, StudioPackCatalog.creditedCount(transaction.productID) != nil else { return }
        if let expected = model.api.route?.distribution, StudioDistribution(transaction.environment) != expected { return }
        guard transaction.appAccountToken == owner else {
            if status?.owner != owner || status?.message == "otherAccount" {
                status = Status(owner: owner, message: "otherAccount")
            }
            return
        }

        // Concurrent purchase results and updates may carry the same JWS. A refund
        // may reuse the transaction ID with a different signed payload.
        let signed = result.jwsRepresentation
        guard submissions.insert(signed).inserted else { return }
        defer { submissions.remove(signed) }
        do {
            let purchase = StudioApplePurchase(id: transaction.id, productID: transaction.productID,
                                               accountToken: transaction.appAccountToken, signed: signed, quantity: transaction.purchasedQuantity)
            guard let receipt = try await purchase.settle(owner: owner, currentOwner: { model.appleAccountToken },
                                                         confirm: model.api.confirmApple, finish: { await transaction.finish() }),
                  model.appleAccountToken == owner else { return }
            if retryOwner == owner { failures = 0 }
            status = Status(owner: owner, message: receipt.state == "REVOKED" ? "refunded" : "credited")
            await model.appleReceiptRecorded(receipt, owner: owner)
        } catch {
            guard model.appleAccountToken == owner else { return }
            status = Status(owner: owner, message: "serverPending")
            if isRetryable(error) { scheduleRetry(model: model, owner: owner) }
        }
    }

    private func isRetryable(_ error: Error) -> Bool {
        if let code = (error as? StudioProblem)?.status { return code == 408 || code == 429 || code >= 500 }
        return error is URLError
    }

    private func scheduleRetry(model: StudioModel, owner: UUID) {
        if retryOwner != owner { scheduledRetry?.cancel(); scheduledRetry = nil; retryOwner = owner; failures = 0 }
        guard scheduledRetry == nil else { return }
        let delay = [5, 20, 60][min(failures, 2)]
        failures = min(failures + 1, 2)
        scheduledRetry = Task { [weak self, weak model] in
            do { try await Task.sleep(for: .seconds(delay)) } catch { return }
            guard let self, let model else { return }
            self.scheduledRetry = nil
            guard model.appleAccountToken == owner else { return }
            await model.recoverAppleTransactions()
        }
    }
}

struct StudioApplePurchase {
    let id: UInt64
    let productID: String
    let accountToken: UUID?
    let signed: String
    var quantity = 1

    // Only locally verified StoreKit transactions reach this boundary in the app.
    // The server independently verifies the JWS and records the grant idempotently.
    @MainActor
    func settle(owner: UUID, currentOwner: () -> UUID?,
                confirm: (String) async throws -> StudioAppleReceipt,
                finish: () async -> Void) async throws -> StudioAppleReceipt? {
        guard let count = StudioPackCatalog.creditedCount(productID), accountToken == owner,
              currentOwner() == owner else { return nil }
        let (expected, overflow) = count.multipliedReportingOverflow(by: quantity)
        guard quantity > 0, !overflow else { throw StudioProblem("invalidResponse") }
        let receipt = try await confirm(signed)
        guard receipt.transactionId == String(id), receipt.productId == productID,
              receipt.appAccountToken == owner, receipt.order.packs == expected,
              (receipt.state == "CREDITED" && receipt.order.state == "PAID") ||
              (receipt.state == "REVOKED" && receipt.order.state == "REFUNDED")
        else { throw StudioProblem("invalidResponse") }
        guard currentOwner() == owner else { return nil }
        await finish()
        return receipt
    }
}

extension StudioModel {
    var appleAccountToken: UUID? {
        guard config?.usesStoreKit == true, account?.email != nil else { return nil }
        return account?.appAccountToken
    }

    func listenForAppleTransactions() async {
        for await result in StoreKit.Transaction.updates {
            if Task.isCancelled { return }
            await applePurchases.deliver(result, model: self)
        }
    }

    func recoverAppleTransactions() async {
        guard let owner = appleAccountToken else { return }
        for await result in StoreKit.Transaction.unfinished {
            guard owner == appleAccountToken, !Task.isCancelled else { return }
            await applePurchases.deliver(result, model: self)
        }
    }
}

struct StudioPackQuote: Identifiable {
    let id: String
    let count: Int
    let amount: Decimal
    let formatted: String
    let format: Decimal.FormatStyle.Currency

    init?(_ product: Product) {
        guard let count = StudioPackCatalog.appleCounts[product.id], StudioPackCatalog.canOfferApple(product) else { return nil }
        id = product.id; self.count = count
        amount = product.price; formatted = product.displayPrice; format = product.priceFormatStyle
    }

    init(_ product: StudioProduct) {
        id = product.id; count = product.packs
        amount = Decimal(product.amountMinor) / 100; formatted = product.price; format = .currency(code: product.currency)
    }

    func comparisonWithPair(in offers: [StudioPackQuote]) -> String? {
        guard count == 3, let pair = offers.first(where: { $0.count == 2 }),
              pair.format.currencyCode == format.currencyCode else { return nil }
        let difference = amount - pair.amount
        if difference == 0 { return purchaseText("trioEqual") }
        return difference > 0
            ? String(format: purchaseText("trioDelta"), difference.formatted(format))
            : String(format: purchaseText("trioLess"), (-difference).formatted(format))
    }

    var title: String { count == 1 ? studioText("oneSetCredit") : studioFormat("creditQuantity", count) }
}

struct StudioPackPicker: View {
    let offers: [StudioPackQuote]
    let forWork: Bool
    let identifierPrefix: String
    let purchase: (String) -> Void

    var body: some View {
        if let trio = offers.first(where: { $0.count == 3 }) {
            Button { purchase(trio.id) } label: {
                VStack(alignment: .leading, spacing: 9) {
                    Text(purchaseText("recommended")).font(.caption.weight(.semibold))
                        .foregroundStyle(StudioTheme.accent)
                    HStack(alignment: .firstTextBaseline) {
                        Text(trio.title).font(.title2.bold())
                        Spacer()
                        Text(trio.formatted).font(.title2.bold().monospacedDigit())
                    }
                    if let comparison = trio.comparisonWithPair(in: offers) {
                        Text(comparison)
                            .font(.subheadline.weight(.semibold)).foregroundStyle(StudioTheme.accent)
                    }
                    Text(purchaseText(forWork ? "trioWorkUse" : "trioGeneralUse"))
                        .font(.footnote).foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading).padding(14)
                .background(StudioTheme.accent.opacity(0.10), in: RoundedRectangle(cornerRadius: 15))
                .contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityIdentifier(identifierPrefix + trio.id)
        }
        ForEach(offers.filter { $0.count != 3 }.sorted { $0.count > $1.count }) { offer in
            Button { purchase(offer.id) } label: {
                HStack {
                    Text(offer.title)
                    Spacer()
                    Text(offer.formatted).font(.body.monospacedDigit())
                    Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
                }.frame(maxWidth: .infinity).padding(.vertical, 3).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityIdentifier(identifierPrefix + offer.id)
        }
    }
}

struct StudioApplePurchaseRows: View {
    @ObservedObject var model: StudioModel
    @ObservedObject var store: StudioStoreKit
    let workID: String?
    let openWork: (String) -> Void
    @State private var products: [Product] = []
    @State private var loading = true
    @State private var lookupFailed = false
    @State private var attempt = 0

    private var productIDs: [String] {
        StudioPackCatalog.advertisedAppleIDs(model.config?.storekitProductIds ?? [])
    }

    var body: some View {
        Section {
            if let account = model.account {
                HStack {
                    Text(studioText("availableCredits"))
                    Spacer()
                    Text(String(account.packBalance)).font(.headline.monospacedDigit())
                }.accessibilityIdentifier("studio-apple-balance")
            }
            Text(purchaseText(workID == nil ? "setsHint" : "workHint")).font(.subheadline).foregroundStyle(.secondary)
            if let workID, (model.account?.packBalance ?? 0) > 0 {
                Button(purchaseText("returnWork")) { openWork(workID) }
                    .accessibilityIdentifier("studio-apple-return-work")
            }
        }
        .task(id: productIDs.joined(separator: ",") + String(attempt) + (model.appleAccountToken?.uuidString ?? "")) {
            products = []; lookupFailed = false; loading = true
            guard model.appleAccountToken != nil, !productIDs.isEmpty else { loading = false; return }
            do {
                let offered = try await Product.products(for: productIDs)
                try Task.checkCancellation()
                products = offered.filter { productIDs.contains($0.id) && StudioPackCatalog.canOfferApple($0) }
                    .sorted { (StudioPackCatalog.appleCounts[$0.id] ?? 0) < (StudioPackCatalog.appleCounts[$1.id] ?? 0) }
            } catch {
                guard !Task.isCancelled else { return }
                lookupFailed = true
            }
            loading = false
        }
        Section {
            if loading {
                ProgressView().frame(maxWidth: .infinity)
            } else if model.appleAccountToken == nil {
                Text(purchaseText("accountUnavailable"))
            } else {
                StudioPackPicker(offers: products.compactMap(StudioPackQuote.init), forWork: workID != nil,
                                 identifierPrefix: "studio-apple-product-") { productID in
                    if let product = products.first(where: { $0.id == productID }) {
                        Task { await store.buy(product, model: model) }
                    }
                }.disabled(store.buying)
                if lookupFailed || products.isEmpty {
                    Text(purchaseText("productsUnavailable")).foregroundStyle(.secondary)
                    Button(studioText("refresh")) { attempt += 1 }
                }
            }
            if store.buying { ProgressView().frame(maxWidth: .infinity) }
        } header: { Text(purchaseText("appleProducts")) }
        Section {
            if let status = store.status, status.owner == model.appleAccountToken {
                Text(purchaseText(status.message)).accessibilityIdentifier("studio-apple-status")
            }
            Button(purchaseText("retryDelivery")) { Task { await model.recoverAppleTransactions(); await model.refresh() } }
                .disabled(store.buying).accessibilityIdentifier("studio-apple-retry")
        }

    }
}
