import SwiftUI

/// Dark, dense "situation room" look: monospaced type, thin borders, neon accents.
enum Theme {
    static let background = Color(red: 0.03, green: 0.05, blue: 0.08)
    static let panel = Color(red: 0.07, green: 0.09, blue: 0.12)
    static let border = Color.white.opacity(0.12)
    static let dim = Color.white.opacity(0.55)
    static let cyan = Color(red: 0.13, green: 0.87, blue: 0.95)
    static let amber = Color(red: 0.98, green: 0.76, blue: 0.18)
    static let orange = Color(red: 0.98, green: 0.52, blue: 0.16)
    static let red = Color(red: 0.96, green: 0.26, blue: 0.29)
    static let green = Color(red: 0.25, green: 0.86, blue: 0.5)
    static let violet = Color(red: 0.75, green: 0.52, blue: 0.99)

    static func mono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }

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
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(stroke, lineWidth: 1))
    }
}

extension View {
    func panel(stroke: Color = Theme.border) -> some View { modifier(PanelStyle(stroke: stroke)) }
}

struct SectionHeader: View {
    let title: String
    var trailing: String?

    var body: some View {
        HStack(spacing: 8) {
            Text("// " + title.uppercased())
                .font(Theme.mono(11, .semibold))
                .foregroundStyle(Theme.dim)
            Rectangle().fill(Theme.border).frame(height: 1)
            if let trailing {
                Text(trailing.uppercased()).font(Theme.mono(10)).foregroundStyle(Theme.dim)
            }
        }
    }
}

struct LiveBadge: View {
    let updated: Date?
    var loading = false

    var body: some View {
        HStack(spacing: 7) {
            Circle()
                .fill(loading ? Theme.amber : Theme.green)
                .frame(width: 7, height: 7)
                .shadow(color: loading ? Theme.amber : Theme.green, radius: 4)
            VStack(alignment: .leading, spacing: 0) {
                Text("LIVE").font(Theme.mono(11, .bold)).foregroundStyle(Theme.green)
                Text(updated.map { $0.formatted(.relative(presentation: .named)) } ?? "—")
                    .font(Theme.mono(8))
                    .foregroundStyle(Theme.dim)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Color.black.opacity(0.65))
        .clipShape(Capsule())
        .overlay(Capsule().stroke(Theme.green.opacity(0.6), lineWidth: 1))
    }
}

struct SeverityTag: View {
    let severity: String

    var body: some View {
        let color = Theme.severity(severity)
        Text(Theme.severityLabel(severity))
            .font(Theme.mono(10, .bold))
            .foregroundStyle(color)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .overlay(RoundedRectangle(cornerRadius: 4).stroke(color, lineWidth: 1))
    }
}

struct Chip: View {
    let title: String
    let selected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title.uppercased())
                .font(Theme.mono(11, .semibold))
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .foregroundStyle(selected ? Color.black : Color.white.opacity(0.8))
                .background(selected ? Theme.cyan : Theme.panel)
                .clipShape(RoundedRectangle(cornerRadius: 5))
                .overlay(RoundedRectangle(cornerRadius: 5).stroke(selected ? Theme.cyan : Theme.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
    }
}

/// Round pin with a glow, coloured by severity or kind.
struct GlowPin: View {
    let symbol: String
    let color: Color
    var rotation: Angle = .zero

    var body: some View {
        ZStack {
            Circle().fill(color.opacity(0.28)).frame(width: 36, height: 36).blur(radius: 5)
            Circle().fill(Color.black.opacity(0.78)).frame(width: 26, height: 26)
                .overlay(Circle().stroke(color, lineWidth: 2))
            Image(systemName: symbol).font(.system(size: 12, weight: .bold)).foregroundStyle(color)
                .rotationEffect(rotation)
        }
        .shadow(color: color.opacity(0.8), radius: 6)
    }
}
