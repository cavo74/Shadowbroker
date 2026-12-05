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

/// The car's state: where it is, locked, fuel or battery, temperatures; walk or drive to it.
struct CarSheet: View {
    let car: Car
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var location = LocationProvider.shared

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Label("MOJE AUTO", systemImage: "car.side.fill")
                        .font(Theme.mono(11, .bold)).foregroundStyle(car.color)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .overlay(Capsule().stroke(car.color.opacity(0.7), lineWidth: 1))
                    Spacer()
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(Theme.dim)
                            .padding(8).overlay(Circle().stroke(Theme.border))
                    }
                    .buttonStyle(.plain)
                }
                HStack(alignment: .firstTextBaseline) {
                    Text(car.name).font(Theme.mono(20, .bold)).foregroundStyle(.white)
                    Spacer()
                    Text(car.stateText).font(Theme.mono(11, .bold)).foregroundStyle(car.color)
                }
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    Field(label: "Odo mňa", value: car.distanceKm(from: location.coordinate).kmText, color: Theme.cyan)
                    Field(label: "Poloha", value: car.ageText.isEmpty ? "—" : car.ageText)
                    if let f = car.fuelPct { Field(label: "Palivo", value: "\(Int(f)) %", color: f < 15 ? Theme.red : .white) }
                    if let b = car.batterySoc { Field(label: "Batéria", value: "\(Int(b)) %" + (car.charging == true ? " ⚡︎" : "")) }
                    if let r = car.rangeKm ?? car.evRangeKm { Field(label: "Dojazd", value: "\(Int(r)) km") }
                    if let v = car.voltage { Field(label: "Akumulátor", value: String(format: "%.1f V", v), color: v < 11.8 ? Theme.orange : .white) }
                    if let t = car.cabinTemp { Field(label: "V aute", value: "\(Int(t)) °C") }
                    if let t = car.outsideTemp { Field(label: "Vonku", value: "\(Int(t)) °C") }
                    if let m = car.mileageKm { Field(label: "Najazdené", value: "\(Int(m)) km") }
                    if car.online == false { Field(label: "Spojenie", value: "offline", color: Theme.orange) }
                }
                .panel()
                HStack(spacing: 10) {
                    ActionButton(title: "Pešo k autu", symbol: "figure.walk") {
                        openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f&dirflg=w", car.lat, car.lng))!)
                    }
                    ActionButton(title: "Apple Mapy", symbol: "map") {
                        openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", car.lat, car.lng))!)
                    }
                }
            }
            .padding(18)
        }
        .background(Theme.background)
    }
}

/// Car summary at the top of the overview.
struct CarCard: View {
    let car: Car
    let from: CLLocationCoordinate2D

    var body: some View {
        HStack(spacing: 12) {
            CarPin(car: car)
            VStack(alignment: .leading, spacing: 3) {
                Text(car.name).font(Theme.mono(14, .bold)).foregroundStyle(.white)
                Text("\(car.stateText) · \(car.distanceKm(from: from).kmText) odo mňa").font(Theme.mono(10)).foregroundStyle(car.color)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 1) {
                if let f = car.fuelPct ?? car.batterySoc {
                    Text("\(Int(f)) %").font(Theme.mono(16, .bold)).foregroundStyle(f < 15 ? Theme.red : .white)
                }
                Text(car.ageText).font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
        }
        .panel(stroke: car.color.opacity(0.5))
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
                            GlowPin(symbol: item.symbol, color: item.color, rotation: item.rotation).scaleEffect(0.8)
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
