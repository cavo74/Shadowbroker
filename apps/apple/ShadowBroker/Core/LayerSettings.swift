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
    ]
    static let placeKinds = [
        Kind(id: "hospital", title: "Nemocnice", symbol: "cross.case.fill"),
        Kind(id: "pharmacy", title: "Lekárne", symbol: "pills.fill"),
        Kind(id: "fire", title: "Hasiči", symbol: "flame.fill"),
        Kind(id: "embassy", title: "Veľvyslanectvá", symbol: "flag.fill"),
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
        hidden = Set(d.stringArray(forKey: "hiddenKinds") ?? [])
        let r = d.double(forKey: "radiusKm")
        radiusKm = r > 0 ? r : 40
        clusters = d.object(forKey: "clusterPins") as? Bool ?? true
    }

    func shows(_ kind: String) -> Bool { !hidden.contains(kind) }

    func shows(_ item: MapItem) -> Bool {
        switch item {
        case .alert(let a): return shows(a.kind)
        case .place(let p): return shows(p.kind)
        }
    }

    func binding(_ kind: String) -> Binding<Bool> {
        Binding(get: { self.shows(kind) }, set: { on in
            if on { self.hidden.remove(kind) } else { self.hidden.insert(kind) }
        })
    }
}
