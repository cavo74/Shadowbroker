import Foundation
import UserNotifications
#if os(iOS)
import UIKit
#endif

/// Push notifications from the server (APNs): the device token and preferences go to
/// `/api/app/push/register`, and the server sends what is new even when the app is closed.
/// Needs a paid Apple Developer account (the aps-environment entitlement); without it
/// registering fails quietly and the app keeps its own local notifications.
@MainActor
final class PushManager: NSObject, ObservableObject {
    static let shared = PushManager()

    @Published private(set) var token: String?
    /// The server accepted the token and has an APNs key: local alert notifications step aside.
    @Published private(set) var active = UserDefaults.standard.bool(forKey: "pushActive")

    private struct Answer: Decodable { let ok: Bool; let pushConfigured: Bool }

    func start() {
        #if os(iOS)
        UNUserNotificationCenter.current().delegate = self
        guard Notifier.enabled else { return }
        UIApplication.shared.registerForRemoteNotifications()
        #endif
    }

    func didRegister(_ deviceToken: Data) {
        token = deviceToken.map { String(format: "%02x", $0) }.joined()
        Task { await sync() }
    }

    func didFail(_ error: Error) {
        setActive(false)
    }

    /// Sends the token, the user's choices and the last position to the server.
    func sync() async {
        guard let token, Notifier.enabled else { return }
        let settings = LayerSettings.shared
        let c = LocationProvider.shared.coordinate
        #if DEBUG
        let env = "development"
        #else
        let env = "production"
        #endif
        let prefs: [String: Any] = [
            "radius_km": settings.radiusKm,
            "hidden": settings.effectiveHidden,
            "places": SavedPlaces.shared.all.map { ["name": $0.name, "lat": $0.lat, "lon": $0.lon] },
            "muted_family": Array(Watch.muted),
            "car": Watch.carOn,
            "family": Watch.familyOn,
            "alerts": true,
            "weather": true,
        ]
        do {
            let answer: Answer = try await APIClient.shared.post("api/app/push/register", json: [
                "token": token, "env": env, "prefs": prefs, "lat": c.latitude, "lon": c.longitude,
            ])
            setActive(answer.ok && answer.pushConfigured)
        } catch {
            // Keep the previous state; the next refresh tries again.
        }
    }

    private func setActive(_ on: Bool) {
        active = on
        UserDefaults.standard.set(on, forKey: "pushActive")
    }
}

extension PushManager: UNUserNotificationCenterDelegate {
    /// Show banners while the app is open too.
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound, .list])
    }

    /// Tapping a notification with a position opens the map there.
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        let lat = (info["lat"] as? NSNumber)?.doubleValue
        let lon = (info["lon"] as? NSNumber)?.doubleValue
        Task { @MainActor in
            if let lat, let lon, let model = AppModel.current {
                model.tab = .map
                model.send(.focus(lat, lon))
            }
            completionHandler()
        }
    }
}

#if os(iOS)
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        Task { @MainActor in PushManager.shared.start() }
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { @MainActor in PushManager.shared.didRegister(deviceToken) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Task { @MainActor in PushManager.shared.didFail(error) }
    }
}
#endif
