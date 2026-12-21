import SwiftUI
import WebKit

/// Layers, radius, notifications, the account and the data sources.
struct SettingsSheet: View {
    @ObservedObject private var settings = LayerSettings.shared
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var session: Session
    @Environment(\.dismiss) private var dismiss
    @State private var signedOut = false
    @State private var notify = Notifier.enabled
    @ObservedObject private var saved = SavedPlaces.shared
    @State private var familyOn = Watch.familyOn
    @State private var carOn = Watch.carOn
    #if os(iOS)
    @State private var chargingLive = ChargingLive.enabled
    #endif
    @State private var muted = Watch.muted
    @ObservedObject private var push = PushManager.shared
    /// Shown as the Settings tab rather than a sheet: no Done button.
    var inTab = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    NavigationLink {
                        ScrollView { LayersPanel(query: .constant("")).padding(18) }
                            .background(Theme.background)
                            .navigationTitle("Vrstvy")
                    } label: {
                        HStack {
                            Label("Vrstvy na mape", systemImage: "square.3.layers.3d").font(Theme.mono(13))
                            Spacer()
                            Image(systemName: "chevron.right").foregroundStyle(Theme.dim)
                        }
                        .foregroundStyle(.white)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .panel()

                    SectionHeader(title: "okruh", trailing: "\(Int(settings.radiusKm)) km")
                    HStack(spacing: 6) {
                        ForEach(LayerSettings.radii, id: \.self) { r in
                            Chip(title: "\(Int(r)) km", selected: settings.radiusKm == r) { settings.radiusKm = r }
                        }
                    }

                    SectionHeader(title: "notifikácie")
                    VStack(alignment: .leading, spacing: 6) {
                        Toggle(isOn: $notify) {
                            Text("Nové uzávierky a anomálie v okruhu a pri mojich miestach").font(Theme.mono(13))
                        }
                        .tint(Theme.cyan)
                        .onChange(of: notify) { _, on in
                            Task {
                                if on { notify = await Notifier.enable() } else { Notifier.disable() }
                            }
                        }
                        Toggle(isOn: $carOn) { Text("Auto: poplach, nabíjanie, akumulátor").font(Theme.mono(13)) }
                            .tint(Theme.cyan)
                            .onChange(of: carOn) { _, on in Watch.carOn = on }
                        #if os(iOS)
                        Toggle(isOn: $chargingLive) { Text("Nabíjanie auta na zamknutej obrazovke").font(Theme.mono(13)) }
                            .tint(Theme.cyan)
                            .onChange(of: chargingLive) { _, on in ChargingLive.enabled = on }
                        #endif
                        Toggle(isOn: $familyOn) { Text("Rodina: príchody a odchody").font(Theme.mono(13)) }
                            .tint(Theme.cyan)
                            .onChange(of: familyOn) { _, on in Watch.familyOn = on }
                        if familyOn {
                            ForEach(model.family) { m in
                                if let user = m.user {
                                    Toggle(isOn: Binding(get: { !muted.contains(user) }, set: { on in
                                        if on { muted.remove(user) } else { muted.insert(user) }
                                        Watch.muted = muted
                                    })) {
                                        Text("   " + m.name).font(Theme.mono(12)).foregroundStyle(Theme.dim)
                                    }
                                    .tint(Theme.cyan)
                                }
                            }
                        }
                        Text(push.active
                             ? "Push zo servera: kontrola každé 2 minúty, aj keď je aplikácia zavretá. Seba si v zozname rodiny vypni."
                             : "Kontroluje sa pri otvorení aplikácie a na pozadí približne každých 15 minút, keď to iOS dovolí. Seba si v zozname rodiny vypni.")
                            .font(Theme.mono(10)).foregroundStyle(push.active ? Theme.green : Theme.dim)
                    }
                    .panel()

                    if !saved.all.isEmpty {
                        SectionHeader(title: "moje miesta", trailing: "\(saved.all.count)")
                        VStack(spacing: 0) {
                            ForEach(saved.all) { place in
                                HStack {
                                    Label(place.name, systemImage: "house.fill").font(Theme.mono(13))
                                    Spacer()
                                    Button { saved.remove(place) } label: {
                                        Image(systemName: "trash").foregroundStyle(Theme.red)
                                    }
                                    .buttonStyle(.plain)
                                }
                                .padding(.vertical, 6)
                            }
                        }
                        .panel()
                    }

                    SectionHeader(title: "účet")
                    VStack(alignment: .leading, spacing: 8) {
                        Text(Config.server.host ?? "").font(Theme.mono(13, .semibold))
                        Text("Prihlásenie cez Cloudflare Access").font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        Button(signedOut ? "ODHLÁSENÉ" : "ODHLÁSIŤ SA") {
                            Task {
                                await session.signOut()
                                signedOut = true
                            }
                        }
                        .font(Theme.mono(12, .bold))
                        .foregroundStyle(Theme.red)
                        .buttonStyle(.plain)
                        .padding(.top, 4)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .panel()

                    SectionHeader(title: "zdroje dát")
                    Text("""
                    Doprava: SSC zjazdnost.sk · Radiácia: SHMÚ, BfS, Safecast, Rosatom · \
                    Zemetrasenia: USGS · Miesta: OpenStreetMap · Trasy: TomTom
                    """)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    Text("Verzia \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.dim)
                }
                .padding(16)
            }
            .background(Theme.background)
            .navigationTitle("Nastavenia")
            .toolbar {
                if !inTab {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Hotovo") { dismiss() }
                    }
                }
            }
        }
        .onDisappear { Task { await PushManager.shared.sync() } }
        .onDisappear { Task { await model.refresh(radiusKm: settings.radiusKm) } }
        #if os(macOS)
        .frame(minWidth: 460, minHeight: 620)
        #endif
    }
}
