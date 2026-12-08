import CoreLocation
import SwiftUI

extension Car {
    var coordinate: CLLocationCoordinate2D { CLLocationCoordinate2D(latitude: lat, longitude: lng) }

    var color: Color {
        if alarm == true { return Theme.red }
        if engineRunning == true || moving == true { return Theme.amber }
        return Theme.green
    }

    var stateText: String {
        if alarm == true { return "POPLACH" }
        if moving == true { return speedKmh.map { "JAZDA \(Int($0)) km/h" } ?? "JAZDA" }
        if engineRunning == true { return "MOTOR BEŽÍ" }
        return locked == true ? "ZAMKNUTÉ" : "ODOMKNUTÉ"
    }

    var ageText: String {
        guard let s = ageS else { return "" }
        switch s {
        case ..<90: return "teraz"
        case ..<3600: return "pred \(s / 60) min"
        case ..<86400: return "pred \(s / 3600) h"
        default: return "pred \(s / 86400) d"
        }
    }

    func distanceKm(from c: CLLocationCoordinate2D) -> Double {
        CLLocation(latitude: lat, longitude: lng).distance(from: CLLocation(latitude: c.latitude, longitude: c.longitude)) / 1000
    }
}

struct CarPin: View {
    let car: Car

    var body: some View {
        ZStack {
            Circle().fill(car.color.opacity(0.25)).frame(width: 40, height: 40).blur(radius: 4)
            Circle().fill(Color.black.opacity(0.85)).frame(width: 34, height: 34)
            Circle().stroke(car.color, lineWidth: 2.5).frame(width: 34, height: 34)
            Image(systemName: "car.side.fill").font(.system(size: 15, weight: .bold)).foregroundStyle(car.color)
        }
    }
}

