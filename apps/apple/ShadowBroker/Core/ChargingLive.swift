#if os(iOS)
import ActivityKit
import Foundation

/// Starts a Live Activity when the car starts charging, keeps it current and ends it when charging stops.
@MainActor
enum ChargingLive {
    private static let d = UserDefaults.standard

    static var enabled: Bool {
        get { d.object(forKey: "chargingLive") as? Bool ?? true }
        set {
            d.set(newValue, forKey: "chargingLive")
            if !newValue { Task { await endAll(final: nil) } }
        }
    }

    /// The first reading of this charge: (soc, time), for the pace.
    private static var start: (soc: Double, at: Date)? {
        get {
            guard let soc = d.object(forKey: "chargeStartSoc") as? Double,
                  let at = d.object(forKey: "chargeStartAt") as? Date else { return nil }
            return (soc, at)
        }
        set {
            d.set(newValue?.soc, forKey: "chargeStartSoc")
            d.set(newValue?.at, forKey: "chargeStartAt")
        }
    }

    static func update(_ cars: [Car]) async {
        guard let car = cars.first(where: { $0.batterySoc != nil }), let soc = car.batterySoc else { return }
        let activities = Activity<ChargingAttributes>.activities
        guard car.charging == true, enabled else {
            start = nil
            if !activities.isEmpty {
                await endAll(final: .init(soc: soc, rangeKm: car.evRangeKm ?? car.rangeKm, charging: false,
                                          fullAt: nil, updated: Date()))
            }
            return
        }
        let now = Date()
        if start == nil || soc < (start?.soc ?? 0) { start = (soc, now) }
        var fullAt: Date?
        if let s = start, soc > s.soc, now.timeIntervalSince(s.at) > 300 {
            let perSecond = (soc - s.soc) / now.timeIntervalSince(s.at)
            fullAt = now.addingTimeInterval((100 - soc) / perSecond)
        }
        let state = ChargingAttributes.ContentState(soc: soc, rangeKm: car.evRangeKm ?? car.rangeKm, charging: true,
                                                     fullAt: fullAt, updated: now)
        let content = ActivityContent(state: state, staleDate: now.addingTimeInterval(30 * 60))
        if let current = activities.first {
            await current.update(content)
        } else if ActivityAuthorizationInfo().areActivitiesEnabled {
            _ = try? Activity.request(attributes: ChargingAttributes(carName: car.name, lat: car.lat, lon: car.lng),
                                      content: content)
        }
    }

    private static func endAll(final: ChargingAttributes.ContentState?) async {
        for a in Activity<ChargingAttributes>.activities {
            let content = final.map { ActivityContent(state: $0, staleDate: nil) }
            await a.end(content, dismissalPolicy: .after(Date().addingTimeInterval(15 * 60)))
        }
    }
}
#endif
