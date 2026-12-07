import StoreKit
import XCTest
@testable import MyPetStickers

private final class RoutingFixture: URLProtocol {
    private static let lock = NSLock()
    private static var requests: [URLRequest] = []
    private static var environment = "Sandbox"
    private static var commerce = "storekit"
    private static var meMismatch = false

    static func reset(_ environment: String = "Sandbox", commerce: String = "storekit", meMismatch: Bool = false) {
        lock.lock(); defer { lock.unlock() }
        requests = []
        self.environment = environment
        self.commerce = commerce
        self.meMismatch = meMismatch
    }

    static var observed: [URLRequest] {
        lock.lock(); defer { lock.unlock() }
        return requests
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.lock.lock()
        Self.requests.append(request)
        let url = request.url!
        let environment = Self.environment
        let commerce = Self.commerce
        let mismatch = Self.meMismatch
        Self.lock.unlock()
        var status = 200
        var headers = ["Content-Type": "application/json"]
        let data: [String: Any]
        switch url.path {
        case "/studio/mobile/config":
            data = ["api_version": 1, "ai_provider": "openai", "subject_types": ["pet"], "consent_version": "v1",
                    "paid_generation_enabled": true, "asset_variant": "imessage408", "apple_environment": environment,
                    "commerce_mode": commerce, "simulated_products": [], "storekit_product_ids": ["uk.wisteriasoftware.emjo.pack.1"]]
            headers["Set-Cookie"] = "emjo_mobile_session=probe-cookie; Path=/; Secure; Max-Age=86400"
        case "/studio/auth/verify", "/studio/me":
            if mismatch {
                status = 409; data = ["code": "apple_environment_mismatch", "error": "Mismatch"]
            } else {
                data = ["email": "routing@example.invalid", "trial_available": true, "pack_balance": 0,
                        "pack_total": 0, "pack_used": 0, "pack_pending": 0, "demo": false]
                if url.path.hasSuffix("/verify") {
                    headers["Set-Cookie"] = "emjo_mobile_session=verified-cookie; Path=/; Secure; HttpOnly; Max-Age=86400"
                }
            }
        case "/studio/auth/code", "/studio/auth/logout": data = [:]
        default: status = 404; data = [:]
        }
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: try! JSONSerialization.data(withJSONObject: data))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

final class StudioRoutingTests: XCTestCase {
    private var routes: StudioReleaseRoutes {
        StudioReleaseRoutes(sandbox: "https://sandbox.example/studio", production: "https://production.example/studio")!
    }

    func testOnlySeparateConfiguredHTTPSHostsCanBeUsed() {
        for invalid in ["http://sandbox.example/studio", "https://localhost/a", "https://127.0.0.1/a",
                        "https://api.wisteriasoftware.uk/alternative", "https://wisteriasoftware.uk./sticker/api",
                        "https://www.wisteriasoftware.uk", "https://pet.wisteriasoftware.uk/sticker",
                        "https://user@sandbox.example/studio", "https://sandbox.example/studio?x=1", "",
                        "https://PRODUCTION.example.:444/sandbox"] {
            XCTAssertNil(StudioReleaseRoutes(sandbox: invalid, production: routes.production.absoluteString), invalid)
        }
        XCTAssertNil(StudioReleaseRoutes(sandbox: nil, production: routes.production.absoluteString))
        XCTAssertEqual(StudioReleaseRoutes.endpoint("http://127.0.0.1:4192/sticker/api/", development: true)?.absoluteString,
                       "http://127.0.0.1:4192/sticker/api/")
    }

    @MainActor
    func testOnlyVerifiedMatchingBundleRoutesAndOfflineHistoryCannotAuthorizeNetworking() async throws {
        let name = "studio-routing-tests-" + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let bundle = "uk.wisteriasoftware.fixture"
        func resolver(_ receipt: @escaping () async throws -> StudioReceiptEvidence) -> StudioRouting {
            StudioRouting(routes: routes, bundleID: bundle, defaults: defaults, receipt: receipt)
        }
        let sandbox = resolver { .verified(bundle: bundle, environment: .sandbox) }
        try await sandbox.resolve()
        XCTAssertEqual(sandbox.route, routes.route(for: .sandbox))
        let offline = resolver { throw URLError(.notConnectedToInternet) }
        XCTAssertEqual(offline.offlineScope, sandbox.route?.scope)
        do { try await offline.resolve(); XCTFail("Offline lookup cannot authorize a server") } catch {}
        XCTAssertNil(offline.route)
        XCTAssertEqual(offline.offlineScope, sandbox.route?.scope)
        let live = resolver { .verified(bundle: bundle, environment: .production) }
        try await live.resolve()
        XCTAssertEqual(live.route, routes.route(for: .production))
        XCTAssertNotEqual(live.route?.scope, sandbox.route?.scope)
        for evidence in [StudioReceiptEvidence.unverified, .verified(bundle: "wrong.bundle", environment: .production),
                         .verified(bundle: bundle, environment: .xcode)] {
            let invalid = resolver { evidence }
            do { try await invalid.resolve(); XCTFail("Unverified or unsupported app receipt") } catch {}
            XCTAssertNil(invalid.route)
            XCTAssertNil(invalid.offlineScope)
        }
    }

