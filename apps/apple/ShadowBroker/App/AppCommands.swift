import Combine
import SwiftUI

enum AppTab: Hashable { case map, overview, route, transit, settings, dashboard }

enum MapCommand: Equatable { case search, refresh, zoomIn, zoomOut, locate, settings, focus(Double, Double) }

/// Menu bar (Mac) and keyboard shortcuts (Mac and iPad with a keyboard).
struct AppCommands: Commands {
    let model: AppModel

    var body: some Commands {
        CommandGroup(replacing: .appSettings) {
            Button("Nastavenia…") { model.send(.settings) }.keyboardShortcut(",", modifiers: .command)
        }
        CommandMenu("Mapa") {
            Button("Hľadať miesto…") { model.send(.search) }.keyboardShortcut("f", modifiers: .command)
            Button("Obnoviť") { model.send(.refresh) }.keyboardShortcut("r", modifiers: .command)
            Divider()
            Button("Priblížiť") { model.send(.zoomIn) }.keyboardShortcut("+", modifiers: .command)
            Button("Oddialiť") { model.send(.zoomOut) }.keyboardShortcut("-", modifiers: .command)
            Button("Moja poloha") { model.send(.locate) }.keyboardShortcut("l", modifiers: .command)
        }
        CommandGroup(before: .sidebar) {
            Button("Mapa") { model.tab = .map }.keyboardShortcut("1", modifiers: .command)
            Button("Prehľad") { model.tab = .overview }.keyboardShortcut("2", modifiers: .command)
            Button("Trasa") { model.tab = .route }.keyboardShortcut("3", modifiers: .command)
            Button("MHD") { model.tab = .transit }.keyboardShortcut("4", modifiers: .command)
            Button("Dashboard") { model.tab = .dashboard }.keyboardShortcut("5", modifiers: .command)
            Divider()
        }
    }
}
