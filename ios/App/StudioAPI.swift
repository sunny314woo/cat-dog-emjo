import CryptoKit
import Foundation
import ImageIO
import UIKit
import UniformTypeIdentifiers

func studioText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "Studio", bundle: .main, comment: "")
}

func studioFormat(_ key: String, _ arguments: CVarArg...) -> String {
    String(format: studioText(key), locale: Locale.current, arguments: arguments)
}

struct StudioProblem: LocalizedError {
    let key: String
    let status: Int?
    init(_ key: String, status: Int? = nil) { self.key = key; self.status = status }
    var errorDescription: String? { key.hasPrefix("privacy.") ? privacyText(key) : studioText(key) }

    static func response(_ status: Int, _ data: Data) -> StudioProblem {
        let fields = try? JSONDecoder().decode([String:String].self, from: data)
        let codes = ["deletion_code_invalid":"privacy.invalidCode", "deletion_code_expired":"privacy.expiredCode",
                     "deletion_rate_limited":"privacy.rateLimited", "deletion_mail_unavailable":"privacy.mailUnavailable",
                     "apple_environment_mismatch":"storeEnvironmentMismatch", "authentication_required":"sessionExpired", "otp_invalid":"codeIncorrect", "otp_expired":"codeExpired", "generation_active":"activeWork",
                     "request_conflict":"workChanged", "ai_consent_required":"consentRequired",
                     "ai_consent_changed":"consentChanged", "mobile_trial_unavailable":"noCredit",
                     "free_daily_budget":"freeBudgetFull", "free_trial_unavailable":"freeTrialUnavailable",
                     "order_conflict":"orderConflict", "invalid_product":"invalidProduct", "retired_product":"retiredProduct", "order_closed":"orderClosed",
                     "image_provider_unconfigured":"providerNotReady", "insufficient_balance":"insufficientBalance", "delivery_unavailable":"deliveryUnavailable"]
        if let code = fields?["code"], let key = codes[code] { return StudioProblem(key, status: status) }
        let message = fields?["error"] ?? ""
        let key: String
        if message.contains("验证码不正确") { key = "codeIncorrect" }
        else if message.contains("验证码已失效") { key = "codeExpired" }
        else if message.contains("有效邮箱") { key = "invalidEmail" }
        else {
            switch status {
            case 401: key = "sessionExpired"
            case 402: key = "noCredit"
            case 403: key = "accessDenied"
            case 404: key = "unavailable"
            case 409: key = "workChanged"
            case 410: key = "expiredWork"
            case 413: key = "photoTooLarge"
            case 429: key = "tryLater"
            case 400, 422: key = "checkInput"
            default: key = "serviceError"
            }
        }
        return StudioProblem(key, status: status)
    }
}

struct StudioConfig: Decodable {
    let apiVersion: Int
    let subjectTypes: [String]
    let aiProvider: String
    let imageGenerationReady: Bool?
    let consentVersion: String
    let paidGenerationEnabled: Bool
    let balanceUnlockEnabled: Bool?
    let appleEnvironment: String?
    let accountDeletionEnabled: Bool?
    let commerceMode: String?
    let storekitProductIds: [String]?
    let deliveryMode: String?
    var showsDelivery: Bool { deliveryMode == "simulated" || deliveryMode == "provider" }
    let simulatedProducts: [StudioProduct]?
    var availableSimulatedProducts: [StudioProduct] {
        (simulatedProducts ?? []).filter(\.canPurchase).sorted { $0.packs < $1.packs }
    }
    let assetVariant: String
    var simulatesOrders: Bool { commerceMode == "simulation" }
    var usesStoreKit: Bool { commerceMode == "storekit" }
    var available: Bool {
        apiVersion == 1 && assetVariant == "imessage408" && !consentVersion.isEmpty
            && ["demo", "volcengine", "openai"].contains(aiProvider)
    }
}

struct StudioAccount: Decodable {
    let email: String?
    let trialAvailable: Bool
    let packBalance: Int
    let packTotal: Int
    let packPending: Int
    let packUsed: Int
    let demo: Bool
    let appAccountToken: UUID?
}

