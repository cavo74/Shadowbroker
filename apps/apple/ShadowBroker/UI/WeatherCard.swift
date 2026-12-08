import SwiftUI

/// Weather where you are: SHMÚ warnings as banners above a card with now, the next hours and three days.
struct WeatherCard: View {
    let weather: Weather

    static func warnColor(_ level: Int?) -> Color {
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
        let name = f.string(from: d)
        return name.prefix(1).uppercased() + name.dropFirst()
    }

    var body: some View {
        VStack(spacing: 12) {
            ForEach(weather.warnings, id: \.self) { WarningBanner(warning: $0) }
            card
        }
    }

    private var card: some View {
        VStack(spacing: 0) {
            HStack(spacing: 16) {
                Image(systemName: WeatherSymbol.name(weather.weatherCode, day: weather.isDay ?? true))
                    .symbolRenderingMode(.multicolor)
                    .font(.system(size: 46))
                    .frame(width: 64)
                divider
                VStack(alignment: .leading, spacing: 2) {
                    Text(deg(weather.temp)).font(.system(size: 42, weight: .bold)).foregroundStyle(.white)
                    Text(weather.summary.prefix(1).uppercased() + weather.summary.dropFirst()).font(.system(size: 16)).foregroundStyle(Theme.dim).lineLimit(2)
                }
                Spacer(minLength: 0)
                divider
                VStack(alignment: .trailing, spacing: 8) {
                    fact("Pocitovo", deg(weather.feelsLike))
                    if let w = weather.windKmh {
                        fact("Vietor", "\(Int(w.rounded())) km/h",
                             color: (weather.gustsKmh ?? 0) >= 60 ? Theme.orange : .white)
                    }
                }
            }
            .padding(.bottom, 16)
            Divider().overlay(Theme.border)
            HStack(spacing: 0) {
                ForEach(weather.hours.prefix(6), id: \.self) { h in
                    VStack(spacing: 6) {
                        Text(h.time).font(.system(size: 14)).foregroundStyle(Theme.dim)
                        Image(systemName: WeatherSymbol.name(h.weatherCode))
                            .symbolRenderingMode(.multicolor).font(.system(size: 20)).frame(height: 24)
                        Text(deg(h.temp)).font(.system(size: 16, weight: .semibold)).foregroundStyle(.white)
                        if weather.hours.prefix(6).contains(where: { ($0.precipProb ?? 0) >= 20 }) {
                            Text((h.precipProb ?? 0) >= 20 ? "\(Int(h.precipProb ?? 0)) %" : " ")
                                .font(.system(size: 11)).foregroundStyle(Theme.cyan)
                        }
                    }
                    .frame(maxWidth: .infinity)
                }
            }
            .padding(.vertical, 14)
            Divider().overlay(Theme.border)
            ForEach(Array(weather.days.enumerated()), id: \.offset) { i, d in
                if i > 0 { Divider().overlay(Theme.border) }
                HStack(spacing: 10) {
                    Text(dayName(d.date, i)).font(.system(size: 16)).foregroundStyle(.white)
                        .frame(width: 84, alignment: .leading)
                    Image(systemName: WeatherSymbol.name(d.weatherCode)).symbolRenderingMode(.multicolor)
                        .font(.system(size: 18)).frame(width: 28)
                    Text(d.summary.prefix(1).uppercased() + d.summary.dropFirst()).font(.system(size: 14)).foregroundStyle(Theme.dim).lineLimit(1)
                    Spacer(minLength: 4)
                    Text("\(deg(d.min)) / \(deg(d.max))").font(.system(size: 16, weight: .semibold)).foregroundStyle(.white)
                }
                .padding(.vertical, 11)
            }
        }
        .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 4)
        .background(Theme.panel)
        .clipShape(RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(Theme.border, lineWidth: 1))
    }

    private var divider: some View { Rectangle().fill(Color.white.opacity(0.14)).frame(width: 1, height: 56) }

    private func fact(_ label: String, _ value: String, color: Color = .white) -> some View {
        HStack(spacing: 6) {
            Text(label).font(.system(size: 15)).foregroundStyle(Theme.dim)
            Text(value).font(.system(size: 15, weight: .semibold)).foregroundStyle(color)
        }
    }
}

/// A SHMÚ warning: tinted banner with the event, what to expect and until when.
struct WarningBanner: View {
    let warning: Weather.Warning

    private var until: String? {
        guard let exp = warning.expires else { return nil }
        let f = ISO8601DateFormatter()
        guard let date = f.date(from: exp) else { return "Platí do " + exp.prefix(16).replacingOccurrences(of: "T", with: " ") }
        let out = DateFormatter()
        out.locale = Locale(identifier: "sk_SK")
        out.dateFormat = "d. M. · HH:mm"
        return "Platí do " + out.string(from: date)
    }

    var body: some View {
        let color = WeatherCard.warnColor(warning.level)
        HStack(spacing: 14) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 26))
                .foregroundStyle(color)
                .frame(width: 36)
            Rectangle().fill(color.opacity(0.5)).frame(width: 1).padding(.vertical, 2)
            VStack(alignment: .leading, spacing: 3) {
                Text(warning.event ?? "Výstraha").font(.system(size: 17, weight: .bold)).foregroundStyle(color)
                if let d = warning.description?.split(whereSeparator: \.isWhitespace).joined(separator: " "), !d.isEmpty {
                    Text(d).font(.system(size: 15)).foregroundStyle(.white).lineLimit(3)
                }
                if let until { Text(until).font(.system(size: 14)).foregroundStyle(Theme.dim) }
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(color.opacity(0.13))
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(color.opacity(0.6), lineWidth: 1))
    }
}
