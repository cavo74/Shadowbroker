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
    @State private var selectedCar: Car?
    @State private var selectedMember: FamilyMember?
    @State private var clusterList: PinCluster?
    @ObservedObject private var radar = Radar.shared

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
        MapReader { proxy in
            map
                .overlay { if radar.on { RadarLayer(proxy: proxy) } }
        }
        .safeAreaInset(edge: .top) { header }
        .overlay(alignment: .bottom) { searchHere }
        .overlay(alignment: .bottomLeading) {
            VStack(alignment: .leading, spacing: 8) {
                RadarControls()
                trailChip
            }
            .padding(.leading, 12).padding(.bottom, 36)
        }
        .overlay(alignment: .trailing) { zoomButtons }
        .modifier(sheets)
        .task {
            location.start()
            if model.nearby == nil { await model.refresh() }
        }
        .task {
            // Aircraft, ships and trains move: reload the view every 30 seconds while the map is open.
            while !Task.isCancelled {
                await model.loadFrontline()
                try? await Task.sleep(nanoseconds: 30_000_000_000)
                if let visible { model.loadMap(visible) }
                await model.loadCars()
                if radar.on { await radar.load() }
            }
        }
        .onChange(of: model.trail?.points.count ?? 0) { _, n in
            guard n > 0, let pts = model.trail?.points else { return }
            let lats = pts.map(\.latitude), lons = pts.map(\.longitude)
            let center = CLLocationCoordinate2D(latitude: (lats.min()! + lats.max()!) / 2, longitude: (lons.min()! + lons.max()!) / 2)
            let span = MKCoordinateSpan(latitudeDelta: max((lats.max()! - lats.min()!) * 1.4, 0.02),
                                        longitudeDelta: max((lons.max()! - lons.min()!) * 1.4, 0.02))
            withAnimation { camera = .region(MKCoordinateRegion(center: center, span: span)) }
        }
        .onChange(of: radar.on) { _, on in
            // The radar is drawn north up: straighten the map.
            if on, let visible {
                camera = .region(visible)
                LiveCamera.shared.region = visible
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

    private var map: some View {
        Map(position: $camera, interactionModes: radar.on ? [.pan, .zoom] : .all) {
            UserAnnotation()
            if settings.shows("frontline") {
                ForEach(model.frontline) { area in
                    MapPolygon(coordinates: area.coordinates)
                        .foregroundStyle(Theme.red.opacity(0.18))
                        .stroke(Theme.red.opacity(0.8), lineWidth: 1.5)
                }
            }
            ForEach(clusters) { cluster in
                Annotation("", coordinate: cluster.coordinate, anchor: .center) {
                    if cluster.items.count == 1 {
                        GlowPin(symbol: cluster.lead.symbol, color: cluster.lead.color, rotation: cluster.lead.rotation)
                            .onTapGesture { selected = cluster.lead }
                    } else {
                        ClusterPin(count: cluster.items.count, color: cluster.lead.color)
                            .onTapGesture { open(cluster) }
                    }
                }
            }
            if let trail = model.trail, trail.points.count >= 2 {
                MapPolyline(coordinates: trail.points)
                    .stroke(trail.color, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            }
            if settings.shows("family") {
                ForEach(model.family) { m in
                    Annotation(m.name, coordinate: m.coordinate, anchor: .center) {
                        FamilyPin(member: m).onTapGesture { selectedMember = m }
                    }
                }
            }
            if settings.shows("car") {
                ForEach(model.cars) { car in
                    Annotation(car.name, coordinate: car.coordinate, anchor: .center) {
                        CarPin(car: car).onTapGesture { selectedCar = car }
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
            if radar.on { LiveCamera.shared.region = context.region }
        }
        .onMapCameraChange(frequency: .continuous) { context in
            if radar.on { LiveCamera.shared.region = context.region }
        }
    }

    private var sheets: Sheets {
        Sheets(showSettings: $showSettings, selectedCar: $selectedCar, selectedMember: $selectedMember,
               clusterList: $clusterList, showSearch: $showSearch, selected: $selected, camera: $camera)
    }

    @ViewBuilder private var trailChip: some View {
        if let trail = model.trail {
            Button { model.trail = nil } label: {
                Label("Trasa: \(trail.name)  ✕", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                    .font(Theme.mono(11, .bold)).foregroundStyle(.black)
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(trail.color).clipShape(Capsule())
            }
            .buttonStyle(.plain)
        }
    }

    /// Zoom into a group; when zooming no longer separates it (same spot), list its pins.
    private func open(_ cluster: PinCluster) {
        let span = visible?.span.latitudeDelta ?? 1
        let r = cluster.region.span
        if span < 0.03 || (r.latitudeDelta < 0.002 && r.longitudeDelta < 0.002) {
            clusterList = cluster
        } else {
            withAnimation { camera = .region(cluster.region) }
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
                roundButton(radar.on ? "cloud.rain.fill" : "cloud.rain", active: radar.on) { radar.on.toggle() }
                roundButton("magnifyingglass") { showSearch = true }
                roundButton("slider.horizontal.3") { showSettings = true }
            }
            .padding(.horizontal, 16)
            LayerBar(settings: settings, counts: counts)
        }
        .padding(.vertical, 8)
        .background(LinearGradient(colors: [Theme.background.opacity(0.95), .clear], startPoint: .top, endPoint: .bottom))
    }

    private func roundButton(_ symbol: String, active: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(active ? Color.black : Theme.cyan)
                .frame(width: 36, height: 36)
                .background(active ? Theme.cyan : Color.black.opacity(0.65))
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

/// The map's sheets, kept apart so the body stays small enough to type-check.
private struct Sheets: ViewModifier {
    @Binding var showSettings: Bool
    @Binding var selectedCar: Car?
    @Binding var selectedMember: FamilyMember?
    @Binding var clusterList: PinCluster?
    @Binding var showSearch: Bool
    @Binding var selected: MapItem?
    @Binding var camera: MapCameraPosition

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: $showSettings) { SettingsSheet() }
            .sheet(item: $selectedCar) { car in
                CarSheet(car: car).presentationDetents([.fraction(0.55), .large]).presentationBackground(Theme.background)
            }
            .sheet(item: $selectedMember) { m in
                FamilySheet(member: m).presentationDetents([.fraction(0.55), .large]).presentationBackground(Theme.background)
            }
            .sheet(item: $clusterList) { cluster in
                ClusterListSheet(items: cluster.items) { item in
                    clusterList = nil
                    Task { @MainActor in
                        try? await Task.sleep(nanoseconds: 400_000_000)
                        selected = item
                    }
                }
                .presentationDetents([.medium, .large])
                .presentationBackground(Theme.background)
            }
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
    }
}
