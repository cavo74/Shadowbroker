import CoreLocation
import SwiftUI

/// Stops around the current position and their next departures (Slovak timetables on the server).
struct TransitScreen: View {
    @ObservedObject private var location = LocationProvider.shared
    @ObservedObject private var favorites = FavoriteStops.shared
    @State private var stops: [Stop] = []
    @State private var open: Stop?
    @State private var departures: [String: DeparturesResponse] = [:]
    @State private var error: String?
    @State private var loading = false

    private var inSlovakia: Bool {
        let c = location.coordinate
        return (47.0...50.5).contains(c.latitude) && (16.0...23.5).contains(c.longitude)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if !favorites.all.isEmpty {
                        SectionHeader(title: "obľúbené", trailing: "\(favorites.all.count)")
                        ForEach(favorites.all) { stop in
                            StopCard(stop: stop, distance: distance(stop), expanded: open == stop,
                                     departures: departures[stop.id]) { toggle(stop) }
                        }
                    }
                    HStack {
                        SectionHeader(title: "zastávky v okolí", trailing: "\(stops.count)")
                        if loading { ProgressView().controlSize(.small) }
                    }
                    if !inSlovakia {
                        Text("Odchody MHD a autobusov sú zatiaľ len pre Slovensko.")
                            .font(Theme.mono(12)).foregroundStyle(Theme.dim)
                    }
                    if let error { Text(error).font(Theme.mono(12)).foregroundStyle(Theme.red) }
                    ForEach(stops.filter { !favorites.contains($0) }) { stop in
                        StopCard(stop: stop, distance: distance(stop), expanded: open == stop,
                                 departures: departures[stop.id]) {
                            toggle(stop)
                        }
                    }
                }
                .padding(16)
            }
            .background(Theme.background)
            .refreshable { await loadStops() }
            .task { await loadStops() }
        }
    }

    private func distance(_ stop: Stop) -> Double {
        CLLocation(latitude: stop.lat, longitude: stop.lng)
            .distance(from: CLLocation(latitude: location.coordinate.latitude, longitude: location.coordinate.longitude)) / 1000
    }

    private func loadStops() async {
        if open == nil, let first = favorites.all.first { toggle(first) }
        guard inSlovakia else { stops = []; return }
        loading = true
        defer { loading = false }
        await Session.shared.syncCookies()
        do {
            let c = location.coordinate
            stops = Array(try await APIClient.shared.stops(lat: c.latitude, lon: c.longitude)
                .sorted { distance($0) < distance($1) }
                .prefix(12))
            error = nil
            if open == nil, let first = stops.first { toggle(first) }
        } catch APIError.notSignedIn {
            Session.shared.requireLogin()
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func toggle(_ stop: Stop) {
        if open == stop { open = nil; return }
        open = stop
        Task {
            do {
                departures[stop.id] = try await APIClient.shared.departures(at: stop)
            } catch {
                self.error = error.localizedDescription
            }
        }
    }
}

struct StopCard: View {
    @ObservedObject private var favorites = FavoriteStops.shared
    let stop: Stop
    let distance: Double
    let expanded: Bool
    let departures: DeparturesResponse?
    let tap: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Button(action: tap) {
                HStack {
                    Image(systemName: "bus.fill").foregroundStyle(Theme.cyan)
                    Text(stop.name).font(Theme.mono(14, .bold)).foregroundStyle(.white)
                    Spacer()
                    Text(distance.kmText).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    Button { favorites.toggle(stop) } label: {
                        Image(systemName: favorites.contains(stop) ? "star.fill" : "star")
                            .font(.system(size: 13)).foregroundStyle(favorites.contains(stop) ? Theme.amber : Theme.dim)
                    }
                    .buttonStyle(.plain)
                    Image(systemName: expanded ? "chevron.up" : "chevron.down").font(.system(size: 11)).foregroundStyle(Theme.dim)
                }
            }
            .buttonStyle(.plain)
            if expanded {
                if let departures {
                    if departures.departures.isEmpty {
                        Text(departures.loading ? "Cestovné poriadky sa načítavajú…" : "V najbližších 90 minútach nič nejde.")
                            .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    }
                    ForEach(departures.departures) { d in DepartureRow(departure: d) }
                } else {
                    ProgressView().controlSize(.small)
                }
            }
        }
        .panel(stroke: expanded ? Theme.cyan.opacity(0.5) : Theme.border)
    }
}

struct DepartureRow: View {
    let departure: Departure

    private var color: Color {
        switch departure.kind {
        case "tram": return Theme.red
        case "trolleybus": return Theme.green
        case "train", "rail": return Theme.violet
        default: return Theme.cyan
        }
    }

    var body: some View {
        HStack(spacing: 10) {
            Text(departure.line)
                .font(Theme.mono(12, .bold))
                .foregroundStyle(.black)
                .frame(minWidth: 38)
                .padding(.vertical, 4)
                .background(color)
                .clipShape(RoundedRectangle(cornerRadius: 4))
            Text(departure.headsign).font(Theme.mono(12)).foregroundStyle(.white).lineLimit(1)
            Spacer()
            VStack(alignment: .trailing, spacing: 0) {
                Text(departure.inMin <= 0 ? "teraz" : "\(departure.inMin) min")
                    .font(Theme.mono(12, .bold))
                    .foregroundStyle(departure.inMin <= 3 ? Theme.amber : .white)
                Text(departure.time).font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
        }
    }
}
