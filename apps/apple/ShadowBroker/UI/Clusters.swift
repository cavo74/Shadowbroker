import CoreLocation
import MapKit
import SwiftUI

/// Pins close together at the current zoom, drawn as one numbered pin.
struct PinCluster: Identifiable {
    let id: String
    let items: [MapItem]

    var coordinate: CLLocationCoordinate2D {
        let lat = items.map(\.coordinate.latitude).reduce(0, +) / Double(items.count)
        let lon = items.map(\.coordinate.longitude).reduce(0, +) / Double(items.count)
        return CLLocationCoordinate2D(latitude: lat, longitude: lon)
    }

    /// The most severe item decides the colour.
    var lead: MapItem { items.min { $0.rank < $1.rank }! }

    var region: MKCoordinateRegion {
        let lats = items.map(\.coordinate.latitude), lons = items.map(\.coordinate.longitude)
        let span = MKCoordinateSpan(latitudeDelta: max(0.01, (lats.max()! - lats.min()!) * 1.6),
                                    longitudeDelta: max(0.01, (lons.max()! - lons.min()!) * 1.6))
        return MKCoordinateRegion(center: coordinate, span: span)
    }

    /// Groups items into a grid of about 8 x 6 cells over the visible region.
    static func make(_ items: [MapItem], span: MKCoordinateSpan, enabled: Bool) -> [PinCluster] {
        guard enabled else { return items.map { PinCluster(id: $0.id, items: [$0]) } }
        let cellLat = max(span.latitudeDelta / 9, 0.0005)
        let cellLon = max(span.longitudeDelta / 6, 0.0005)
        var cells: [String: [MapItem]] = [:]
        var order: [String] = []
        for item in items {
            let key = "\(Int(floor(item.coordinate.latitude / cellLat)))_\(Int(floor(item.coordinate.longitude / cellLon)))"
            if cells[key] == nil { order.append(key) }
            cells[key, default: []].append(item)
        }
        return order.map { key in
            let members = cells[key]!
            return PinCluster(id: members.count == 1 ? members[0].id : "c-\(key)-\(members.count)", items: members)
        }
    }
}

extension MapItem {
    /// Lower is more important: alerts by severity, then places.
    var rank: Int {
        switch self {
        case .alert(let a):
            return ["critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4][a.severity] ?? 4
        case .place: return 5
        case .vehicle: return 6
        }
    }
}

struct ClusterPin: View {
    let count: Int
    let color: Color

    var body: some View {
        ZStack {
            Circle().fill(color.opacity(0.3)).frame(width: 42, height: 42).blur(radius: 5)
            Circle().fill(Color.black.opacity(0.82)).frame(width: 32, height: 32)
                .overlay(Circle().stroke(color, lineWidth: 2))
            Text("\(count)").font(Theme.mono(12, .bold)).foregroundStyle(color)
        }
        .shadow(color: color.opacity(0.8), radius: 6)
    }
}
