import SwiftUI

/// Situation overview: counters, filters and the list of alerts and places around.
struct OverviewScreen: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var settings = LayerSettings.shared
    @State private var severity = "all"
    @State private var kind = "all"
    @State private var selected: MapItem?
    @State private var selectedCar: Car?
    @State private var news: [NewsItem] = []
    @State private var brief: Brief?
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
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Prehľad").font(.system(size: 34, weight: .bold)).foregroundStyle(.white)
                            Label {
                                Text("\(model.placeName ?? "Moja poloha") a okolie · \(Int(settings.radiusKm)) km")
                                    .foregroundStyle(Theme.dim)
                            } icon: {
                                Image(systemName: "mappin.circle").foregroundStyle(Theme.cyan)
                            }
                            .font(.system(size: 17))
                        }
                        Spacer()
                        LiveBadge(updated: model.updated, loading: model.loading).padding(.top, 8)
                    }
                    stats
                    if let weather = model.weather {
                        SectionHeader(title: "Počasie", subtitle: model.placeName ?? weather.district)
                        WeatherCard(weather: weather)
                    }
                    if settings.shows("car"), !model.cars.isEmpty {
                        SectionHeader(title: "Moje auto")
                        ForEach(model.cars) { car in
                            Button { selectedCar = car } label: { CarCard(car: car, from: LocationProvider.shared.coordinate) }
                            .buttonStyle(.plain)
                        }
                    }
                    if settings.shows("family"), !model.family.isEmpty {
                        SectionHeader(title: "Rodina", trailing: "\(model.family.count)")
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
                                        Text(Date(timeIntervalSince1970: e.tst).formatted(Date.RelativeFormatStyle(presentation: .named, locale: Locale(identifier: "sk_SK"))))
                                            .font(Theme.mono(9)).foregroundStyle(Theme.dim)
                                    }
                                }
                            }
                            .panel()
                        }
                    }
                    if let brief { WorldCard(brief: brief) }
                    SavedPlacesSection(reloadToken: reloadToken)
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
                    SectionHeader(title: "Najnovšie udalosti", trailing: "\(alerts.count)")
                    if alerts.isEmpty {
                        Text(model.error ?? "Žiadne upozornenia v okolí.").font(Theme.mono(12)).foregroundStyle(Theme.dim)
                    }
                    ForEach(alerts) { a in
                        Button { selected = .alert(a) } label: { AlertRow(alert: a) }.buttonStyle(.plain)
                    }
                    if settings.shows("radiation"), let stations = model.nearby?.radiationStations, !stations.isEmpty {
                        SectionHeader(title: "Radiácia v okolí", trailing: "µSv/h")
                        ForEach(stations) { st in RadiationRow(station: st) }
                    }
                    if !news.isEmpty {
                        SectionHeader(title: "Správy", trailing: "\(news.count)")
                        ForEach(news.prefix(12)) { item in
                            Button { if let url = URL(string: item.link) { openURL(url) } } label: { NewsRow(item: item) }
                                .buttonStyle(.plain)
                        }
                    }
                    SectionHeader(title: "Miesta v okolí", trailing: "\(places.count)")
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
            .sheet(item: $selectedCar) { car in
                CarSheet(car: car).presentationDetents([.large]).presentationBackground(Theme.background)
                    #if os(macOS)
                    .frame(minWidth: 460, minHeight: 640)
                    #endif
            }
        }
    }

    private func loadNews() async {
        await Session.shared.syncCookies()
        if let items = try? await APIClient.shared.news() { news = items }
        if let b = try? await APIClient.shared.brief() { brief = b }
    }

    private var stats: some View {
        let by = model.nearby?.counts.bySeverity ?? [:]
        return HStack(spacing: 8) {
            StatTile(symbol: "exclamationmark.octagon", value: (by["critical"] ?? 0) + (by["high"] ?? 0),
                     label: "Vážne", note: "vysoká priorita", color: Theme.red)
            StatTile(symbol: "exclamationmark.triangle", value: model.nearby?.counts.alerts ?? 0,
                     label: "Udalosti", note: "v okruhu", color: Theme.amber)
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
        VStack(spacing: 8) {
            HStack(spacing: 7) {
                Image(systemName: symbol).foregroundStyle(color).font(.system(size: 18, weight: .semibold))
                Text(label).font(.system(size: 16, weight: .medium)).foregroundStyle(.white).lineLimit(1)
            }
            Text("\(value)").font(.system(size: 36, weight: .bold)).foregroundStyle(.white)
                .minimumScaleFactor(0.6).lineLimit(1)
            Capsule().fill(color).frame(height: 3)
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 12).padding(.top, 14).padding(.bottom, 10)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Theme.border, lineWidth: 1))
        .accessibilityElement(children: .combine)
        .accessibilityHint(note)
    }
}

/// "pred 14 min" from an ISO time, or nil.
func relativeTime(_ iso: String?) -> String? {
    guard let iso else { return nil }
    let f = ISO8601DateFormatter()
    let date = f.date(from: iso) ?? { f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]; return f.date(from: iso) }()
    return date.map { $0.formatted(Date.RelativeFormatStyle(presentation: .named, locale: Locale(identifier: "sk_SK"))) }
}

/// A list row: coloured symbol tile, category, title, a dim line and a chevron.
struct ListRow: View {
    let symbol: String
    let color: Color
    let category: String
    let title: String
    let meta: String
    var trailing: String?

    var body: some View {
        HStack(spacing: 14) {
            IconTile(symbol: symbol, color: color)
            VStack(alignment: .leading, spacing: 3) {
                Text(category).font(.system(size: 13, weight: .semibold)).foregroundStyle(color)
                Text(title).font(.system(size: 16, weight: .semibold)).foregroundStyle(.white)
                    .multilineTextAlignment(.leading).lineLimit(3)
                if !meta.isEmpty { Text(meta).font(.system(size: 13)).foregroundStyle(Theme.dim).lineLimit(1) }
            }
            Spacer(minLength: 4)
            if let trailing { Text(trailing).font(.system(size: 13, weight: .medium)).foregroundStyle(Theme.dim) }
            Image(systemName: "chevron.right").font(.system(size: 14, weight: .semibold)).foregroundStyle(Theme.dim)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel()
    }
}

struct AlertRow: View {
    let alert: Alert

    var body: some View {
        let item = MapItem.alert(alert)
        let color = alert.kind == "news" ? item.color : Theme.severity(alert.severity)
        ListRow(symbol: item.symbol, color: color, category: item.category, title: alert.title,
                meta: [relativeTime(alert.time), alert.source.isEmpty ? nil : alert.source].compactMap { $0 }.joined(separator: " · "),
                trailing: alert.distanceKm.kmText)
    }
}

struct PlaceRow: View {
    let place: Place

    var body: some View {
        let item = MapItem.place(place)
        ListRow(symbol: item.symbol, color: item.color, category: item.category, title: place.name,
                meta: place.address, trailing: place.distanceKm.kmText)
    }
}
