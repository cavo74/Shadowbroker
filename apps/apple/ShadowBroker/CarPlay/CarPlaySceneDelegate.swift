#if os(iOS)
import CarPlay
import CoreLocation
import UIKit

/// CarPlay (driving task): alerts and places around the car, and a trip check to recent
/// destinations. Apple's templates only; the phone app holds the sign-in cookie.
final class CarPlaySceneDelegate: UIResponder, CPTemplateApplicationSceneDelegate {
    private var interfaceController: CPInterfaceController?
    private weak var scene: CPTemplateApplicationScene?
    private let alerts = CPListTemplate(title: "Upozornenia", sections: [])
    private let places = CPListTemplate(title: "Miesta", sections: [])
    private let trip = CPListTemplate(title: "Trasa", sections: [])
    private var autoRefresh: Task<Void, Never>?

    func templateApplicationScene(_ templateApplicationScene: CPTemplateApplicationScene,
                                  didConnect interfaceController: CPInterfaceController) {
        self.interfaceController = interfaceController
        scene = templateApplicationScene
        alerts.tabTitle = "Upozornenia"
        alerts.tabImage = UIImage(systemName: "exclamationmark.triangle")
        places.tabTitle = "Miesta"
        places.tabImage = UIImage(systemName: "mappin.and.ellipse")
        trip.tabTitle = "Trasa"
        trip.tabImage = UIImage(systemName: "car")
        let reload = CPBarButton(title: "Obnoviť") { [weak self] _ in self?.reloadNearby() }
        alerts.trailingNavigationBarButtons = [reload]
        places.trailingNavigationBarButtons = [CPBarButton(title: "Obnoviť") { [weak self] _ in self?.reloadNearby() }]
        let tabs = CPTabBarTemplate(templates: [alerts, places, trip])
        interfaceController.setRootTemplate(tabs, animated: false, completion: nil)
        Task { @MainActor in LocationProvider.shared.start() }
        reloadNearby()
        reloadTrips()
        // While driving the surroundings change: refresh every two minutes.
        autoRefresh = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 120_000_000_000)
                self?.reloadNearby()
            }
        }
    }

    func templateApplicationScene(_ templateApplicationScene: CPTemplateApplicationScene,
                                  didDisconnectInterfaceController interfaceController: CPInterfaceController) {
        self.interfaceController = nil
        autoRefresh?.cancel()
        autoRefresh = nil
    }

    // MARK: - Alerts and places

    private func reloadNearby() {
        Task { @MainActor in
            await Session.shared.syncCookies()
            let c = LocationProvider.shared.coordinate
            do {
                let data = try await APIClient.shared.nearby(lat: c.latitude, lon: c.longitude, radiusKm: 40)
                alerts.updateSections(alertSections(data, from: LocationProvider.shared.location))
                var sections: [CPListSection] = []
                if let cars = try? await APIClient.shared.cars(), !cars.isEmpty {
                    sections.append(CPListSection(items: cars.map(carItem), header: "Moje auto", sectionIndexTitle: nil))
                }
                sections.append(CPListSection(items: Array(data.places.prefix(maxItems - sections.count).map(placeItem)),
                                              header: "V okolí", sectionIndexTitle: nil))
                places.updateSections(sections)
            } catch {
                let section = message(error is APIError ? "Prihlás sa v aplikácii na iPhone" : "Server nedostupný",
                                      error.localizedDescription)
                alerts.updateSections([section])
                places.updateSections([section])
            }
        }
    }

    private var maxItems: Int { min(CPListTemplate.maximumItemCount, 24) }

    /// While driving, what lies in the direction of travel comes first; radiation stations last.
    private func alertSections(_ data: NearbyResponse, from here: CLLocation?) -> [CPListSection] {
        var sections: [CPListSection] = []
        var budget = maxItems
        if let here, here.speed > 3, here.course >= 0 {
            let cams = data.places.filter { $0.kind == "speedcam" && $0.distanceKm <= 15
                && Self.isAhead(lat: $0.lat, lng: $0.lng, of: here) }
            if !cams.isEmpty {
                let items = cams.prefix(3).map(placeItem)
                budget -= items.count
                sections.append(CPListSection(items: items, header: "Radary pred tebou", sectionIndexTitle: nil))
            }
            let ahead = data.alerts.filter { Self.isAhead($0, of: here) }
            let rest = data.alerts.filter { !Self.isAhead($0, of: here) }
            if !ahead.isEmpty {
                let items = ahead.prefix(budget).map(alertItem)
                budget -= items.count
                sections.append(CPListSection(items: items, header: "Pred tebou", sectionIndexTitle: nil))
            }
            if !rest.isEmpty, budget > 4 {
                let items = rest.prefix(budget - 4).map(alertItem)
                budget -= items.count
                sections.append(CPListSection(items: items, header: "Ostatné v okolí", sectionIndexTitle: nil))
            }
        } else if !data.alerts.isEmpty {
            let items = data.alerts.prefix(budget - 4).map(alertItem)
            budget -= items.count
            sections.append(CPListSection(items: items, header: "V okolí do 40 km", sectionIndexTitle: nil))
        }
        if sections.isEmpty { sections.append(message("Žiadne upozornenia v okolí", "do 40 km")) }
        if let stations = data.radiationStations, !stations.isEmpty, budget > 0 {
            let items = stations.prefix(min(3, budget)).map(radiationItem)
            sections.append(CPListSection(items: items, header: "Radiácia", sectionIndexTitle: nil))
        }
        return sections
    }

    /// Within 60° either side of the car's course.
    private static func isAhead(_ a: Alert, of here: CLLocation) -> Bool {
        isAhead(lat: a.lat, lng: a.lng, of: here)
    }

    private static func isAhead(lat: Double, lng: Double, of here: CLLocation) -> Bool {
        let lat1 = here.coordinate.latitude * .pi / 180, lat2 = lat * .pi / 180
        let dLon = (lng - here.coordinate.longitude) * .pi / 180
        let y = sin(dLon) * cos(lat2)
        let x = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(dLon)
        let bearing = (atan2(y, x) * 180 / .pi + 360).truncatingRemainder(dividingBy: 360)
        let diff = abs((bearing - here.course + 540).truncatingRemainder(dividingBy: 360) - 180)
        return diff <= 60
    }

    private func radiationItem(_ st: RadiationStation) -> CPListItem {
        let state = st.anomaly ? "ANOMÁLIA" : st.usvH < 0.2 ? "normál" : st.usvH < 0.3 ? "zvýšená" : "vysoká"
        let item = CPListItem(text: st.name,
                              detailText: String(format: "%.3f µSv/h · %@ · %@", st.usvH, state, st.distanceKm.kmText),
                              image: UIImage(systemName: "atom"))
        item.handler = { [weak self] _, done in
            self?.showDetail(title: st.name, lat: st.lat, lng: st.lng, rows: [
                ("Dávka", String(format: "%.3f µSv/h", st.usvH)),
                ("Bežne", st.usualUsvH.map { String(format: "%.3f µSv/h", $0) } ?? ""),
                ("Stav", state),
                ("Sieť", st.network),
                ("Vzdialenosť", st.distanceKm.kmText),
            ])
            done()
        }
        return item
    }

    private func message(_ text: String, _ detail: String) -> CPListSection {
        CPListSection(items: [CPListItem(text: text, detailText: detail)])
    }

    private func alertItem(_ a: Alert) -> CPListItem {
        let item = CPListItem(text: a.title,
                              detailText: "\(Theme.severityLabel(a.severity)) · \(a.distanceKm.kmText) · \(a.source)",
                              image: UIImage(systemName: MapItem.symbol(for: .alert(a))))
        item.handler = { [weak self] _, done in
            self?.showDetail(title: a.title, lat: a.lat, lng: a.lng, rows: [
                ("Závažnosť", Theme.severityLabel(a.severity)),
                ("Vzdialenosť", a.distanceKm.kmText),
                ("Zdroj", a.source),
                ("Popis", String(a.description.prefix(200))),
            ])
            done()
        }
        return item
    }

    private func carItem(_ car: Car) -> CPListItem {
        let here = LocationProvider.shared.coordinate
        let item = CPListItem(text: car.name, detailText: "\(car.stateText) · \(car.distanceKm(from: here).kmText)",
                              image: UIImage(systemName: "car.side.fill"))
        item.handler = { [weak self] _, done in
            var rows = [("Stav", car.stateText), ("Vzdialenosť", car.distanceKm(from: here).kmText), ("Poloha", car.ageText)]
            if let f = car.fuelPct { rows.append(("Palivo", "\(Int(f)) %")) }
            if let b = car.batterySoc { rows.append(("Batéria", "\(Int(b)) %")) }
            self?.showDetail(title: car.name, lat: car.lat, lng: car.lng, rows: rows)
            done()
        }
        return item
    }

    private func placeItem(_ p: Place) -> CPListItem {
        let item = CPListItem(text: p.name.isEmpty ? MapItem.placeLabel(p.kind) : p.name,
                              detailText: "\(MapItem.placeLabel(p.kind)) · \(p.distanceKm.kmText)",
                              image: UIImage(systemName: MapItem.placeSymbol(p.kind)))
        item.handler = { [weak self] _, done in
            var rows = [("Typ", MapItem.placeLabel(p.kind)), ("Vzdialenosť", p.distanceKm.kmText)]
            if !p.address.isEmpty { rows.append(("Adresa", p.address)) }
            if !p.openingHours.isEmpty { rows.append(("Otvorené", p.openingHours)) }
            if !p.phone.isEmpty { rows.append(("Telefón", p.phone)) }
            self?.showDetail(title: p.name, lat: p.lat, lng: p.lng, rows: rows)
            done()
        }
        return item
    }

    private func showDetail(title: String, lat: Double, lng: Double, rows: [(String, String)]) {
        let navigate = CPTextButton(title: "Navigovať", textStyle: .confirm) { [weak self] _ in
            self?.open(String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", lat, lng))
        }
        let waze = CPTextButton(title: "Waze", textStyle: .normal) { [weak self] _ in
            self?.open(String(format: "https://waze.com/ul?ll=%.6f,%.6f&navigate=yes", lat, lng))
        }
        let info = CPInformationTemplate(title: title, layout: .leading,
                                         items: rows.filter { !$0.1.isEmpty }.map { CPInformationItem(title: $0.0, detail: $0.1) },
                                         actions: [navigate, waze])
        interfaceController?.pushTemplate(info, animated: true, completion: nil)
    }

    // MARK: - Trip check

    private func reloadTrips() {
        let items = RecentDestinations.all.map { dest -> CPListItem in
            let item = CPListItem(text: dest, detailText: "Skontrolovať trasu", image: UIImage(systemName: "flag.checkered"))
            item.handler = { [weak self] _, done in
                self?.checkTrip(to: dest, done: done)
            }
            return item
        }
        trip.updateSections([CPListSection(items: items, header: "Posledné ciele (pridáš ich v iPhone)", sectionIndexTitle: nil)])
    }

    private func checkTrip(to destination: String, done: @escaping () -> Void) {
        Task { @MainActor [weak self] in
            defer { done() }
            guard let self else { return }
            do {
                let result = try await Trips.check(to: destination)
                var rows: [CPInformationItem] = []
                for r in result.routes {
                    let name = r.index == 0 ? "Najrýchlejšia" : "Alternatíva \(r.index)"
                    let closures = r.slovakRoadReports.filter { $0.severity == "critical" }.count
                    var detail = "\(r.durationMin) min, \(Int(r.distanceKm)) km"
                    if r.trafficDelayMin > 0 { detail += ", zdržanie \(r.trafficDelayMin) min" }
                    if !r.via.isEmpty { detail += ", cez \(r.via.prefix(3).joined(separator: " "))" }
                    if !r.incidents.isEmpty { detail += ", nehody \(r.incidents.count)" }
                    if closures > 0 { detail += ", uzávierky \(closures)" }
                    rows.append(CPInformationItem(title: name, detail: detail))
                }
                let fastest = result.routes.first
                var actions: [CPTextButton] = []
                if let waze = fastest?.links.waze {
                    actions.append(CPTextButton(title: "Waze", textStyle: .confirm) { [weak self] _ in self?.open(waze) })
                }
                let d = result.destination
                actions.append(CPTextButton(title: "Apple Mapy", textStyle: .normal) { [weak self] _ in
                    self?.open(String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", d.lat, d.lon))
                })
                let info = CPInformationTemplate(title: destination, layout: .leading, items: Array(rows.prefix(4)), actions: actions)
                interfaceController?.pushTemplate(info, animated: true, completion: nil)
                reloadTrips()
            } catch {
                let alert = CPAlertTemplate(titleVariants: [error.localizedDescription],
                                            actions: [CPAlertAction(title: "OK", style: .cancel) { [weak self] _ in
                                                self?.interfaceController?.dismissTemplate(animated: true, completion: nil)
                                            }])
                interfaceController?.presentTemplate(alert, animated: true, completion: nil)
            }
        }
    }

    private func open(_ link: String) {
        guard let url = URL(string: link) else { return }
        scene?.open(url, options: nil, completionHandler: nil)
    }
}
#endif
