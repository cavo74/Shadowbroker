import SwiftUI

@main
struct ShadowBrokerApp: App {
    #if os(iOS)
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    #endif
    @StateObject private var model = AppModel()
    @StateObject private var session = Session.shared

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .environmentObject(session)
                .preferredColorScheme(.dark)
                .tint(Theme.cyan)
                .environment(\.locale, Locale(identifier: "sk_SK"))
        }
        .commands { AppCommands(model: model) }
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
    @EnvironmentObject private var model: AppModel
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
        content
        .task {
            await session.syncCookies()
            Notifier.scheduleBackgroundRefresh()
        }
        .sheet(isPresented: $session.showLogin) { LoginView() }
        .onOpenURL { open($0) }
    }

    @ViewBuilder private var content: some View {
        #if os(macOS)
        MacRootView()
        #else
        TabView(selection: $model.tab) {
            MapScreen().tabItem { Label("Mapa", systemImage: "map") }.tag(AppTab.map)
            OverviewScreen().tabItem { Label("Prehľad", systemImage: "chart.bar") }.tag(AppTab.overview)
            RouteScreen().tabItem { Label("Trasa", systemImage: "car") }.tag(AppTab.route)
            TransitScreen().tabItem { Label("MHD", systemImage: "bus") }.tag(AppTab.transit)
            SettingsSheet(inTab: true).tabItem { Label("Nastavenia", systemImage: "gearshape") }.tag(AppTab.settings)
            if showsDashboard {
                DashboardScreen().tabItem { Label("Dashboard", systemImage: "globe") }.tag(AppTab.dashboard)
            }
        }
        #endif
    }

    /// Links from the widgets: shadowbroker://map?lat=…&lon=… or shadowbroker://overview.
    private func open(_ url: URL) {
        guard url.scheme == "shadowbroker" else { return }
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        func value(_ name: String) -> Double? { items.first { $0.name == name }?.value.flatMap(Double.init) }
        switch url.host {
        case "map":
            model.tab = .map
            if let lat = value("lat"), let lon = value("lon") { model.send(.focus(lat, lon)) }
        case "overview": model.tab = .overview
        default: break
        }
    }
}
