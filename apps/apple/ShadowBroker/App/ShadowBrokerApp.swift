import SwiftUI

@main
struct ShadowBrokerApp: App {
    @StateObject private var model = AppModel()
    @StateObject private var session = Session.shared

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .environmentObject(session)
                .preferredColorScheme(.dark)
                .tint(Theme.cyan)
        }
        #if os(macOS)
        .defaultSize(width: 1200, height: 800)
        #else
        .backgroundTask(.appRefresh(Notifier.refreshTaskID)) {
            await Notifier.backgroundCheck()
        }
        #endif
    }
}

struct RootView: View {
    @EnvironmentObject private var session: Session
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    #endif

    /// The web dashboard is laid out for wide screens; on an iPhone it is left out.
    private var showsDashboard: Bool {
        #if os(iOS)
        return sizeClass == .regular
        #else
        return true
        #endif
    }

    var body: some View {
        TabView {
            MapScreen().tabItem { Label("Mapa", systemImage: "map") }
            OverviewScreen().tabItem { Label("Prehľad", systemImage: "list.bullet.rectangle") }
            RouteScreen().tabItem { Label("Trasa", systemImage: "car") }
            TransitScreen().tabItem { Label("MHD", systemImage: "bus") }
            if showsDashboard {
                DashboardScreen().tabItem { Label("Dashboard", systemImage: "globe") }
            }
        }
        .task { await session.syncCookies() }
        .sheet(isPresented: $session.showLogin) { LoginView() }
    }
}
