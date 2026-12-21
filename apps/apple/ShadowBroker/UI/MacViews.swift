import SwiftUI

/// Alerts in view as a strip of cards under the map (Mac).
struct AlertsStrip: View {
    let alerts: [Alert]
    let select: (Alert) -> Void
    let showAll: () -> Void

    private var sorted: [Alert] {
        let rank = ["critical": 0, "high": 1, "medium": 2, "low": 3]
        return alerts.sorted { (rank[$0.severity] ?? 4, $0.distanceKm) < (rank[$1.severity] ?? 4, $1.distanceKm) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Udalosti v oblasti").font(.system(size: 17, weight: .bold)).foregroundStyle(.white)
                Text("\(alerts.count)").font(.system(size: 14)).foregroundStyle(Theme.dim)
                Spacer()
                Button(action: showAll) {
                    HStack(spacing: 4) {
                        Text("Zobraziť všetky")
                        Image(systemName: "chevron.right")
                    }
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(Theme.cyan)
                }
                .buttonStyle(.plain)
            }
            if alerts.isEmpty {
                Text("V zábere mapy nie sú žiadne udalosti.").font(.system(size: 13)).foregroundStyle(Theme.dim)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(sorted.prefix(20)) { a in
                            Button { select(a) } label: { card(a) }.buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .padding(14)
        .background(.ultraThinMaterial)
        .background(Theme.background.opacity(0.6))
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.white.opacity(0.1), lineWidth: 1))
    }

    private func card(_ a: Alert) -> some View {
        let item = MapItem.alert(a)
        return HStack(spacing: 12) {
            Image(systemName: item.symbol).font(.system(size: 24, weight: .semibold)).foregroundStyle(item.color).frame(width: 30)
            VStack(alignment: .leading, spacing: 3) {
                Text(a.title).font(.system(size: 14, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                Text(a.description.hasPrefix("http") ? item.category : a.description)
                    .font(.system(size: 12)).foregroundStyle(Theme.dim).lineLimit(1)
            }
            .frame(width: 230, alignment: .leading)
            Rectangle().fill(Theme.border).frame(width: 1, height: 30)
            Text(a.distanceKm.kmText).font(.system(size: 12)).foregroundStyle(Theme.dim).frame(width: 52)
        }
        .padding(.horizontal, 12).padding(.vertical, 10)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Theme.border, lineWidth: 1))
    }
}

#if os(macOS)
/// The Mac window: sidebar with sections, layers and saved areas; the screen; the inspector.
struct MacRootView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var settings = LayerSettings.shared
    @State private var showInspector = true

    var body: some View {
        NavigationSplitView {
            MacSidebar()
                .navigationSplitViewColumnWidth(min: 220, ideal: 250, max: 320)
        } detail: {
            detail
                .safeAreaInset(edge: .bottom, spacing: 0) { statusBar }
                .inspector(isPresented: $showInspector) {
                    MacInspector()
                        .inspectorColumnWidth(min: 300, ideal: 340, max: 420)
                }
        }
        .toolbar {
            ToolbarItem(placement: .principal) {
                Button { model.send(.search) } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "magnifyingglass")
                        Text("Hľadať miesto alebo objekt")
                        Spacer()
                    }
                    .foregroundStyle(Theme.dim)
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .frame(width: 420)
                    .background(Theme.panel)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Theme.border, lineWidth: 1))
                }
                .buttonStyle(.plain)
            }
            ToolbarItemGroup(placement: .primaryAction) {
                Button { model.send(.refresh) } label: { Label("Obnoviť", systemImage: "arrow.clockwise") }
                Picker("Zobrazenie", selection: Binding(get: { model.tab == .overview ? AppTab.overview : AppTab.map },
                                                       set: { model.tab = $0 })) {
                    Image(systemName: "map").tag(AppTab.map)
                    Image(systemName: "list.bullet").tag(AppTab.overview)
                }
                .pickerStyle(.segmented)
                Button { showInspector.toggle() } label: { Label("Detail", systemImage: "sidebar.right") }
            }
        }
        .frame(minWidth: 1100, minHeight: 700)
    }

    @ViewBuilder private var detail: some View {
        switch model.tab {
        case .map: MapScreen(desktop: true)
        case .overview: OverviewScreen()
        case .route: RouteScreen()
        case .transit: TransitScreen()
        case .settings: SettingsSheet(inTab: true)
        case .dashboard: DashboardScreen()
        }
    }

    private var statusBar: some View {
        let n = settings.shownKinds.count
        return HStack {
            Text(model.updated.map { "Aktualizované " + $0.formatted(Date.RelativeFormatStyle(presentation: .named, locale: Locale(identifier: "sk_SK"))) }
                 ?? "Načítavam…")
            if let error = model.error { Text("· " + error).foregroundStyle(Theme.red) }
            Spacer()
            Text("\(n) \(NearbyCard.plural(n, "aktívna vrstva", "aktívne vrstvy", "aktívnych vrstiev"))")
        }
        .font(.system(size: 12))
        .foregroundStyle(Theme.dim)
        .padding(.horizontal, 16).padding(.vertical, 6)
        .background(Theme.background)
        .overlay(alignment: .top) { Rectangle().fill(Theme.border).frame(height: 1) }
    }
}