/// The car's state: where it is, locked, doors, fuel or battery, temperatures, then
/// its trips and events from Pandora's feed; walk or drive to it.
struct CarSheet: View {
    let car: Car
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var location = LocationProvider.shared
    @State private var history: CarHistory?
    @State private var historyError = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                status
                LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                    Field(label: "Odo mňa", value: car.distanceKm(from: location.coordinate).kmText, color: Theme.cyan)
                    Field(label: "Poloha", value: car.ageText.isEmpty ? "—" : car.ageText)
                    if let f = car.fuelPct { Field(label: "Palivo", value: "\(Int(f)) %", color: f < 15 ? Theme.red : .white) }
                    if let b = car.batterySoc { Field(label: "Batéria", value: "\(Int(b)) %" + (car.charging == true ? " ⚡︎" : "")) }
                    if let r = car.rangeKm ?? car.evRangeKm { Field(label: "Dojazd", value: "\(Int(r)) km") }
                    if let v = car.voltage { Field(label: "Akumulátor", value: String(format: "%.1f V", v), color: v < 11.8 ? Theme.orange : .white) }
                    if let t = car.cabinTemp { Field(label: "V aute", value: "\(Int(t)) °C") }
                    if let t = car.outsideTemp, t != 0 { Field(label: "Vonku", value: "\(Int(t)) °C") }
                    if let m = car.mileageKm { Field(label: "Najazdené", value: "\(Int(m).formatted(.number.locale(Locale(identifier: "sk_SK")))) km") }
                    if let k = car.kmToService { Field(label: "Do servisu", value: "\(Int(k)) km") }
                    if let d = car.daysToService { Field(label: "Do servisu", value: "\(Int(d)) dní") }
                    if let c = car.consumption { Field(label: "Spotreba", value: String(format: "%.1f l/100 km", c)) }
                    if let h = car.batterySoh { Field(label: "Stav batérie", value: "\(Int(h)) %") }
                    if let t = car.batteryTemp { Field(label: "Teplota batérie", value: "\(Int(t)) °C") }
                }
                if let tires = car.tirePressure, !tires.isEmpty { tiresView(tires) }
                PrimaryButton(title: "Pešo k autu", symbol: "figure.walk") {
                    openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f&dirflg=w", car.lat, car.lng))!)
                }
                if let history { trips(history); events(history) }
                else if historyError {
                    Text("História z Pandory sa nenačítala.").font(.system(size: 14)).foregroundStyle(Theme.dim)
                } else {
                    ProgressView().frame(maxWidth: .infinity).padding()
                }
            }
            .padding(18)
        }
        .background(Theme.background)
        .task {
            do { history = try await APIClient.shared.carHistory(id: car.id) } catch { historyError = true }
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 14) {
            IconTile(symbol: "car.side.fill", color: car.color, size: 48)
            VStack(alignment: .leading, spacing: 6) {
                Text(car.name).font(.system(size: 24, weight: .bold)).foregroundStyle(.white).lineLimit(2)
                Text(car.stateText.prefix(1) + car.stateText.dropFirst().lowercased())
                    .font(.system(size: 13, weight: .semibold)).foregroundStyle(car.color)
                    .padding(.horizontal, 10).padding(.vertical, 4)
                    .background(car.color.opacity(0.14)).clipShape(Capsule())
            }
            Spacer()
            Button { dismiss() } label: {
                Image(systemName: "xmark").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                    .frame(width: 34, height: 34).background(Theme.panel).clipShape(Circle())
            }
            .buttonStyle(.plain)
        }
    }

    private static let doorNames = ["driver": "vodič", "passenger": "spolujazdec", "back_left": "zadné ľavé", "back_right": "zadné pravé",
                                    "backLeft": "zadné ľavé", "backRight": "zadné pravé"]

    /// Locks, doors, trunk, hood and handbrake as chips: green when closed, orange when not.
    private var status: some View {
        let doors = car.doorsOpen ?? []
        var chips: [(String, String, Bool)] = [
            (car.locked == true ? "Zamknuté" : "Odomknuté", car.locked == true ? "lock.fill" : "lock.open.fill", car.locked == true),
            (doors.isEmpty ? "Dvere zatvorené" : "Otvorené: " + doors.map { Self.doorNames[$0] ?? $0 }.joined(separator: ", "),
             "car.side", doors.isEmpty),
            (car.trunkOpen == true ? "Kufor otvorený" : "Kufor zatvorený", "suitcase.cart", car.trunkOpen != true),
        ]
        if car.hoodOpen == true { chips.append(("Kapota otvorená", "wrench.and.screwdriver", false)) }
        if car.handbrake == true { chips.append(("Ručná brzda", "parkingsign.circle", true)) }
        if car.pluggedIn == true { chips.append((car.charging == true ? "Nabíja sa" : "V zásuvke", "powerplug.fill", true)) }
        if car.autostart == true { chips.append(("Autoštart", "engine.combustion", true)) }
        if car.serviceMode == true { chips.append(("Servisný režim", "wrench.fill", false)) }
        return FlowChips(chips: chips)
    }

    private func tiresView(_ tires: [String: Double]) -> some View {
        let order = [("Ľavá predná", ["front_left", "frontLeft"]), ("Pravá predná", ["front_right", "frontRight"]),
                     ("Ľavá zadná", ["back_left", "backLeft"]), ("Pravá zadná", ["back_right", "backRight"])]
        return VStack(alignment: .leading, spacing: 8) {
            Text("Tlak v pneumatikách").font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                ForEach(order, id: \.0) { name, keys in
                    if let v = keys.compactMap({ tires[$0] }).first {
                        Field(label: name, value: String(format: "%.1f bar", v), color: v < 2 ? Theme.orange : .white)
                    }
                }
            }
        }
    }

    // MARK: trips and events

    private func trips(_ h: CarHistory) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionHeader(title: "Jazdy")
            HStack(spacing: 10) {
                totals("Dnes", h.today)
                totals("7 dní", h.week)
                totals("30 dní", h.month)
            }
            if h.trips.isEmpty {
                Text("Za posledných 30 dní žiadne jazdy.").font(.system(size: 14)).foregroundStyle(Theme.dim)
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(h.trips.prefix(12).enumerated()), id: \.offset) { i, trip in
                        if i > 0 { Divider().overlay(Theme.border) }
                        tripRow(trip)
                    }
                }
                .padding(.horizontal, 14)
                .background(Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
                .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
            }
        }
    }

    private func totals(_ title: String, _ t: CarHistory.Totals) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.system(size: 13)).foregroundStyle(Theme.dim)
            Text("\(Int(t.km.rounded())) km").font(.system(size: 22, weight: .bold)).foregroundStyle(.white)
                .minimumScaleFactor(0.7).lineLimit(1)
            Text("\(t.trips) " + NearbyCard.plural(t.trips, "jazda", "jazdy", "jázd") + (t.driveS > 0 ? " · " + Self.duration(t.driveS) : ""))
                .font(.system(size: 12)).foregroundStyle(Theme.dim).lineLimit(1).minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
        .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
    }

    private func tripRow(_ trip: CarHistory.Trip) -> some View {
        HStack(spacing: 12) {
            Image(systemName: trip.alarm == true ? "exclamationmark.triangle.fill" : "point.topleft.down.to.point.bottomright.curvepath")
                .font(.system(size: 17)).foregroundStyle(trip.alarm == true ? Theme.red : Theme.cyan).frame(width: 26)
            VStack(alignment: .leading, spacing: 2) {
                Text(Self.when(trip.start) + (trip.end.map { "–" + Self.clock($0) } ?? ""))
                    .font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
                Text([trip.end.map { Self.duration($0 - trip.start) }, trip.maxKmh.map { "max \(Int($0)) km/h" }]
                        .compactMap { $0 }.joined(separator: " · "))
                    .font(.system(size: 13)).foregroundStyle(Theme.dim)
            }
            Spacer()
            Text(String(format: "%.1f km", trip.km)).font(.system(size: 16, weight: .semibold)).foregroundStyle(.white)
            if let to = trip.to, to.count == 2 {
                Button {
                    openURL(URL(string: String(format: "https://maps.apple.com/?ll=%.6f,%.6f&q=%@", to[0], to[1], "Cieľ jazdy".addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? ""))!)
                } label: {
                    Image(systemName: "mappin.circle").font(.system(size: 18)).foregroundStyle(Theme.dim)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.vertical, 11)
    }

    private static let eventInfo: [String: (String, String, Color)] = [
        "locked": ("Zamknuté", "lock.fill", Theme.green),
        "unlocked": ("Odomknuté", "lock.open.fill", Theme.dim),
        "alarm": ("Poplach", "exclamationmark.triangle.fill", Theme.red),
        "engine_start": ("Štart motora", "engine.combustion.fill", Theme.amber),
        "engine_stop": ("Motor vypnutý", "engine.combustion", Theme.dim),
        "refuel": ("Tankovanie", "fuelpump.fill", Theme.cyan),
        "collision": ("Náraz", "car.rear.and.collision.road.lane", Theme.red),
        "failed_start": ("Neúspešný štart", "xmark.octagon", Theme.orange),
        "power_loss": ("Odpojené napájanie", "bolt.slash.fill", Theme.red),
        "power_dip": ("Pokles napätia", "bolt.badge.exclamationmark", Theme.orange),
        "trunk": ("Otvorený kufor", "suitcase.cart.fill", Theme.amber),
        "tire_pressure": ("Nízky tlak v pneumatike", "tirepressure", Theme.orange),
    ]

    private func events(_ h: CarHistory) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            let alarms = h.events.filter { ["alarm", "collision", "power_loss"].contains($0.kind) }.count
            SectionHeader(title: "Udalosti", trailing: alarms > 0 ? "\(alarms) " + NearbyCard.plural(alarms, "poplach", "poplachy", "poplachov") : nil)
            if h.events.isEmpty {
                Text("Žiadne udalosti.").font(.system(size: 14)).foregroundStyle(Theme.dim)
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(h.events.prefix(20).enumerated()), id: \.offset) { i, e in
                        if i > 0 { Divider().overlay(Theme.border).padding(.leading, 38) }
                        let info = Self.eventInfo[e.kind] ?? (e.kind, "circle", Theme.dim)
                        HStack(spacing: 12) {
                            Image(systemName: info.1).font(.system(size: 16)).foregroundStyle(info.2).frame(width: 26)
                            Text(info.0).font(.system(size: 15, weight: info.2 == Theme.red ? .bold : .regular))
                                .foregroundStyle(info.2 == Theme.red ? Theme.red : .white)
                            Spacer()
                            Text(Self.when(e.time)).font(.system(size: 13)).foregroundStyle(Theme.dim)
                        }
                        .padding(.vertical, 10)
                    }
                }
                .padding(.horizontal, 14)
                .background(Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
                .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(Theme.border, lineWidth: 1))
            }
        }
    }

    // MARK: formatting

    static func clock(_ t: Int) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "sk_SK")
        f.dateFormat = "HH:mm"
        return f.string(from: Date(timeIntervalSince1970: TimeInterval(t)))
    }

    /// "Dnes 21:03", "Včera 8:15", "Št 4. 12. 17:40".
    static func when(_ t: Int) -> String {
        let date = Date(timeIntervalSince1970: TimeInterval(t))
        let cal = Calendar.current
        if cal.isDateInToday(date) { return "Dnes " + clock(t) }
        if cal.isDateInYesterday(date) { return "Včera " + clock(t) }
        let f = DateFormatter()
        f.locale = Locale(identifier: "sk_SK")
        f.dateFormat = "EEEEEE d. M."
        return f.string(from: date).capitalized + " " + clock(t)
    }

    static func duration(_ s: Int) -> String {
        let m = max(1, s / 60)
        return m < 60 ? "\(m) min" : "\(m / 60) h \(m % 60) min"
    }
}

