import MapKit
import SwiftUI

/// Alerts around each saved place, loaded with the overview.
struct SavedPlacesSection: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var places = SavedPlaces.shared
    @State private var data: [UUID: NearbyResponse] = [:]
    @State private var adding = false
    let reloadToken: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                SectionHeader(title: "moje miesta", trailing: "do \(Int(SavedPlaces.radiusKm)) km")
                Button { adding = true } label: {
                    Label("PRIDAŤ", systemImage: "plus").font(Theme.mono(10, .bold)).foregroundStyle(Theme.cyan)
                }
                .buttonStyle(.plain)
            }
            if places.all.isEmpty {
                Text("Pridaj si domov, prácu alebo rodinu a uvidíš, čo sa deje okolo nich.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
            }
            ForEach(places.all) { place in
                Button {
                    model.tab = .map
                    model.send(.focus(place.lat, place.lon))
                } label: {
                    SavedPlaceRow(place: place, data: data[place.id])
                }
                .buttonStyle(.plain)
            }
        }
        .sheet(isPresented: $adding) {
            AddPlaceSheet().presentationDetents([.large]).presentationBackground(Theme.background)
        }
        .task(id: "\(reloadToken)-\(places.all.count)") { await load() }
    }

    private func load() async {
        var found: [(alert: Alert, near: String?)] = []
        for place in places.all {
            if let r = try? await APIClient.shared.nearby(lat: place.lat, lon: place.lon, radiusKm: SavedPlaces.radiusKm) {
                data[place.id] = r
                found += r.alerts.map { ($0, place.name) }
            }
        }
        if !found.isEmpty { Notifier.process(found) }
    }
}

struct SavedPlaceRow: View {
    let place: SavedPlace
    let data: NearbyResponse?

    var body: some View {
        let by = data?.counts.bySeverity ?? [:]
        let serious = (by["critical"] ?? 0) + (by["high"] ?? 0)
        let worst = data?.alerts.first
        HStack(spacing: 12) {
            GlowPin(symbol: "house.fill", color: serious > 0 ? Theme.orange : Theme.green).scaleEffect(0.85)
            VStack(alignment: .leading, spacing: 3) {
                Text(place.name).font(Theme.mono(14, .bold)).foregroundStyle(.white)
                if let worst {
                    Text(worst.title).font(Theme.mono(10)).foregroundStyle(Theme.dim).lineLimit(1)
                } else if data != nil {
                    Text("Pokoj v okolí").font(Theme.mono(10)).foregroundStyle(Theme.green)
                } else {
                    Text("Načítavam…").font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 1) {
                Text("\(serious)").font(Theme.mono(18, .bold)).foregroundStyle(serious > 0 ? Theme.orange : Theme.dim)
                Text("vážnych · \(data?.counts.alerts ?? 0) spolu").font(Theme.mono(8)).foregroundStyle(Theme.dim)
            }
        }
        .panel(stroke: serious > 0 ? Theme.orange.opacity(0.5) : Theme.border)
    }
}

/// Name a place and pick it from search or the current position.
struct AddPlaceSheet: View {
    @StateObject private var search = PlaceSearch()
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var picked: CLLocationCoordinate2D?
    @State private var pickedLabel = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                SectionHeader(title: "nové miesto")
                TextField("Názov (Domov, Práca…)", text: $name)
                    .font(Theme.mono(15))
                    .panel()
                HStack(spacing: 6) {
                    ForEach(["Domov", "Práca", "Rodičia", "Chata"], id: \.self) { n in
                        Chip(title: n, selected: name == n) { name = n }
                    }
                }
                Button {
                    picked = LocationProvider.shared.coordinate
                    pickedLabel = "Moja aktuálna poloha"
                } label: {
                    Label("POUŽIŤ MOJU POLOHU", systemImage: "location.fill")
                        .font(Theme.mono(12, .bold)).foregroundStyle(Theme.cyan)
                        .frame(maxWidth: .infinity).padding(.vertical, 10)
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.cyan.opacity(0.6)))
                }
                .buttonStyle(.plain)
                HStack {
                    Image(systemName: "magnifyingglass").foregroundStyle(Theme.cyan)
                    TextField("alebo vyhľadaj adresu", text: $search.query).font(Theme.mono(14)).autocorrectionDisabled()
                }
                .panel()
                ForEach(search.results, id: \.self) { r in
                    Button {
                        Task {
                            if let region = await search.region(for: r) {
                                picked = region.center
                                pickedLabel = r.title + (r.subtitle.isEmpty ? "" : ", " + r.subtitle)
                                if name.isEmpty { name = r.title }
                                search.query = ""
                            }
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(r.title).font(Theme.mono(13, .bold)).foregroundStyle(.white)
                            if !r.subtitle.isEmpty { Text(r.subtitle).font(Theme.mono(10)).foregroundStyle(Theme.dim) }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .panel()
                    }
                    .buttonStyle(.plain)
                }
                if picked != nil {
                    Label(pickedLabel, systemImage: "mappin.circle.fill").font(Theme.mono(12)).foregroundStyle(Theme.green)
                }
                Button {
                    if let picked { SavedPlaces.shared.add(name: name, at: picked) }
                    dismiss()
                } label: {
                    Text("ULOŽIŤ").font(Theme.mono(14, .bold)).foregroundStyle(.black)
                        .frame(maxWidth: .infinity).padding(.vertical, 12)
                        .background(picked == nil ? Theme.dim : Theme.cyan)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
                .buttonStyle(.plain)
                .disabled(picked == nil)
            }
            .padding(16)
        }
        .background(Theme.background)
    }
}

/// World situation: the server's threat level and geomagnetic activity.
struct WorldCard: View {
    let brief: Brief

    private var color: Color {
        switch brief.threat.level.uppercased() {
        case "SEVERE", "CRITICAL": return Theme.red
        case "HIGH", "ELEVATED": return Theme.orange
        case "GUARDED": return Theme.cyan
        default: return Theme.green
        }
    }

    private var levelText: String {
        switch brief.threat.level.uppercased() {
        case "LOW": return "NÍZKA"
        case "GUARDED": return "ZVÝŠENÁ POZORNOSŤ"
        case "ELEVATED": return "ZVÝŠENÁ"
        case "HIGH": return "VYSOKÁ"
        case "SEVERE", "CRITICAL": return "KRITICKÁ"
        default: return brief.threat.level
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text("SVETOVÁ ÚROVEŇ HROZBY").font(Theme.mono(10, .semibold)).foregroundStyle(Theme.dim)
                Spacer()
                if let kp = brief.kpIndex {
                    Text(String(format: "Kp %.0f", kp)).font(Theme.mono(10, .bold))
                        .foregroundStyle(kp >= 5 ? Theme.orange : Theme.dim)
                }
            }
            HStack(alignment: .lastTextBaseline, spacing: 10) {
                Text(levelText).font(Theme.mono(18, .bold)).foregroundStyle(color)
                if let score = brief.threat.score {
                    Text("\(Int(score))/100").font(Theme.mono(12)).foregroundStyle(Theme.dim)
                }
            }
            ForEach(brief.threat.drivers.prefix(3), id: \.self) { d in
                Text("· " + d).font(Theme.mono(10)).foregroundStyle(.white.opacity(0.7)).lineLimit(2)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel(stroke: color.opacity(0.5))
    }
}
