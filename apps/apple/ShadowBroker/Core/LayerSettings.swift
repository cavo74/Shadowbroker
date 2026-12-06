import Foundation
import SwiftUI

/// What the map and overview show, and how far around; kept between launches.
@MainActor
final class LayerSettings: ObservableObject {
    static let shared = LayerSettings()

    struct Kind: Identifiable {
        let id: String
        let title: String
        let symbol: String
    }

    static let alertKinds = [
        Kind(id: "road", title: "Doprava", symbol: "car.fill"),
        Kind(id: "radiation", title: "Radiácia", symbol: "atom"),
        Kind(id: "earthquake", title: "Zemetrasenia", symbol: "waveform.path.ecg"),
        Kind(id: "news", title: "Správy", symbol: "newspaper.fill"),
        Kind(id: "conflict", title: "Konflikty", symbol: "exclamationmark.shield.fill"),
        Kind(id: "weather", title: "Výstrahy počasia", symbol: "cloud.bolt.fill"),
        Kind(id: "wildfire", title: "Požiare", symbol: "flame.fill"),
        Kind(id: "jamming", title: "Rušenie GPS", symbol: "location.slash.fill"),
        Kind(id: "frontline", title: "Front na Ukrajine", symbol: "flag.2.crossed.fill"),
    ]
    static let vehicleKinds = [
        Kind(id: "car", title: "Moje auto", symbol: "car.side.fill"),
        Kind(id: "family", title: "Rodina", symbol: "person.2.fill"),
        Kind(id: "military", title: "Vojenské lietadlá", symbol: "airplane"),
        Kind(id: "jet", title: "Súkromné jety", symbol: "airplane"),
        Kind(id: "aircraft", title: "Dopravné lietadlá", symbol: "airplane"),
        Kind(id: "train", title: "Vlaky", symbol: "tram.fill"),
        Kind(id: "ship", title: "Lode", symbol: "ferry.fill"),
        Kind(id: "bus", title: "Autobusy", symbol: "bus.fill"),
        Kind(id: "tram", title: "Električky", symbol: "lightrail.fill"),
    ]
    static let placeKinds = [
        Kind(id: "hospital", title: "Nemocnice", symbol: "cross.case.fill"),
        Kind(id: "pharmacy", title: "Lekárne", symbol: "pills.fill"),
        Kind(id: "fire", title: "Hasiči", symbol: "flame.fill"),
        Kind(id: "embassy", title: "Veľvyslanectvá", symbol: "flag.fill"),
        Kind(id: "fuel", title: "Pumpy", symbol: "fuelpump.fill"),
        Kind(id: "charger", title: "Nabíjačky", symbol: "bolt.car.fill"),
        Kind(id: "parcel", title: "Výdajné boxy", symbol: "shippingbox.fill"),
        Kind(id: "rest", title: "Odpočívadlá", symbol: "cup.and.saucer.fill"),
        Kind(id: "wc", title: "WC", symbol: "toilet.fill"),
        Kind(id: "truckpark", title: "Parkoviská pre kamióny", symbol: "truck.box.fill"),
        Kind(id: "bay", title: "Núdzové zálivy", symbol: "car.side.fill"),
        Kind(id: "speedcam", title: "Radary", symbol: "camera.fill"),
        Kind(id: "police", title: "Polícia", symbol: "shield.fill"),
        Kind(id: "roadweather", title: "Cestné meteostanice", symbol: "thermometer.medium"),
        Kind(id: "base", title: "Vojenské základne", symbol: "star.fill"),
        Kind(id: "volcano", title: "Sopky", symbol: "mountain.2.fill"),
    ]
    static let radii: [Double] = [10, 25, 40, 80, 150]

    @Published var hidden: Set<String> {
        didSet { UserDefaults.standard.set(Array(hidden), forKey: "hiddenKinds") }
    }
    @Published var radiusKm: Double {
        didSet { UserDefaults.standard.set(radiusKm, forKey: "radiusKm") }
    }
    @Published var clusters: Bool {
        didSet { UserDefaults.standard.set(clusters, forKey: "clusterPins") }
    }

    init() {
        let d = UserDefaults.standard
        // Airliners and ships number in the thousands: off until the user turns them on.
        hidden = Set(d.stringArray(forKey: "hiddenKinds") ?? ["aircraft", "ship"])
        let r = d.double(forKey: "radiusKm")
        radiusKm = r > 0 ? r : 40
        clusters = d.object(forKey: "clusterPins") as? Bool ?? true
    }

    func shows(_ kind: String) -> Bool { !hidden.contains(kind) }

    func shows(_ item: MapItem) -> Bool {
        switch item {
        case .alert(let a): return shows(a.kind)
        case .place(let p): return shows(p.kind)
        case .vehicle(let v): return shows(v.kind)
        }
    }

    func binding(_ kind: String) -> Binding<Bool> {
        Binding(get: { self.shows(kind) }, set: { on in
            if on { self.hidden.remove(kind) } else { self.hidden.insert(kind) }
        })
    }
}
