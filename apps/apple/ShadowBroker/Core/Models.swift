import CoreLocation
import Foundation

/// `/api/nearby`: alerts and the nearest places around a point.
struct NearbyResponse: Decodable {
    struct Counts: Decodable {
        let alerts: Int
        let places: Int
        let bySeverity: [String: Int]
    }

    let generatedAt: String
    let counts: Counts
    let alerts: [Alert]
    let places: [Place]
    let radiationStations: [RadiationStation]?
    let vehicles: [Vehicle]?
}

/// Aircraft, ships and trains in view.
struct Vehicle: Decodable, Identifiable, Hashable {
    let id: String
    let kind: String          // aircraft, military, jet, ship, train, bus, tram
    let name: String
    let lat: Double
    let lng: Double
    let heading: Double?
    let detail: String
    let country: String
}

struct RadiationStation: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let network: String
    let country: String
    let usvH: Double
    let usualUsvH: Double?
    let level: String
    let anomaly: Bool
    let measuredAt: String?
    let lat: Double
    let lng: Double
    let distanceKm: Double
}

/// `/api/news/latest`
struct NewsResponse: Decodable { let news: [NewsItem] }

struct NewsItem: Decodable, Identifiable, Hashable {
    var id: String { link + title }
    let title: String
    let link: String
    let published: String
    let source: String
    let riskScore: Double
    let lat: Double?
    let lng: Double?
    let articles: Int
}

/// `/api/transit/stops` and `/api/transit/departures`
struct StopsResponse: Decodable {
    let stations: [Stop]?
    let stops: [Stop]?
}

struct Stop: Codable, Hashable, Identifiable {
    var id: String { "\(name)-\(lat)-\(lng)" }
    let name: String
    let lat: Double
    let lng: Double
}

struct DeparturesResponse: Decodable {
    let departures: [Departure]
    let loading: Bool
}

struct Departure: Decodable, Hashable, Identifiable {
    var id: String { "\(time)-\(line)-\(headsign)" }
    let time: String
    let inMin: Int
    let past: Bool
    let line: String
    let kind: String
    let headsign: String
    let `operator`: String?
}

struct Alert: Decodable, Identifiable, Hashable {
    let id: String
    let kind: String          // road, radiation, earthquake
    let subtype: String?
    let severity: String      // critical, high, medium, low, info
    let title: String
    let description: String
    let source: String
    let lat: Double
    let lng: Double
    let distanceKm: Double
    let time: String?
    let planned: Bool?
}

struct Place: Decodable, Identifiable, Hashable {
    let id: String
    let kind: String          // hospital, pharmacy, fire, embassy, fuel, charger, parcel, rest, wc, truckpark, bay
    let subtype: String
    let name: String
    let lat: Double
    let lng: Double
    let distanceKm: Double
    let address: String
    let phone: String
    let website: String
    let openingHours: String
    let emergency: Bool?
    let country: String
    var brand: String? = nil
    var fuels: [String]? = nil
    var maxKw: Double? = nil
    var sockets: [String: Int]? = nil
    var detail: String? = nil
    var temperatureC: Double? = nil
}

/// `/api/trip/check`: car routes with live traffic and the reports on them.
struct TripCheck: Decodable {
    struct Endpoint: Decodable {
        let name: String?
        let lat: Double
        let lon: Double
    }

    struct Incident: Decodable, Hashable {
        let type: String?
        let description: String?
        let road: String?
        let from: String?
        let to: String?
        let delayMin: Int?
        let magnitude: String?
        let kmAlong: Double?
        let onRoute: String?
    }

    struct RoadReport: Decodable, Hashable {
        let type: String?
        let title: String?
        let description: String?
        let severity: String?
        let kmAlong: Double?
    }

    struct Links: Decodable {
        let waze: String?
        let googleMaps: String?
    }

    struct Route: Decodable, Identifiable {
        let index: Int
        var id: Int { index }
        let label: String
        let via: [String]
        let countries: [String]
        let distanceKm: Double
        let durationMin: Int
        let extraVsFastestMin: Int
        let trafficDelayMin: Int
        let usualMin: Int?
        let departure: String?
        let arrival: String?
        let motorwayKm: Int
        let tollSections: Bool
        let incidents: [Incident]
        let slovakRoadReports: [RoadReport]
        let links: Links
    }

    let origin: Endpoint
    let destination: Endpoint
    let checkedAt: String
    let routes: [Route]
    let warnings: [String]
}


/// `/api/trains/timetable`: stops of a Slovak train (scheduled; ŽSR has no live delays feed).
struct TrainTimetable: Decodable {
    let id: String
    let name: String
    let number: String
    let `operator`: String
    let headsign: String
    let stops: [TrainStop]
}

struct TrainStop: Decodable, Hashable {
    let name: String
    let arrival: String
    let departure: String
    let lat: Double
    let lng: Double
    let passed: Bool
}


/// `/api/app/brief`: the world situation for the overview.
struct Brief: Decodable {
    struct Threat: Decodable {
        let score: Double?
        let level: String
        let drivers: [String]
    }
    let threat: Threat
    let kpIndex: Double?
    let kpText: String?
}


