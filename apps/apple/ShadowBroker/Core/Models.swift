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
    let kind: String          // hospital, pharmacy, fire, embassy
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
