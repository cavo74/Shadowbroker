import CoreLocation
import SwiftUI

/// Something on the map: an alert or a place.
enum MapItem: Identifiable, Hashable {
    case alert(Alert)
    case place(Place)
    case vehicle(Vehicle)

    var id: String {
        switch self {
        case .alert(let a): return "a-" + a.id
        case .place(let p): return "p-" + p.id
        case .vehicle(let v): return "v-" + v.id
        }
    }

    var coordinate: CLLocationCoordinate2D {
        switch self {
        case .alert(let a): return CLLocationCoordinate2D(latitude: a.lat, longitude: a.lng)
        case .place(let p): return CLLocationCoordinate2D(latitude: p.lat, longitude: p.lng)
        case .vehicle(let v): return CLLocationCoordinate2D(latitude: v.lat, longitude: v.lng)
        }
    }

    var title: String {
        switch self {
        case .alert(let a): return a.title
        case .place(let p): return p.name
        case .vehicle(let v): return v.name.isEmpty ? Self.vehicleLabel(v.kind) : v.name
        }
    }

    var distanceKm: Double {
        switch self {
        case .alert(let a): return a.distanceKm
        case .place(let p): return p.distanceKm
        case .vehicle: return 0
        }
    }

    var symbol: String { Self.symbol(for: self) }
    var color: Color { Self.color(for: self) }

    var category: String {
        switch self {
        case .alert(let a):
            switch a.kind {
            case "road": return "DOPRAVA"
            case "radiation": return "RADIÁCIA"
            case "earthquake": return "ZEMETRASENIE"
            case "news": return "SPRÁVY"
            case "conflict": return "KONFLIKT"
            case "weather": return "POČASIE"
            case "wildfire": return "POŽIAR"
            case "jamming": return "RUŠENIE GPS"
            default: return a.kind.uppercased()
            }
        case .place(let p): return Self.placeLabel(p.kind)
        case .vehicle(let v): return Self.vehicleLabel(v.kind)
        }
    }

    static func vehicleLabel(_ kind: String) -> String {
        switch kind {
        case "military": return "VOJENSKÉ LIETADLO"
        case "jet": return "SÚKROMNÝ JET"
        case "aircraft": return "LIETADLO"
        case "train": return "VLAK"
        case "ship": return "LOĎ"
        case "bus": return "AUTOBUS"
        case "tram": return "ELEKTRIČKA"
        default: return kind.uppercased()
        }
    }

    static func placeLabel(_ kind: String) -> String {
        switch kind {
        case "hospital": return "NEMOCNICA"
        case "pharmacy": return "LEKÁREŇ"
        case "fire": return "HASIČI"
        case "embassy": return "VEĽVYSLANECTVO"
        case "fuel": return "ČERPACIA STANICA"
        case "charger": return "NABÍJAČKA"
        case "parcel": return "VÝDAJNÝ BOX"
        case "rest": return "ODPOČÍVADLO"
        case "wc": return "WC"
        case "truckpark": return "PARKOVISKO PRE KAMIÓNY"
        case "bay": return "NÚDZOVÝ ZÁLIV"
        case "speedcam": return "RÝCHLOSTNÝ RADAR"
        case "police": return "POLÍCIA"
        case "roadweather": return "CESTNÁ METEOSTANICA"
        case "base": return "VOJENSKÁ ZÁKLADŇA"
        case "volcano": return "SOPKA"
        default: return kind.uppercased()
        }
    }

    static func symbol(for item: MapItem) -> String {
        switch item {
        case .alert(let a):
            switch a.kind {
            case "road": return a.subtype == "closure" ? "xmark.octagon.fill" : "exclamationmark.triangle.fill"
            case "radiation": return "atom"
            case "earthquake": return "waveform.path.ecg"
            case "news": return "newspaper.fill"
            case "conflict": return "exclamationmark.shield.fill"
            case "weather": return "cloud.bolt.fill"
            case "wildfire": return "flame.fill"
            case "jamming": return "location.slash.fill"
            default: return "exclamationmark.circle.fill"
            }
        case .place(let p): return placeSymbol(p.kind)
        case .vehicle(let v):
            switch v.kind {
            case "train": return "tram.fill"
            case "ship": return "ferry.fill"
            case "bus": return "bus.fill"
            case "tram": return "lightrail.fill"
            default: return "airplane"
            }
        }
    }

