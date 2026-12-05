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

    /// Weather, the car and the family for the status widgets; parts not given keep their last value.
    @MainActor static func publishStatus(weather: Weather? = nil, cars: [Car]? = nil, family: [FamilyMember]? = nil) {
        #if os(iOS)
        let here = LocationProvider.shared.coordinate
        var s = StatusSnapshot.load() ?? StatusSnapshot(updated: Date(), weather: nil, car: nil, family: [])
        s.updated = Date()
        if let w = weather {
            let top = w.warnings.max { ($0.level ?? 0) < ($1.level ?? 0) }
            s.weather = .init(temp: w.temp, summary: w.summary, code: w.weatherCode, isDay: w.isDay ?? true,
                              min: w.days.first?.min, max: w.days.first?.max, district: w.district,
                              warning: top?.event, warningLevel: top?.level)
        }
        if let cars {
            s.car = cars.first.map { c in
                .init(name: c.name, state: c.stateText,
                      tone: c.alarm == true ? "alarm" : (c.moving == true || c.engineRunning == true) ? "moving" : "ok",
                      fuelPct: c.fuelPct, batterySoc: c.batterySoc, rangeKm: c.rangeKm ?? c.evRangeKm,
                      charging: c.charging == true, distanceKm: c.distanceKm(from: here),
                      lat: c.lat, lon: c.lng, updated: c.ageS.map { Date(timeIntervalSinceNow: -Double($0)) })
            }
        }
        if let family {
            s.family = family.map { m in
                .init(name: m.name, initials: m.initials, color: m.color, place: m.whereText, battery: m.battery,
                      lat: m.lat, lon: m.lng, updated: m.ageS.map { Date(timeIntervalSinceNow: -Double($0)) })
            }
        }
        s.save()
        WidgetCenter.shared.reloadAllTimelines()
        #endif
    }
}
