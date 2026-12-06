import SwiftUI

/// The map's top chips: one per group of layers. A tap switches the group, a long press
/// (right click on the Mac) picks its layers one by one.
struct GroupBar: View {
    @ObservedObject var settings: LayerSettings
    let counts: [String: Int]
    let openAll: () -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(LayerSettings.groups) { group in
                    chip(group)
                }
            }
            .padding(.horizontal, 16)
        }
    }

    private func chip(_ group: LayerSettings.Group) -> some View {
        let on = settings.isOn(group)
        let n = group.kinds.filter(settings.shows).reduce(0) { $0 + (counts[$1] ?? 0) }
        return Button { withAnimation(.easeOut(duration: 0.15)) { settings.toggle(group) } } label: {
            HStack(spacing: 7) {
                Image(systemName: group.symbol)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(on ? Color.black : LayersPanel.groupColor(group.id))
                Text(group.title).font(.system(size: 15, weight: .medium))
                if on, n > 0 { Text("\(n)").font(.system(size: 13, weight: .semibold)).opacity(0.6) }
            }
            .padding(.horizontal, 14).padding(.vertical, 9)
            .foregroundStyle(on ? Color.black : .white)
            .background(on ? AnyShapeStyle(Theme.cyan) : AnyShapeStyle(.ultraThinMaterial))
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(on ? Theme.cyan : Color.white.opacity(0.14), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .contextMenu {
            ForEach(group.kinds, id: \.self) { id in
                if let kind = LayerSettings.kind(id) {
                    Toggle(isOn: settings.binding(id)) { Label(kind.title, systemImage: kind.symbol) }
                }
            }
            Divider()
            Button(action: openAll) { Label("Všetky vrstvy…", systemImage: "square.3.layers.3d") }
        }
    }
}

/// Every layer as a list of switches, grouped as the top chips, with quick choices and a filter.
struct LayersPanel: View {
    @ObservedObject private var settings = LayerSettings.shared
    @ObservedObject private var radar = Radar.shared
    var counts: [String: Int] = [:]
    @Binding var query: String

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            if query.isEmpty { presets }
            ForEach(LayerSettings.groups) { group in
                let kinds = group.kinds.compactMap(LayerSettings.kind).filter(matches)
                if !kinds.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        caption(group.title)
                        VStack(spacing: 0) {
                            ForEach(Array(kinds.enumerated()), id: \.element.id) { i, kind in
                                if i > 0 { Divider().overlay(Theme.border).padding(.leading, 52) }
                                row(kind)
                            }
                        }
                        .background(Theme.panel)
                        .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
                        .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
                    }
                }
            }
            if query.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    caption("Mapa")
                    VStack(spacing: 0) {
                        switchRow(symbol: "cloud.rain.fill", color: Theme.cyan, title: "Radar zrážok",
                                  note: "RainViewer · posledné 2 hodiny", isOn: $radar.on)
                        Divider().overlay(Theme.border).padding(.leading, 52)
                        switchRow(symbol: "circle.grid.2x2.fill", color: Theme.dim, title: "Zoskupovať blízke body",
                                  note: "Čísla namiesto preplnenej mapy", isOn: $settings.clusters)
                    }
                    .background(Theme.panel)
                    .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
                    .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
                }
            }
        }
    }

    private func matches(_ kind: LayerSettings.Kind) -> Bool {
        query.isEmpty || kind.title.localizedCaseInsensitiveContains(query)
            || (Self.notes[kind.id] ?? "").localizedCaseInsensitiveContains(query)
    }

    private func caption(_ text: String) -> some View {
        Text(text.uppercased())
            .font(.system(size: 13, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(Theme.dim)
    }

    private var presets: some View {
        VStack(alignment: .leading, spacing: 8) {
            caption("Rýchle voľby")
            let shown = settings.shownKinds
            let matched = LayerSettings.presets.first { $0.kinds == shown }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(LayerSettings.presets) { p in
                        presetChip(p.title, symbol: p.symbol, selected: matched?.id == p.id) {
                            settings.show(only: p.kinds)
                        }
                    }
                    presetChip("Vlastné", symbol: "slider.horizontal.3", selected: matched == nil) {
                        if let custom = settings.custom { settings.show(only: custom) }
                    }
                }
            }
        }
    }

    private func presetChip(_ title: String, symbol: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.system(size: 14, weight: .medium))
                .padding(.horizontal, 14).padding(.vertical, 9)
                .foregroundStyle(selected ? Color.black : .white)
                .background(selected ? Theme.cyan : Theme.panel)
                .clipShape(Capsule())
                .overlay(Capsule().stroke(selected ? Theme.cyan : Color.white.opacity(0.16), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    private func row(_ kind: LayerSettings.Kind) -> some View {
        let n = counts[kind.id] ?? 0
        let note = [Self.notes[kind.id], n > 0 ? "\(n) na mape" : nil].compactMap { $0 }.joined(separator: " · ")
        return switchRow(symbol: kind.symbol, color: Self.color(kind.id), title: kind.title, note: note,
                         isOn: settings.binding(kind.id))
    }

    private func switchRow(symbol: String, color: Color, title: String, note: String, isOn: Binding<Bool>) -> some View {
        Toggle(isOn: isOn) {
            HStack(spacing: 14) {
                Image(systemName: symbol)
                    .font(.system(size: 19, weight: .semibold))
                    .foregroundStyle(color)
                    .frame(width: 26)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 16, weight: .semibold)).foregroundStyle(.white)
                    if !note.isEmpty {
                        Text(note).font(.system(size: 12)).foregroundStyle(Theme.dim).lineLimit(1)
                    }
                }
            }
        }
        .tint(Theme.cyan)
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
    }

    /// Where each layer comes from or what it holds, under its name.
    static let notes: [String: String] = [
        "car": "Pandora", "family": "Zdieľaná poloha",
        "road": "Nehody, uzávierky, práce", "speedcam": "Stacionárne radary", "police": "Policajné stanice",
        "roadweather": "SSC · teplota vozovky", "fuel": "OpenStreetMap", "charger": "OpenStreetMap · TomTom",
        "rest": "Diaľnice a rýchlostné cesty", "wc": "OpenStreetMap", "truckpark": "OpenStreetMap", "bay": "Diaľnice",
        "train": "Podľa grafikonu ŽSR", "bus": "Podľa cestovného poriadku", "tram": "Podľa cestovného poriadku",
        "aircraft": "ADS-B", "jet": "ADS-B", "ship": "AIS",
        "hospital": "OpenStreetMap", "pharmacy": "OpenStreetMap", "fire": "OpenStreetMap", "embassy": "OpenStreetMap",
        "parcel": "Packeta, Alza, SPS, DPD",
        "weather": "SHMÚ", "earthquake": "USGS", "radiation": "Dávkový príkon", "wildfire": "NASA FIRMS",
        "volcano": "Smithsonian GVP", "news": "Spravodajstvo",
        "conflict": "Udalosti zo sveta", "frontline": "Obsadené územie", "military": "ADS-B",
        "base": "Databáza základní", "jamming": "Z presnosti polohy lietadiel",
    ]

    /// The layer's colour on the map.
    static func color(_ kind: String) -> Color { MapItem.kindColor(kind) }

    static func groupColor(_ group: String) -> Color {
        switch group {
        case "mine": return Theme.green
        case "road", "warnings": return Theme.amber
        case "help", "conflict": return Theme.red
        default: return Theme.cyan
        }
    }
}

