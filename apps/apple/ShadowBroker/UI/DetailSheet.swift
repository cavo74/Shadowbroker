import SwiftUI

/// A fact card: symbol and label above, the value large.
struct Field: View {
    let label: String
    let value: String
    var color: Color = .white

    private static let symbols: [String: String] = [
        "Vzdialenosť": "location", "Odo mňa": "location", "Kurz": "location.north.line", "Detail": "info.circle",
        "Krajina": "flag", "Čas": "clock.arrow.circlepath", "Typ": "calendar", "Teplota": "thermometer.medium",
        "Adresa": "mappin.and.ellipse", "Otvorené": "clock", "Pohotovosť": "cross.case", "Značka": "tag", "Sieť": "tag",
        "Palivá": "fuelpump", "Palivo": "fuelpump", "Výkon": "bolt", "Konektory": "powerplug", "Poloha": "clock.arrow.circlepath",
        "Batéria": "battery.75percent", "Dojazd": "road.lanes", "Zdržanie": "hourglass", "Nehody": "exclamationmark.triangle",
        "Uzávierky SK": "xmark.octagon",
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                if let symbol = Self.symbols[label] { Image(systemName: symbol).font(.system(size: 13)) }
                Text(label).font(.system(size: 14))
            }
            .foregroundStyle(Theme.dim)
            Text(value)
                .font(.system(size: value.count > 16 ? 16 : 24, weight: .semibold))
                .foregroundStyle(color)
                .lineLimit(3)
                .minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity, minHeight: 64, alignment: .topLeading)
        .padding(14)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
        .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
    }
}

/// Bottom card of a tapped pin: category, title, severity, facts and actions.
struct DetailSheet: View {
    let item: MapItem
    /// In the Mac inspector the close button clears the selection instead of dismissing a sheet.
    var onClose: (() -> Void)?
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .top, spacing: 12) {
                    IconTile(symbol: item.symbol, color: item.color, size: 48)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.title.isEmpty ? item.category : item.title)
                            .font(.system(size: 24, weight: .bold))
                            .foregroundStyle(.white)
                            .fixedSize(horizontal: false, vertical: true)
                        HStack(spacing: 8) {
                            Text(item.category)
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(item.color)
                                .padding(.horizontal, 9).padding(.vertical, 4)
                                .background(item.color.opacity(0.16))
                                .clipShape(Capsule())
                            if case .alert(let a) = item { SeverityTag(severity: a.severity) }
                        }
                    }
                    Spacer()
                    Button { if let onClose { onClose() } else { dismiss() } } label: {
                        Image(systemName: "xmark").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                            .frame(width: 34, height: 34).background(Theme.panel).clipShape(Circle())
                    }
                    .buttonStyle(.plain)
                }
                LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                    facts
                }
                if let source {
                    Label("Zdroj: \(source)", systemImage: "dot.radiowaves.left.and.right")
                        .font(.system(size: 15))
                        .foregroundStyle(Theme.dim)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .panel()
                }
                if case .vehicle(let v) = item, v.kind == "train", v.id.hasPrefix("SK-") {
                    TrainStopsView(trainID: v.id)
                }
                if !text.isEmpty {
                    Text(text).font(.system(size: 15)).foregroundStyle(.white.opacity(0.85))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .panel()
                }
                actions
            }
            .padding(18)
        }
        .background(Theme.background)
    }

    @ViewBuilder private var facts: some View {
        if case .vehicle(let v) = item {
            if !v.detail.isEmpty { Field(label: "Detail", value: v.detail) }
            if !v.country.isEmpty { Field(label: "Krajina", value: v.country) }
            if let h = v.heading { Field(label: "Kurz", value: "\(Int(h))°", color: Theme.cyan) }
        } else if case .alert(let a) = item, ["news", "conflict"].contains(a.kind) {
            EmptyView()
        } else {
            Field(label: "Vzdialenosť", value: item.distanceKm.kmText, color: Theme.cyan)
        }
        switch item {
        case .alert(let a):
            if let time = a.time { Field(label: "Čas", value: time.replacingOccurrences(of: "T", with: " ").replacingOccurrences(of: "Z", with: " UTC")) }
            if a.planned == true { Field(label: "Typ", value: "plánované", color: Theme.amber) }
        case .vehicle:
            EmptyView()
        case .place(let p):
            if let detail = p.detail, !detail.isEmpty { Field(label: "Detail", value: detail) }
            if let t = p.temperatureC { Field(label: "Teplota", value: String(format: "%.1f °C", t), color: t <= 0 ? Theme.cyan : .white) }
            if !p.address.isEmpty { Field(label: "Adresa", value: p.address) }
            if !p.openingHours.isEmpty { Field(label: "Otvorené", value: p.openingHours) }
            if p.kind == "hospital", let er = p.emergency { Field(label: "Pohotovosť", value: er ? "áno" : "nie", color: er ? Theme.green : Theme.dim) }
            if p.kind == "embassy", !p.country.isEmpty { Field(label: "Krajina", value: p.country) }
            if let brand = p.brand, !brand.isEmpty, brand != p.name { Field(label: p.kind == "parcel" ? "Sieť" : "Značka", value: brand) }
            if p.kind == "fuel", let fuels = p.fuels, !fuels.isEmpty { Field(label: "Palivá", value: Place.fuelText(fuels)) }
            if p.kind == "charger" {
                if let kw = p.maxKw { Field(label: "Výkon", value: String(format: "do %.0f kW", kw), color: kw >= 50 ? Theme.green : .white) }
                if let sockets = p.sockets, !sockets.isEmpty { Field(label: "Konektory", value: Place.socketText(sockets)) }
            }
        }
    }

    private var source: String? {
        switch item {
        case .alert(let a): return a.source.isEmpty ? nil : a.source
        case .place(let p): return LayersPanel.notes[p.kind]
        case .vehicle(let v): return LayersPanel.notes[v.kind]
        }
    }

    private var text: String {
        if case .alert(let a) = item, !["news", "conflict"].contains(a.kind) { return a.description }
        return ""
    }

    private var actions: some View {
        VStack(spacing: 10) {
            PrimaryButton(title: "Navigovať", symbol: "arrow.triangle.turn.up.right.diamond.fill") {
                openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", item.coordinate.latitude, item.coordinate.longitude))!)
            }
            HStack(spacing: 10) { secondaryActions }
        }
    }

    @ViewBuilder private var secondaryActions: some View {
            if case .alert(let a) = item, ["news", "conflict"].contains(a.kind), let url = URL(string: a.description) {
                ActionButton(title: "Článok", symbol: "safari") { openURL(url) }
            }
            ActionButton(title: "Waze", symbol: "car.fill") {
                openURL(URL(string: String(format: "https://waze.com/ul?ll=%.6f,%.6f&navigate=yes", item.coordinate.latitude, item.coordinate.longitude))!)
            }
            if case .place(let p) = item, let phone = p.phone.split(separator: ",").first {
                let digits = phone.filter { "+0123456789".contains($0) }
                if let url = URL(string: "tel:\(digits)") {
                    ActionButton(title: "Volať", symbol: "phone.fill") { openURL(url) }
                }
            }
    }
}

