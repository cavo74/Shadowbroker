import Foundation
import UserNotifications
#if os(iOS)
import BackgroundTasks
#endif

/// Local notifications for new serious alerts around the user: closures, high severity
/// reports, radiation anomalies. The first check after turning it on only remembers what
/// is already there, so turning it on does not flood the phone.
@MainActor
enum Notifier {
    static let refreshTaskID = "sk.vytlacmi.shadowbroker.refresh"
    private static let seenKey = "notifiedAlertIDs"
    private static let primedKey = "notifyPrimed"

    static var enabled: Bool {
        get { UserDefaults.standard.bool(forKey: "notifyEnabled") }
        set { UserDefaults.standard.set(newValue, forKey: "notifyEnabled") }
    }

    /// Asks for permission; returns whether notifications may be shown.
    static func enable() async -> Bool {
        let granted = (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])) ?? false
        enabled = granted
        UserDefaults.standard.set(false, forKey: primedKey)
        if granted {
            scheduleBackgroundRefresh()
            PushManager.shared.start()
        }
        return granted
    }

    static func disable() { enabled = false }

    static func isSerious(_ a: Alert) -> Bool {
        a.severity == "critical" || a.severity == "high" || a.subtype == "anomaly"
    }

    static func process(_ response: NearbyResponse) {
        process(response.alerts.map { ($0, nil) })
    }

    /// `near` names the saved place an alert was found around (nil: around the user).
    static func process(_ found: [(alert: Alert, near: String?)]) {
        // With server push on, the server sends these; avoid doubles.
        guard enabled, !PushManager.shared.active else { return }
        let settings = LayerSettings.shared
        var places: [String: String] = [:]
        for f in found where places[f.alert.id] == nil { places[f.alert.id] = f.near ?? "" }
        var unique = Set<String>()
        let serious = found.map(\.alert).filter {
            isSerious($0) && settings.shows($0.kind) && $0.planned != true && unique.insert($0.id).inserted
        }
        var seen = Set(UserDefaults.standard.stringArray(forKey: seenKey) ?? [])
        let fresh = serious.filter { !seen.contains($0.id) }
        seen.formUnion(serious.map(\.id))
        UserDefaults.standard.set(Array(seen.suffix(800)), forKey: seenKey)
        guard UserDefaults.standard.bool(forKey: primedKey) else {
            UserDefaults.standard.set(true, forKey: primedKey)
            return
        }
        for a in fresh.prefix(3) { post(a, near: places[a.id] ?? "") }
        if fresh.count > 3 { postSummary(fresh.count - 3) }
    }

    static func post(title: String, body: String, id: String) {
        guard enabled, !PushManager.shared.active else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    private static func post(_ a: Alert, near: String) {
        let content = UNMutableNotificationContent()
        content.title = MapItem.alert(a).category + " · " + Theme.severityLabel(a.severity)
        content.body = "\(a.title) (\(a.distanceKm.kmText)" + (near.isEmpty ? ")" : " od \(near))")
        content.sound = .default
        content.userInfo = ["lat": a.lat, "lon": a.lng]
        let request = UNNotificationRequest(identifier: "alert-\(a.id)", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }

    private static func postSummary(_ more: Int) {
        let content = UNMutableNotificationContent()
        content.title = "ShadowBroker"
        content.body = "Ďalších \(more) nových upozornení v okolí."
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "summary-\(Date().timeIntervalSince1970)",
                                                                    content: content, trigger: nil))
    }

    /// Runs for notifications and to keep the widget fresh.
    static func scheduleBackgroundRefresh() {
        #if os(iOS)
        let request = BGAppRefreshTaskRequest(identifier: refreshTaskID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(request)
        #endif
    }

    /// Background check from the last known position (no location updates in the background).
    static func backgroundCheck() async {
        scheduleBackgroundRefresh()
        await Session.shared.syncCookies()
        let c = LocationProvider.shared.coordinate
        var found: [(alert: Alert, near: String?)] = []
        if let response = try? await APIClient.shared.nearby(lat: c.latitude, lon: c.longitude,
                                                             radiusKm: LayerSettings.shared.radiusKm) {
            found += response.alerts.map { ($0, nil) }
            WidgetBridge.publish(response, radiusKm: LayerSettings.shared.radiusKm)
        }
        for place in SavedPlaces.shared.all {
            if let r = try? await APIClient.shared.nearby(lat: place.lat, lon: place.lon, radiusKm: SavedPlaces.radiusKm) {
                found += r.alerts.map { ($0, place.name) }
            }
        }
        process(found)
        let cars = try? await APIClient.shared.cars()
        if let cars {
            Watch.cars(cars)
            #if os(iOS)
            await ChargingLive.update(cars)
            #endif
        }
        let family = try? await APIClient.shared.family()
        if let family { Watch.family(family.events ?? []) }
        let weather = try? await APIClient.shared.weather(lat: c.latitude, lon: c.longitude)
        WidgetBridge.publishStatus(weather: weather, cars: cars, family: family?.members)
    }
}
