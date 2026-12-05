import SwiftUI

enum WeatherSymbol {
    /// SF Symbol for a WMO weather code.
    static func name(_ code: Int?, day: Bool = true) -> String {
        switch code ?? -1 {
        case 0: return day ? "sun.max.fill" : "moon.stars.fill"
        case 1, 2: return day ? "cloud.sun.fill" : "cloud.moon.fill"
        case 3: return "cloud.fill"
        case 45, 48: return "cloud.fog.fill"
        case 51...57: return "cloud.drizzle.fill"
        case 61...67, 80...82: return "cloud.rain.fill"
        case 71...77, 85, 86: return "cloud.snow.fill"
        case 95...99: return "cloud.bolt.rain.fill"
        default: return "thermometer.medium"
        }
    }
}

/// Weather where you are, with SHMÚ warnings on top.
struct WeatherCard: View {
    let weather: Weather

    private func warnColor(_ level: Int?) -> Color {
        switch level ?? 2 {
        case 4: return Theme.red
        case 3: return Theme.orange
        default: return Theme.amber
        }
    }

    private func deg(_ v: Double?) -> String { v.map { "\(Int($0.rounded()))°" } ?? "–" }

    private func dayName(_ iso: String, _ index: Int) -> String {
        if index == 0 { return "Dnes" }
        if index == 1 { return "Zajtra" }
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        guard let d = f.date(from: iso) else { return iso }
        f.locale = Locale(identifier: "sk_SK")
        f.dateFormat = "EEEE"
        return f.string(from: d).capitalized
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(weather.warnings, id: \.self) { w in
                VStack(alignment: .leading, spacing: 3) {
                    Label((w.event ?? "Výstraha").uppercased(), systemImage: "exclamationmark.triangle.fill")
                        .font(Theme.mono(11, .bold)).foregroundStyle(warnColor(w.level))
                    if let d = w.description, !d.isEmpty {
                        Text(d).font(Theme.mono(10)).foregroundStyle(.white.opacity(0.8)).lineLimit(3)
                    }
                    if let exp = w.expires {
                        Text("do " + exp.prefix(16).replacingOccurrences(of: "T", with: " "))
                            .font(Theme.mono(9)).foregroundStyle(Theme.dim)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(10)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(warnColor(w.level).opacity(0.7)))
            }
            HStack(alignment: .center, spacing: 14) {
                Image(systemName: WeatherSymbol.name(weather.weatherCode, day: weather.isDay ?? true))
                    .symbolRenderingMode(.multicolor)
                    .font(.system(size: 34))
                VStack(alignment: .leading, spacing: 2) {
                    Text(deg(weather.temp)).font(Theme.mono(28, .bold)).foregroundStyle(.white)
                    Text(weather.summary).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 3) {
                    Text("pocitovo \(deg(weather.feelsLike))").font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    if let w = weather.windKmh {
                        Text("vietor \(Int(w)) km/h" + (weather.gustsKmh.map { ", nárazy \(Int($0))" } ?? ""))
                            .font(Theme.mono(10)).foregroundStyle((weather.gustsKmh ?? 0) >= 60 ? Theme.orange : Theme.dim)
                    }
                    if let d = weather.district { Text("okres \(d)").font(Theme.mono(9)).foregroundStyle(Theme.dim) }
                }
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 14) {
                    ForEach(weather.hours, id: \.self) { h in
                        VStack(spacing: 4) {
                            Text(h.time).font(Theme.mono(9)).foregroundStyle(Theme.dim)
                            Image(systemName: WeatherSymbol.name(h.weatherCode)).symbolRenderingMode(.multicolor).font(.system(size: 15))
                            Text(deg(h.temp)).font(Theme.mono(11, .semibold)).foregroundStyle(.white)
                            Text((h.precipProb ?? 0) >= 20 ? "\(Int(h.precipProb ?? 0)) %" : " ")
                                .font(Theme.mono(8)).foregroundStyle(Theme.cyan)
                        }
                    }
                }
            }
            Divider().overlay(Theme.border)
            ForEach(Array(weather.days.enumerated()), id: \.offset) { i, d in
                HStack {
                    Text(dayName(d.date, i)).font(Theme.mono(11)).foregroundStyle(.white).frame(width: 80, alignment: .leading)
                    Image(systemName: WeatherSymbol.name(d.weatherCode)).symbolRenderingMode(.multicolor).frame(width: 24)
                    Text(d.summary).font(Theme.mono(10)).foregroundStyle(Theme.dim).lineLimit(1)
                    Spacer()
                    Text("\(deg(d.min)) / \(deg(d.max))").font(Theme.mono(11, .semibold)).foregroundStyle(.white)
                }
            }
        }
        .panel(stroke: weather.warnings.isEmpty ? Theme.border : warnColor(weather.warnings.map { $0.level ?? 2 }.max()).opacity(0.6))
    }
}
