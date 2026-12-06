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

    nonisolated static let alertKinds = [
        Kind(id: "road", title: "Nehody a uzávierky", symbol: "exclamationmark.triangle.fill"),
        Kind(id: "radiation", title: "Radiácia", symbol: "atom"),
        Kind(id: "earthquake", title: "Zemetrasenia", symbol: "waveform.path.ecg"),
        Kind(id: "news", title: "Správy", symbol: "newspaper.fill"),
        Kind(id: "conflict", title: "Konflikty", symbol: "exclamationmark.shield.fill"),
        Kind(id: "weather", title: "Výstrahy počasia", symbol: "cloud.bolt.fill"),
        Kind(id: "wildfire", title: "Požiare", symbol: "flame.fill"),
        Kind(id: "jamming", title: "Rušenie GPS", symbol: "location.slash.fill"),
        Kind(id: "frontline", title: "Front na Ukrajine", symbol: "flag.2.crossed.fill"),
    ]
    nonisolated static let vehicleKinds = [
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
    nonisolated static let placeKinds = [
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

    /// Layers gathered by purpose: the map's top bar shows only these, each with one switch.
    struct Group: Identifiable {
        let id: String
        let title: String
        let symbol: String
        let kinds: [String]
    }

    static let groups = [
        Group(id: "mine", title: "Moje", symbol: "person.crop.circle.fill", kinds: ["car", "family"]),
        Group(id: "road", title: "Na ceste", symbol: "car.fill",
              kinds: ["road", "speedcam", "police", "roadweather", "fuel", "charger", "rest", "wc", "truckpark", "bay"]),
        Group(id: "transport", title: "Doprava", symbol: "bus.fill",
              kinds: ["train", "bus", "tram", "aircraft", "jet", "ship"]),
        Group(id: "help", title: "Služby", symbol: "cross.case.fill",
              kinds: ["hospital", "pharmacy", "fire", "embassy", "parcel"]),
        Group(id: "warnings", title: "Výstrahy", symbol: "exclamationmark.triangle.fill",
              kinds: ["weather", "earthquake", "radiation", "wildfire", "volcano", "news"]),
        Group(id: "conflict", title: "Konflikty", symbol: "exclamationmark.shield.fill",
              kinds: ["conflict", "frontline", "military", "base", "jamming"]),
    ]

    /// Quick choices in the layer panel: each shows exactly its layers.
    struct Preset: Identifiable {
        let id: String
        let title: String
        let symbol: String
        let kinds: Set<String>
    }

    static let presets = [
        Preset(id: "drive", title: "Šoférujem", symbol: "car.fill",
               kinds: ["car", "family", "road", "speedcam", "police", "roadweather", "fuel", "charger", "rest", "wc", "bay", "weather"]),
        Preset(id: "air", title: "Letecký", symbol: "airplane", kinds: ["aircraft", "jet", "military", "jamming", "weather"]),
        Preset(id: "sea", title: "Námorný", symbol: "ferry.fill", kinds: ["ship", "weather"]),
        Preset(id: "world", title: "Svet", symbol: "globe.europe.africa.fill",
               kinds: ["conflict", "frontline", "military", "base", "wildfire", "earthquake", "volcano", "news", "jamming"]),
    ]

    nonisolated static let allKinds = alertKinds + vehicleKinds + placeKinds
    nonisolated static func kind(_ id: String) -> Kind? { allKinds.first { $0.id == id } }
    static func group(of kind: String) -> Group? { groups.first { $0.kinds.contains(kind) } }

    @Published var hidden: Set<String> {
        didSet { UserDefaults.standard.set(Array(hidden), forKey: "hiddenKinds") }
    }
    /// Groups switched off as a whole; their own selection stays for when they come back on.
    @Published var groupsOff: Set<String> {
        didSet { UserDefaults.standard.set(Array(groupsOff), forKey: "groupsOff") }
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
        groupsOff = Set(d.stringArray(forKey: "groupsOff") ?? [])
        let r = d.double(forKey: "radiusKm")
        radiusKm = r > 0 ? r : 40
        clusters = d.object(forKey: "clusterPins") as? Bool ?? true
    }

    func shows(_ kind: String) -> Bool {
        guard !hidden.contains(kind) else { return false }
        guard let g = Self.group(of: kind) else { return true }
        return !groupsOff.contains(g.id)
    }

    /// Every kind the map does not show, whether switched off alone or with its group.
    var effectiveHidden: [String] { Self.allKinds.map(\.id).filter { !shows($0) } }

    /// The layers the map shows now.
    var shownKinds: Set<String> { Set(Self.allKinds.map(\.id).filter(shows)) }

    /// Shows exactly these layers.
    func show(only kinds: Set<String>) {
        groupsOff = []
        hidden = Set(Self.allKinds.map(\.id)).subtracting(kinds)
    }

    /// The user's own selection, saved from the layer panel.
    var custom: Set<String>? {
        get { UserDefaults.standard.stringArray(forKey: "customLayers").map(Set.init) }
        set {
            UserDefaults.standard.set(newValue.map(Array.init), forKey: "customLayers")
            objectWillChange.send()
        }
    }

    func isOn(_ group: Group) -> Bool { !groupsOff.contains(group.id) && group.kinds.contains { !hidden.contains($0) } }

    /// The group's master switch. Turning on a group whose every layer is off turns them all on.
    func toggle(_ group: Group) {
        if isOn(group) {
            groupsOff.insert(group.id)
        } else {
            groupsOff.remove(group.id)
            if group.kinds.allSatisfy(hidden.contains) { hidden.subtract(group.kinds) }
        }
    }

    func shows(_ item: MapItem) -> Bool {
        switch item {
        case .alert(let a): return shows(a.kind)
        case .place(let p): return shows(p.kind)
        case .vehicle(let v): return shows(v.kind)
        }
    }

    func binding(_ kind: String) -> Binding<Bool> {
        Binding(get: { self.shows(kind) }, set: { on in
            if on {
                self.hidden.remove(kind)
                // A layer turned on inside a switched-off group brings the group back.
                if let g = Self.group(of: kind) { self.groupsOff.remove(g.id) }
            } else {
                self.hidden.insert(kind)
            }
        })
    }
}
