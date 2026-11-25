import CoreLocation
import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate, CLLocationManagerDelegate {
  // the home screen widget's buttons (AuroraIntent.swift) to the app (lib/widget.dart); kept until it listens
  private var widgetChannel: FlutterMethodChannel?
  private var pending: [String] = []
  // "Always" location, asked once the app has "While Using" (geolocator asks only the first time); and the
  // significant location changes that wake the app in the background to reach the hub (lib/app.dart _keepAliveIos)
  private let location = CLLocationManager()
  private var iosChannel: FlutterMethodChannel?
  private var awake: UIBackgroundTaskIdentifier = .invalid

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    NotificationCenter.default.addObserver(
      forName: Notification.Name("AuroraWidgetAction"), object: nil, queue: .main
    ) { [weak self] note in
      if let action = note.userInfo?["action"] as? String { self?.deliver(action) }
    }
    location.delegate = self
    // relaunched by iOS for a location change: watch again (the app turns it off itself when it should not)
    if launchOptions?[.location] != nil, UserDefaults.standard.bool(forKey: "auroraWatch") {
      location.startMonitoringSignificantLocationChanges()
    }
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    guard let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "AuroraWidget") else { return }
    let channel = FlutterMethodChannel(name: "aurora/widget", binaryMessenger: registrar.messenger())
    channel.setMethodCallHandler { [weak self] call, result in
      switch call.method {
      case "group": result(Bundle.main.object(forInfoDictionaryKey: "AuroraAppGroup") as? String)
      case "pending":
        result(self?.pending ?? [])
        self?.pending = []
      default: result(FlutterMethodNotImplemented)
      }
    }
    widgetChannel = channel
    let ios = FlutterMethodChannel(name: "aurora/ios", binaryMessenger: registrar.messenger())
    ios.setMethodCallHandler { [weak self] call, result in
      guard let self = self else { return result(nil) }
      switch call.method {
      case "askAlways": self.location.requestAlwaysAuthorization()
      case "watch":
        UserDefaults.standard.set(true, forKey: "auroraWatch")
        self.location.startMonitoringSignificantLocationChanges()
      case "unwatch":
        UserDefaults.standard.set(false, forKey: "auroraWatch")
        self.location.stopMonitoringSignificantLocationChanges()
      default: return result(FlutterMethodNotImplemented)
      }
      result(nil)
    }
    iosChannel = ios
  }

  /// Moved: half a minute in the background to reconnect and take what the hub kept.
  func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    stayAwake()
  }

  private func stayAwake() {
    guard UIApplication.shared.applicationState != .active else { return }
    if awake == .invalid {
      awake = UIApplication.shared.beginBackgroundTask(withName: "aurora-wake") { [weak self] in self?.sleep() }
      DispatchQueue.main.asyncAfter(deadline: .now() + 25) { [weak self] in self?.sleep() }
    }
    iosChannel?.invokeMethod("wake", arguments: nil)
  }

  func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}

  /// The half minute is over: the app closes its connection, then iOS may suspend it.
  private func sleep() {
    guard awake != .invalid else { return }
    let task = awake
    awake = .invalid
    iosChannel?.invokeMethod("sleep", arguments: nil)
    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { UIApplication.shared.endBackgroundTask(task) }
  }

  private func deliver(_ action: String) {
    stayAwake()                     // the app may have been asleep: it connects, then does it
    guard let channel = widgetChannel else { return pending.append(action) }
    channel.invokeMethod("action", arguments: action) { [weak self] reply in
      if let o = reply as? NSObject, o === FlutterMethodNotImplemented { self?.pending.append(action) }
    }
  }
}