/// Status chips that wrap onto the next line.
struct FlowChips: View {
    let chips: [(String, String, Bool)]

    var body: some View {
        FlowLayout(spacing: 8) {
            ForEach(chips, id: \.0) { title, symbol, ok in
                Label(title, systemImage: symbol)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(ok ? Theme.green : Theme.orange)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background((ok ? Theme.green : Theme.orange).opacity(0.12))
                    .clipShape(Capsule())
            }
        }
    }
}

/// Lays children out left to right, wrapping to a new row when the width runs out.
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, row: CGFloat = 0, widest: CGFloat = 0
        for v in subviews {
            let size = v.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width { y += row + spacing; x = 0; row = 0 }
            x += size.width + spacing
            row = max(row, size.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: min(widest, width), height: y + row)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, row: CGFloat = 0
        for v in subviews {
            let size = v.sizeThatFits(.unspecified)
            if x > bounds.minX, x + size.width > bounds.maxX { y += row + spacing; x = bounds.minX; row = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            row = max(row, size.height)
        }
    }
}

/// Car summary at the top of the overview.
/// The car in the overview: ringed icon, name and state, fuel or battery.
struct CarCard: View {
    let car: Car
    let from: CLLocationCoordinate2D

    private var level: Double? { car.batterySoc ?? car.fuelPct }

