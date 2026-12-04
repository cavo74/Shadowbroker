import SwiftUI

struct Field: View {
    let label: String
    let value: String
    var color: Color = .white

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label.uppercased()).font(Theme.mono(10)).foregroundStyle(Theme.dim)
            Text(value).font(Theme.mono(14, .semibold)).foregroundStyle(color).lineLimit(3)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.border, lineWidth: 1))
    }
}

/// Bottom card of a tapped pin: category, title, severity, facts and actions.
struct DetailSheet: View {
    let item: MapItem
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Label(item.category, systemImage: item.symbol)
                        .font(Theme.mono(11, .bold))
                        .foregroundStyle(item.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .overlay(Capsule().stroke(item.color.opacity(0.7), lineWidth: 1))
                    Spacer()
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(Theme.dim)
                            .padding(8).overlay(Circle().stroke(Theme.border))
                    }
                    .buttonStyle(.plain)
                }
                HStack(alignment: .top) {
                    Text(item.title.isEmpty ? item.category : item.title)
                        .font(Theme.mono(19, .bold))
                        .foregroundStyle(item.color)
                    Spacer()
                    if case .alert(let a) = item { SeverityTag(severity: a.severity) }
                }
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    facts
                }
                .panel()
                if !text.isEmpty {
                    Text(text).font(Theme.mono(13)).foregroundStyle(.white.opacity(0.85))
                }
                actions
            }
            .padding(18)
        }
        .background(Theme.background)
    }

    @ViewBuilder private var facts: some View {
        if case .vehicle(let v) = item {
            if !v.detail.isEmpty { Field(label: "Detail", value: v.detail) }
            if !v.country.isEmpty { Field(label: "Krajina", value: v.country) }
            if let h = v.heading { Field(label: "Kurz", value: "\(Int(h))°", color: Theme.cyan) }
        } else if case .alert(let a) = item, ["news", "conflict"].contains(a.kind) {
            EmptyView()
        } else {
            Field(label: "Vzdialenosť", value: item.distanceKm.kmText, color: Theme.cyan)
        }
        switch item {
        case .alert(let a):
            Field(label: "Zdroj", value: a.source)
            if let time = a.time { Field(label: "Čas", value: time.replacingOccurrences(of: "T", with: " ").replacingOccurrences(of: "Z", with: " UTC")) }
            if a.planned == true { Field(label: "Typ", value: "plánované", color: Theme.amber) }
        case .vehicle:
            EmptyView()
        case .place(let p):
            if !p.address.isEmpty { Field(label: "Adresa", value: p.address) }
            if !p.openingHours.isEmpty { Field(label: "Otvorené", value: p.openingHours) }
            if p.kind == "hospital", let er = p.emergency { Field(label: "Pohotovosť", value: er ? "áno" : "nie", color: er ? Theme.green : Theme.dim) }
            if p.kind == "embassy", !p.country.isEmpty { Field(label: "Krajina", value: p.country) }
        }
    }

    private var text: String {
        if case .alert(let a) = item, !["news", "conflict"].contains(a.kind) { return a.description }
        return ""
    }

    private var actions: some View {
        HStack(spacing: 10) {
            if case .alert(let a) = item, ["news", "conflict"].contains(a.kind), let url = URL(string: a.description) {
                ActionButton(title: "Článok", symbol: "safari") { openURL(url) }
            }
            ActionButton(title: "Apple Mapy", symbol: "map") {
                openURL(URL(string: String(format: "https://maps.apple.com/?daddr=%.6f,%.6f", item.coordinate.latitude, item.coordinate.longitude))!)
            }
            ActionButton(title: "Waze", symbol: "car.fill") {
                openURL(URL(string: String(format: "https://waze.com/ul?ll=%.6f,%.6f&navigate=yes", item.coordinate.latitude, item.coordinate.longitude))!)
            }
            if case .place(let p) = item, let phone = p.phone.split(separator: ",").first {
                let digits = phone.filter { "+0123456789".contains($0) }
                if let url = URL(string: "tel:\(digits)") {
                    ActionButton(title: "Volať", symbol: "phone.fill") { openURL(url) }
                }
            }
        }
    }
}

struct ActionButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title.uppercased(), systemImage: symbol)
                .font(Theme.mono(11, .bold))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .foregroundStyle(Theme.cyan)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.cyan.opacity(0.7), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }
}
