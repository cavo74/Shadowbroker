import Foundation

enum Config {
    /// The user's own ShadowBroker server; every screen reads from it.
    static let server = URL(string: "https://shadowbroker.vytlacmi.sk")!
    /// Used until the first location fix arrives (Bratislava).
    static let fallbackLatitude = 48.1486
    static let fallbackLongitude = 17.1077
}
