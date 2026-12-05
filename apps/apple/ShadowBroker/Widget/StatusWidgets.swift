import SwiftUI
import WidgetKit

struct StatusEntry: TimelineEntry {
    let date: Date
    let status: StatusSnapshot?
}

struct StatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> StatusEntry { StatusEntry(date: Date(), status: .preview) }

    func getSnapshot(in context: Context, completion: @escaping (StatusEntry) -> Void) {
        completion(StatusEntry(date: Date(), status: context.isPreview ? .preview : StatusSnapshot.load() ?? .preview))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<StatusEntry>) -> Void) {
        completion(Timeline(entries: [StatusEntry(date: Date(), status: StatusSnapshot.load())],
                            policy: .after(Date(timeIntervalSinceNow: 15 * 60))))
    }
}

private func carColor(_ tone: String) -> Color {
    switch tone {
    case "alarm": return W.red
    case "moving": return W.amber
    default: return W.green
    }
}

private func warnColor(_ level: Int?) -> Color {
    switch level ?? 2 {
    case 4: return W.red
    case 3: return W.orange
    default: return W.amber
    }
}

private func degrees(_ t: Double?) -> String { t.map { String(format: "%.0f°", $0) } ?? "–" }

private func distance(_ km: Double?) -> String {
    guard let km else { return "" }
    return km < 1 ? String(format: "%.0f m", km * 1000) : String(format: "%.1f km", km)
}

