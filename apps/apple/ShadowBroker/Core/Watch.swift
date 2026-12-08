import Foundation

/// Notifications about the car and the family, from changes between two checks. The first
/// check only remembers the state, so turning notifications on does not replay the past.
@MainActor
enum Watch {
    private static let d = UserDefaults.standard

    static var familyOn: Bool {
        get { d.object(forKey: "notifyFamily") as? Bool ?? true }
        set { d.set(newValue, forKey: "notifyFamily") }
    }

    static var carOn: Bool {
        get { d.object(forKey: "notifyCar") as? Bool ?? true }
        set { d.set(newValue, forKey: "notifyCar") }
    }

    /// Members whose arrivals and departures are not announced (usually yourself).
    static var muted: Set<String> {
        get { Set(d.stringArray(forKey: "mutedFamily") ?? []) }
        set { d.set(Array(newValue), forKey: "mutedFamily") }
    }

    static func family(_ events: [FamilyEvent]) {
        let last = d.double(forKey: "familySeenTst")
        let newest = events.map(\.tst).max() ?? last
        defer { if newest > last { d.set(newest, forKey: "familySeenTst") } }
        guard last > 0, familyOn, Notifier.enabled else { return }
        let fresh = events.filter { $0.tst > last && !muted.contains($0.user) }.sorted { $0.tst < $1.tst }
        for e in fresh.suffix(4) {
            let verb = e.kind == "enter" ? "prišiel(a) do zóny" : "odišiel(a) zo zóny"
            Notifier.post(title: "Rodina · \(e.name)", body: "\(e.name) \(verb) \(e.zone)" + (e.time.map { " o \($0.suffix(5))" } ?? ""),
                          id: "family-\(e.id)")
        }
    }

    static func cars(_ cars: [Car]) {
        for car in cars {
            let key = "carState-\(car.id)"
            let before = d.dictionary(forKey: key)
            let now: [String: Any] = [
                "alarm": car.alarm ?? false,
                "charging": car.charging ?? false,
                "lowVoltage": (car.voltage ?? 13) < 11.8,
            ]
            d.set(now, forKey: key)
            guard let before, carOn, Notifier.enabled else { continue }
            if car.alarm == true, before["alarm"] as? Bool != true {
                Notifier.post(title: "🚨 \(car.name)", body: "Spustil sa poplach (poloha \(car.ageText)). Ťukni a pozri mapu.",
                              id: "car-alarm-\(car.id)-\(Int(Date().timeIntervalSince1970))")
            }
            if car.charging != true, before["charging"] as? Bool == true {
                let soc = car.batterySoc.map { " Batéria \(Int($0)) %." } ?? ""
                Notifier.post(title: car.name, body: "Nabíjanie skončilo." + soc,
                              id: "car-charged-\(car.id)-\(Int(Date().timeIntervalSince1970))")
            }
            if (car.voltage ?? 13) < 11.8, before["lowVoltage"] as? Bool != true {
                Notifier.post(title: car.name, body: String(format: "Slabý akumulátor: %.1f V.", car.voltage ?? 0),
                              id: "car-voltage-\(car.id)-\(Int(Date().timeIntervalSince1970))")
            }
        }
    }
}
