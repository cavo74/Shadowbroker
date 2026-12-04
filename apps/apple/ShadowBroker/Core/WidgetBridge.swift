import Foundation
#if canImport(WidgetKit)
import WidgetKit
#endif

/// Hands the latest nearby data to the home screen widget.
enum WidgetBridge {
    static func publish(_ response: NearbyResponse, radiusKm: Double) {
        #if os(iOS)
        let serious = response.alerts.filter { $0.severity == "critical" || $0.severity == "high" }
        let station = response.radiationStations?.first
        WidgetSnapshot(
            updated: Date(),
            radiusKm: radiusKm,
            critical: response.alerts.filter { $0.severity == "critical" }.count,
            high: response.alerts.filter { $0.severity == "high" }.count,
            total: response.alerts.count,
            top: serious.prefix(3).map {
                WidgetSnapshot.Item(title: $0.title, category: MapItem.alert($0).category,
                                    severity: $0.severity, distanceKm: $0.distanceKm)
            },
            radiationUsvH: station?.usvH,
            radiationAnomaly: response.radiationStations?.contains { $0.anomaly } ?? false
        ).save()
        WidgetCenter.shared.reloadAllTimelines()
        #endif
    }
}
