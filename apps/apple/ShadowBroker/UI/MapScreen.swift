import MapKit
import SwiftUI

struct MapScreen: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject private var location = LocationProvider.shared
    @State private var camera: MapCameraPosition = .region(MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: Config.fallbackLatitude, longitude: Config.fallbackLongitude),
        span: MKCoordinateSpan(latitudeDelta: 0.5, longitudeDelta: 0.5)))
    @State private var selected: MapItem?
    @State private var visible: MKCoordinateRegion?
    @State private var centeredOnUser = false

    private var items: [MapItem] {
        (model.nearby?.places.map(MapItem.place) ?? []) + (model.nearby?.alerts.map(MapItem.alert) ?? [])
    }

    var body: some View {
        Map(position: $camera) {
            UserAnnotation()
            ForEach(items) { item in
                Annotation("", coordinate: item.coordinate, anchor: .center) {
                    GlowPin(symbol: item.symbol, color: item.color)
                        .onTapGesture { selected = item }
                }
            }
        }
        .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll))
        .mapControls {
            MapUserLocationButton()
            MapCompass()
            MapScaleView()
        }
        .onMapCameraChange(frequency: .onEnd) { context in visible = context.region }
        .safeAreaInset(edge: .top) { header }
        .overlay(alignment: .bottom) { searchHere }
        .sheet(item: $selected) { item in
            DetailSheet(item: item)
                .presentationDetents([.fraction(0.45), .large])
                .presentationBackground(Theme.background)
        }
        .task {
            location.start()
            if model.nearby == nil { await model.refresh() }
        }
        .onChange(of: location.location) { _, new in
            guard let new, !centeredOnUser else { return }
            centeredOnUser = true
            camera = .region(MKCoordinateRegion(center: new.coordinate, span: MKCoordinateSpan(latitudeDelta: 0.4, longitudeDelta: 0.4)))
            Task { await model.refresh(around: new.coordinate) }
        }
    }

    private var header: some View {
        HStack {
            Text("ShadowBroker").font(Theme.mono(17, .semibold)).foregroundStyle(.white)
            Spacer()
            LiveBadge(updated: model.updated, loading: model.loading)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(LinearGradient(colors: [Theme.background.opacity(0.95), .clear], startPoint: .top, endPoint: .bottom))
    }

    @ViewBuilder private var searchHere: some View {
        if let region = visible, moved(region) {
            Button {
                let radius = max(10, min(150, region.span.latitudeDelta * 111 / 2))
                Task { await model.refresh(around: region.center, radiusKm: radius) }
            } label: {
                Label("HĽADAŤ V TEJTO OBLASTI", systemImage: "scope")
                    .font(Theme.mono(12, .bold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .foregroundStyle(Theme.cyan)
                    .background(Color.black.opacity(0.75))
                    .clipShape(Capsule())
                    .overlay(Capsule().stroke(Theme.cyan.opacity(0.7), lineWidth: 1))
            }
            .buttonStyle(.plain)
            .padding(.bottom, 24)
        } else if let error = model.error {
            Text(error).font(Theme.mono(11)).foregroundStyle(Theme.red)
                .padding(10).background(Color.black.opacity(0.75)).clipShape(RoundedRectangle(cornerRadius: 8))
                .padding(.bottom, 24)
        }
    }

    private func moved(_ region: MKCoordinateRegion) -> Bool {
        let a = CLLocation(latitude: region.center.latitude, longitude: region.center.longitude)
        let b = CLLocation(latitude: model.center.latitude, longitude: model.center.longitude)
        return a.distance(from: b) > 5_000
    }
}
