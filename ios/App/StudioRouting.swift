import Foundation
import StoreKit
import SwiftUI

enum StudioDistribution: String, CaseIterable {
    case sandbox = "Sandbox"
    case production = "Production"

    init?(_ environment: AppStore.Environment) {
        switch environment {
        case .sandbox: self = .sandbox
        case .production: self = .production
        default: return nil
        }
    }
}

struct StudioRoute: Hashable {
    let base: URL
    let distribution: StudioDistribution?
    var scope: String { distribution.map { $0.rawValue + "|" + base.absoluteString } ?? base.absoluteString }
}

struct StudioReleaseRoutes {
    let sandbox: URL
    let production: URL

    init?(sandbox rawSandbox: String?, production rawProduction: String?) {
        guard let rawSandbox, let rawProduction,
              let sandbox = Self.endpoint(rawSandbox), let production = Self.endpoint(rawProduction),
              sandbox.host?.lowercased() != production.host?.lowercased() else { return nil }
        self.sandbox = sandbox
        self.production = production
    }

    static func endpoint(_ raw: String, development: Bool = false) -> URL? {
        guard var components = URLComponents(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              let name = components.host?.lowercased(), !name.isEmpty,
              components.scheme == "https" || (development && components.scheme == "http"),
              components.user == nil, components.password == nil, components.query == nil, components.fragment == nil
        else { return nil }
        let host = name.hasSuffix(".") ? String(name.dropLast()) : name
        guard !host.isEmpty, !host.hasSuffix("."),
              !["api.wisteriasoftware.uk", "wisteriasoftware.uk", "www.wisteriasoftware.uk", "pet.wisteriasoftware.uk"].contains(host)
        else { return nil }
        if !development {
            guard host.contains("."), !host.hasSuffix(".local"), !host.hasSuffix(".localhost"),
                  !host.contains(":"), !host.allSatisfy({ $0.isNumber || $0 == "." }) else { return nil }
        }
        // Preserve the original paired Debug endpoint as its existing on-disk library and draft scope.
        if development { return URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines))?.standardized }
        components.host = host
        if components.port == 443 && components.scheme == "https" { components.port = nil }
        while components.path.hasSuffix("/") { components.path.removeLast() }
        return components.url?.standardized
    }

    func route(for distribution: StudioDistribution) -> StudioRoute {
        StudioRoute(base: distribution == .sandbox ? sandbox : production, distribution: distribution)
    }
}

enum StudioReceiptEvidence {
    case verified(bundle: String, environment: AppStore.Environment)
    case unverified

    static func local() async throws -> Self {
        switch try await AppTransaction.shared {
        case .verified(let transaction): return .verified(bundle: transaction.bundleID, environment: transaction.environment)
        case .unverified: return .unverified
        }
    }
}

@MainActor
final class StudioRouting: ObservableObject {
    @Published private(set) var route: StudioRoute?
    @Published private(set) var offlineScope: String?
    private let routes: StudioReleaseRoutes?
    private let bundleID: String
    private let receipt: () async throws -> StudioReceiptEvidence
    private let defaults: UserDefaults
    private var offlineKey: String { "studio.lastVerifiedDistribution." + bundleID }

    convenience init() {
        let bundle = Bundle.main
        let release = StudioReleaseRoutes(sandbox: bundle.object(forInfoDictionaryKey: "StickerStudioSandboxAPIRoot") as? String,
                                         production: bundle.object(forInfoDictionaryKey: "StickerStudioProductionAPIRoot") as? String)
        self.init(routes: release, bundleID: bundle.bundleIdentifier ?? "", defaults: .standard, receipt: StudioReceiptEvidence.local)
        #if DEBUG
        // An explicitly paired Debug host takes precedence; Release ignores launch-environment overrides.
        if let raw = ProcessInfo.processInfo.environment["EMJO_API_BASE_URL"] ?? bundle.object(forInfoDictionaryKey: "StickerStudioAPIRoot") as? String,
           let base = StudioReleaseRoutes.endpoint(raw, development: true) {
            route = StudioRoute(base: base, distribution: nil)
            offlineScope = route?.scope
        }
        #endif
    }

    init(routes: StudioReleaseRoutes?, bundleID: String, defaults: UserDefaults,
         receipt: @escaping () async throws -> StudioReceiptEvidence) {
        self.routes = routes
        self.bundleID = bundleID
        self.defaults = defaults
        self.receipt = receipt
        if let saved = defaults.string(forKey: offlineKey), let routes,
           StudioDistribution.allCases.contains(where: { routes.route(for: $0).scope == saved }) {
            offlineScope = saved
        }
    }

