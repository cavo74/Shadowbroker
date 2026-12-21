import Foundation

/// What the home screen widget shows; the app writes it after each refresh into the shared
/// app group, the widget only reads it (it has no sign-in of its own).
struct WidgetSnapshot: Codable {
    struct Item: Codable, Hashable {
        let title: String
        let category: String
        let severity: String
        let distanceKm: Double
    }

    let updated: Date
    let radiusKm: Double
    let critical: Int
    let high: Int
    let total: Int
    let top: [Item]
    let radiationUsvH: Double?
    let radiationAnomaly: Bool

    static let appGroup = "group.sk.vytlacmi.shadowbroker"
    private static let key = "widgetSnapshot"

    static func load() -> WidgetSnapshot? {
        guard let data = UserDefaults(suiteName: appGroup)?.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(WidgetSnapshot.self, from: data)
    }

    func save() {
        guard let data = try? JSONEncoder().encode(self) else { return }
        UserDefaults(suiteName: Self.appGroup)?.set(data, forKey: Self.key)
    }

    static let preview = WidgetSnapshot(
        updated: Date(), radiusKm: 40, critical: 2, high: 5, total: 12,
        top: [Item(title: "D1 Trnava – uzávierka", category: "DOPRAVA", severity: "critical", distanceKm: 12.4),
              Item(title: "I/51 práce na ceste", category: "DOPRAVA", severity: "high", distanceKm: 4.1)],
        radiationUsvH: 0.104, radiationAnomaly: false)
}
