import SwiftUI

/// Card at the bottom of the map: the place, the radius and what is around; opens the overview.
struct NearbyCard: View {
    let nearby: NearbyResponse?
    let place: String?
    let radiusKm: Double
    let open: () -> Void
    @ObservedObject private var settings = LayerSettings.shared

    var body: some View {
        let alerts = (nearby?.alerts ?? []).filter { settings.shows($0.kind) }
        let critical = alerts.filter { ["critical", "high"].contains($0.severity) }.count
        let places = (nearby?.places ?? []).filter { settings.shows($0.kind) }.count
        Button(action: open) {
            VStack(alignment: .leading, spacing: 12) {
                Capsule().fill(Color.white.opacity(0.25)).frame(width: 38, height: 5).frame(maxWidth: .infinity)
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("V okolí").font(.system(size: 22, weight: .bold)).foregroundStyle(.white)
                        Text("\(place ?? "Moja poloha") · \(Int(radiusKm)) km").font(.system(size: 15)).foregroundStyle(Theme.dim)
                    }
                    Spacer()
                    Image(systemName: "chevron.right").font(.system(size: 17, weight: .semibold)).foregroundStyle(Theme.dim)
                }
                HStack(spacing: 14) {
                    stat("exclamationmark.triangle", color: critical > 0 ? Theme.red : Theme.amber,
                         text: "\(alerts.count) \(Self.plural(alerts.count, "udalosť", "udalosti", "udalostí"))")
                    divider
                    stat("mappin.and.ellipse", color: Theme.cyan, text: "\(places) \(Self.plural(places, "miesto", "miesta", "miest"))")
                    Spacer(minLength: 0)
                }
            }
            .padding(.horizontal, 18).padding(.top, 8).padding(.bottom, 16)
            .background(.ultraThinMaterial)
            .background(Theme.panel.opacity(0.6))
            .clipShape(RoundedRectangle(cornerRadius: 24))
            .overlay(RoundedRectangle(cornerRadius: 24).stroke(Color.white.opacity(0.1), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    private var divider: some View { Rectangle().fill(Color.white.opacity(0.18)).frame(width: 1, height: 22) }

    private func stat(_ symbol: String, color: Color, text: String) -> some View {
        HStack(spacing: 7) {
            Image(systemName: symbol).font(.system(size: 17, weight: .semibold)).foregroundStyle(color)
            Text(text).font(.system(size: 16, weight: .medium)).foregroundStyle(.white).lineLimit(1).fixedSize()
        }
    }

    /// Slovak plural: 1 udalosť, 2–4 udalosti, 5 and more (and 0) udalostí.
    static func plural(_ n: Int, _ one: String, _ few: String, _ many: String) -> String {
        n == 1 ? one : (2...4).contains(n) ? few : many
    }
}
