import SwiftUI

/// Trip check: routes with live traffic, incidents and Slovak road reports, then Waze or Google Maps.
struct RouteScreen: View {
    @State private var destination = ""
    @State private var origin = ""
    @State private var result: TripCheck?
    @State private var error: String?
    @State private var loading = false
    @State private var recent = RecentDestinations.all
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "kontrola trasy")
                    VStack(spacing: 8) {
                        input("Odkiaľ (prázdne = moja poloha)", text: $origin, symbol: "location")
                        input("Kam", text: $destination, symbol: "flag.checkered")
                    }
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            ForEach(recent, id: \.self) { d in
                                Chip(title: d, selected: d == destination) { destination = d; Task { await run() } }
                            }
                        }
                    }
                    Button { Task { await run() } } label: {
                        HStack {
                            if loading { ProgressView().controlSize(.small) }
                            Text(loading ? "KONTROLUJEM…" : "SKONTROLOVAŤ TRASU").font(Theme.mono(13, .bold))
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .foregroundStyle(.black)
                        .background(Theme.cyan)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                    .buttonStyle(.plain)
                    .disabled(destination.trimmingCharacters(in: .whitespaces).isEmpty || loading)

                    if let error { Text(error).font(Theme.mono(12)).foregroundStyle(Theme.red) }
                    if let result {
                        SectionHeader(title: "trasy", trailing: result.checkedAt)
                        ForEach(result.routes) { route in RouteCard(route: route, open: open) }
                        ForEach(result.warnings, id: \.self) { w in
                            Text(w).font(Theme.mono(10)).foregroundStyle(Theme.amber)
                        }
                    }
                }
                .padding(16)
            }
            .background(Theme.background)
        }
    }

    private func input(_ placeholder: String, text: Binding<String>, symbol: String) -> some View {
        HStack {
            Image(systemName: symbol).foregroundStyle(Theme.dim)
            TextField(placeholder, text: text)
                .font(Theme.mono(14))
                .textFieldStyle(.plain)
                .onSubmit { Task { await run() } }
        }
        .panel()
    }

    private func open(_ link: String?) {
        if let link, let url = URL(string: link) { openURL(url) }
    }

    private func run() async {
        let dest = destination.trimmingCharacters(in: .whitespaces)
        guard !dest.isEmpty else { return }
        loading = true
        defer { loading = false }
        do {
            result = try await Trips.check(to: dest, from: origin.trimmingCharacters(in: .whitespaces))
            error = nil
            recent = RecentDestinations.all
        } catch APIError.notSignedIn {
            error = APIError.notSignedIn.errorDescription
            Session.shared.requireLogin()
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct RouteCard: View {
    let route: TripCheck.Route
    let open: (String?) -> Void

    private var title: String { route.index == 0 ? "NAJRÝCHLEJŠIA" : "ALTERNATÍVA \(route.index)" }

    var body: some View {
        let critical = route.slovakRoadReports.filter { $0.severity == "critical" }.count
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(title).font(Theme.mono(11, .bold)).foregroundStyle(route.index == 0 ? Theme.cyan : Theme.dim)
                Spacer()
                if route.extraVsFastestMin > 0 { Text("+\(route.extraVsFastestMin) min").font(Theme.mono(11)).foregroundStyle(Theme.dim) }
            }
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text("\(route.durationMin) min").font(Theme.mono(24, .bold)).foregroundStyle(.white)
                Text(String(format: "%.0f km", route.distanceKm)).font(Theme.mono(13)).foregroundStyle(Theme.dim)
                Spacer()
                if let arrival = route.arrival { Text("príchod \(arrival)").font(Theme.mono(11)).foregroundStyle(Theme.dim) }
            }
            if !route.via.isEmpty {
                Text("cez " + route.via.joined(separator: " · ")).font(Theme.mono(11)).foregroundStyle(.white.opacity(0.8))
            }
            HStack(spacing: 8) {
                Field(label: "Zdržanie", value: "\(route.trafficDelayMin) min", color: route.trafficDelayMin >= 10 ? Theme.amber : Theme.green)
                Field(label: "Nehody", value: "\(route.incidents.count)", color: route.incidents.isEmpty ? Theme.green : Theme.amber)
                Field(label: "Uzávierky SK", value: "\(critical)", color: critical == 0 ? Theme.green : Theme.red)
            }
            ForEach(Array(route.incidents.prefix(5).enumerated()), id: \.offset) { _, i in
                Text("• " + [i.road, i.description, i.delayMin.map { "+\($0) min" }].compactMap { $0 }.joined(separator: " — "))
                    .font(Theme.mono(11)).foregroundStyle(Theme.amber)
            }
            ForEach(Array(route.slovakRoadReports.prefix(5).enumerated()), id: \.offset) { _, r in
                Text("• " + (r.title ?? r.type ?? "")).font(Theme.mono(11))
                    .foregroundStyle(r.severity == "critical" ? Theme.red : Theme.dim)
            }
            HStack(spacing: 10) {
                ActionButton(title: "Waze", symbol: "car.fill") { open(route.links.waze) }
                ActionButton(title: "Google Mapy", symbol: "map") { open(route.links.googleMaps) }
            }
        }
        .panel(stroke: route.index == 0 ? Theme.cyan.opacity(0.5) : Theme.border)
    }
}
