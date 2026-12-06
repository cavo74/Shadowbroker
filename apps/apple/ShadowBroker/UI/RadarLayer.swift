import ImageIO
import MapKit
import SwiftUI

/// Precipitation radar from RainViewer (the composite the web dashboard shows), drawn over the map.
/// The free tiles stop at zoom 7; closer in they are drawn larger.
@MainActor
final class Radar: ObservableObject {
    static let shared = Radar()

    struct Frame: Decodable, Hashable {
        let time: Int
        let path: String
    }

    private struct Maps: Decodable {
        struct Group: Decodable {
            let past: [Frame]
            let nowcast: [Frame]?
        }
        let host: String
        let radar: Group
    }

    @Published var on: Bool {
        didSet {
            UserDefaults.standard.set(on, forKey: "radarOn")
            if on { Task { await load() } } else { playing = false }
        }
    }
    @Published private(set) var frames: [Frame] = []
    @Published var index = 0
    @Published var playing = false {
        didSet { if playing { play() } }
    }
    /// Bumped when a tile arrives, so the layer redraws.
    @Published private(set) var tick = 0

    private var host = "https://tilecache.rainviewer.com"
    private var loadedAt: Date?
    private var images: [String: CGImage] = [:]
    private var pending: Set<String> = []
    private let session = URLSession(configuration: .ephemeral)

    static let maxZoom = 7

    private init() {
        on = UserDefaults.standard.bool(forKey: "radarOn")
        if on { Task { await load() } }
    }

    var frame: Frame? { frames.indices.contains(index) ? frames[index] : frames.last }

    func load() async {
        if let at = loadedAt, Date().timeIntervalSince(at) < 300 { return }
        guard let url = URL(string: "https://api.rainviewer.com/public/weather-maps.json"),
              let (data, _) = try? await session.data(from: url),
              let maps = try? JSONDecoder().decode(Maps.self, from: data) else { return }
        host = maps.host
        frames = maps.radar.past
        index = max(0, frames.count - 1)
        loadedAt = Date()
        let keep = Set(frames.map(\.path))
        images = images.filter { key, _ in keep.contains { key.hasPrefix($0) } }
    }

    private func play() {
        Task {
            while playing, on, !frames.isEmpty {
                try? await Task.sleep(nanoseconds: 700_000_000)
                guard playing else { break }
                index = (index + 1) % frames.count
            }
        }
    }

    func image(_ frame: Frame, z: Int, x: Int, y: Int) -> CGImage? {
        let key = "\(frame.path)/\(z)/\(x)/\(y)"
        if let img = images[key] { return img }
        if !pending.contains(key), let url = URL(string: "\(host)\(frame.path)/256/\(z)/\(x)/\(y)/2/1_1.png") {
            pending.insert(key)
            Task {
                defer { pending.remove(key) }
                guard let (data, response) = try? await session.data(from: url),
                      (response as? HTTPURLResponse)?.statusCode == 200,
                      let src = CGImageSourceCreateWithData(data as CFData, nil),
                      let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return }
                images[key] = img
                tick += 1
            }
        }
        return nil
    }

    // MARK: Web Mercator tiles

    struct Tile: Hashable {
        let z: Int, x: Int, y: Int
    }

    /// The tiles covering a region at a zoom fitting its width, at most `maxZoom`.
    static func tiles(for region: MKCoordinateRegion, width: CGFloat) -> [Tile] {
        let lonSpan = max(region.span.longitudeDelta, 0.0001)
        let ideal = log2(360 / lonSpan * Double(width) / 256)
        let z = min(maxZoom, max(1, Int(ideal.rounded())))
        let n = 1 << z
        func x(_ lon: Double) -> Int { Int(floor((lon + 180) / 360 * Double(n))) }
        func y(_ lat: Double) -> Int {
            let r = min(max(lat, -85), 85) * .pi / 180
            return Int(floor((1 - log(tan(r) + 1 / cos(r)) / .pi) / 2 * Double(n)))
        }
        let north = region.center.latitude + region.span.latitudeDelta / 2
        let south = region.center.latitude - region.span.latitudeDelta / 2
        let west = region.center.longitude - region.span.longitudeDelta / 2
        let east = region.center.longitude + region.span.longitudeDelta / 2
        let y0 = max(0, y(north)), y1 = min(n - 1, y(south))
        let x0 = x(west), x1 = x(east)
        guard x1 - x0 < 40, y1 - y0 < 40 else { return [] }
        var out: [Tile] = []
        for ty in y0...max(y0, y1) {
            for tx in x0...max(x0, x1) {
                out.append(Tile(z: z, x: ((tx % n) + n) % n, y: ty))
            }
        }
        return out
    }

    /// North-west and south-east corners of a tile.
    static func corners(_ t: Tile) -> (CLLocationCoordinate2D, CLLocationCoordinate2D) {
        let n = Double(1 << t.z)
        func lon(_ x: Int) -> Double { Double(x) / n * 360 - 180 }
        func lat(_ y: Int) -> Double { atan(sinh(.pi * (1 - 2 * Double(y) / n))) * 180 / .pi }
        return (CLLocationCoordinate2D(latitude: lat(t.y), longitude: lon(t.x)),
                CLLocationCoordinate2D(latitude: lat(t.y + 1), longitude: lon(t.x + 1)))
    }
}

/// Where the map is right now, every frame while it moves; only the radar layer watches it.
@MainActor
final class LiveCamera: ObservableObject {
    static let shared = LiveCamera()
    @Published var region: MKCoordinateRegion?
}

/// The radar tiles placed on screen through the map's own projection.
struct RadarLayer: View {
    let proxy: MapProxy
    @ObservedObject var radar = Radar.shared
    @ObservedObject var camera = LiveCamera.shared

    var body: some View {
        GeometryReader { geo in
            Canvas { ctx, _ in
                _ = radar.tick
                guard let region = camera.region, let frame = radar.frame else { return }
                for t in Radar.tiles(for: region, width: geo.size.width) {
                    guard let img = radar.image(frame, z: t.z, x: t.x, y: t.y) else { continue }
                    let (nw, se) = Radar.corners(t)
                    guard let a = proxy.convert(nw, to: .local), let b = proxy.convert(se, to: .local) else { continue }
                    let rect = CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y)
                    guard rect.width > 0, rect.height > 0 else { continue }
                    ctx.draw(Image(decorative: img, scale: 1), in: rect)
                }
            }
        }
        .opacity(0.65)
        .allowsHitTesting(false)
    }
}

/// Play, pause and the time of the radar frame shown.
struct RadarControls: View {
    @ObservedObject var radar = Radar.shared

    var body: some View {
        if radar.on, let frame = radar.frame {
            HStack(spacing: 10) {
                Button { radar.playing.toggle() } label: {
                    Image(systemName: radar.playing ? "pause.fill" : "play.fill").frame(width: 20)
                }
                .buttonStyle(.plain)
                Text(Date(timeIntervalSince1970: TimeInterval(frame.time)), style: .time)
                    .font(Theme.mono(11, .bold))
                if !radar.playing, radar.index < radar.frames.count - 1 {
                    Button("teraz") { radar.index = radar.frames.count - 1 }
                        .font(Theme.mono(10, .bold)).buttonStyle(.plain).foregroundStyle(Theme.cyan)
                }
                Text("RADAR").font(Theme.mono(9, .bold)).foregroundStyle(Theme.dim)
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 12).padding(.vertical, 8)
            .background(Color.black.opacity(0.75))
            .clipShape(Capsule())
            .overlay(Capsule().stroke(Theme.cyan.opacity(0.5), lineWidth: 1))
        }
    }
}
