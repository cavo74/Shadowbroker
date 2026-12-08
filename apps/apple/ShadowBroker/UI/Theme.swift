import SwiftUI

/// Dark navy look: system type, rounded cards with hairline borders, cyan accent.
enum Theme {
    static let background = Color(red: 0.07, green: 0.09, blue: 0.12)
    static let panel = Color(red: 0.12, green: 0.15, blue: 0.19)
    static let border = Color.white.opacity(0.09)
    static let dim = Color.white.opacity(0.58)
    static let cyan = Color(red: 0.13, green: 0.87, blue: 0.95)
    static let amber = Color(red: 0.98, green: 0.76, blue: 0.18)
    static let orange = Color(red: 0.98, green: 0.52, blue: 0.16)
    static let red = Color(red: 0.96, green: 0.26, blue: 0.29)
    static let green = Color(red: 0.25, green: 0.86, blue: 0.5)
    static let violet = Color(red: 0.75, green: 0.52, blue: 0.99)

    /// The app's type. Named for the monospaced face it once used; now the system face, a touch larger.
    static func mono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size + 1, weight: weight)
    }

    static let radius: CGFloat = 14

    static func severity(_ s: String) -> Color {
        switch s {
        case "critical": return red
        case "high": return orange
        case "medium": return amber
        case "low": return cyan
        default: return dim
        }
    }

    static func severityLabel(_ s: String) -> String {
        switch s {
        case "critical": return "KRITICKÉ"
        case "high": return "VYSOKÉ"
        case "medium": return "STREDNÉ"
        case "low": return "NÍZKE"
        default: return "INFO"
        }
    }
}

struct PanelStyle: ViewModifier {
    var stroke: Color = Theme.border
    func body(content: Content) -> some View {
        content
            .padding(12)
            .background(Theme.panel)
            .clipShape(RoundedRectangle(cornerRadius: Theme.radius))
            .overlay(RoundedRectangle(cornerRadius: Theme.radius).stroke(stroke, lineWidth: 1))
    }
}

extension View {
    func panel(stroke: Color = Theme.border) -> some View { modifier(PanelStyle(stroke: stroke)) }
}

struct SectionHeader: View {
    let title: String
    var trailing: String?
    var subtitle: String?

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title.prefix(1).uppercased() + title.dropFirst())
                    .font(.system(size: 24, weight: .bold))
                    .foregroundStyle(.white)
                if let subtitle { Text(subtitle).font(.system(size: 15)).foregroundStyle(Theme.dim) }
            }
            Spacer()
            if let trailing {
                Text(trailing).font(.system(size: 13)).foregroundStyle(Theme.dim)
            }
        }
        .padding(.top, 4)
    }
}

struct LiveBadge: View {
    let updated: Date?
    var loading = false

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(loading ? Theme.amber : Theme.green)
                .frame(width: 7, height: 7)
                .shadow(color: loading ? Theme.amber : Theme.green, radius: 3)
            Text(updated.map { $0.formatted(Date.RelativeFormatStyle(presentation: .named, locale: Locale(identifier: "sk_SK"))) } ?? "načítavam")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Theme.dim)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(Theme.panel.opacity(0.9))
        .clipShape(Capsule())
        .overlay(Capsule().stroke(Theme.border, lineWidth: 1))
    }
}

/// The app mark: two rings and a dot.
struct LogoMark: View {
    var size: CGFloat = 26

    var body: some View {
        ZStack {
            Circle().stroke(Theme.cyan, lineWidth: size * 0.09)
            Circle().stroke(Theme.cyan, lineWidth: size * 0.09).padding(size * 0.22)
            Circle().fill(Theme.cyan).frame(width: size * 0.16, height: size * 0.16)
        }
        .frame(width: size, height: size)
    }
}

/// Logo and name at the top of a screen.
struct AppTitle: View {
    var body: some View {
        HStack(spacing: 10) {
            LogoMark()
            Text("ShadowBroker").font(.system(size: 22, weight: .bold)).foregroundStyle(.white)
        }
    }
}

/// A rounded square with the symbol in the item's colour, at the head of a list row.
struct IconTile: View {
    let symbol: String
    let color: Color
    var size: CGFloat = 44

    var body: some View {
        Image(systemName: symbol)
            .font(.system(size: size * 0.42, weight: .semibold))
            .foregroundStyle(color)
            .frame(width: size, height: size)
            .background(color.opacity(0.15))
            .clipShape(RoundedRectangle(cornerRadius: size * 0.27))
    }
}

/// Round map button: dark glass with a cyan symbol, filled when active.
struct MapRoundButton: View {
    let symbol: String
    var active = false
    var label = ""
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(active ? Color.black : .white)
                .frame(width: 46, height: 46)
                .background(active ? AnyShapeStyle(Theme.cyan) : AnyShapeStyle(.ultraThinMaterial))
                .clipShape(Circle())
                .overlay(Circle().stroke(Color.white.opacity(0.12), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// Wide cyan button for a sheet's main action.
struct PrimaryButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.system(size: 17, weight: .semibold))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 15)
                .foregroundStyle(.black)
                .background(Theme.cyan)
                .clipShape(RoundedRectangle(cornerRadius: 16))
        }
        .buttonStyle(.plain)
    }
}

struct SeverityTag: View {
    let severity: String

    var body: some View {
        let color = Theme.severity(severity)
        Text(Theme.severityLabel(severity).prefix(1) + Theme.severityLabel(severity).dropFirst().lowercased())
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(color)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .background(color.opacity(0.15))
            .clipShape(Capsule())
    }
}

struct Chip: View {
    let title: String
    let selected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 14, weight: .medium))
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .foregroundStyle(selected ? Color.black : Color.white.opacity(0.85))
                .background(selected ? Theme.cyan : Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(selected ? Theme.cyan : Theme.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
    }
}

/// A map pin. Moving things are a bare symbol turned the way they head; alerts sit in a
/// ring and places in a rounded square, both in their layer's colour. The chosen one gets a cyan halo.
struct MapPin: View {
    let item: MapItem
    var selected = false

    var body: some View {
        pin
            .frame(width: 40, height: 40)
            .background {
                if selected {
                    Circle().fill(Theme.cyan.opacity(0.15)).overlay(Circle().stroke(Theme.cyan, lineWidth: 2))
                        .frame(width: 46, height: 46)
                }
            }
            .contentShape(Rectangle())
    }

    @ViewBuilder private var pin: some View {
        let color = item.color
        switch item {
        case .vehicle:
            Image(systemName: item.symbol)
                .font(.system(size: 20, weight: .bold))
                .foregroundStyle(color)
                .rotationEffect(item.rotation)
                .shadow(color: .black.opacity(0.9), radius: 1.5)
                .shadow(color: color.opacity(0.5), radius: 4)
        case .alert:
            Image(systemName: item.symbol)
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(color)
                .frame(width: 30, height: 30)
                .background(Circle().fill(Theme.background.opacity(0.88)))
                .overlay(Circle().stroke(color, lineWidth: 2))
                .shadow(color: color.opacity(0.45), radius: 5)
        case .place:
            Image(systemName: item.symbol)
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(color)
                .frame(width: 27, height: 27)
                .background(RoundedRectangle(cornerRadius: 8).fill(Theme.background.opacity(0.88)))
                .overlay(RoundedRectangle(cornerRadius: 8).stroke(color.opacity(0.9), lineWidth: 1.5))
                .shadow(color: .black.opacity(0.5), radius: 2)
        }
    }
}
