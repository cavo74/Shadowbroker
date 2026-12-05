import CoreLocation
import SwiftUI

extension FamilyMember {
    var coordinate: CLLocationCoordinate2D { CLLocationCoordinate2D(latitude: lat, longitude: lng) }

    var tint: Color {
        guard let hex = color?.trimmingCharacters(in: CharacterSet(charactersIn: "#")), hex.count == 6,
              let v = Int(hex, radix: 16) else { return Theme.violet }
        return Color(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
    }

    var initials: String {
        if let tid, !tid.isEmpty { return String(tid.prefix(2)).uppercased() }
        return String(name.prefix(1)).uppercased()
    }

    /// "Doma", "pri Zastávka X", or the nearest place.
    var whereText: String {
        if let zone, !zone.isEmpty { return zone }
        if let nearPlace, !nearPlace.isEmpty {
            return nearStop.map { "\(nearPlace), pri \($0)" } ?? nearPlace
        }
        if let nearStop { return "pri \(nearStop)" }
        return String(format: "%.4f, %.4f", lat, lng)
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

    var sinceText: String? {
        guard let since else { return nil }
        return Date(timeIntervalSince1970: since).formatted(date: .omitted, time: .shortened)
    }

    var moving: Bool { (speedKmh ?? 0) >= 5 }
}

struct FamilyPin: View {
    let member: FamilyMember

    var body: some View {
        ZStack {
            Circle().fill(member.tint.opacity(0.3)).frame(width: 40, height: 40).blur(radius: 4)
            Circle().fill(member.tint).frame(width: 32, height: 32)
            Circle().stroke(Color.white, lineWidth: 2).frame(width: 32, height: 32)
            Text(member.initials).font(Theme.mono(12, .bold)).foregroundStyle(.black)
        }
        .opacity((member.ageS ?? 0) > 6 * 3600 ? 0.55 : 1)
    }
}

struct FamilyRow: View {
    let member: FamilyMember
    let from: CLLocationCoordinate2D

    var body: some View {
        let km = CLLocation(latitude: member.lat, longitude: member.lng)
            .distance(from: CLLocation(latitude: from.latitude, longitude: from.longitude)) / 1000
        HStack(spacing: 12) {
            FamilyPin(member: member).scaleEffect(0.85)
            VStack(alignment: .leading, spacing: 3) {
                Text(member.name).font(Theme.mono(14, .bold)).foregroundStyle(.white)
                Text(member.moving ? "v pohybe \(Int(member.speedKmh ?? 0)) km/h" : member.whereText)
                    .font(Theme.mono(10)).foregroundStyle(member.moving ? Theme.amber : Theme.dim).lineLimit(1)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 1) {
                Text(km.kmText).font(Theme.mono(13, .bold)).foregroundStyle(Theme.cyan)
                Text(member.ageText).font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
        }
        .panel(stroke: member.tint.opacity(0.5))
    }
}

struct FamilySheet: View {
    let member: FamilyMember
    @EnvironmentObject private var model: AppModel
    @State private var loadingTrail = false
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var location = LocationProvider.shared

    var body: some View {
        let km = CLLocation(latitude: member.lat, longitude: member.lng)
            .distance(from: CLLocation(latitude: location.coordinate.latitude, longitude: location.coordinate.longitude)) / 1000
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Label("RODINA", systemImage: "person.2.fill")
                        .font(Theme.mono(11, .bold)).foregroundStyle(member.tint)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .overlay(Capsule().stroke(member.tint.opacity(0.7), lineWidth: 1))
                    Spacer()
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(Theme.dim)
                            .padding(8).overlay(Circle().stroke(Theme.border))
                    }
                    .buttonStyle(.plain)
                }
                HStack(spacing: 12) {
                    FamilyPin(member: member)
                    Text(member.name).font(Theme.mono(20, .bold)).foregroundStyle(.white)
                }
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    Field(label: "Kde", value: member.whereText)
                    Field(label: "Odo mňa", value: km.kmText, color: Theme.cyan)
                    Field(label: "Poloha", value: member.ageText.isEmpty ? "—" : member.ageText)
                    if let since = member.sinceText, member.zone?.isEmpty == false { Field(label: "Tam od", value: since) }
                    if let left = member.leftZone, !left.isEmpty, let since = member.sinceText {
                        Field(label: "Odišiel(a) z", value: "\(left) o \(since)")
                    }
                    if member.moving { Field(label: "Rýchlosť", value: "\(Int(member.speedKmh ?? 0)) km/h", color: Theme.amber) }
                    if let b = member.battery {
                        Field(label: "Batéria", value: "\(Int(b)) %" + (member.charging == true ? " ⚡︎" : ""),
                              color: b < 15 ? Theme.red : .white)
                    }
                    if let acc = member.accM { Field(label: "Presnosť", value: "± \(Int(acc)) m") }
                }
                .panel()
                if let user = member.user {
                    Button {
                        loadingTrail = true
                        Task {
                            let pts = (try? await APIClient.shared.familyTrack(user: user)) ?? []
                            loadingTrail = false
                            model.trail = (member.name, member.tint, pts.isEmpty ? [member.coordinate] : pts)
                            dismiss()
                        }
                    } label: {
                        Label(loadingTrail ? "NAČÍTAVAM…" : "TRASA ZA 24 HODÍN", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                            .font(Theme.mono(11, .bold)).foregroundStyle(.black)
                            .frame(maxWidth: .infinity).padding(.vertical, 10)
                            .background(member.tint).clipShape(RoundedRectangle(cornerRadius: 6))
                    }
                    .buttonStyle(.plain)
                }
                HStack(spacing: 10) {
                    ActionButton(title: "Apple Mapy", symbol: "map") {
                        openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", member.lat, member.lng))!)
                    }
                    ActionButton(title: "Waze", symbol: "car.fill") {
                        openURL(URL(string: String(format: "https://waze.com/ul?ll=%.6f,%.6f&navigate=yes", member.lat, member.lng))!)
                    }
                }
            }
            .padding(18)
        }
        .background(Theme.background)
    }
}
