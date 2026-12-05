import SwiftUI

struct Field: View {
    let label: String
    let value: String
    var color: Color = .white

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label.uppercased()).font(Theme.mono(10)).foregroundStyle(Theme.dim)
            Text(value).font(Theme.mono(14, .semibold)).foregroundStyle(color).lineLimit(3)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.border, lineWidth: 1))
    }
}

/// Bottom card of a tapped pin: category, title, severity, facts and actions.
struct DetailSheet: View {
    let item: MapItem
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Label(item.category, systemImage: item.symbol)
                        .font(Theme.mono(11, .bold))
                        .foregroundStyle(item.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .overlay(Capsule().stroke(item.color.opacity(0.7), lineWidth: 1))
                    Spacer()
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(Theme.dim)
                            .padding(8).overlay(Circle().stroke(Theme.border))
                    }
                    .buttonStyle(.plain)
                }
                HStack(alignment: .top) {
                    Text(item.title.isEmpty ? item.category : item.title)
                        .font(Theme.mono(19, .bold))
                        .foregroundStyle(item.color)
                    Spacer()
                    if case .alert(let a) = item { SeverityTag(severity: a.severity) }
                }
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    facts
                }
                .panel()
                if case .vehicle(let v) = item, v.kind == "train", v.id.hasPrefix("SK-") {
                    TrainStopsView(trainID: v.id)
                }
                if !text.isEmpty {
                    Text(text).font(Theme.mono(13)).foregroundStyle(.white.opacity(0.85))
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
            Field(label: "Zdroj", value: a.source)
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

    private var text: String {
        if case .alert(let a) = item, !["news", "conflict"].contains(a.kind) { return a.description }
        return ""
    }

    private var actions: some View {
        HStack(spacing: 10) {
            if case .alert(let a) = item, ["news", "conflict"].contains(a.kind), let url = URL(string: a.description) {
                ActionButton(title: "Článok", symbol: "safari") { openURL(url) }
            }
            ActionButton(title: "Apple Mapy", symbol: "map") {
                openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", item.coordinate.latitude, item.coordinate.longitude))!)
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
}

struct ActionButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title.uppercased(), systemImage: symbol)
                .font(Theme.mono(11, .bold))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .foregroundStyle(Theme.cyan)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.cyan.opacity(0.7), lineWidth: 1))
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
