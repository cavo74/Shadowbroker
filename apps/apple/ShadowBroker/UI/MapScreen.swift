import MapKit
import SwiftUI

struct MapScreen: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var location = LocationProvider.shared
    @ObservedObject private var settings = LayerSettings.shared
    @State private var showSettings = false
    @State private var camera: MapCameraPosition = .region(MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: Config.fallbackLatitude, longitude: Config.fallbackLongitude),
        span: MKCoordinateSpan(latitudeDelta: 0.5, longitudeDelta: 0.5)))
    @State private var selected: MapItem?
    @State private var visible: MKCoordinateRegion?
    @State private var centeredOnUser = false
    @State private var showSearch = false

    private var items: [MapItem] {
        let data = model.mapData ?? model.nearby
        let all = (data?.places.map(MapItem.place) ?? []) + (data?.alerts.map(MapItem.alert) ?? [])
            + (data?.vehicles?.map(MapItem.vehicle) ?? [])
        return all.filter(settings.shows)
    }

    /// How many of each kind the server returned for the view, before the layer switches.
    private var counts: [String: Int] {
        let data = model.mapData ?? model.nearby
        var c: [String: Int] = [:]
        for a in data?.alerts ?? [] { c[a.kind, default: 0] += 1 }
        for p in data?.places ?? [] { c[p.kind, default: 0] += 1 }
        for v in data?.vehicles ?? [] { c[v.kind, default: 0] += 1 }
        return c
    }

    private var clusters: [PinCluster] {
        let span = visible?.span ?? MKCoordinateSpan(latitudeDelta: 0.5, longitudeDelta: 0.5)
        return PinCluster.make(items, span: span, enabled: settings.clusters)
    }

    var body: some View {
        Map(position: $camera) {
            UserAnnotation()
            ForEach(clusters) { cluster in
                Annotation("", coordinate: cluster.coordinate, anchor: .center) {
                    if cluster.items.count == 1 {
                        GlowPin(symbol: cluster.lead.symbol, color: cluster.lead.color, rotation: cluster.lead.rotation)
                            .onTapGesture { selected = cluster.lead }
                    } else {
                        ClusterPin(count: cluster.items.count, color: cluster.lead.color)
                            .onTapGesture { withAnimation { camera = .region(cluster.region) } }
                    }
                }
            }
        }
        .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll))
        .mapControls {
            MapUserLocationButton()
            MapCompass()
            MapScaleView()
        }
        .onMapCameraChange(frequency: .onEnd) { context in
            visible = context.region
            model.loadMap(context.region)
        }
        .safeAreaInset(edge: .top) { header }
        .overlay(alignment: .bottom) { searchHere }
        .overlay(alignment: .trailing) { zoomButtons }
        .sheet(isPresented: $showSettings) { SettingsSheet() }
        .sheet(isPresented: $showSearch) {
            SearchSheet { region in withAnimation { camera = .region(region) } }
                .presentationDetents([.medium, .large])
                .presentationBackground(Theme.background)
        }
        .sheet(item: $selected) { item in
            DetailSheet(item: item)
                .presentationDetents([.fraction(0.45), .large])
                .presentationBackground(Theme.background)
        }
        .task {
            location.start()
            if model.nearby == nil { await model.refresh() }
        }
        .task {
            // Aircraft, ships and trains move: reload the view every 30 seconds while the map is open.
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 30_000_000_000)
                if let visible { model.loadMap(visible) }
            }
        }
        .onReceive(model.commands) { command in
            switch command {
            case .search: showSearch = true
            case .settings: showSettings = true
            case .zoomIn: zoom(by: 0.5)
            case .zoomOut: zoom(by: 2)
            case .refresh: if let visible { model.loadMap(visible) }
            case .focus(let lat, let lon):
                withAnimation {
                    camera = .region(MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: lat, longitude: lon),
                                                        span: MKCoordinateSpan(latitudeDelta: 0.3, longitudeDelta: 0.3)))
                }
            case .locate:
                let c = location.coordinate
                withAnimation {
                    camera = .region(MKCoordinateRegion(center: c, span: MKCoordinateSpan(latitudeDelta: 0.4, longitudeDelta: 0.4)))
                }
            }
        }
        .onChange(of: location.location) { _, new in
            guard let new, !centeredOnUser else { return }
            centeredOnUser = true
            camera = .region(MKCoordinateRegion(center: new.coordinate, span: MKCoordinateSpan(latitudeDelta: 0.4, longitudeDelta: 0.4)))
            Task { await model.refresh(around: new.coordinate) }
        }
    }

    /// + and − for a mouse or one hand: halve or double the visible span around its centre.
    private var zoomButtons: some View {
        VStack(spacing: 0) {
            zoomButton("plus") { zoom(by: 0.5) }
            Rectangle().fill(Theme.cyan.opacity(0.35)).frame(width: 28, height: 1)
            zoomButton("minus") { zoom(by: 2) }
        }
        .background(Color.black.opacity(0.7))
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Theme.cyan.opacity(0.5), lineWidth: 1))
        .padding(.trailing, 12)
    }

    private func zoomButton(_ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(Theme.cyan)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func zoom(by factor: Double) {
        let region = visible ?? MKCoordinateRegion(center: model.center,
                                                   span: MKCoordinateSpan(latitudeDelta: 0.5, longitudeDelta: 0.5))
        let span = MKCoordinateSpan(latitudeDelta: min(max(region.span.latitudeDelta * factor, 0.002), 120),
                                    longitudeDelta: min(max(region.span.longitudeDelta * factor, 0.002), 200))
        withAnimation(.easeInOut(duration: 0.25)) {
            camera = .region(MKCoordinateRegion(center: region.center, span: span))
        }
    }

    private var header: some View {
        VStack(spacing: 8) {
            HStack {
                Text("ShadowBroker").font(Theme.mono(17, .semibold)).foregroundStyle(.white)
                Spacer()
                LiveBadge(updated: model.updated, loading: model.loading)
                roundButton("magnifyingglass") { showSearch = true }
                roundButton("slider.horizontal.3") { showSettings = true }
            }
            .padding(.horizontal, 16)
            LayerBar(settings: settings, counts: counts)
        }
        .padding(.vertical, 8)
        .background(LinearGradient(colors: [Theme.background.opacity(0.95), .clear], startPoint: .top, endPoint: .bottom))
    }

    private func roundButton(_ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(Theme.cyan)
                .frame(width: 36, height: 36)
                .background(Color.black.opacity(0.65))
                .clipShape(Circle())
                .overlay(Circle().stroke(Theme.cyan.opacity(0.5), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    /// The map reloads by itself after every move; only an error is shown here.
    @ViewBuilder private var searchHere: some View {
        if let error = model.error {
            Text(error).font(Theme.mono(11)).foregroundStyle(Theme.red)
                .padding(10).background(Color.black.opacity(0.75)).clipShape(RoundedRectangle(cornerRadius: 8))
                .padding(.bottom, 24)
        }
    }
}
