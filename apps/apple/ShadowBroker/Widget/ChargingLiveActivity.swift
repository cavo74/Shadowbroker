import ActivityKit
import SwiftUI
import WidgetKit

private func socColor(_ soc: Double) -> Color {
    soc < 20 ? W.red : soc < 50 ? W.amber : W.green
}

private struct Bar: View {
    let soc: Double

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.15))
                Capsule().fill(socColor(soc)).frame(width: g.size.width * min(1, max(0, soc / 100)))
            }
        }
        .frame(height: 8)
    }
}

private struct FullAt: View {
    let state: ChargingAttributes.ContentState

    var body: some View {
        if !state.charging {
            Text("nabíjanie skončilo")
        } else if let full = state.fullAt, full > Date() {
            Text("plné o \(full.formatted(date: .omitted, time: .shortened))")
        } else {
            Text("nabíja sa")
        }
    }
}

struct ChargingLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: ChargingAttributes.self) { context in
            let s = context.state
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Label(context.attributes.carName.uppercased(), systemImage: s.charging ? "bolt.car.fill" : "car.side.fill")
                        .font(W.mono(11, .bold)).foregroundStyle(W.cyan).lineLimit(1)
                    Spacer()
                    Text(s.updated, style: .time).font(W.mono(10)).foregroundStyle(W.dim)
                }
                HStack(alignment: .firstTextBaseline) {
                    Text("\(Int(s.soc)) %").font(W.mono(30, .bold)).foregroundStyle(socColor(s.soc))
                    Spacer()
                    VStack(alignment: .trailing, spacing: 2) {
                        if let r = s.rangeKm { Text("\(Int(r)) km dojazd").foregroundStyle(.white) }
                        FullAt(state: s).foregroundStyle(W.dim)
                    }
                    .font(W.mono(11))
                }
                Bar(soc: s.soc)
            }
            .padding(14)
            .activityBackgroundTint(W.background)
            .activitySystemActionForegroundColor(W.cyan)
            .widgetURL(AppLink.focus(context.attributes.lat, context.attributes.lon))
        } dynamicIsland: { context in
            let s = context.state
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Label("\(Int(s.soc)) %", systemImage: "bolt.car.fill")
                        .font(W.mono(16, .bold)).foregroundStyle(socColor(s.soc))
                }
                DynamicIslandExpandedRegion(.trailing) {
                    if let r = s.rangeKm { Text("\(Int(r)) km").font(W.mono(14, .semibold)) }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 6) {
                        Bar(soc: s.soc)
                        HStack {
                            Text(context.attributes.carName).lineLimit(1)
                            Spacer()
                            FullAt(state: s)
                        }
                        .font(W.mono(11)).foregroundStyle(W.dim)
                    }
                }
            } compactLeading: {
                Image(systemName: "bolt.car.fill").foregroundStyle(socColor(s.soc))
            } compactTrailing: {
                Text("\(Int(s.soc))%").font(W.mono(12, .bold)).foregroundStyle(socColor(s.soc))
            } minimal: {
                Text("\(Int(s.soc))").font(W.mono(11, .bold)).foregroundStyle(socColor(s.soc))
            }
            .widgetURL(AppLink.focus(context.attributes.lat, context.attributes.lon))
        }
    }
}
