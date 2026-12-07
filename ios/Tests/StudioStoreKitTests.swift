import StoreKit
import StoreKitTest
import XCTest
@testable import MyPetStickers

@MainActor
final class StudioStoreKitTests: XCTestCase {
    private let productID = "uk.wisteriasoftware.emjo.pack.3"
    private let prices = ["uk.wisteriasoftware.emjo.pack.1": "10.00",
                          "uk.wisteriasoftware.emjo.pack.3": "19.99",
                          "uk.wisteriasoftware.emjo.pack.2": "18.99"]

    private func catalog() throws -> URL {
        try XCTUnwrap(Bundle(for: Self.self).url(forResource: "StickerPacks", withExtension: "storekit"))
    }

    private func receipt(id: UInt64, owner: UUID, count: Int = 3, amount: Int = 1999, quantity: Int = 1) -> StudioAppleReceipt {
        let order = StudioOrder(entitlement: nil, generationIds: [], id: "local-order", product: "PACK_" + String(count),
                                state: "PAID", created: 0, generationId: nil, packs: count * quantity, amountMinor: amount,
                                priceMilliunits: amount * 10, currency: "USD", packsUsedForWork: 0, channel: "apple_sandbox")
        return StudioAppleReceipt(transactionId: String(id), productId: "uk.wisteriasoftware.emjo.pack." + String(count), appAccountToken: owner,
                                  state: "CREDITED", order: order)
    }

