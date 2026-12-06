import MapKit
import SwiftUI

/// Finds a town, address or place with Apple's search and returns its region.
@MainActor
final class PlaceSearch: NSObject, ObservableObject, MKLocalSearchCompleterDelegate {
    @Published var query = "" { didSet { completer.queryFragment = query } }
    @Published var results: [MKLocalSearchCompletion] = []
    private let completer = MKLocalSearchCompleter()

    override init() {
        super.init()
        completer.delegate = self
        completer.resultTypes = [.address, .pointOfInterest]
    }

    nonisolated func completerDidUpdateResults(_ completer: MKLocalSearchCompleter) {
        let found = completer.results
        Task { @MainActor in self.results = Array(found.prefix(8)) }
    }

    nonisolated func completer(_ completer: MKLocalSearchCompleter, didFailWithError error: Error) {}

    func region(for completion: MKLocalSearchCompletion) async -> MKCoordinateRegion? {
        let response = try? await MKLocalSearch(request: MKLocalSearch.Request(completion: completion)).start()
        guard let response else { return nil }
        var region = response.boundingRegion
        region.span.latitudeDelta = max(region.span.latitudeDelta, 0.05)
        region.span.longitudeDelta = max(region.span.longitudeDelta, 0.05)
        return region
    }
}

struct SearchSheet: View {
    @StateObject private var search = PlaceSearch()
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    let pick: (MKCoordinateRegion) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(Theme.cyan)
                TextField("Mesto, adresa, miesto", text: $search.query)
                    .font(Theme.mono(15))
                    .focused($focused)
                    .autocorrectionDisabled()
                if !search.query.isEmpty {
                    Button { search.query = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.dim) }
                        .buttonStyle(.plain)
                }
            }
            .panel(stroke: Theme.cyan.opacity(0.5))
            ScrollView {
                VStack(spacing: 8) {
                    ForEach(search.results, id: \.self) { r in
                        Button {
                            Task {
                                if let region = await search.region(for: r) {
                                    pick(region)
                                    dismiss()
                                }
                            }
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(r.title).font(Theme.mono(14, .bold)).foregroundStyle(.white)
                                if !r.subtitle.isEmpty {
                                    Text(r.subtitle).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .panel()
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .padding(16)
        .background(Theme.background)
        .onAppear { focused = true }
    }
}
