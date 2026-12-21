import Combine
import CoreLocation
import Foundation
import MapKit
import SwiftUI

@MainActor
final class AppModel: ObservableObject {
    /// The app's model, for notification taps that arrive outside the view tree.
    static weak var current: AppModel?

    init() { Self.current = self }
    @Published var nearby: NearbyResponse?
    @Published var updated: Date?
    @Published var error: String?
    @Published var loading = false
    /// What the map shows: everything inside the visible region, the whole world when zoomed out.
    @Published var mapData: NearbyResponse?
    private var mapTask: Task<Void, Never>?
    @Published var tab: AppTab = .map
    /// The pin shown in the Mac inspector.
    @Published var inspected: MapItem?
    @Published var cars: [Car] = []

    @Published var weather: Weather?
    /// The town around the centre, for the map's "around you" card.
    @Published var placeName: String?
    private var namedCenter: CLLocation?

    private func nameCenter() async {
        let here = CLLocation(latitude: center.latitude, longitude: center.longitude)
        if let last = namedCenter, last.distance(from: here) < 2000, placeName != nil { return }
        namedCenter = here
        let mark = try? await CLGeocoder().reverseGeocodeLocation(here).first
        if let name = mark?.locality ?? mark?.subAdministrativeArea { placeName = name }
    }
    /// Occupied areas in Ukraine, refreshed every half hour at most.
    @Published var frontline: [FrontArea] = []
    private var frontlineLoaded: Date?

    func loadFrontline() async {
        if let at = frontlineLoaded, Date().timeIntervalSince(at) < 1800 { return }
        if let areas = try? await APIClient.shared.frontline() {
            frontline = areas
            frontlineLoaded = Date()
        }
    }
    @Published var family: [FamilyMember] = []
    @Published var familyEvents: [FamilyEvent] = []
    /// A family member's path drawn on the map, until closed.
    @Published var trail: (name: String, color: Color, points: [CLLocationCoordinate2D])?

    /// The owner's car and family: small, refreshed with the map.
    func loadCars() async {
        if let list = try? await APIClient.shared.cars() {
            cars = list
            Watch.cars(list)
            #if os(iOS)
            await ChargingLive.update(list)
            #endif
        }
        if let r = try? await APIClient.shared.family() {
            family = r.members
            familyEvents = r.events ?? []
            Watch.family(familyEvents)
        }
        let c = LocationProvider.shared.coordinate
        if let w = try? await APIClient.shared.weather(lat: c.latitude, lon: c.longitude) { weather = w }
        WidgetBridge.publishStatus(weather: weather, cars: cars, family: family)
    }
    /// Menu and keyboard commands for the map screen.
    let commands = PassthroughSubject<MapCommand, Never>()

    func send(_ command: MapCommand) {
        if command == .settings { tab = .settings; return }
        if tab != .map, command != .refresh { tab = .map }
        commands.send(command)
        if command == .refresh { Task { await refresh() } }
    }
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
            Task { await nameCenter() }
            await loadCars()
            Task { await PushManager.shared.sync() }
            if let nearby {
                Notifier.process(nearby)
                WidgetBridge.publish(nearby, radiusKm: radiusKm ?? LayerSettings.shared.radiusKm)
            }
        } catch APIError.notSignedIn {
            error = APIError.notSignedIn.errorDescription
            Session.shared.requireLogin()
        } catch {
            self.error = error.localizedDescription
        }
    }

    func loadMap(_ region: MKCoordinateRegion) {
        mapTask?.cancel()
        mapTask = Task {
            try? await Task.sleep(nanoseconds: 300_000_000)  // wait until the map stops moving
            guard !Task.isCancelled else { return }
            let latHalf = region.span.latitudeDelta / 2, lonHalf = region.span.longitudeDelta / 2
            let south = max(-90, region.center.latitude - latHalf), north = min(90, region.center.latitude + latHalf)
            var west = region.center.longitude - lonHalf, east = region.center.longitude + lonHalf
            if region.span.longitudeDelta >= 359 { west = -180; east = 180 }
            if west < -180 { west += 360 }
            if east > 180 { east -= 360 }
            await Session.shared.syncCookies()
            do {
                let data = try await APIClient.shared.mapItems(south: south, west: west, north: north, east: east)
                guard !Task.isCancelled else { return }
                mapData = data
                updated = Date()
                error = nil
            } catch APIError.notSignedIn {
                Session.shared.requireLogin()
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled { self.error = error.localizedDescription }
            }
        }
    }
}
