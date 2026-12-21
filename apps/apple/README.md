# ShadowBroker for iPhone, Mac and CarPlay

A SwiftUI app that reads everything from the ShadowBroker server
(`Config.server`): a dark map with alerts and nearby places, a situation
overview, a car trip check, and the full web dashboard. CarPlay (driving task)
shows alerts and places around the car and checks trips to recent destinations.

## Build

1. Install Xcode and XcodeGen (`brew install xcodegen`).
2. `cd apps/apple && xcodegen` creates `ShadowBroker.xcodeproj`.
3. Open it, pick your team under Signing for both targets, and run
   `ShadowBroker-iOS` on an iPhone or the Simulator, or `ShadowBroker-macOS`.

The first API call opens the server's sign-in (Cloudflare Access) in a web
view; its cookie is reused for the API.

## CarPlay

Simulator: run the iOS target, then I/O > External Displays > CarPlay.
The CarPlay entitlement is only applied to Simulator builds. A real car needs
Apple's CarPlay entitlement (driving task) on a paid developer account; then
add `CarPlay.entitlements` to device builds too.

## Push notifications (paid Apple Developer account)

The server pushes alerts through APNs once it has a key (`APNS_KEY_P8`, `APNS_KEY_ID`,
`APNS_TEAM_ID`, optionally `APNS_TOPIC`). The app needs the Push Notifications capability:
add `aps-environment` (`development`) to `Support/iOS.entitlements` and
`Support/CarPlay.entitlements`. A free personal team cannot sign it, so it stays out
until the account is paid; without it the app keeps its own local notifications.
