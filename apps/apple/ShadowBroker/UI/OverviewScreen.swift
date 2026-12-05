import SwiftUI

/// Situation overview: counters, filters and the list of alerts and places around.
struct OverviewScreen: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var settings = LayerSettings.shared
    @State private var severity = "all"
    @State private var kind = "all"
    @State private var selected: MapItem?
    @State private var news: [NewsItem] = []
    @State private var brief: Brief?
    @State private var weather: Weather?
    @State private var reloadToken = 0
    @Environment(\.openURL) private var openURL

    private var alerts: [Alert] {
        (model.nearby?.alerts ?? []).filter { a in
            settings.shows(a.kind)
                && (severity == "all" || a.severity == severity || (severity == "critical" && a.severity == "high"))
                && (kind == "all" || a.kind == kind)
        }
    }

    private var places: [Place] { (model.nearby?.places ?? []).filter { settings.shows($0.kind) } }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    HStack(alignment: .firstTextBaseline) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("SITUAČNÝ PREHĽAD").font(Theme.mono(12, .semibold)).foregroundStyle(Theme.dim)
                            Text(Date().formatted(date: .abbreviated, time: .shortened)).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        }
                        Spacer()
                        LiveBadge(updated: model.updated, loading: model.loading)
                    }
                    stats
                    if let weather {
                        SectionHeader(title: "počasie")
                        WeatherCard(weather: weather)
                    }
                    if settings.shows("car") {
                        ForEach(model.cars) { car in
                            Button {
                                model.tab = .map
                                model.send(.focus(car.lat, car.lng))
                            } label: { CarCard(car: car, from: LocationProvider.shared.coordinate) }
                            .buttonStyle(.plain)
                        }
                    }
                    if settings.shows("family"), !model.family.isEmpty {
                        SectionHeader(title: "rodina", trailing: "\(model.family.count)")
                        ForEach(model.family) { m in
                            Button {
                                model.tab = .map
                                model.send(.focus(m.lat, m.lng))
                            } label: { FamilyRow(member: m, from: LocationProvider.shared.coordinate) }
                            .buttonStyle(.plain)
                        }
                        if !model.familyEvents.isEmpty {
                            VStack(alignment: .leading, spacing: 6) {
                                ForEach(model.familyEvents.prefix(6)) { e in
                                    HStack(spacing: 8) {
                                        Image(systemName: e.kind == "enter" ? "arrow.down.right.circle.fill" : "arrow.up.right.circle")
                                            .foregroundStyle(e.kind == "enter" ? Theme.green : Theme.amber)
                                        Text("\(e.name) \(e.kind == "enter" ? "→" : "←") \(e.zone)")
                                            .font(Theme.mono(11)).foregroundStyle(.white).lineLimit(1)
                                        Spacer()
                                        Text(Date(timeIntervalSince1970: e.tst).formatted(.relative(presentation: .named)))
                                            .font(Theme.mono(9)).foregroundStyle(Theme.dim)
                                    }
                                }
                            }
                            .panel()
                        }
                    }
                    if let brief { WorldCard(brief: brief) }
                    SavedPlacesSection(reloadToken: reloadToken)
                    SectionHeader(title: "filter")
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            Chip(title: "Všetko", selected: severity == "all") { severity = "all" }
                            Chip(title: "Kritické", selected: severity == "critical") { severity = "critical" }
                            Chip(title: "Stredné", selected: severity == "medium") { severity = "medium" }
                            Chip(title: "Info", selected: severity == "info") { severity = "info" }
                        }
                    }
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            Chip(title: "Všetky typy", selected: kind == "all") { kind = "all" }
                            Chip(title: "Doprava", selected: kind == "road") { kind = "road" }
                            Chip(title: "Radiácia", selected: kind == "radiation") { kind = "radiation" }
                            Chip(title: "Zemetrasenia", selected: kind == "earthquake") { kind = "earthquake" }
                        }
                    }
                    SectionHeader(title: "udalosti", trailing: "\(alerts.count) záznamov")
                    if alerts.isEmpty {
                        Text(model.error ?? "Žiadne upozornenia v okolí.").font(Theme.mono(12)).foregroundStyle(Theme.dim)
                    }
                    ForEach(alerts) { a in
                        Button { selected = .alert(a) } label: { AlertRow(alert: a) }.buttonStyle(.plain)
                    }
                    if settings.shows("radiation"), let stations = model.nearby?.radiationStations, !stations.isEmpty {
                        SectionHeader(title: "radiácia v okolí", trailing: "µSv/h")
                        ForEach(stations) { st in RadiationRow(station: st) }
                    }
                    if !news.isEmpty {
                        SectionHeader(title: "správy", trailing: "\(news.count)")
                        ForEach(news.prefix(12)) { item in
                            Button { if let url = URL(string: item.link) { openURL(url) } } label: { NewsRow(item: item) }
                                .buttonStyle(.plain)
                        }
                    }
                    SectionHeader(title: "miesta v okolí", trailing: "\(places.count)")
                    ForEach(places) { p in
                        Button { selected = .place(p) } label: { PlaceRow(place: p) }.buttonStyle(.plain)
                    }
                }
                .padding(16)
            }
            .background(Theme.background)
            .refreshable {
                await model.refresh()
                await loadNews()
                reloadToken += 1
            }
            .task { await loadNews() }
            .sheet(item: $selected) { item in
                DetailSheet(item: item).presentationDetents([.fraction(0.45), .large]).presentationBackground(Theme.background)
            }
        }
    }

    private func loadNews() async {
        await Session.shared.syncCookies()
        if let items = try? await APIClient.shared.news() { news = items }
        if let b = try? await APIClient.shared.brief() { brief = b }
        let c = LocationProvider.shared.coordinate
        if let w = try? await APIClient.shared.weather(lat: c.latitude, lon: c.longitude) { weather = w }
    }

    private var stats: some View {
        let by = model.nearby?.counts.bySeverity ?? [:]
        return HStack(spacing: 8) {
            StatTile(symbol: "exclamationmark.triangle.fill", value: (by["critical"] ?? 0) + (by["high"] ?? 0),
                     label: "Kritické", note: "vysoká priorita", color: Theme.red)
            StatTile(symbol: "dot.radiowaves.left.and.right", value: model.nearby?.counts.alerts ?? 0,
                     label: "Aktívne", note: "upozornenia", color: Theme.amber)
            StatTile(symbol: "mappin.and.ellipse", value: model.nearby?.counts.places ?? 0,
                     label: "Miesta", note: "v okolí", color: Theme.cyan)
        }
    }
}