struct StudioProduct: Decodable, Identifiable, Equatable {
    let id: String
    let packs: Int
    let amountMinor: Int
    let currency: String
    var canPurchase: Bool { StudioPackCatalog.canOfferSimulation(id: id, count: packs, amountMinor: amountMinor, currency: currency) }
    var price: String { (Decimal(amountMinor) / 100).formatted(.currency(code: currency)) }
}

struct StudioOrder: Decodable, Identifiable {
    struct Entitlement: Decodable {
        let quantity: Int
        let used: Int
        let pending: Int
        let remaining: Int
    }
    let entitlement: Entitlement?
    let generationIds: [String]?
    var relatedWorks: [String] {
        Array(Set((generationIds ?? []) + [generationId].compactMap { $0 })).sorted()
    }
    let id: String
    let product: String
    let state: String
    let created: Double
    let generationId: String?
    let packs: Int
    let amountMinor: Int?
    let priceMilliunits: Int?
    let currency: String?
    let packsUsedForWork: Int
    let channel: String
    var price: String {
        guard let currency else { return purchaseText("priceUnavailable") }
        if let priceMilliunits { return (Decimal(priceMilliunits) / 1000).formatted(.currency(code: currency)) }
        if let amountMinor { return (Decimal(amountMinor) / 100).formatted(.currency(code: currency)) }
        return purchaseText("priceUnavailable")
    }
    func canPaySimulation(using products: [StudioProduct]) -> Bool {
        guard channel == "simulation", state == "PENDING" else { return false }
        return products.contains { offer in
            offer.canPurchase && offer.id == product && offer.packs == packs && offer.amountMinor == amountMinor && offer.currency == currency
        }
    }
    var title: String { studioFormat("orderNumber", String(id.suffix(8))) }
    var stateTitle: String {
        if state == "REFUNDED" { return purchaseText("refunded") }
        if state == "PAID" && channel.hasPrefix("apple_") { return purchaseText("applePaid") }
        return ["PENDING","PAID","CANCELLED"].contains(state) ? studioText("order." + state) : studioText("unknownStatus")
    }
}

struct StudioAppleReceipt: Decodable {
    let transactionId: String
    let productId: String
    let appAccountToken: UUID
    let state: String
    let order: StudioOrder
}

struct StudioDelivery: Decodable {
    let workId: String
    let state: String
    let mode: String
    let attempts: Int
    let canRetry: Bool
    var stateTitle: String {
        ["NOT_QUEUED","PENDING","SENDING","FAILED","SIMULATED","PROVIDER_ACCEPTED"].contains(state)
            ? studioText("delivery." + state) : studioText("unknownStatus")
    }
}

struct StudioStyle: Decodable, Identifiable {
    let id: String
    let index: Int
    var title: String {
        let key = "style." + id
        let value = studioText(key)
        return value == key ? studioFormat("styleNumber", index) : value
    }
}

struct StudioWork: Decodable, Identifiable {
    let id: String
    let state: String
    let subjectType: String?
    let style: String?
    let created: Double?
    let selected: [Int]?
    let unlocked: Bool?
    let free: Bool?
    let demo: Bool?
    let previewStyles: [StudioStyle]?
    var polling: Bool { ["PREVIEW_QUEUED", "PREVIEW_GENERATING", "QUEUED", "GENERATING", "PROCESSING"].contains(state) }
    var stateTitle: String {
        let key = "state." + state
        let value = studioText(key)
        return value == key ? studioText("unavailable") : value
    }
    var allowed: [Int] {
        guard state == "READY" else { return [] }
        if unlocked == true { return Array(1...9) }
        return free == true ? (selected ?? []).sorted() : []
    }
    var title: String {
        let subject: String?
        switch subjectType {
        case "human": subject = shellText("portraitPack")
        case "pet": subject = shellText("petPack")
        case "group": subject = shellText("groupPack")
        default: subject = nil
        }
        if let style {
            let key = "style." + style
            let name = studioText(key)
            if name != key {
                return subject.map { String(format: shellText("styledPack"), $0, name) } ?? name
            }
        }
        return subject ?? studioFormat("workNumber", String(id.prefix(8)))
    }
}

struct StudioManifest: Decodable {
    struct Item: Decodable {
        let cell: Int
        let path: String
        let sha256: String
        let width: Int
        let height: Int
        let bytes: Int
        let variant: String
        let descriptions: [String:String]
    }
    let workId: String
    let assetVersion: String
    let entitlementRevision: String
    let items: [Item]
}

