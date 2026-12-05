import Foundation
import WebKit

/// The server sits behind Cloudflare Access: the user signs in once in a web view,
/// and its cookies are copied to URLSession for the API calls.
@MainActor
final class Session: ObservableObject {
    static let shared = Session()

    @Published var showLogin = false
    private var lastLoginShown = Date.distantPast

    func syncCookies() async {
        guard let host = Config.server.host else { return }
        let cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
        for cookie in cookies {
            let domain = cookie.domain.hasPrefix(".") ? String(cookie.domain.dropFirst()) : cookie.domain
            if host == domain || host.hasSuffix("." + domain) {
                HTTPCookieStorage.shared.setCookie(cookie)
            }
        }
    }

    /// Forgets the server's and Cloudflare Access cookies; the next API call asks for a sign-in.
    func signOut() async {
        let store = WKWebsiteDataStore.default()
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        let records = await store.dataRecords(ofTypes: types)
        let ours = records.filter { r in
            r.displayName.contains("vytlacmi") || r.displayName.contains("cloudflareaccess")
        }
        await store.removeData(ofTypes: types, for: ours)
        for cookie in HTTPCookieStorage.shared.cookies ?? [] {
            HTTPCookieStorage.shared.deleteCookie(cookie)
        }
        lastLoginShown = .distantPast
    }

    /// Asks for a sign-in, but not again right after one (avoids a loop if the API still refuses).
    func requireLogin() {
        guard Date().timeIntervalSince(lastLoginShown) > 15 else { return }
        lastLoginShown = Date()
        showLogin = true
    }
}
