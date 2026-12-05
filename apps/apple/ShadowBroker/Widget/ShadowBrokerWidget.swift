import SwiftUI
import WidgetKit

enum W {
    static let background = Color(red: 0.03, green: 0.06, blue: 0.08)
    static let cyan = Color(red: 0.13, green: 0.85, blue: 0.93)
    static let dim = Color.white.opacity(0.5)
    static let red = Color(red: 0.94, green: 0.27, blue: 0.27)
    static let orange = Color(red: 0.98, green: 0.45, blue: 0.09)
    static let amber = Color(red: 0.98, green: 0.80, blue: 0.08)
    static let green = Color(red: 0.13, green: 0.77, blue: 0.37)

    static func mono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }

    static func severity(_ s: String) -> Color {
        switch s {
        case "critical": return red
        case "high": return orange
        case "medium": return amber
        default: return cyan
        }
    }
}

struct SnapshotEntry: TimelineEntry {
    let date: Date
    let snapshot: WidgetSnapshot?
}

struct SnapshotProvider: TimelineProvider {
    func placeholder(in context: Context) -> SnapshotEntry { SnapshotEntry(date: Date(), snapshot: .preview) }

    func getSnapshot(in context: Context, completion: @escaping (SnapshotEntry) -> Void) {
        completion(SnapshotEntry(date: Date(), snapshot: context.isPreview ? .preview : WidgetSnapshot.load() ?? .preview))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<SnapshotEntry>) -> Void) {
        // The app pushes new data; this only re-reads it now and then.
        completion(Timeline(entries: [SnapshotEntry(date: Date(), snapshot: WidgetSnapshot.load())],
                            policy: .after(Date(timeIntervalSinceNow: 15 * 60))))
    }
}

struct AlertsWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: SnapshotEntry

    var body: some View {
        Group {
            if let s = entry.snapshot {
                switch family {
                case .accessoryRectangular: lockScreen(s)
                case .accessoryInline: Text("⚠︎ \(s.critical + s.high) vážnych v okolí")
                case .systemSmall: small(s)
                default: medium(s)
                }
            } else {
                Text("Otvor ShadowBroker a prihlás sa.").font(W.mono(11)).foregroundStyle(W.dim)
            }
        }
        .containerBackground(for: .widget) { W.background }
        .widgetURL(AppLink.overview)
    }

    private func header(_ s: WidgetSnapshot) -> some View {
        HStack(spacing: 4) {
            Circle().fill(W.green).frame(width: 6, height: 6)
            Text("SHADOWBROKER").font(W.mono(9, .bold)).foregroundStyle(W.cyan)
            Spacer()
            Text(s.updated, style: .time).font(W.mono(9)).foregroundStyle(W.dim)
        }
    }

    private func count(_ n: Int, _ label: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("\(n)").font(W.mono(24, .bold)).foregroundStyle(n > 0 ? color : W.dim)
            Text(label).font(W.mono(8, .semibold)).foregroundStyle(W.dim)
        }
    }

    private func radiation(_ s: WidgetSnapshot) -> some View {
        Group {
            if let u = s.radiationUsvH {
                Text(String(format: "☢ %.3f µSv/h", u))
                    .font(W.mono(10, .semibold))
                    .foregroundStyle(s.radiationAnomaly ? W.red : u < 0.2 ? W.green : u < 0.3 ? W.amber : W.orange)
            }
        }
    }

    private func small(_ s: WidgetSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            header(s)
            HStack(spacing: 12) {
                count(s.critical, "KRITICKÉ", W.red)
                count(s.high, "VYSOKÉ", W.orange)
            }
            Spacer(minLength: 0)
            Text("\(s.total) upozornení do \(Int(s.radiusKm)) km").font(W.mono(9)).foregroundStyle(W.dim)
            radiation(s)
        }
    }

    private func medium(_ s: WidgetSnapshot) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                header(s)
                count(s.critical, "KRITICKÉ", W.red)
                count(s.high, "VYSOKÉ", W.orange)
                Spacer(minLength: 0)
                radiation(s)
            }
            .frame(width: 110)
            VStack(alignment: .leading, spacing: 6) {
                if s.top.isEmpty {
                    Text("V okolí je pokoj.").font(W.mono(11)).foregroundStyle(W.dim)
                }
                ForEach(s.top.prefix(3), id: \.self) { item in
                    HStack(alignment: .top, spacing: 6) {
                        RoundedRectangle(cornerRadius: 1).fill(W.severity(item.severity)).frame(width: 3, height: 26)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(item.title).font(W.mono(10, .semibold)).foregroundStyle(.white).lineLimit(1)
                            Text("\(item.category) · \(String(format: "%.0f km", item.distanceKm))")
                                .font(W.mono(8)).foregroundStyle(W.dim)
                        }
                    }
                }
                Spacer(minLength: 0)
            }
        }
    }

    private func lockScreen(_ s: WidgetSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text("ShadowBroker").font(.system(size: 11, weight: .bold))
            Text("\(s.critical) kritické · \(s.high) vysoké")
            if let first = s.top.first { Text(first.title).lineLimit(1).font(.system(size: 11)) }
        }
    }
}

struct AlertsWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ShadowBrokerAlerts", provider: SnapshotProvider()) { entry in
            AlertsWidgetView(entry: entry)
        }
        .configurationDisplayName("Upozornenia v okolí")
        .description("Kritické a vysoké upozornenia a radiácia okolo teba.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryRectangular, .accessoryInline])
    }
}

@main
struct ShadowBrokerWidgets: WidgetBundle {
    var body: some Widget {
        AlertsWidget()
        StatusWidget()
        FamilyWidget()
        ChargingLiveActivity()
    }
}
