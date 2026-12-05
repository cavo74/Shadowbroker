import CoreLocation
import Foundation

/// Places the user cares about besides where they are: home, work, family. The overview and
/// notifications watch alerts around each of them.
struct SavedPlace: Codable, Identifiable, Hashable {
    var id = UUID()
    var name: String
    var lat: Double
    var lon: Double

    var coordinate: CLLocationCoordinate2D { CLLocationCoordinate2D(latitude: lat, longitude: lon) }
}

@MainActor
final class SavedPlaces: ObservableObject {
    static let shared = SavedPlaces()
    static let radiusKm: Double = 15
    private static let key = "savedPlaces"

    @Published private(set) var all: [SavedPlace] = []

    init() {
        if let data = UserDefaults.standard.data(forKey: Self.key),
           let list = try? JSONDecoder().decode([SavedPlace].self, from: data) {
            all = list
        }
    }

    func add(name: String, at c: CLLocationCoordinate2D) {
        let text = name.trimmingCharacters(in: .whitespaces)
        all.append(SavedPlace(name: text.isEmpty ? "Miesto" : text, lat: c.latitude, lon: c.longitude))
        save()
    }

    func remove(_ place: SavedPlace) {
        all.removeAll { $0.id == place.id }
        save()
    }

    private func save() {
        UserDefaults.standard.set(try? JSONEncoder().encode(all), forKey: Self.key)
    }
}

/// Favourite stops: their departures are shown wherever the user is.
@MainActor
final class FavoriteStops: ObservableObject {
    static let shared = FavoriteStops()
    private static let key = "favoriteStops"

    @Published private(set) var all: [Stop] = []

    init() {
        if let data = UserDefaults.standard.data(forKey: Self.key),
           let list = try? JSONDecoder().decode([Stop].self, from: data) {
            all = list
        }
    }

    func contains(_ stop: Stop) -> Bool { all.contains { $0.name == stop.name } }

    func toggle(_ stop: Stop) {
        if contains(stop) { all.removeAll { $0.name == stop.name } } else { all.append(stop) }
        UserDefaults.standard.set(try? JSONEncoder().encode(all), forKey: Self.key)
    }
}
