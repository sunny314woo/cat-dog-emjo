import Foundation
#if DEBUG
import Security
#endif

final class StudioDevelopment: NSObject, URLSessionTaskDelegate {
    static func sessionConfiguration() -> URLSessionConfiguration {
        let configuration = URLSessionConfiguration.default
        #if DEBUG
        if let pair = setting("StickerStudioPair"), endpoint != nil {
            configuration.httpAdditionalHeaders = ["X-Sticker-Test-Pair": pair]
        }
        #endif
        return configuration
    }

    static func sessionDelegate() -> URLSessionDelegate? { StudioDevelopment() }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        guard let initial = task.originalRequest?.url, let target = request.url,
              initial.scheme == target.scheme, initial.host == target.host, initial.port == target.port
        else { completionHandler(nil); return }
        completionHandler(request)
    }

    #if DEBUG
    private static func setting(_ name: String) -> String? {
        guard let value = Bundle.main.object(forInfoDictionaryKey: name) as? String, !value.isEmpty else { return nil }
        return value
    }

    private static var endpoint: URL? {
        guard let root = setting("StickerStudioAPIRoot"), let url = URL(string: root),
              url.scheme == "https", let host = url.host,
              host == "localhost" || host.hasSuffix(".local") || isPrivateIPv4(host),
              ProcessInfo.processInfo.environment["EMJO_API_BASE_URL"].map({ $0 == root }) ?? true
        else { return nil }
        return url
    }

    private static func isPrivateIPv4(_ host: String) -> Bool {
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count == 4 else { return false }
        let parts = labels.compactMap { UInt8($0) }
        guard parts.count == 4 else { return false }
        return parts[0] == 10 || parts[0] == 127 || (parts[0] == 192 && parts[1] == 168)
            || (parts[0] == 172 && (16...31).contains(parts[1]))
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, let endpoint = Self.endpoint,
              space.host == endpoint.host, space.port == (endpoint.port ?? 443),
              let pin = Self.setting("StickerStudioCertificate") else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        guard let trust = space.serverTrust,
              let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate], let leaf = chain.first,
              StickerLibrary.digest(SecCertificateCopyData(leaf) as Data) == pin,
              SecTrustSetAnchorCertificates(trust, [leaf] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil) else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    #endif
}
