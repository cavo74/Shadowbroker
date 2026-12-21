import Foundation

/// Weather, the car and the family for the widgets; the app writes it after each refresh into
/// the shared app group, the widgets only read it.
struct StatusSnapshot: Codable {
    struct WeatherPart: Codable {
        let temp: Double?
        let summary: String
        let code: Int?
        let isDay: Bool
        let min: Double?
        let max: Double?
        let district: String?
        let warning: String?
        let warningLevel: Int?
    }

    struct CarPart: Codable {
        let name: String
        let state: String
        /// alarm, moving or ok
        let tone: String
        let fuelPct: Double?
        let batterySoc: Double?
        let rangeKm: Double?
        let charging: Bool
        let distanceKm: Double?
        let lat: Double
        let lon: Double
        let updated: Date?
    }

    struct Member: Codable, Hashable {
        let name: String
        let initials: String
        let color: String?
        let place: String
        let battery: Double?
        let lat: Double
        let lon: Double
        let updated: Date?
    }

    var updated: Date
    var weather: WeatherPart?
    var car: CarPart?
    var family: [Member]

    private static let key = "statusSnapshot"

    static func load() -> StatusSnapshot? {
        guard let data = UserDefaults(suiteName: WidgetSnapshot.appGroup)?.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(StatusSnapshot.self, from: data)
    }

    func save() {
        guard let data = try? JSONEncoder().encode(self) else { return }
        UserDefaults(suiteName: WidgetSnapshot.appGroup)?.set(data, forKey: Self.key)
    }

    static let preview = StatusSnapshot(
        updated: Date(),
        weather: WeatherPart(temp: 3.4, summary: "Zamračené", code: 3, isDay: true, min: -1, max: 5,
                             district: "Nitra", warning: "Poľadovica", warningLevel: 2),
        car: CarPart(name: "Moje auto", state: "ZAMKNUTÉ", tone: "ok", fuelPct: 62, batterySoc: 80, rangeKm: 540,
                     charging: false, distanceKm: 0.3, lat: 48.31, lon: 18.09, updated: Date()),
        family: [Member(name: "Člen rodiny", initials: "ČR", color: "#a78bfa", place: "Domov", battery: 74,
                        lat: 48.3, lon: 18.08, updated: Date())])
}

/// Links from the widgets into the app.
enum AppLink {
    static func focus(_ lat: Double, _ lon: Double) -> URL {
        URL(string: "shadowbroker://map?lat=\(lat)&lon=\(lon)")!
    }
    static let overview = URL(string: "shadowbroker://overview")!
}

enum WeatherSymbol {
    /// SF Symbol for a WMO weather code.
    static func name(_ code: Int?, day: Bool = true) -> String {
        switch code ?? -1 {
        case 0: return day ? "sun.max.fill" : "moon.stars.fill"
        case 1, 2: return day ? "cloud.sun.fill" : "cloud.moon.fill"
        case 3: return "cloud.fill"
        case 45, 48: return "cloud.fog.fill"
        case 51...57: return "cloud.drizzle.fill"
        case 61...67, 80...82: return "cloud.rain.fill"
        case 71...77, 85, 86: return "cloud.snow.fill"
        case 95...99: return "cloud.bolt.rain.fill"
        default: return "thermometer.medium"
        }
    }
}
