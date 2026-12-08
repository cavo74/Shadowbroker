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
            IconTile(symbol: "atom", color: color)
            VStack(alignment: .leading, spacing: 3) {
                Text(station.network).font(.system(size: 13, weight: .semibold)).foregroundStyle(color)
                Text(station.name).font(.system(size: 16, weight: .semibold)).foregroundStyle(.white).lineLimit(1)
                if let usual = station.usualUsvH {
                    Text(String(format: "bežne %.3f µSv/h", usual)).font(.system(size: 13)).foregroundStyle(Theme.dim)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(String(format: "%.3f", station.usvH)).font(.system(size: 18, weight: .bold)).foregroundStyle(color)
                Text("µSv/h · \(station.distanceKm.kmText)").font(.system(size: 12)).foregroundStyle(Theme.dim)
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
        ListRow(symbol: "newspaper.fill", color: color, category: "Riziko \(Int(item.riskScore))"
                    + (item.articles > 1 ? " · \(item.articles) článkov" : ""),
                title: item.title, meta: item.source)
    }
}