private func memberColor(_ hex: String?) -> Color {
    guard let hex = hex?.trimmingCharacters(in: CharacterSet(charactersIn: "#")), hex.count == 6,
          let v = Int(hex, radix: 16) else { return Color(red: 0.65, green: 0.55, blue: 0.98) }
    return Color(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
}

private struct Empty: View {
    var body: some View {
        Text("Otvor ShadowBroker a prihlás sa.").font(W.mono(11)).foregroundStyle(W.dim)
    }
}

// MARK: - Weather and car

struct StatusWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: StatusEntry

    var body: some View {
        Group {
            if let s = entry.status {
                switch family {
                case .accessoryCircular: circular(s)
                case .accessoryRectangular: rectangular(s)
                case .accessoryInline: inline(s)
                case .systemSmall: weather(s, compact: true).widgetURL(AppLink.overview)
                default: medium(s)
                }
            } else {
                Empty()
            }
        }
        .containerBackground(for: .widget) { W.background }
    }

    @ViewBuilder
    private func weather(_ s: StatusSnapshot, compact: Bool) -> some View {
        if let w = s.weather {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 4) {
                    Text((w.district ?? "POČASIE").uppercased()).font(W.mono(9, .bold)).foregroundStyle(W.cyan).lineLimit(1)
                    Spacer(minLength: 0)
                }
                HStack(alignment: .center, spacing: 6) {
                    Image(systemName: WeatherSymbol.name(w.code, day: w.isDay))
                        .symbolRenderingMode(.multicolor).font(.system(size: compact ? 26 : 22))
                    Text(degrees(w.temp)).font(W.mono(compact ? 30 : 26, .bold)).foregroundStyle(.white)
                }
                Text(w.summary).font(W.mono(10)).foregroundStyle(.white.opacity(0.8)).lineLimit(1)
                Text("\(degrees(w.min)) / \(degrees(w.max))").font(W.mono(9)).foregroundStyle(W.dim)
                Spacer(minLength: 0)
                if let warning = w.warning {
                    Label(warning, systemImage: "exclamationmark.triangle.fill")
                        .font(W.mono(9, .semibold)).foregroundStyle(warnColor(w.warningLevel)).lineLimit(1)
                }
            }
        } else {
            Text("Počasie sa načíta po otvorení aplikácie.").font(W.mono(10)).foregroundStyle(W.dim)
        }
    }

    @ViewBuilder
    private func car(_ s: StatusSnapshot) -> some View {
        if let c = s.car {
            Link(destination: AppLink.focus(c.lat, c.lon)) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 4) {
                        Image(systemName: "car.side.fill").font(.system(size: 10))
                        Text(c.name.uppercased()).font(W.mono(9, .bold)).lineLimit(1)
                    }
                    .foregroundStyle(carColor(c.tone))
                    Text(c.state).font(W.mono(12, .bold)).foregroundStyle(carColor(c.tone)).lineLimit(1)
                    if let fuel = c.fuelPct {
                        gauge(label: "⛽", value: fuel, color: fuel < 15 ? W.red : W.cyan)
                    }
                    if let soc = c.batterySoc {
                        gauge(label: c.charging ? "⚡︎" : "🔋", value: soc, color: soc < 15 ? W.red : W.green)
                    }
                    Spacer(minLength: 0)
                    HStack(spacing: 6) {
                        if let r = c.rangeKm { Text("\(Int(r)) km").foregroundStyle(.white) }
                        Text(distance(c.distanceKm)).foregroundStyle(W.dim)
                    }
                    .font(W.mono(9))
                }
            }
        } else {
            Text("Auto nie je pripojené.").font(W.mono(10)).foregroundStyle(W.dim)
        }
    }

    private func gauge(label: String, value: Double, color: Color) -> some View {
        HStack(spacing: 4) {
            Text(label).font(.system(size: 9))
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.12))
                    Capsule().fill(color).frame(width: g.size.width * min(1, max(0, value / 100)))
                }
            }
            .frame(height: 5)
            Text("\(Int(value))%").font(W.mono(9, .semibold)).foregroundStyle(.white).frame(width: 30, alignment: .trailing)
        }
    }

    private func medium(_ s: StatusSnapshot) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Link(destination: AppLink.overview) { weather(s, compact: false) }
                .frame(maxWidth: .infinity, alignment: .leading)
            Rectangle().fill(Color.white.opacity(0.1)).frame(width: 1)
            car(s).frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Lock screen: the car's fuel or battery as a ring, the temperature without a car.
    @ViewBuilder
    private func circular(_ s: StatusSnapshot) -> some View {
        if let c = s.car, let value = c.batterySoc ?? c.fuelPct {
            Gauge(value: value, in: 0...100) {
                Image(systemName: "car.side.fill")
            } currentValueLabel: {
                Text("\(Int(value))")
            }
            .gaugeStyle(.accessoryCircular)
            .widgetURL(AppLink.focus(c.lat, c.lon))
        } else if let w = s.weather {
            VStack(spacing: 0) {
                Image(systemName: WeatherSymbol.name(w.code, day: w.isDay)).font(.system(size: 14))
                Text(degrees(w.temp)).font(.system(size: 15, weight: .semibold))
            }
        } else {
            Image(systemName: "car.side")
        }
    }

    private func rectangular(_ s: StatusSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            if let w = s.weather {
                HStack(spacing: 4) {
                    Image(systemName: WeatherSymbol.name(w.code, day: w.isDay))
                    Text("\(degrees(w.temp)) \(w.summary)").lineLimit(1)
                }
                .font(.system(size: 13, weight: .semibold))
                if let warning = w.warning { Text("⚠︎ \(warning)").font(.system(size: 11)).lineLimit(1) }
            }
            if let c = s.car {
                Text("\(c.state) · \(c.rangeKm.map { "\(Int($0)) km" } ?? "")").font(.system(size: 11)).lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func inline(_ s: StatusSnapshot) -> some View {
        Group {
            if let w = s.weather {
                Label("\(degrees(w.temp)) \(w.summary)", systemImage: WeatherSymbol.name(w.code, day: w.isDay))
            } else if let c = s.car {
                Label(c.state, systemImage: "car.side.fill")
            }
        }
    }
}

struct StatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ShadowBrokerStatus", provider: StatusProvider()) { entry in
            StatusWidgetView(entry: entry)
        }
        .configurationDisplayName("Počasie a auto")
        .description("Počasie s výstrahami SHMÚ a stav tvojho auta.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

// MARK: - Family

struct FamilyWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: StatusEntry

    var body: some View {
        Group {
            if let s = entry.status {
                switch family {
                case .accessoryRectangular: lockScreen(s)
                default: list(s)
                }
            } else {
                Empty()
            }
        }
        .containerBackground(for: .widget) { W.background }
    }

    private var limit: Int {
        switch family {
        case .systemSmall: return 3
        case .systemLarge: return 8
        default: return 4
        }
    }

    private func list(_ s: StatusSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("RODINA").font(W.mono(9, .bold)).foregroundStyle(W.cyan)
                Spacer()
                Text(s.updated, style: .time).font(W.mono(9)).foregroundStyle(W.dim)
            }
            if s.family.isEmpty {
                Text("Nikto nezdieľa polohu.").font(W.mono(10)).foregroundStyle(W.dim)
            }
            ForEach(s.family.prefix(limit), id: \.self) { m in
                Link(destination: AppLink.focus(m.lat, m.lon)) { row(m) }
            }
            Spacer(minLength: 0)
        }
    }

    private func row(_ m: StatusSnapshot.Member) -> some View {
        HStack(spacing: 6) {
            Text(m.initials).font(W.mono(9, .bold)).foregroundStyle(.black)
                .frame(width: 22, height: 22).background(Circle().fill(memberColor(m.color)))
            VStack(alignment: .leading, spacing: 0) {
                Text(m.name).font(W.mono(10, .semibold)).foregroundStyle(.white).lineLimit(1)
                Text(m.place).font(W.mono(9)).foregroundStyle(W.dim).lineLimit(1)
            }
            Spacer(minLength: 0)
            if family != .systemSmall, let b = m.battery {
                Text("\(Int(b))%").font(W.mono(9)).foregroundStyle(b < 20 ? W.red : W.dim)
            }
        }
    }

    private func lockScreen(_ s: StatusSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            ForEach(s.family.prefix(3), id: \.self) { m in
                Text("\(m.name): \(m.place)").font(.system(size: 12)).lineLimit(1)
            }
            if s.family.isEmpty { Text("Rodina: bez polohy").font(.system(size: 12)) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct FamilyWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ShadowBrokerFamily", provider: StatusProvider()) { entry in
            FamilyWidgetView(entry: entry)
        }
        .configurationDisplayName("Rodina")
        .description("Kde je tvoja rodina a koľko majú batérie.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge, .accessoryRectangular])
    }
}