/// Sections, the layer switches by group and the saved areas.
struct MacSidebar: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var settings = LayerSettings.shared
    @ObservedObject private var saved = SavedPlaces.shared
    @State private var filter = ""
    @State private var open: Set<String> = []

    var body: some View {
        List(selection: Binding(get: { Optional(model.tab) }, set: { if let t = $0 { model.tab = t } })) {
            Section {
                Label("Mapa", systemImage: "map").tag(AppTab.map)
                Label("Prehľad", systemImage: "chart.bar").tag(AppTab.overview)
                Label("Trasa", systemImage: "point.topleft.down.to.point.bottomright.curvepath").tag(AppTab.route)
                Label("MHD", systemImage: "bus").tag(AppTab.transit)
                Label("Dashboard", systemImage: "globe").tag(AppTab.dashboard)
            }
            Section("Mapové vrstvy") {
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Theme.dim)
                    TextField("Filtrovať vrstvy", text: $filter).textFieldStyle(.plain)
                }
                .padding(.horizontal, 8).padding(.vertical, 5)
                .background(Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: 7))
                if filter.isEmpty {
                    ForEach(LayerSettings.groups) { group in
                        DisclosureGroup(isExpanded: Binding(get: { open.contains(group.id) },
                                                            set: { if $0 { open.insert(group.id) } else { open.remove(group.id) } })) {
                            ForEach(group.kinds, id: \.self) { id in
                                if let kind = LayerSettings.kind(id) { kindRow(kind) }
                            }
                        } label: {
                            Toggle(isOn: Binding(get: { settings.isOn(group) }, set: { _ in settings.toggle(group) })) {
                                Label {
                                    Text(group.title)
                                } icon: {
                                    Image(systemName: group.symbol).foregroundStyle(LayersPanel.groupColor(group.id))
                                }
                            }
                            .toggleStyle(.switch)
                            .controlSize(.small)
                        }
                    }
                } else {
                    ForEach(LayerSettings.allKinds.filter { $0.title.localizedCaseInsensitiveContains(filter) }) { kindRow($0) }
                }
            }
            Section("Uložené oblasti") {
                Button { model.send(.locate) } label: { Label("Moja poloha", systemImage: "location") }
                    .buttonStyle(.plain)
                ForEach(saved.all) { p in
                    Button { model.send(.focus(p.lat, p.lon)) } label: { Label(p.name, systemImage: "mappin.circle") }
                        .buttonStyle(.plain)
                }
            }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom) {
            Button { model.tab = .settings } label: {
                Label("Nastavenia", systemImage: "gearshape")
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 18).padding(.vertical, 10)
                    .foregroundStyle(model.tab == .settings ? Theme.cyan : .white)
            }
            .buttonStyle(.plain)
            .overlay(alignment: .top) { Rectangle().fill(Theme.border).frame(height: 1) }
        }
    }

    private func kindRow(_ kind: LayerSettings.Kind) -> some View {
        Toggle(isOn: settings.binding(kind.id)) {
            Label {
                Text(kind.title)
            } icon: {
                Image(systemName: kind.symbol).foregroundStyle(MapItem.kindColor(kind.id))
            }
        }
        .toggleStyle(.switch)
        .controlSize(.mini)
    }
}

/// Right column: the chosen pin's details, then the weather here.
struct MacInspector: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 0) {
            if let item = model.inspected {
                Text("DETAIL OBJEKTU")
                    .font(.system(size: 12, weight: .semibold)).tracking(0.8).foregroundStyle(Theme.dim)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 18).padding(.top, 14)
                DetailSheet(item: item) { model.inspected = nil }
                    .id(item.id)
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "hand.tap").font(.system(size: 30)).foregroundStyle(Theme.dim)
                    Text("Vyber bod na mape").font(.system(size: 15)).foregroundStyle(Theme.dim)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            if let w = model.weather {
                Divider().overlay(Theme.border)
                weather(w)
            }
        }
        .background(Theme.background)
    }

    private func weather(_ w: Weather) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Počasie · \(model.placeName ?? w.district ?? "tu")").font(.system(size: 17, weight: .bold)).foregroundStyle(.white)
            HStack(spacing: 14) {
                Image(systemName: WeatherSymbol.name(w.weatherCode, day: w.isDay ?? true))
                    .symbolRenderingMode(.multicolor).font(.system(size: 38))
                VStack(alignment: .leading, spacing: 0) {
                    Text(w.temp.map { "\(Int($0.rounded()))°" } ?? "–").font(.system(size: 30, weight: .bold)).foregroundStyle(.white)
                    Text(w.summary.prefix(1).uppercased() + w.summary.dropFirst()).font(.system(size: 14)).foregroundStyle(Theme.dim)
                }
            }
            ForEach(w.warnings, id: \.self) { warning in
                let color = WeatherCard.warnColor(warning.level)
                Label(warning.event ?? "Výstraha", systemImage: "exclamationmark.triangle.fill")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(color)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12).padding(.vertical, 9)
                    .background(color.opacity(0.13))
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(color.opacity(0.6), lineWidth: 1))
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
#endif