struct StatTile: View {
    let symbol: String
    let value: Int
    let label: String
    let note: String
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Image(systemName: symbol).foregroundStyle(color).font(.system(size: 13))
            Text("\(value)").font(Theme.mono(26, .bold)).foregroundStyle(.white)
            Text(label.uppercased()).font(Theme.mono(10, .bold)).foregroundStyle(color)
            Text(note).font(Theme.mono(9)).foregroundStyle(Theme.dim)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel()
    }
}

struct AlertRow: View {
    let alert: Alert

    var body: some View {
        let item = MapItem.alert(alert)
        VStack(alignment: .leading, spacing: 5) {
            Text(item.category).font(Theme.mono(10, .semibold)).foregroundStyle(Theme.dim)
            Text(alert.title).font(Theme.mono(14, .bold)).foregroundStyle(.white).multilineTextAlignment(.leading)
            HStack(spacing: 8) {
                Text(alert.source.uppercased()).font(Theme.mono(9)).foregroundStyle(Theme.dim).lineLimit(1)
                Text(Theme.severityLabel(alert.severity)).font(Theme.mono(9, .bold)).foregroundStyle(Theme.severity(alert.severity))
                Spacer()
                Text(alert.distanceKm.kmText).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                Image(systemName: "chevron.right").font(.system(size: 10)).foregroundStyle(Theme.dim)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel(stroke: Theme.severity(alert.severity).opacity(alert.severity == "critical" ? 0.6 : 0.15))
    }
}

struct PlaceRow: View {
    let place: Place

    var body: some View {
        let item = MapItem.place(place)
        HStack(spacing: 12) {
            GlowPin(symbol: item.symbol, color: item.color).scaleEffect(0.85)
            VStack(alignment: .leading, spacing: 3) {
                Text(item.category).font(Theme.mono(9, .semibold)).foregroundStyle(Theme.dim)
                Text(place.name).font(Theme.mono(13, .bold)).foregroundStyle(.white).lineLimit(2)
                if !place.address.isEmpty { Text(place.address).font(Theme.mono(10)).foregroundStyle(Theme.dim).lineLimit(1) }
            }
            Spacer()
            Text(place.distanceKm.kmText).font(Theme.mono(11)).foregroundStyle(Theme.cyan)
        }
        .panel()
    }
}