    func testLocalCatalogContainsThreeLocalizedConsumablePacks() throws {
        let config = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(contentsOf: catalog())) as? [String: Any])
        let products = try XCTUnwrap(config["products"] as? [[String: Any]])
        XCTAssertEqual(Set(products.compactMap { $0["productID"] as? String }), Set(prices.keys))
        for product in products {
            let id = try XCTUnwrap(product["productID"] as? String)
            XCTAssertEqual(product["type"] as? String, "Consumable")
            XCTAssertEqual(product["displayPrice"] as? String, prices[id])
            let names = try XCTUnwrap(product["localizations"] as? [[String:String]])
            XCTAssertEqual(Set(names.compactMap { $0["locale"] }), Set(["en_US", "zh_CN", "zh_TW"]))
            XCTAssertTrue(names.allSatisfy { $0["displayName"]?.isEmpty == false })
        }
    }

    func testOnlyCurrentStoreProductsCanBeFetchedShownOrBoughtAtAnEligiblePrice() throws {
        let legacy = "uk.wisteriasoftware.emjo.pack.5"
        let entry = "uk.wisteriasoftware.emjo.pack.1"
        let ids = Array(prices.keys) + [legacy, "unrecognized", entry]
        XCTAssertEqual(StudioPackCatalog.advertisedAppleIDs(ids), prices.keys.sorted())
        XCTAssertFalse(StudioPackCatalog.canOfferApple(id: legacy, price: 20, currency: "USD"))
        for id in prices.keys {
            XCTAssertFalse(StudioPackCatalog.canOfferApple(id: id, price: Decimal(999) / 100, currency: "USD"))
            XCTAssertTrue(StudioPackCatalog.canOfferApple(id: id, price: Decimal(1000) / 100, currency: "USD"))
            XCTAssertTrue(StudioPackCatalog.canOfferApple(id: id, price: 9, currency: "EUR"))
            XCTAssertFalse(StudioPackCatalog.canOfferApple(id: id, price: 15, currency: "UNKNOWN"))
        }
        XCTAssertFalse(StudioPackCatalog.canOfferSimulation(id: "PACK_5", count: 5, amountMinor: 1000, currency: "USD"))
        XCTAssertFalse(StudioPackCatalog.canOfferSimulation(id: "PACK_3", count: 1, amountMinor: 1000, currency: "USD"))
        XCTAssertFalse(StudioPackCatalog.canOfferSimulation(id: "PACK_1", count: 1, amountMinor: 999, currency: "USD"))
        XCTAssertTrue(StudioPackCatalog.canOfferSimulation(id: "PACK_1", count: 1, amountMinor: 1000, currency: "USD"))
    }

    func testPendingSimulationRequiresCurrentSKUQuantityCurrencyAndPrice() {
        let offers = [StudioProduct(id: "PACK_1", packs: 1, amountMinor: 1000, currency: "USD"),
                      StudioProduct(id: "PACK_2", packs: 2, amountMinor: 1899, currency: "USD"),
                      StudioProduct(id: "PACK_3", packs: 3, amountMinor: 1999, currency: "USD")]
        func order(_ count: Int, _ cents: Int, _ currency: String = "USD") -> StudioOrder {
            StudioOrder(entitlement: nil, generationIds: nil, id: "pending", product: "PACK_" + String(count),
                        state: "PENDING", created: 0, generationId: nil, packs: count, amountMinor: cents,
                        priceMilliunits: nil, currency: currency, packsUsedForWork: 0, channel: "simulation")
        }
        XCTAssertTrue(order(1, 1000).canPaySimulation(using: offers))
        XCTAssertTrue(order(2, 1899).canPaySimulation(using: offers))
        XCTAssertTrue(order(3, 1999).canPaySimulation(using: offers))
        for unavailable in [order(1, 699), order(2, 1000), order(3, 1299), order(3, 1999, "EUR"), order(5, 2999)] {
            XCTAssertFalse(unavailable.canPaySimulation(using: offers))
        }
    }

    func testPreviouslySignedSingleCreditReceiptCanSettleAtItsHistoricalPrice() async throws {
        let owner = UUID()
        let id = "uk.wisteriasoftware.emjo.pack.1"
        let signed = StudioApplePurchase(id: 5, productID: id, accountToken: owner, signed: "old-signed-receipt")
        var finished = false
        let returned = try await signed.settle(owner: owner, currentOwner: { owner }, confirm: { _ in
            receipt(id: 5, owner: owner, count: 1, amount: 699)
        }, finish: { finished = true })
        let recorded = try XCTUnwrap(returned?.order)
        XCTAssertEqual(recorded.packs, 1)
        XCTAssertEqual(recorded.product, "PACK_1")
        XCTAssertEqual(recorded.price, (Decimal(699) / 100).formatted(.currency(code: "USD")))
        XCTAssertFalse(recorded.canPaySimulation(using: []))
        XCTAssertTrue(finished)
    }

    func testOlderStoreReceiptWithMultipleUnitsCreditsItsOriginalQuantity() async throws {
        let owner = UUID()
        let purchase = StudioApplePurchase(id: 12, productID: "uk.wisteriasoftware.emjo.pack.1",
                                           accountToken: owner, signed: "earlier-two-units", quantity: 2)
        var finished = false
        let receipt = try await purchase.settle(owner: owner, currentOwner: { owner }, confirm: { _ in
            self.receipt(id: 12, owner: owner, count: 1, amount: 1398, quantity: 2)
        }, finish: { finished = true })
        XCTAssertEqual(receipt?.order.product, "PACK_1")
        XCTAssertEqual(receipt?.order.packs, 2)
        XCTAssertTrue(finished)
    }

    func testRetiredFiveCreditReceiptCanStillFinish() async throws {
        let owner = UUID()
        let signed = StudioApplePurchase(id: 6, productID: "uk.wisteriasoftware.emjo.pack.5",
                                         accountToken: owner, signed: "five-credit-receipt")
        var finished = false
        let returned = try await signed.settle(owner: owner, currentOwner: { owner }, confirm: { _ in
            receipt(id: 6, owner: owner, count: 5, amount: 2999)
        }, finish: { finished = true })
        XCTAssertTrue(finished)
        XCTAssertEqual(returned?.order.packs, 5)
    }

    func testComparisonUsesActualComparablePricesOnly() {
        func quote(_ count: Int, _ amount: Int, _ currency: String) -> StudioPackQuote {
            StudioPackQuote(StudioProduct(id: "PACK_" + String(count), packs: count, amountMinor: amount, currency: currency))
        }
        let trio = quote(3, 1999, "USD")
        XCTAssertEqual(trio.comparisonWithPair(in: [quote(2, 1899, "USD")]), String(format: purchaseText("trioDelta"), Decimal(1).formatted(trio.format)))
        XCTAssertEqual(trio.comparisonWithPair(in: [quote(2, 1624, "USD")]), String(format: purchaseText("trioDelta"), (Decimal(375) / 100).formatted(trio.format)))
        XCTAssertNil(trio.comparisonWithPair(in: [quote(2, 1899, "EUR")]))
        XCTAssertNil(trio.comparisonWithPair(in: []))
        XCTAssertEqual(trio.comparisonWithPair(in: [quote(2, 1999, "USD")]), purchaseText("trioEqual"))
        XCTAssertEqual(trio.comparisonWithPair(in: [quote(2, 2200, "USD")]),
                       String(format: purchaseText("trioLess"), (Decimal(201) / 100).formatted(trio.format)))
    }

    func testOnlyConfirmedPurchaseForTheSameAccountCanFinish() async throws {
        let owner = UUID(), other = UUID()
        let purchase = StudioApplePurchase(id: 174, productID: productID, accountToken: owner, signed: "local-test-jws")
        var active = other
        var finished = 0
        let wrong = try await purchase.settle(owner: other, currentOwner: { active }, confirm: { _ in
            XCTFail("A different account must never submit the transaction.")
            throw URLError(.userAuthenticationRequired)
        }, finish: { finished += 1 })
        XCTAssertNil(wrong)
        active = owner
        do {
            _ = try await purchase.settle(owner: owner, currentOwner: { active }, confirm: { _ in
                throw URLError(.notConnectedToInternet)
            }, finish: { finished += 1 })
            XCTFail("A lost response must leave the purchase unfinished.")
        } catch let error as URLError {
            XCTAssertEqual(error.code, .notConnectedToInternet)
        }
        do {
            _ = try await purchase.settle(owner: owner, currentOwner: { active }, confirm: { _ in
                receipt(id: 175, owner: owner)
            }, finish: { finished += 1 })
            XCTFail("An acknowledgement for a different transaction must not finish this one.")
        } catch let issue as StudioProblem {
            XCTAssertEqual(issue.key, "invalidResponse")
        }
        let changed = try await purchase.settle(owner: owner, currentOwner: { active }, confirm: { _ in
            active = other
            return receipt(id: purchase.id, owner: owner)
        }, finish: { finished += 1 })
        XCTAssertNil(changed)
        XCTAssertEqual(finished, 0)
        active = owner
        let credited = try await purchase.settle(owner: owner, currentOwner: { active }, confirm: { signed in
            XCTAssertEqual(signed, purchase.signed)
            return receipt(id: purchase.id, owner: owner)
        }, finish: { finished += 1 })
        XCTAssertEqual(credited?.order.packs, 3)
        XCTAssertEqual(finished, 1)
    }

    func testXcodePurchaseStaysInUnfinishedUntilCreditConfirmed() async throws {
        #if targetEnvironment(simulator)
        // Only an explicitly enabled Xcode StoreKit scheme should mutate its test storefront.
        let env = ProcessInfo.processInfo.environment
        try XCTSkipUnless((env["EMJO_LOCAL_STOREKIT_TEST"] ?? env["TEST_RUNNER_EMJO_LOCAL_STOREKIT_TEST"]) == "1",
                          "Requires an explicitly enabled local StoreKit configuration.")
        let session = try SKTestSession(contentsOf: catalog())
        session.disableDialogs = true
        session.clearTransactions()
        defer { session.clearTransactions() }
        let owner = UUID()
        // The StoreKitTest-only operation must succeed before querying products;
        // an unavailable local test daemon must never fall back to another storefront.
        let local = try await session.buyProduct(identifier: productID, options: [.appAccountToken(owner)])
        XCTAssertEqual(local.environment, .xcode)
        guard local.environment == .xcode else { return }
        let products = try await Product.products(for: Array(prices.keys))
        XCTAssertEqual(Set(products.map(\.id)), Set(prices.keys))
        for product in products {
            let expected = try XCTUnwrap(prices[product.id])
            XCTAssertEqual(product.type, .consumable)
            XCTAssertEqual(product.price, Decimal(string: expected, locale: Locale(identifier: "en_US_POSIX")))
            XCTAssertEqual(product.priceFormatStyle.currencyCode, "USD")
            XCTAssertTrue(StudioPackCatalog.canOfferApple(product))
            XCTAssertFalse(product.displayPrice.isEmpty)
        }
        let original = await pending(local.id)
        let result = try XCTUnwrap(original)
        let transaction = try result.payloadValue
        XCTAssertEqual(transaction.appAccountToken, owner)
        XCTAssertEqual(result.jwsRepresentation.split(separator: ".").count, 3)
        let purchase = StudioApplePurchase(id: transaction.id, productID: transaction.productID,
                                           accountToken: transaction.appAccountToken, signed: result.jwsRepresentation)
        do {
            _ = try await purchase.settle(owner: owner, currentOwner: { owner }, confirm: { _ in
                throw URLError(.notConnectedToInternet)
            }, finish: { await transaction.finish() })
            XCTFail("A failed delivery must not finish the StoreKit transaction.")
        } catch let error as URLError {
            XCTAssertEqual(error.code, .notConnectedToInternet)
        }
        let waiting = await pending(local.id)
        XCTAssertNotNil(waiting)
        _ = try await purchase.settle(owner: owner, currentOwner: { owner }, confirm: { signed in
            XCTAssertEqual(signed, result.jwsRepresentation)
            return receipt(id: local.id, owner: owner)
        }, finish: { await transaction.finish() })
        var remaining = await pending(local.id)
        for _ in 0..<12 where remaining != nil {
            try await Task.sleep(for: .milliseconds(200))
            remaining = await pending(local.id)
        }
        XCTAssertNil(remaining)
        #else
        throw XCTSkip("The StoreKit test uses a local configuration on a simulator.")
        #endif
    }

    private func pending(_ id: UInt64) async -> VerificationResult<StoreKit.Transaction>? {
        for await result in StoreKit.Transaction.unfinished {
            if case .verified(let transaction) = result, transaction.id == id { return result }
        }
        return nil
    }
}