struct StudioOptions: Codable, Equatable {
    var captions = false
    var accessories = true
}

struct StudioDraft: Codable {
    let account: String
    let requestID: String
    let subject: String
    let groupSize: Int?
    let provider: String
    let consentVersion: String
    let images: [Data]
    let created: Date
    // Earlier saved drafts used these defaults for every upload.
    let options: StudioOptions?
    var generationOptions: StudioOptions { options ?? StudioOptions() }
}

final class StudioAPI {
    static var language: String {
        Bundle.main.preferredLocalizations.first(where: { ["en", "zh-Hans", "zh-Hant"].contains($0) }) ?? "en"
    }

    let route: StudioRoute?
    var base: URL? { route?.base }
    private let releaseGate: StudioReleaseGate?
    private let releaseCookie: StudioReleaseCookie?
    private let session: URLSession
    private struct OTP: Decodable { let demoCode: String? }
    struct History: Decodable { let jobs: [StudioWork]; let nextCursor: String? }

    struct Orders: Decodable { let orders: [StudioOrder]; let nextCursor: String? }

    private func url(_ path: [String]) throws -> URL {
        guard let base else { throw StudioProblem("noEndpoint") }
        return path.reduce(base) { $0.appendingPathComponent($1) }
    }

    init(route: StudioRoute?, configuration: URLSessionConfiguration? = nil, cookieStorage: HTTPCookieStorage = .shared) {
        self.route = route
        if let route, let distribution = route.distribution {
            let config = configuration ?? .ephemeral
            config.httpCookieStorage = nil
            config.httpShouldSetCookies = false
            config.urlCredentialStorage = nil
            config.urlCache = nil
            config.requestCachePolicy = .reloadIgnoringLocalCacheData
            let transport = URLSession(configuration: config, delegate: StudioReleaseDelegate(), delegateQueue: nil)
            session = transport
            releaseGate = StudioReleaseGate(base: route.base, environment: distribution, session: transport)
            releaseCookie = StudioReleaseCookie(route: route, storage: cookieStorage)
        } else {
            let config = configuration ?? StudioDevelopment.sessionConfiguration()
            config.urlCache = nil
            config.requestCachePolicy = .reloadIgnoringLocalCacheData
            session = URLSession(configuration: config, delegate: StudioDevelopment.sessionDelegate(), delegateQueue: nil)
            releaseGate = nil
            releaseCookie = nil
        }
    }

    func releaseConfigForRefresh() async throws -> StudioConfig? {
        try await releaseGate?.config(refresh: true)
    }

    private func fetch(_ original: URLRequest) async throws -> Data {
        guard let base else { throw StudioProblem("noEndpoint") }
        var request = original
        var previous: String?
        if let gate = releaseGate, let distribution = route?.distribution {
            _ = try await gate.config(refresh: false)
            request.setValue(distribution.rawValue, forHTTPHeaderField: "X-EMJO-Apple-Environment")
            if original.httpShouldHandleCookies {
                previous = releaseCookie?.header()
                request.setValue(previous, forHTTPHeaderField: "Cookie")
            }
            request.httpShouldHandleCookies = false
        }
        request.setValue("ios", forHTTPHeaderField: "X-EMJO-Client")
        request.setValue(Self.language, forHTTPHeaderField: "Accept-Language")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse,
              response.url?.host == base.host, response.url?.scheme == base.scheme,
              response.url?.port == base.port else { throw StudioProblem("serviceError") }
        guard (200..<300).contains(http.statusCode) else {
            let issue = StudioProblem.response(http.statusCode, data)
            if issue.key == "storeEnvironmentMismatch" { await releaseGate?.invalidate() }
            throw issue
        }
        if original.httpShouldHandleCookies { releaseCookie?.receive(http, previous: previous) }
        return data
    }

    func bytes(_ path: [String], query: [URLQueryItem] = []) async throws -> Data {
        var url = try url(path)
        if !query.isEmpty { url.append(queryItems: query) }
        return try await fetch(URLRequest(url: url))
    }