/// The layer panel as a sheet over the map.
struct LayersSheet: View {
    let counts: [String: Int]
    @ObservedObject private var settings = LayerSettings.shared
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""
    @State private var saved = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Vrstvy").font(.system(size: 30, weight: .bold)).foregroundStyle(.white)
                        Text(activeText).font(.system(size: 16)).foregroundStyle(Theme.dim)
                    }
                    Spacer()
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                            .frame(width: 34, height: 34).background(Theme.panel).clipShape(Circle())
                    }
                    .buttonStyle(.plain)
                }
                HStack(spacing: 10) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Theme.dim)
                    TextField("Hľadať vrstvu", text: $query)
                        .textFieldStyle(.plain)
                        .font(.system(size: 16))
                        #if os(iOS)
                        .textInputAutocapitalization(.never)
                        #endif
                }
                .padding(.horizontal, 14).padding(.vertical, 11)
                .background(Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(Theme.border, lineWidth: 1))
                LayersPanel(counts: counts, query: $query)
            }
            .padding(18)
        }
        .safeAreaInset(edge: .bottom) { footer }
        .background(Theme.background)
        #if os(macOS)
        .frame(minWidth: 460, minHeight: 640)
        #endif
    }

    private var activeText: String {
        let n = settings.shownKinds.count
        switch n {
        case 1: return "1 aktívna"
        case 2...4: return "\(n) aktívne"
        default: return "\(n) aktívnych"
        }
    }

    private var footer: some View {
        VStack(spacing: 12) {
            HStack {
                Button("Vypnúť všetky") { settings.show(only: []) }
                Spacer()
                Rectangle().fill(Theme.border).frame(width: 1, height: 20)
                Spacer()
                Button(saved ? "Uložené" : "Uložiť výber") {
                    settings.custom = settings.shownKinds
                    saved = true
                }
            }
            .font(.system(size: 16, weight: .semibold))
            .foregroundStyle(Theme.cyan)
            .buttonStyle(.plain)
            .padding(.horizontal, 12)
            PrimaryButton(title: "Zobraziť mapu", symbol: "map") { dismiss() }
        }
        .padding(.horizontal, 18).padding(.top, 12).padding(.bottom, 8)
        .background(Theme.background.ignoresSafeArea())
        .onChange(of: settings.shownKinds) { _, _ in saved = false }
    }
}
