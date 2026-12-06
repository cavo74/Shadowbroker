import SwiftUI

/// Nearest dose rate stations, coloured like the web map.
struct RadiationRow: View {
    let station: RadiationStation

    private var color: Color {
        if station.anomaly { return Theme.red }
        switch station.usvH {
        case ..<0.2: return Theme.green
        case ..<0.3: return Theme.amber
        case ..<1: return Theme.orange
        default: return Theme.red
        }
    }

    var body: some View {
        HStack(spacing: 12) {
            GlowPin(symbol: "atom", color: color).scaleEffect(0.85)
            VStack(alignment: .leading, spacing: 3) {
                Text(station.network.uppercased()).font(Theme.mono(9, .semibold)).foregroundStyle(Theme.dim)
                Text(station.name).font(Theme.mono(13, .bold)).foregroundStyle(.white).lineLimit(1)
                if let usual = station.usualUsvH {
                    Text(String(format: "bežne %.3f µSv/h", usual)).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(String(format: "%.3f", station.usvH)).font(Theme.mono(15, .bold)).foregroundStyle(color)
                Text("µSv/h · \(station.distanceKm.kmText)").font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
        }
        .panel(stroke: station.anomaly ? Theme.red.opacity(0.7) : Theme.border)
    }
}

struct NewsRow: View {
    let item: NewsItem

    private var color: Color {
        switch item.riskScore {
        case 8...: return Theme.red
        case 6..<8: return Theme.orange
        case 4..<6: return Theme.amber
        default: return Theme.cyan
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text("RIZIKO \(Int(item.riskScore))").font(Theme.mono(9, .bold)).foregroundStyle(color)
                if item.articles > 1 {
                    Text("· \(item.articles) článkov").font(Theme.mono(9)).foregroundStyle(Theme.dim)
                }
                Spacer()
                Text(item.source.uppercased()).font(Theme.mono(9)).foregroundStyle(Theme.dim).lineLimit(1)
            }
            Text(item.title).font(Theme.mono(13, .bold)).foregroundStyle(.white).multilineTextAlignment(.leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel(stroke: item.riskScore >= 8 ? Theme.red.opacity(0.5) : Theme.border)
    }
}
