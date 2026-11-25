// Aurora's home screen widget on iOS (Android: android/.../AuroraWidget.kt). What it shows the app writes into the
// App Group's defaults (lib/widget.dart, home_widget); its buttons: Talk opens the app listening, Hush / Yes / No
// run in the app's process (AuroraIntent.swift) without opening it.

import AppIntents
import SwiftUI
import WidgetKit

private let group = Bundle.main.object(forInfoDictionaryKey: "AuroraAppGroup") as? String ?? ""

private let accent = Color(hex: "#B57CFF"), violet = Color(hex: "#7B30C0"), line = Color(hex: "#2E1D4A")
private let textC = Color(hex: "#EEE4FF"), dim = Color(hex: "#9A88B8")

struct AuroraEntry: TimelineEntry {
  let date: Date
  let phase, phaseColor, status, statusColor, text, dotColor, confirm: String

  static func read() -> AuroraEntry {
    let d = UserDefaults(suiteName: group)
    func s(_ k: String, _ fallback: String) -> String { d?.string(forKey: k) ?? fallback }
    return AuroraEntry(
      date: Date(), phase: s("phase", "IDLE"), phaseColor: s("phase_color", "#9A88B8"),
      status: s("status", "AURORA"), statusColor: s("status_color", "#9A88B8"),
      text: s("text", "Open the Aurora app once."), dotColor: s("dot_color", "#9A88B8"),
      confirm: s("confirm", ""))
  }
}

/// The app reloads the widget whenever what it shows changes (HomeWidget.updateWidget): no timeline of its own.
struct Provider: TimelineProvider {
  func placeholder(in context: Context) -> AuroraEntry { .read() }
  func getSnapshot(in context: Context, completion: @escaping (AuroraEntry) -> Void) { completion(.read()) }
  func getTimeline(in context: Context, completion: @escaping (Timeline<AuroraEntry>) -> Void) {
    completion(Timeline(entries: [.read()], policy: .never))
  }
}

struct AuroraWidgetView: View {
  @Environment(\.widgetFamily) var family
  let e: AuroraEntry

  var body: some View {
    VStack(alignment: .leading, spacing: 5) {
      HStack(spacing: 6) {
        Image("Logo").resizable().frame(width: 18, height: 18)
        Text(e.phase).font(.system(size: 11, weight: .bold, design: .monospaced))
          .foregroundColor(Color(hex: e.phaseColor)).lineLimit(1)
        Spacer(minLength: 0)
        Circle().fill(Color(hex: e.dotColor)).frame(width: 7, height: 7)
      }
      Text(e.status).font(.system(size: 10, weight: .semibold, design: .monospaced))
        .foregroundColor(Color(hex: e.statusColor)).lineLimit(1)
      Text(e.confirm.isEmpty ? e.text : e.confirm).font(.system(size: family == .systemSmall ? 12 : 13))
        .foregroundColor(textC)
        .lineLimit(family == .systemLarge ? 12 : family == .systemSmall ? 4 : 3)
      Spacer(minLength: 0)
      if family != .systemSmall { buttons }
    }
    .containerBackground(for: .widget) {
      LinearGradient(colors: [Color(hex: "#1E1033"), Color(hex: "#0D0716")], startPoint: .topLeading,
                     endPoint: .bottomTrailing)
    }
    .widgetURL(URL(string: "aurora://open?homeWidget"))
  }

  @ViewBuilder var buttons: some View {
    HStack(spacing: 8) {
      if e.confirm.isEmpty {
        Link(destination: URL(string: "aurora://talk?homeWidget")!) { pill("Talk", filled: true) }
        Button(intent: AuroraWidgetAction("hush")) { pill("Hush", filled: false) }.buttonStyle(.plain)
      } else {
        Button(intent: AuroraWidgetAction("yes")) { pill("Yes", filled: true) }.buttonStyle(.plain)
        Button(intent: AuroraWidgetAction("no")) { pill("No", filled: false) }.buttonStyle(.plain)
      }
    }
  }

  func pill(_ title: String, filled: Bool) -> some View {
    Text(title).font(.system(size: 13, weight: filled ? .bold : .regular))
      .foregroundColor(filled ? .white : dim)
      .frame(maxWidth: .infinity, minHeight: 34)
      .background(
        RoundedRectangle(cornerRadius: 12).fill(
          filled ? AnyShapeStyle(LinearGradient(colors: [accent, violet], startPoint: .leading, endPoint: .trailing))
            : AnyShapeStyle(line)))
  }
}

struct AuroraWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "AuroraWidget", provider: Provider()) { AuroraWidgetView(e: $0) }
      .configurationDisplayName("Aurora")
      .description("Aurora's status: talk, hush, yes / no.")
      .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
  }
}

@main
struct AuroraWidgets: WidgetBundle {
  var body: some Widget { AuroraWidget() }
}

extension Color {
  /// "#RRGGBB", as the app writes its colours (lib/widget.dart).
  init(hex: String) {
    let v = UInt64(hex.trimmingCharacters(in: CharacterSet(charactersIn: "#")), radix: 16) ?? 0x9A88B8
    self.init(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
  }
}
