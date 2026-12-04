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
        if granted { scheduleBackgroundRefresh() }
        return granted
    }

    static func disable() { enabled = false }

    static func isSerious(_ a: Alert) -> Bool {
        a.severity == "critical" || a.severity == "high" || a.subtype == "anomaly"
    }

    static func process(_ response: NearbyResponse) {
        guard enabled else { return }
        let settings = LayerSettings.shared
        let serious = response.alerts.filter { isSerious($0) && settings.shows($0.kind) && $0.planned != true }
        var seen = Set(UserDefaults.standard.stringArray(forKey: seenKey) ?? [])
        let fresh = serious.filter { !seen.contains($0.id) }
        seen.formUnion(serious.map(\.id))
        UserDefaults.standard.set(Array(seen.suffix(800)), forKey: seenKey)
        guard UserDefaults.standard.bool(forKey: primedKey) else {
            UserDefaults.standard.set(true, forKey: primedKey)
            return
        }
        for a in fresh.prefix(3) { post(a) }
        if fresh.count > 3 { postSummary(fresh.count - 3) }
    }

    private static func post(_ a: Alert) {
        let content = UNMutableNotificationContent()
        content.title = MapItem.alert(a).category + " · " + Theme.severityLabel(a.severity)
        content.body = "\(a.title) (\(a.distanceKm.kmText))"
        content.sound = .default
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
        if let response = try? await APIClient.shared.nearby(lat: c.latitude, lon: c.longitude,
                                                             radiusKm: LayerSettings.shared.radiusKm) {
            process(response)
            WidgetBridge.publish(response, radiusKm: LayerSettings.shared.radiusKm)
        }
    }
}
