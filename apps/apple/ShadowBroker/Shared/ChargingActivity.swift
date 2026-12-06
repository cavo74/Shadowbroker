#if os(iOS)
import ActivityKit
import Foundation

/// The car's charging on the lock screen and in the Dynamic Island.
struct ChargingAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var soc: Double
        var rangeKm: Double?
        var charging: Bool
        /// When the battery is full at the current pace, once two readings tell the pace.
        var fullAt: Date?
        var updated: Date
    }

    let carName: String
    let lat: Double
    let lon: Double
}
#endif
