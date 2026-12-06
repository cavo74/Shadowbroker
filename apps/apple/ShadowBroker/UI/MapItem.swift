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
            case "road": return "Doprava"
            case "radiation": return "Radiácia"
            case "earthquake": return "Zemetrasenie"
            case "news": return "Správy"
            case "conflict": return "Konflikt"
            case "weather": return "Počasie"
            case "wildfire": return "Požiar"
            case "jamming": return "Rušenie GPS"
            default: return a.kind.capitalized
            }
        case .place(let p): return Self.placeLabel(p.kind)
        case .vehicle(let v): return Self.vehicleLabel(v.kind)
        }
    }

    static func vehicleLabel(_ kind: String) -> String {
        switch kind {
        case "military": return "Vojenské lietadlo"
        case "jet": return "Súkromný jet"
        case "aircraft": return "Lietadlo"
        case "train": return "Vlak"
        case "ship": return "Loď"
        case "bus": return "Autobus"
        case "tram": return "Električka"
        default: return kind.capitalized
        }
    }

    static func placeLabel(_ kind: String) -> String {
        switch kind {
        case "hospital": return "Nemocnica"
        case "pharmacy": return "Lekáreň"
        case "fire": return "Hasiči"
        case "embassy": return "Veľvyslanectvo"
        case "fuel": return "Čerpacia stanica"
        case "charger": return "Nabíjačka"
        case "parcel": return "Výdajný box"
        case "rest": return "Odpočívadlo"
        case "wc": return "WC"
        case "truckpark": return "Parkovisko pre kamióny"
        case "bay": return "Núdzový záliv"
        case "speedcam": return "Rýchlostný radar"
        case "police": return "Polícia"
        case "roadweather": return "Cestná meteostanica"
        case "base": return "Vojenská základňa"
        case "volcano": return "Sopka"
        default: return kind.capitalized
        }
    }

    /// The layer the item belongs to, as in the layer settings.
    var kind: String {
        switch self {
        case .alert(let a): return a.kind
        case .place(let p): return p.kind
        case .vehicle(let v): return v.kind
        }
    }

    /// The same symbol as the item's layer in the layer settings.
    static func symbol(for item: MapItem) -> String {
        LayerSettings.kind(item.kind)?.symbol ?? "exclamationmark.circle.fill"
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

    static func placeSymbol(_ kind: String) -> String { LayerSettings.kind(kind)?.symbol ?? "mappin" }

    /// Each layer's colour, shared by its map pins and its row in the layer settings.
    static func kindColor(_ kind: String) -> Color {
        switch kind {
        case "speedcam", "hospital", "volcano", "conflict", "frontline", "military": return Theme.red
        case "police", "truckpark": return Color(red: 0.35, green: 0.55, blue: 1)
        case "roadweather": return Color(red: 0.55, green: 0.8, blue: 1)
        case "road", "fuel", "train", "tram", "weather", "jamming", "parcel": return Theme.amber
        case "fire", "wildfire", "earthquake", "base", "bay": return Theme.orange
        case "bus", "jet", "embassy", "news": return Theme.violet
        case "pharmacy", "ship", "family", "radiation", "rest": return Theme.green
        default: return Theme.cyan
        }
    }

    /// The layer's colour; a serious alert turns red or orange, and a few places show their state.
    static func color(for item: MapItem) -> Color {
        switch item {
        case .alert(let a):
            return ["critical", "high"].contains(a.severity) ? Theme.severity(a.severity) : kindColor(a.kind)
        case .place(let p):
            switch p.kind {
            case "parcel": return p.detail == "mimo prevádzky" ? Theme.dim : Self.parcelColor(p.subtype)
            case "roadweather": return (p.temperatureC ?? 1) <= 0 ? kindColor(p.kind) : Theme.dim
            default: return kindColor(p.kind)
            }
        case .vehicle(let v): return kindColor(v.kind)
        }
    }

    /// Aircraft point where they head (the airplane symbol points east, i.e. 90°). Buses, trams,
    /// trains and ships are drawn side on, so turning them would only tilt them.
    var rotation: Angle {
        guard case .vehicle(let v) = self, let h = v.heading, ["aircraft", "military", "jet"].contains(v.kind) else { return .zero }
        return .degrees(h - 90)
    }
}

extension Double {
    var kmText: String { self < 1 ? "\(Int(self * 1000)) m" : String(format: "%.1f km", self) }
}