    /// Parcel locker colour per carrier, the same as on the web map.
    static func parcelColor(_ carrier: String) -> Color {
        switch carrier {
        case "packeta": return Color(red: 0.88, green: 0.11, blue: 0.28)
        case "sps": return Color(red: 0.15, green: 0.39, blue: 0.92)
        case "gls": return Color(red: 0.98, green: 0.80, blue: 0.08)
        case "alza": return Color(red: 0.09, green: 0.64, blue: 0.29)
        case "posta": return Color(red: 0.96, green: 0.62, blue: 0.04)
        case "dpd": return Color(red: 0.86, green: 0.25, blue: 0.25)
        default: return Theme.dim
        }
    }

    static func placeSymbol(_ kind: String) -> String {
        switch kind {
        case "hospital": return "cross.case.fill"
        case "pharmacy": return "pills.fill"
        case "fire": return "flame.fill"
        case "embassy": return "flag.fill"
        case "fuel": return "fuelpump.fill"
        case "charger": return "bolt.car.fill"
        case "parcel": return "shippingbox.fill"
        case "rest": return "cup.and.saucer.fill"
        case "wc": return "toilet.fill"
        case "truckpark": return "truck.box.fill"
        case "bay": return "car.side.fill"
        case "speedcam": return "camera.fill"
        case "police": return "shield.fill"
        case "roadweather": return "thermometer.medium"
        case "base": return "star.fill"
        case "volcano": return "mountain.2.fill"
        default: return "mappin"
        }
    }

    static func color(for item: MapItem) -> Color {
        switch item {
        case .alert(let a):
            return a.kind == "news" ? (a.severity == "high" ? Theme.red : Theme.violet) : Theme.severity(a.severity)
        case .place(let p):
            switch p.kind {
            case "hospital": return p.emergency == true ? Theme.red : Theme.cyan
            case "pharmacy": return Theme.green
            case "fire": return Theme.orange
            case "embassy": return Theme.violet
            case "fuel": return Theme.amber
            case "charger": return Theme.cyan
            case "parcel": return p.detail == "mimo prevádzky" ? Theme.dim : Self.parcelColor(p.subtype)
            case "rest": return Theme.green
            case "wc": return Theme.cyan
            case "truckpark": return Color(red: 0.35, green: 0.55, blue: 1)
            case "bay": return Theme.orange
            case "speedcam": return Theme.red
            case "police": return Color(red: 0.35, green: 0.55, blue: 1)
            case "roadweather":
                guard let t = p.temperatureC else { return Theme.dim }
                return t <= 0 ? Color(red: 0.55, green: 0.8, blue: 1) : Theme.dim
            case "base": return Theme.orange
            case "volcano": return Theme.red
            default: return Theme.dim
            }
        case .vehicle(let v):
            switch v.kind {
            case "military": return Theme.red
            case "jet": return Theme.violet
            case "aircraft": return Theme.cyan
            case "train": return Theme.amber
            case "ship": return Theme.green
            case "bus": return Theme.violet
            case "tram": return Theme.amber
            default: return Theme.dim
            }
        }
    }

    /// Aircraft and ships point where they head (the airplane symbol points east, i.e. 90°).
    var rotation: Angle {
        guard case .vehicle(let v) = self, let h = v.heading, v.kind != "train" else { return .zero }
        return .degrees(v.kind == "ship" ? 0 : h - 90)
    }
}

extension Double {
    var kmText: String { self < 1 ? "\(Int(self * 1000)) m" : String(format: "%.1f km", self) }
}