    private func client(_ distribution: StudioDistribution, jar: HTTPCookieStorage) -> StudioAPI {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [RoutingFixture.self]
        return StudioAPI(route: routes.route(for: distribution), configuration: config, cookieStorage: jar)
    }

    func testDebugFixtureKeepsItsDirectTransportAndAppLanguage() async throws {
        let local = try XCTUnwrap(StudioReleaseRoutes.endpoint("http://127.0.0.1:4192/studio", development: true))
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [RoutingFixture.self]
        let api = StudioAPI(route: StudioRoute(base: local, distribution: nil), configuration: config)
        RoutingFixture.reset()
        _ = try await api.requestCode(email: "fixture@example.invalid")
        XCTAssertEqual(RoutingFixture.observed.map { $0.url?.absoluteString }, ["http://127.0.0.1:4192/studio/auth/code"])
        XCTAssertNil(RoutingFixture.observed.first?.value(forHTTPHeaderField: "X-EMJO-Apple-Environment"))
        XCTAssertEqual(RoutingFixture.observed.first?.value(forHTTPHeaderField: "Accept-Language"), StudioAPI.language)
    }

    func testNoCredentialsOrPayloadBeforeMatchingPreflightAndSafeRetry() async throws {
        let jar = try XCTUnwrap(URLSessionConfiguration.ephemeral.httpCookieStorage)
        let api = client(.sandbox, jar: jar)
        for (environment, commerce) in [("Production", "storekit"), ("Sandbox", "simulation"), ("", "storekit")] {
            RoutingFixture.reset(environment, commerce: commerce)
            do { _ = try await api.requestCode(email: "fixture@example.invalid"); XCTFail("Wrong service accepted email") } catch {}
            let requests = RoutingFixture.observed
            XCTAssertEqual(requests.map { $0.url?.path }, ["/studio/mobile/config"])
            XCTAssertEqual(requests.first?.httpMethod, "GET")
            XCTAssertNil(requests.first?.httpBody)
            XCTAssertNil(requests.first?.value(forHTTPHeaderField: "Cookie"))
            XCTAssertEqual(requests.first?.value(forHTTPHeaderField: "X-EMJO-Apple-Environment"), "Sandbox")
        }
        RoutingFixture.reset()
        _ = try await api.verify(email: "fixture@example.invalid", code: "000000")
        let requests = RoutingFixture.observed
        XCTAssertEqual(requests.map { $0.url?.path }, ["/studio/mobile/config", "/studio/auth/verify"])
        XCTAssertNil(requests.last?.value(forHTTPHeaderField: "Cookie"), "Ignore Set-Cookie from anonymous probe")
        XCTAssertTrue(requests.allSatisfy { $0.value(forHTTPHeaderField: "Accept-Language") == StudioAPI.language })
        XCTAssertTrue(["en", "zh-Hans", "zh-Hant"].contains(StudioAPI.language))
        XCTAssertFalse(jar.cookies(for: routes.sandbox)?.contains(where: { $0.value == "verified-cookie" }) ?? false)
        RoutingFixture.reset()
        let relaunched = client(.sandbox, jar: jar)
        _ = try await relaunched.account()
        XCTAssertEqual(RoutingFixture.observed.count, 2)
        XCTAssertNil(RoutingFixture.observed.first?.value(forHTTPHeaderField: "Cookie"))
        XCTAssertEqual(RoutingFixture.observed.last?.value(forHTTPHeaderField: "Cookie"), "emjo_mobile_session=verified-cookie")
        RoutingFixture.reset("Production")
        _ = try await client(.production, jar: jar).account()
        XCTAssertNil(RoutingFixture.observed.last?.value(forHTTPHeaderField: "Cookie"))
        XCTAssertTrue(RoutingFixture.observed.allSatisfy { $0.url?.host == "production.example" })
        RoutingFixture.reset(meMismatch: true)
        do { _ = try await relaunched.account(); XCTFail() } catch {}
        RoutingFixture.reset("Production")
        do { _ = try await relaunched.requestCode(email: "fixture@example.invalid"); XCTFail() } catch {}
        XCTAssertEqual(RoutingFixture.observed.map { $0.url?.path }, ["/studio/mobile/config"])
        relaunched.clearMobileSession()
        RoutingFixture.reset()
        _ = try await client(.sandbox, jar: jar).account()
        XCTAssertNil(RoutingFixture.observed.last?.value(forHTTPHeaderField: "Cookie"))
    }
}
