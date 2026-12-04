import SwiftUI
import WebKit

/// The server's own pages (sign-in and the full dashboard) in a web view that shares cookies with the app.
struct WebView {
    let url: URL
    var onFinish: ((URL?) -> Void)?

    func makeCoordinator() -> Coordinator { Coordinator(onFinish: onFinish) }

    final class Coordinator: NSObject, WKNavigationDelegate {
        let onFinish: ((URL?) -> Void)?
        init(onFinish: ((URL?) -> Void)?) { self.onFinish = onFinish }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            onFinish?(webView.url)
        }
    }

    fileprivate func makeWebView(_ coordinator: Coordinator) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = coordinator
        view.allowsBackForwardNavigationGestures = true
        view.load(URLRequest(url: url))
        return view
    }
}

#if os(iOS)
extension WebView: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView { makeWebView(context.coordinator) }
    func updateUIView(_ uiView: WKWebView, context: Context) {}
}
#else
extension WebView: NSViewRepresentable {
    func makeNSView(context: Context) -> WKWebView { makeWebView(context.coordinator) }
    func updateNSView(_ nsView: WKWebView, context: Context) {}
}
#endif

struct LoginView: View {
    @EnvironmentObject private var session: Session
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationStack {
            WebView(url: Config.server) { url in
                // Back on the server after Cloudflare Access: the cookie is set.
                guard url?.host == Config.server.host else { return }
                Task {
                    await session.syncCookies()
                    session.showLogin = false
                    await model.refresh()
                }
            }
            .navigationTitle("Prihlásenie")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Zavrieť") { session.showLogin = false }
                }
            }
        }
        #if os(macOS)
        .frame(minWidth: 480, minHeight: 640)
        #endif
    }
}

struct DashboardScreen: View {
    var body: some View {
        WebView(url: Config.server)
            .ignoresSafeArea(edges: .bottom)
    }
}