    func resolve() async throws {
        guard route == nil else { return }
        guard let routes, !bundleID.isEmpty else { throw StudioProblem("noEndpoint") }
        // A network/StoreKit failure leaves authorized offline files available. It never selects a network URL.
        let evidence: StudioReceiptEvidence
        do { evidence = try await receipt() }
        catch is CancellationError { throw CancellationError() }
        catch { throw StudioProblem("storeReceiptUnavailable") }
        guard route == nil else { return }
        guard case .verified(let bundle, let environment) = evidence,
              bundle == bundleID, let distribution = StudioDistribution(environment) else {
            defaults.removeObject(forKey: offlineKey)
            offlineScope = nil
            throw StudioProblem("storeEnvironmentMismatch")
        }
        let verified = routes.route(for: distribution)
        defaults.set(verified.scope, forKey: offlineKey)
        offlineScope = verified.scope
        route = verified
    }
}

final class StudioReleaseDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

// A release request is sent only after the same origin identifies itself to a cookie-free probe.
actor StudioReleaseGate {
    private let base: URL
    private let environment: StudioDistribution
    private let session: URLSession
    private var approved: StudioConfig?
    private var checking: Task<StudioConfig, Error>?
    private var revision = UUID()

    init(base: URL, environment: StudioDistribution, session: URLSession) {
        self.base = base
        self.environment = environment
        self.session = session
    }

    func invalidate() {
        revision = UUID()
        checking?.cancel()
        checking = nil
        approved = nil
    }

    func config(refresh: Bool) async throws -> StudioConfig {
        if let checking {
            let current = revision
            let result = try await checking.value
            guard current == revision else { throw CancellationError() }
            return result
        }
        if let approved, !refresh { return approved }
        approved = nil
        let current = revision
        let probe = Task { [base, environment, session] in
            let url = base.appendingPathComponent("mobile/config")
            var request = URLRequest(url: url)
            request.httpShouldHandleCookies = false
            request.setValue("ios", forHTTPHeaderField: "X-EMJO-Client")
            request.setValue(StudioAPI.language, forHTTPHeaderField: "Accept-Language")
            request.setValue(environment.rawValue, forHTTPHeaderField: "X-EMJO-Apple-Environment")
            let (bytes, response) = try await session.data(for: request)
            guard let response = response as? HTTPURLResponse, response.statusCode == 200, response.url == url else {
                throw StudioProblem("storeEnvironmentMismatch")
            }
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            guard let config = try? decoder.decode(StudioConfig.self, from: bytes),
                  config.available, config.appleEnvironment == environment.rawValue, config.usesStoreKit,
                  config.aiProvider != "demo", config.simulatedProducts?.isEmpty != false else {
                throw StudioProblem("storeEnvironmentMismatch")
            }
            return config
        }
        checking = probe
        defer { if current == revision { checking = nil } }
        let result = try await probe.value
        guard current == revision else { throw CancellationError() }
        approved = result
        return result
    }
}

// Store one host-only cookie per signed distribution and exact base. URLSession never reads the system jar in Release.
final class StudioReleaseCookie {
    private let base: URL
    // Keep the stored credential off every real host, including an older Debug build's automatic cookie jar.
    private let storageURL: URL
    private let storage: HTTPCookieStorage
    private let lock = NSLock()

    init(route: StudioRoute, storage: HTTPCookieStorage) {
        base = route.base
        storageURL = URL(string: "https://" + StudioAPI.hash(Data(route.scope.utf8)).prefix(48) + ".invalid")!
        self.storage = storage
    }

    private var cookie: HTTPCookie? {
        storage.cookies(for: storageURL)?.first { $0.name == "emjo_mobile_session" && $0.domain == storageURL.host }
    }

    func header() -> String? {
        lock.lock(); defer { lock.unlock() }
        return cookie.map { "emjo_mobile_session=" + $0.value }
    }

    func clear() {
        lock.lock(); defer { lock.unlock() }
        if let cookie { storage.deleteCookie(cookie) }
    }

    func receive(_ response: HTTPURLResponse, previous: String?) {
        lock.lock(); defer { lock.unlock() }
        let current = cookie
        guard previous == current.map({ "emjo_mobile_session=" + $0.value }), let fields = response.allHeaderFields as? [String: String],
              let incoming = HTTPCookie.cookies(withResponseHeaderFields: fields, for: base).first(where: {
                  $0.name == "emjo_mobile_session" && $0.domain.lowercased() == base.host?.lowercased() && $0.isSecure
              }) else { return }
        if let current { storage.deleteCookie(current) }
        guard !incoming.value.isEmpty, incoming.expiresDate.map({ $0 > Date() }) ?? true,
              let host = storageURL.host else { return }
        var props: [HTTPCookiePropertyKey: Any] = [.name: "emjo_mobile_session", .value: incoming.value, .domain: host, .path: "/", .secure: "TRUE"]
        if let expires = incoming.expiresDate { props[.expires] = expires }
        if let item = HTTPCookie(properties: props) { storage.setCookie(item) }
    }
}
