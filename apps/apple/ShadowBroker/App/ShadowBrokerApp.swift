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
        #endif
    }
}

struct RootView: View {
    @EnvironmentObject private var session: Session

    var body: some View {
        TabView {
            MapScreen().tabItem { Label("Mapa", systemImage: "map") }
            OverviewScreen().tabItem { Label("Prehľad", systemImage: "list.bullet.rectangle") }
            RouteScreen().tabItem { Label("Trasa", systemImage: "car") }
            DashboardScreen().tabItem { Label("Dashboard", systemImage: "globe") }
        }
        .task { await session.syncCookies() }
        .sheet(isPresented: $session.showLogin) { LoginView() }
    }
}