/// `/api/app/cars`: the owner's cars from Pandora Online.
struct CarsResponse: Decodable { let cars: [Car] }

struct Car: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let model: String?
    let lat: Double
    let lng: Double
    let speedKmh: Double?
    let heading: Double?
    let moving: Bool?
    let locked: Bool?
    let alarm: Bool?
    let engineRunning: Bool?
    let ignition: Bool?
    let engineTemp: Double?
    let cabinTemp: Double?
    let outsideTemp: Double?
    let voltage: Double?
    let fuelPct: Double?
    let batterySoc: Double?
    let evRangeKm: Double?
    let rangeKm: Double?
    let charging: Bool?
    let pluggedIn: Bool?
    let mileageKm: Double?
    let online: Bool?
    let updated: Int?
    let ageS: Int?
    let doorsOpen: [String]?
    let trunkOpen: Bool?
    let hoodOpen: Bool?
    let handbrake: Bool?
    let autostart: Bool?
    let serviceMode: Bool?
    let engineRpm: Double?
    let batteryTemp: Double?
    let batterySoh: Double?
    let tirePressure: [String: Double]?
    let kmToService: Double?
    let daysToService: Double?
    let consumption: Double?
}

/// `/api/app/cars/{id}/history`: trips and events from Pandora's event feed, newest first.
struct CarHistory: Decodable {
    struct Trip: Decodable, Hashable {
        let start: Int
        let end: Int?
        let km: Double
        let maxKmh: Double?
        let from: [Double]?
        let to: [Double]?
        let alarm: Bool?
    }
    struct Event: Decodable, Hashable {
        let time: Int
        let kind: String
        let at: [Double]?
    }
    struct Totals: Decodable, Hashable {
        let trips: Int
        let km: Double
        let driveS: Int
    }
    let trips: [Trip]
    let events: [Event]
    let today: Totals
    let week: Totals
    let month: Totals
}


/// `/api/app/family`: family members' last fixes (OwnTracks).
struct FamilyResponse: Decodable {
    let members: [FamilyMember]
    let events: [FamilyEvent]?
}

/// Arriving at or leaving a zone (home, work…).
struct FamilyEvent: Decodable, Identifiable, Hashable {
    var id: String { "\(user)-\(tst)-\(zone)-\(kind)" }
    let user: String
    let name: String
    let time: String?
    let tst: Double
    let zone: String
    let kind: String      // enter, leave
}

struct FamilyMember: Decodable, Identifiable, Hashable {
    let id: String
    let user: String?
    let name: String
    let tid: String?
    let color: String?
    let lat: Double
    let lng: Double
    let accM: Double?
    let speedKmh: Double?
    let heading: Double?
    let battery: Double?
    let charging: Bool?
    let zone: String?
    let leftZone: String?
    let since: Double?
    let updated: Double?
    let ageS: Int?
    let nearStop: String?
    let nearPlace: String?
}


/// `/api/app/weather`: weather at a point and the district's SHMÚ warnings.
struct Weather: Decodable {
    struct Hour: Decodable, Hashable {
        let time: String
        let temp: Double?
        let precipProb: Double?
        let weatherCode: Int?
    }
    struct Day: Decodable, Hashable {
        let date: String
        let min: Double?
        let max: Double?
        let precipMm: Double?
        let weatherCode: Int?
        let summary: String
    }
    struct Warning: Decodable, Hashable {
        let event: String?
        let level: Int?
        let color: String?
        let onset: String?
        let expires: String?
        let description: String?
    }
    let temp: Double?
    let feelsLike: Double?
    let weatherCode: Int?
    let summary: String
    let isDay: Bool?
    let windKmh: Double?
    let gustsKmh: Double?
    let humidity: Double?
    let precipMm: Double?
    let hours: [Hour]
    let days: [Day]
    let district: String?
    let warnings: [Warning]
}

/// `/api/family/track`: GeoJSON of a member's path.
struct TrackGeoJSON: Decodable {
    struct Feature: Decodable {
        struct Geometry: Decodable {
            let type: String
            let coordinates: GeoCoordinates
        }
        let geometry: Geometry
    }
    let features: [Feature]
}

/// Point ([lon, lat]) or line ([[lon, lat], …]) coordinates.
enum GeoCoordinates: Decodable {
    case point([Double])
    case line([[Double]])

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if let line = try? c.decode([[Double]].self) { self = .line(line) } else { self = .point(try c.decode([Double].self)) }
    }
}

/// `/api/app/frontline`: occupied areas in Ukraine as rings of [lat, lng].
struct FrontlineResponse: Decodable {
    let areas: [FrontArea]
}

struct FrontArea: Decodable, Identifiable {
    let id = UUID()
    let name: String
    let ring: [[Double]]

    private enum CodingKeys: String, CodingKey { case name, ring }

    var coordinates: [CLLocationCoordinate2D] {
        ring.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil }
    }
}