    private var levelSymbol: String {
        guard car.batterySoc != nil, let l = level else { return "fuelpump" }
        if car.charging == true { return "battery.100percent.bolt" }
        switch l {
        case ..<13: return "battery.0percent"
        case ..<38: return "battery.25percent"
        case ..<63: return "battery.50percent"
        case ..<88: return "battery.75percent"
        default: return "battery.100percent"
        }
    }

    var body: some View {
        HStack(spacing: 16) {
            Image(systemName: "car.fill")
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(car.color)
                .frame(width: 56, height: 56)
                .background(Circle().fill(car.color.opacity(0.12)))
                .overlay(Circle().stroke(car.color, lineWidth: 2.5))
                .shadow(color: car.color.opacity(0.5), radius: 6)
            Rectangle().fill(Color.white.opacity(0.14)).frame(width: 1, height: 44)
            VStack(alignment: .leading, spacing: 3) {
                Text(car.name).font(.system(size: 19, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                Text([car.stateText.prefix(1) + car.stateText.dropFirst().lowercased(),
                      car.distanceKm(from: from).kmText + " odo mňa"].joined(separator: " · "))
                    .font(.system(size: 14)).foregroundStyle(Theme.dim).lineLimit(1)
            }
            Spacer(minLength: 4)
            if let l = level {
                Rectangle().fill(Color.white.opacity(0.14)).frame(width: 1, height: 44)
                VStack(alignment: .trailing, spacing: 2) {
                    HStack(spacing: 6) {
                        Image(systemName: levelSymbol).font(.system(size: 18))
                        Text("\(Int(l)) %").font(.system(size: 22, weight: .bold))
                    }
                    .foregroundStyle(l < 15 ? Theme.red : .white)
                    if !car.ageText.isEmpty { Text(car.ageText).font(.system(size: 12)).foregroundStyle(Theme.dim) }
                }
            }
        }
        .padding(16)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(Theme.border, lineWidth: 1))
    }
}

/// Pins that stay together even zoomed in all the way: pick one from a list.
struct ClusterListSheet: View {
    let items: [MapItem]
    let pick: (MapItem) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "na tomto mieste", trailing: "\(items.count)")
                ForEach(items) { item in
                    Button { pick(item) } label: {
                        HStack(spacing: 12) {
                            MapPin(item: item)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.category).font(Theme.mono(9, .semibold)).foregroundStyle(Theme.dim)
                                Text(item.title.isEmpty ? item.category : item.title)
                                    .font(Theme.mono(13, .bold)).foregroundStyle(.white).lineLimit(2)
                            }
                            Spacer()
                            Image(systemName: "chevron.right").font(.system(size: 10)).foregroundStyle(Theme.dim)
                        }
                        .panel()
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(16)
        }
        .background(Theme.background)
    }
}
