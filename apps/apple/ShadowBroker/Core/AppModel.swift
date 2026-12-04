import CoreLocation
import Foundation

@MainActor
final class AppModel: ObservableObject {
    @Published var nearby: NearbyResponse?
    @Published var updated: Date?
    @Published var error: String?
    @Published var loading = false
    private(set) var center = CLLocationCoordinate2D(latitude: Config.fallbackLatitude, longitude: Config.fallbackLongitude)

    func refresh(around point: CLLocationCoordinate2D? = nil, radiusKm: Double? = nil) async {
        if let point { center = point }
        loading = true
        defer { loading = false }
        await Session.shared.syncCookies()
        do {
            nearby = try await APIClient.shared.nearby(lat: center.latitude, lon: center.longitude,
                                                       radiusKm: radiusKm ?? LayerSettings.shared.radiusKm)
            updated = Date()
            error = nil
            if let nearby { Notifier.process(nearby) }
        } catch APIError.notSignedIn {
            error = APIError.notSignedIn.errorDescription
            Session.shared.requireLogin()
        } catch {
            self.error = error.localizedDescription
        }
    }
}
