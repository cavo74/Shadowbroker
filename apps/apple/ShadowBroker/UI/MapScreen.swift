import MapKit
import SwiftUI

struct MapScreen: View {
    /// The Mac layout: the sidebar holds the layers and the inspector the details, so the map
    /// shows only its own controls and the alerts strip.
    var desktop = false
    @EnvironmentObject private var model: AppModel
    @AppStorage("mapSatellite") private var satellite = false
    @ObservedObject private var location = LocationProvider.shared
    @ObservedObject private var settings = LayerSettings.shared
    @State private var showLayers = false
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
        .safeAreaInset(edge: .top) { if !desktop { header } }
        .overlay(alignment: .bottom) { if desktop { desktopBottom } else { bottomBar } }
        .overlay(alignment: .top) { if desktop { desktopTop } }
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
            case .settings: break
            case .zoomIn: zoom(by: 0.5)
            case .zoomOut: zoom(by: 2)
            case .refresh: if let visible { model.loadMap(visible) }
            case .focus(let lat, let lon):
                withAnimation {
                    camera = .region(MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: lat, longitude: lon),
                                                        span: MKCoordinateSpan(latitudeDelta: 0.3, longitudeDelta: 0.3)))
                }
            case .locate: locate()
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
                        MapPin(item: cluster.lead, selected: chosen?.id == cluster.lead.id)
                            .onTapGesture { select(cluster.lead) }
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
        .mapStyle(satellite ? .hybrid(elevation: .flat, pointsOfInterest: .excludingAll)
                            : .standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll))
        .mapControls {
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
        Sheets(showLayers: $showLayers, counts: counts, selectedCar: $selectedCar, selectedMember: $selectedMember,
               clusterList: $clusterList, showSearch: $showSearch, selected: $selected, camera: $camera, select: select)
    }

    /// The pin shown as chosen: in the Mac inspector, or in the sheet on the phone.
    private var chosen: MapItem? { desktop ? model.inspected : selected }

    private func select(_ item: MapItem) {
        if desktop { model.inspected = item } else { selected = item }
    }

    /// Mac: where and how far on the left, map or satellite on the right.
    private var desktopTop: some View {
        HStack(spacing: 10) {
            Menu {
                Button("Moja poloha") { locate() }
                if !SavedPlaces.shared.all.isEmpty {
                    Divider()
                    ForEach(SavedPlaces.shared.all) { p in
                        Button(p.name) { model.send(.focus(p.lat, p.lon)) }
                    }
                }
            } label: {
                Label("\(model.placeName ?? "Moja poloha") a okolie", systemImage: "mappin.circle")
            }
            .fixedSize()
            Menu {
                ForEach(LayerSettings.radii, id: \.self) { r in
                    Button("\(Int(r)) km") {
                        settings.radiusKm = r
                        Task { await model.refresh(radiusKm: r) }
                    }
                }
            } label: {
                Text("\(Int(settings.radiusKm)) km")
            }
            .fixedSize()
            Spacer()
            Picker("", selection: $satellite) {
                Text("Mapa").tag(false)
                Text("Satelit").tag(true)
            }
            .pickerStyle(.segmented)
            .fixedSize()
        }
        .padding(12)
    }

    /// Mac: map buttons above the strip of alerts in view.
    private var desktopBottom: some View {
        VStack(alignment: .trailing, spacing: 10) {
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: 8) {
                    RadarControls()
                    trailChip
                }
                Spacer()
                VStack(spacing: 8) {
                    MapRoundButton(symbol: "location", label: "Moja poloha") { locate() }
                    zoomButtons
                    MapRoundButton(symbol: radar.on ? "cloud.rain.fill" : "cloud.rain", active: radar.on, label: "Radar zrážok") {
                        radar.on.toggle()
                    }
                }
            }
            AlertsStrip(alerts: items.compactMap { if case .alert(let a) = $0 { return a } else { return nil } },
                        select: { a in select(.alert(a)) },
                        showAll: { model.tab = .overview })
        }
        .padding(12)
    }

    @ViewBuilder private var trailChip: some View {
        if let trail = model.trail {
            Button { model.trail = nil } label: {
                Label("Trasa: \(trail.name)  ✕", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                    .font(.system(size: 13, weight: .semibold)).foregroundStyle(.black)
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
            Rectangle().fill(Color.white.opacity(0.14)).frame(width: 26, height: 1)
            zoomButton("minus") { zoom(by: 2) }
        }
        .background(.ultraThinMaterial)
        .clipShape(Capsule())
        .overlay(Capsule().stroke(Color.white.opacity(0.12), lineWidth: 1))
    }

    private func zoomButton(_ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 48, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func locate() {
        let c = location.coordinate
        withAnimation {
            camera = .region(MKCoordinateRegion(center: c, span: MKCoordinateSpan(latitudeDelta: 0.4, longitudeDelta: 0.4)))
        }
    }

    /// Map buttons on the right, the radar player and trail on the left, the "around you" card below.
    private var bottomBar: some View {
        VStack(spacing: 10) {
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: 8) {
                    RadarControls()
                    trailChip
                }
                Spacer()
                VStack(spacing: 10) {
                    zoomButtons
                    MapRoundButton(symbol: radar.on ? "cloud.rain.fill" : "cloud.rain", active: radar.on, label: "Radar zrážok") {
                        radar.on.toggle()
                    }
                    MapRoundButton(symbol: "square.3.layers.3d", label: "Vrstvy") { showLayers = true }
                    MapRoundButton(symbol: "location", label: "Moja poloha") { locate() }
                }
            }
            .padding(.horizontal, 14)
            searchHere
            NearbyCard(nearby: model.nearby, place: model.placeName, radiusKm: settings.radiusKm) { model.tab = .overview }
                .padding(.horizontal, 10)
        }
        .padding(.bottom, 8)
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
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                AppTitle()
                Spacer()
                LiveBadge(updated: model.updated, loading: model.loading)
            }
            .padding(.horizontal, 16)
            Button { showSearch = true } label: {
                HStack(spacing: 10) {
                    Image(systemName: "magnifyingglass").font(.system(size: 17, weight: .medium))
                    Text("Hľadať miesto alebo objekt").font(.system(size: 17))
                    Spacer()
                }
                .foregroundStyle(Theme.dim)
                .padding(.horizontal, 14).padding(.vertical, 12)
                .background(.ultraThinMaterial)
                .clipShape(RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.white.opacity(0.12), lineWidth: 1))
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 16)
            GroupBar(settings: settings, counts: counts) { showLayers = true }
        }
        .padding(.top, 4).padding(.bottom, 10)
        .background(LinearGradient(colors: [Theme.background, Theme.background.opacity(0.85), .clear],
                                   startPoint: .top, endPoint: .bottom).ignoresSafeArea(edges: .top))
    }

    /// The map reloads by itself after every move; only an error is shown here.
    @ViewBuilder private var searchHere: some View {
        if let error = model.error {
            Text(error).font(.system(size: 12)).foregroundStyle(Theme.red)
                .padding(10).background(Theme.panel).clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }
}

/// The map's sheets, kept apart so the body stays small enough to type-check.
private struct Sheets: ViewModifier {
    @Binding var showLayers: Bool
    let counts: [String: Int]
    @Binding var selectedCar: Car?
    @Binding var selectedMember: FamilyMember?
    @Binding var clusterList: PinCluster?
    @Binding var showSearch: Bool
    @Binding var selected: MapItem?
    @Binding var camera: MapCameraPosition
    let select: (MapItem) -> Void

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: $showLayers) {
                LayersSheet(counts: counts)
                    .presentationDetents([.large])
                    .presentationBackground(Theme.background)
            }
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
                        select(item)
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
                    .presentationDetents([.fraction(0.6), .large])
                    .presentationBackground(Theme.background)
            }
    }
}
