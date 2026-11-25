// A button on the home screen widget (AuroraWidget/AuroraWidget.swift): Hush, Yes, No. Built into both the app
// and the widget; as a LiveActivityIntent iOS runs it in the app's process, where the running app does it
// (AppDelegate.swift → lib/widget.dart) without coming to the front.

import AppIntents
import Foundation

@available(iOS 17.0, *)
struct AuroraWidgetAction: LiveActivityIntent {
  static var title: LocalizedStringResource = "Aurora"
  static var isDiscoverable: Bool = false

  @Parameter(title: "Action") var action: String

  init() { action = "" }
  init(_ action: String) { self.action = action }

  func perform() async throws -> some IntentResult {
    let action = self.action
    await MainActor.run {
      NotificationCenter.default.post(name: Notification.Name("AuroraWidgetAction"), object: nil,
                                      userInfo: ["action": action])
    }
    return .result()
  }
}