struct ActionButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.system(size: 15, weight: .semibold))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 12)
                .foregroundStyle(.white)
                .background(Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
                .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
    }
}


/// The train's stops, struck through once left; the next one is highlighted.
struct TrainStopsView: View {
    let trainID: String
    @State private var timetable: TrainTimetable?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHeader(title: "zastávky podľa cestovného poriadku")
                .padding(.bottom, 8)
            if let timetable {
                let next = timetable.stops.firstIndex { !$0.passed }
                ForEach(Array(timetable.stops.enumerated()), id: \.offset) { i, stop in
                    HStack(spacing: 10) {
                        VStack(spacing: 0) {
                            Rectangle().fill(i == 0 ? .clear : line(stop)).frame(width: 2, height: 9)
                            Circle().fill(i == next ? Theme.amber : stop.passed ? Theme.dim : Theme.cyan).frame(width: 9, height: 9)
                            Rectangle().fill(i == timetable.stops.count - 1 ? .clear : line(stop)).frame(width: 2, height: 9)
                        }
                        Text(stop.name)
                            .font(Theme.mono(13, i == next ? .bold : .regular))
                            .foregroundStyle(stop.passed ? Theme.dim : .white)
                            .lineLimit(1)
                        Spacer()
                        Text(i == 0 ? stop.departure : stop.arrival)
                            .font(Theme.mono(12, .semibold))
                            .foregroundStyle(i == next ? Theme.amber : stop.passed ? Theme.dim : .white)
                    }
                }
                Text("Časy sú podľa grafikonu ŽSR, meškania nie sú verejne dostupné.")
                    .font(Theme.mono(10)).foregroundStyle(Theme.dim).padding(.top, 8)
            } else if failed {
                Text("Cestovný poriadok sa nepodarilo načítať.").font(Theme.mono(11)).foregroundStyle(Theme.dim)
            } else {
                ProgressView().controlSize(.small)
            }
        }
        .panel()
        .task {
            do { timetable = try await APIClient.shared.trainTimetable(id: trainID) } catch { failed = true }
        }
    }

    private func line(_ stop: TrainStop) -> Color { stop.passed ? Theme.dim.opacity(0.5) : Theme.cyan.opacity(0.5) }
}

extension Place {
    static func fuelText(_ fuels: [String]) -> String {
        let names = ["petrol": "benzín", "diesel": "nafta", "lpg": "LPG", "cng": "CNG", "adblue": "AdBlue", "electric": "nabíjanie"]
        return fuels.map { names[$0] ?? $0 }.joined(separator: ", ")
    }

    static func socketText(_ sockets: [String: Int]) -> String {
        let names = ["ccs": "CCS", "type2": "Type 2", "chademo": "CHAdeMO", "tesla": "Tesla", "schuko": "zásuvka"]
        return sockets.sorted { $0.key < $1.key }
            .map { $0.value > 0 ? "\(names[$0.key] ?? $0.key) ×\($0.value)" : names[$0.key] ?? $0.key }
            .joined(separator: ", ")
    }
}