    private func decode<T: Decodable>(_ data: Data) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        do { return try decoder.decode(T.self, from: data) }
        catch { throw StudioProblem("invalidResponse") }
    }

    private func submit(_ path: [String], _ body: [String:Any] = [:], method: String = "POST") async throws -> Data {
        var request = URLRequest(url: try url(path))
        request.httpMethod = method
        if method != "DELETE" {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return try await fetch(request)
    }

    func config() async throws -> StudioConfig {
        if let gate = releaseGate { return try await gate.config(refresh: true) }
        return try decode(await bytes(["mobile", "config"]))
    }
    func account() async throws -> StudioAccount { try decode(await bytes(["me"])) }
    func requestCode(email: String) async throws -> String? {
        let result: OTP = try decode(await submit(["auth", "code"], ["email":email]))
        return result.demoCode
    }
    func verify(email: String, code: String) async throws -> StudioAccount {
        try decode(await submit(["auth", "verify"], ["email":email, "code":code]))
    }
    struct DeletionChallenge: Decodable { let demoCode: String? }
    private struct DeletionResult: Decodable { let deleted: Bool }

    func requestDeletionCode() async throws -> DeletionChallenge {
        try decode(await submit(["mobile", "account", "deletion-code"]))
    }

    func deleteAccount(code: String) async throws {
        let result: DeletionResult = try decode(await submit(["mobile", "account", "delete"], ["code": code]))
        guard result.deleted else { throw StudioProblem("invalidResponse") }
    }

    func clearMobileSession() {
        if let releaseCookie { releaseCookie.clear(); return }
        guard let base, let jar = session.configuration.httpCookieStorage else { return }
        for cookie in jar.cookies(for: base) ?? [] where cookie.name == "emjo_mobile_session" {
            jar.deleteCookie(cookie)
        }
    }

    // Keep only the old session cookie on the revocation request. The local jar can be cleared immediately.
    func signoutRequest() throws -> URLRequest {
        let endpoint = try url(["auth", "logout"])
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.httpShouldHandleCookies = false
        if let releaseCookie {
            request.setValue(releaseCookie.header(), forHTTPHeaderField: "Cookie")
            releaseCookie.clear()
            return request
        }
        let jar = session.configuration.httpCookieStorage
        let cookies = (jar?.cookies(for: endpoint) ?? []).filter { $0.name == "emjo_mobile_session" }
        for (name, value) in HTTPCookie.requestHeaderFields(with: cookies) {
            request.setValue(value, forHTTPHeaderField: name)
        }
        for cookie in cookies { jar?.deleteCookie(cookie) }
        return request
    }

    func revokeSession(_ request: URLRequest) async throws { _ = try await fetch(request) }
    func feedback(_ work: String, category: String, description: String) async throws {
        _ = try await submit(["generations", work, "feedback"], ["category":category, "description":description])
    }
    func history(cursor: String? = nil) async throws -> History {
        let query = cursor.map { [URLQueryItem(name: "cursor", value: $0)] } ?? []
        return try decode(await bytes(["account", "history"], query: query))
    }
    func orders(cursor: String? = nil) async throws -> Orders {
        let query = cursor.map { [URLQueryItem(name: "cursor", value: $0)] } ?? []
        return try decode(await bytes(["mobile","orders"], query: query))
    }
    func simulatedOrder(_ product: String, work: String?, requestID: String) async throws -> StudioOrder {
        var body = ["product": product, "request_id": requestID]
        body["generation_id"] = work
        return try decode(await submit(["mobile","orders"], body))
    }
    func order(_ id: String) async throws -> StudioOrder { try decode(await bytes(["mobile","orders",id])) }
    func updateOrder(_ id: String, pay: Bool) async throws -> StudioOrder {
        try decode(await submit(["mobile","orders",id,pay ? "pay" : "cancel"]))
    }
    func delivery(_ id: String, retry: Bool) async throws -> StudioDelivery {
        let path = ["generations",id,"delivery"]
        if retry { return try decode(await submit(path + ["retry"])) }
        return try decode(await bytes(path))
    }
    func work(_ id: String) async throws -> StudioWork { try decode(await bytes(["generations", id])) }
    func recover(_ request: String) async throws -> StudioWork? {
        do { return try decode(await bytes(["generation-requests", request])) }
        catch let error as StudioProblem where error.status == 404 { return nil }
    }
    func choose(_ work: String, style: String) async throws -> StudioWork {
        try decode(await submit(["generations", work, "style"], ["style":style]))
    }
    func claim(_ work: String, cells: Set<Int>) async throws -> StudioWork {
        try decode(await submit(["generations", work, "claim"], ["cells":cells.sorted()]))
    }
    func unlock(_ work: String) async throws -> StudioWork { try decode(await submit(["generations", work, "unlock"])) }
    func cancel(_ work: String) async throws { _ = try await submit(["style-previews", work], method: "DELETE") }
    func manifest(_ work: String) async throws -> StudioManifest { try decode(await bytes(["generations", work, "stickers"])) }

    func confirmApple(_ signedTransaction: String) async throws -> StudioAppleReceipt {
        try decode(await submit(["mobile", "apple", "transactions"], ["signed_transaction": signedTransaction]))
    }

    func packArchive(_ work: String) async throws -> Data {
        let data = try await bytes(["files", work, "stickers.zip"])
        guard data.starts(with: [0x50, 0x4b, 0x03, 0x04]), data.count <= 48 * 1024 * 1024 else {
            throw StudioProblem("invalidResponse")
        }
        return data
    }

    func upload(_ draft: StudioDraft) async throws -> StudioWork {
        let boundary = "emjo-" + UUID().uuidString
        var data = Data()
        func line(_ text: String) { data.append(contentsOf: (text + "\r\n").utf8) }
        var fields = ["request_id": draft.requestID, "subject_type": draft.subject,
                      "ai_provider": draft.provider, "consent_version": draft.consentVersion,
                      "ai_consent":"true", "captions":String(draft.generationOptions.captions),
                      "accessories":String(draft.generationOptions.accessories), "calibration_consent":"false"]
        if let count = draft.groupSize { fields["group_size"] = String(count) }
        for (name, value) in fields {
            line("--" + boundary); line("Content-Disposition: form-data; name=\"\(name)\""); line(""); line(value)
        }
        for (index, image) in draft.images.enumerated() {
            line("--" + boundary)
            line("Content-Disposition: form-data; name=\"photos\"; filename=\"reference-\(index+1).jpg\"")
            line("Content-Type: image/jpeg"); line(""); data.append(image); line("")
        }
        line("--" + boundary + "--")
        var request = URLRequest(url: try url(["style-previews"]))
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=" + boundary, forHTTPHeaderField: "Content-Type")
        request.setValue(String(data.count), forHTTPHeaderField: "Content-Length")
        request.httpBody = data
        return try decode(await fetch(request))
    }

    func sticker(_ item: StudioManifest.Item, work: String) async throws -> Data {
        let filename = "sticker-\(item.cell)-408.png"
        let expected = ["files", work, filename]
        let canonical = try url(expected)
        guard item.path == canonical.path || item.path == "/sticker/api/files/\(work)/\(filename)",
              item.variant == "imessage408", item.width == 408, item.height == 408,
              (1..<500_000).contains(item.bytes) else { throw StudioProblem("invalidSticker") }
        let data = try await bytes(expected)
        guard data.count == item.bytes, Self.hash(data) == item.sha256.lowercased(),
              let source = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetType(source) as String? == UTType.png.identifier,
              let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString:Any],
              info[kCGImagePropertyPixelWidth] as? Int == 408,
              info[kCGImagePropertyPixelHeight] as? Int == 408 else { throw StudioProblem("invalidSticker") }
        return data
    }

    static func hash(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }

    static func preparePhoto(_ data: Data) throws -> Data {
        let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways:true,
                                      kCGImageSourceCreateThumbnailWithTransform:true,
                                      kCGImageSourceThumbnailMaxPixelSize:1536]
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let context = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8,
                                      bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { throw StudioProblem("invalidPhoto") }
        let bounds = CGRect(x: 0, y: 0, width: image.width, height: image.height)
        context.setFillColor(UIColor.white.cgColor); context.fill(bounds); context.draw(image, in: bounds)
        let output = NSMutableData()
        guard let flattened = context.makeImage(),
              let destination = CGImageDestinationCreateWithData(output, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw StudioProblem("invalidPhoto") }
        CGImageDestinationAddImage(destination, flattened, [kCGImageDestinationLossyCompressionQuality:0.87] as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { throw StudioProblem("invalidPhoto") }
        return output as Data
    }
}
