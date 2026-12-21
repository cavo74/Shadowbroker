import Foundation

/// Destinations used recently on the phone; CarPlay offers them, since it has no keyboard.
enum RecentDestinations {
    private static let key = "recentDestinations"
    private static let defaults = ["Viedeň", "Praha", "Budapešť", "Košice"]

    static var all: [String] {
        UserDefaults.standard.stringArray(forKey: key) ?? defaults
    }

    static func add(_ destination: String) {
        let text = destination.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return }
        var list = all.filter { $0.caseInsensitiveCompare(text) != .orderedSame }
        list.insert(text, at: 0)
        UserDefaults.standard.set(Array(list.prefix(8)), forKey: key)
    }
}

enum Trips {
    /// Checks a trip from the current position (the server takes "lat,lon" as an origin).
    @MainActor
    static func check(to destination: String, from origin: String? = nil) async throws -> TripCheck {
        await Session.shared.syncCookies()
        let c = LocationProvider.shared.coordinate
        let from = origin?.isEmpty == false ? origin! : String(format: "%.5f,%.5f", c.latitude, c.longitude)
        let result = try await APIClient.shared.tripCheck(origin: from, destination: destination)
        RecentDestinations.add(destination)
        return result
    }
}
