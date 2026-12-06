import CoreLocation
import Foundation

enum APIError: LocalizedError {
    case notSignedIn
    case http(Int)
    case server(String)

    var errorDescription: String? {
        switch self {
        case .notSignedIn: return "Nie si prihlásený na server."
        case .http(let code): return "Server odpovedal chybou \(code)."
        case .server(let message): return message
        }
    }
}

struct APIClient {
    static let shared = APIClient()

    private let session: URLSession = {
        let cfg = URLSessionConfiguration.default
        cfg.httpCookieStorage = .shared
        cfg.httpShouldSetCookies = true
        cfg.timeoutIntervalForRequest = 60
        return URLSession(configuration: cfg)
    }()

    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    private struct Detail: Decodable { let detail: String }

    func get<T: Decodable>(_ path: String, _ query: [URLQueryItem]) async throws -> T {
        var parts = URLComponents(url: Config.server.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        parts.queryItems = query
        let request = URLRequest(url: parts.url!)
        return try await send(request)
    }

    func post<T: Decodable>(_ path: String, json body: [String: Any]) async throws -> T {
        var request = URLRequest(url: Config.server.appendingPathComponent(path))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        return try await send(request)
    }

    private func send<T: Decodable>(_ original: URLRequest) async throws -> T {
        var request = original
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.http(0) }
        // Cloudflare Access answers an unsigned request with a redirect to its login page.
        let isJSON = (http.value(forHTTPHeaderField: "Content-Type") ?? "").contains("json")
        if http.url?.host != Config.server.host || http.statusCode == 401 || http.statusCode == 403 || !isJSON {
            throw APIError.notSignedIn
        }
        guard (200..<300).contains(http.statusCode) else {
            if let detail = try? JSONDecoder().decode(Detail.self, from: data) { throw APIError.server(detail.detail) }
            throw APIError.http(http.statusCode)
        }
        return try decoder.decode(T.self, from: data)
    }

    func nearby(lat: Double, lon: Double, radiusKm: Double = 40) async throws -> NearbyResponse {
        try await get("api/nearby", [
            URLQueryItem(name: "lat", value: String(format: "%.5f", lat)),
            URLQueryItem(name: "lon", value: String(format: "%.5f", lon)),
            URLQueryItem(name: "radius_km", value: String(Int(radiusKm))),
        ])
    }

    /// Alerts (and, zoomed in, places) inside the visible map box.
    func mapItems(south: Double, west: Double, north: Double, east: Double) async throws -> NearbyResponse {
        try await get("api/map/items", [
            URLQueryItem(name: "s", value: String(format: "%.4f", south)),
            URLQueryItem(name: "w", value: String(format: "%.4f", west)),
            URLQueryItem(name: "n", value: String(format: "%.4f", north)),
            URLQueryItem(name: "e", value: String(format: "%.4f", east)),
        ])
    }

    func trainTimetable(id: String) async throws -> TrainTimetable {
        try await get("api/trains/timetable", [URLQueryItem(name: "id", value: id)])
    }

    func cars() async throws -> [Car] {
        let r: CarsResponse = try await get("api/app/cars", [])
        return r.cars
    }

    func carHistory(id: String, days: Int = 30) async throws -> CarHistory {
        try await get("api/app/cars/\(id)/history", [URLQueryItem(name: "days", value: String(days))])
    }

    func family() async throws -> FamilyResponse {
        try await get("api/app/family", [])
    }

    func weather(lat: Double, lon: Double) async throws -> Weather {
        try await get("api/app/weather", [
            URLQueryItem(name: "lat", value: String(format: "%.4f", lat)),
            URLQueryItem(name: "lon", value: String(format: "%.4f", lon)),
        ])
    }

    /// The member's path over the last hours as map coordinates.
    func familyTrack(user: String, hours: Int = 24) async throws -> [CLLocationCoordinate2D] {
        let r: TrackGeoJSON = try await get("api/family/track", [
            URLQueryItem(name: "member", value: user), URLQueryItem(name: "hours", value: String(hours)),
        ])
        for f in r.features {
            if case .line(let pts) = f.geometry.coordinates {
                return pts.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[1], longitude: $0[0]) : nil }
            }
        }
        return []
    }

    func brief() async throws -> Brief { try await get("api/app/brief", []) }

    func frontline() async throws -> [FrontArea] {
        let r: FrontlineResponse = try await get("api/app/frontline", [])
        return r.areas
    }

    func news(limit: Int = 30) async throws -> [NewsItem] {
        let r: NewsResponse = try await get("api/news/latest", [URLQueryItem(name: "limit", value: String(limit))])
        return r.news
    }

    /// Stops and stations in a box around a point (Slovakia only on the server).
    func stops(lat: Double, lon: Double, box: Double = 0.007) async throws -> [Stop] {
        let r: StopsResponse = try await get("api/transit/stops", [
            URLQueryItem(name: "s", value: String(format: "%.5f", lat - box)),
            URLQueryItem(name: "w", value: String(format: "%.5f", lon - box * 1.5)),
            URLQueryItem(name: "n", value: String(format: "%.5f", lat + box)),
            URLQueryItem(name: "e", value: String(format: "%.5f", lon + box * 1.5)),
            URLQueryItem(name: "stops", value: "true"),
        ])
        var seen = Set<String>()
        return ((r.stations ?? []) + (r.stops ?? [])).filter { seen.insert($0.name).inserted }
    }

    func departures(at stop: Stop, limit: Int = 12) async throws -> DeparturesResponse {
        try await get("api/transit/departures", [
            URLQueryItem(name: "lat", value: String(stop.lat)),
            URLQueryItem(name: "lng", value: String(stop.lng)),
            URLQueryItem(name: "name", value: stop.name),
            URLQueryItem(name: "limit", value: String(limit)),
        ])
    }

    func tripCheck(origin: String, destination: String) async throws -> TripCheck {
        try await get("api/trip/check", [
            URLQueryItem(name: "origin", value: origin),
            URLQueryItem(name: "destination", value: destination),
            URLQueryItem(name: "alternatives", value: "2"),
        ])
    }
}
