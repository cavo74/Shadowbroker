import CoreLocation
import SwiftUI

/// Something on the map: an alert or a place.
enum MapItem: Identifiable, Hashable {
    case alert(Alert)
    case place(Place)

    var id: String {
        switch self {
        case .alert(let a): return "a-" + a.id
        case .place(let p): return "p-" + p.id
        }
    }

    var coordinate: CLLocationCoordinate2D {
        switch self {
        case .alert(let a): return CLLocationCoordinate2D(latitude: a.lat, longitude: a.lng)
        case .place(let p): return CLLocationCoordinate2D(latitude: p.lat, longitude: p.lng)
        }
    }

    var title: String {
        switch self {
        case .alert(let a): return a.title
        case .place(let p): return p.name
        }
    }

    var distanceKm: Double {
        switch self {
        case .alert(let a): return a.distanceKm
        case .place(let p): return p.distanceKm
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
            default: return a.kind.uppercased()
            }
        case .place(let p): return Self.placeLabel(p.kind)
        }
    }

    static func placeLabel(_ kind: String) -> String {
        switch kind {
        case "hospital": return "NEMOCNICA"
        case "pharmacy": return "LEKÁREŇ"
        case "fire": return "HASIČI"
        case "embassy": return "VEĽVYSLANECTVO"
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
            default: return "exclamationmark.circle.fill"
            }
        case .place(let p): return placeSymbol(p.kind)
        }
    }

    static func placeSymbol(_ kind: String) -> String {
        switch kind {
        case "hospital": return "cross.case.fill"
        case "pharmacy": return "pills.fill"
        case "fire": return "flame.fill"
        case "embassy": return "flag.fill"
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
            default: return Theme.dim
            }
        }
    }
}

extension Double {
    var kmText: String { self < 1 ? "\(Int(self * 1000)) m" : String(format: "%.1f km", self) }
}
