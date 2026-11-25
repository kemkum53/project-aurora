// What the app does around the ADP device: the conversation, push-to-talk with the phone's own speech
// recognition (English), playing Aurora's spoken answers, and notifications when the app is in the background.

import 'dart:async';
import 'dart:io';
import 'dart:ui' show IsolateNameServer;

import 'package:audioplayers/audioplayers.dart';
import 'package:battery_plus/battery_plus.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:geocoding/geocoding.dart';
import 'package:geolocator/geolocator.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:speech_to_text/speech_to_text.dart';

import 'adp/device.dart';
import 'adp/store.dart';
import 'i18n.dart';
import 'live.dart';

class Message {
  final bool mine;
  final String text;
  final DateTime at;
  final bool pending;
  final bool announce;           // Aurora said it on its own (a finished task, a reminder)
  final List<int>? image;        // a picture the user sent with it
  Message(this.mine, this.text, {this.pending = false, this.announce = false, this.image}) : at = DateTime.now();
}

/// A notification's button pressed while the app is not running in this isolate: the running app does it (its port,
/// as the widget's buttons: widget.dart).
@pragma('vm:entry-point')
void notificationActionInBackground(NotificationResponse r) {
  final words = r.actionId == 'yes' ? 'yes' : r.actionId == 'no' ? 'no' : (r.input ?? '').trim();
  if (words.isNotEmpty) IsolateNameServer.lookupPortByName('aurora_main')?.send('say:$words');
}

class AppState extends ChangeNotifier with WidgetsBindingObserver {
  late final Device device;
  late final Live live;          // the HUD's state from the hub (scope "manage")
  double level = 0;              // the microphone's loudness while listening, 0..1, for the reactor
  final SpeechToText _speech = SpeechToText();
  final AudioPlayer _player = AudioPlayer();
  final FlutterLocalNotificationsPlugin _notes = FlutterLocalNotificationsPlugin();
  final List<Message> messages = [];
  bool listening = false, speechReady = false, foreground = true;
  String heard = '';
  String phase = 'idle';
  // the phone's own switches (device settings, shown on Aurora's card too, docs/adp-v1.md §7.5)
  bool mic = true, speaker = true;
  // stay connected in the background, so announcements arrive: Android a foreground service (KeepAliveService.kt);
  // iOS keeps a running app alive only while it follows the location ("Location: Always", a coarse stream, the blue
  // arrow in the status bar) - push needs a paid Apple account
  bool background = true;
  // iOS: background needs the location ("While Using" is enough while the stream runs, "Always" better); false
  // shows the way to Settings
  bool alwaysOk = true;
  static const _ios = MethodChannel('aurora/ios');
  // the phone's location for Aurora, only when it asks (away from home: "when will I get home", once an hour);
  // it replaced Home Assistant's companion app (2026-11-19)
  bool location = true;
  static const _keepalive = MethodChannel('aurora/keepalive');
  late SharedPreferences _prefs;

  // The interface texts: asked from the hub when the channel comes up, and again when Aurora's language changes
  // (the app follows it unless the user chose another interface language).
  bool _wasConnected = false;
  String? _auroraLang;
  void _uiPack() {
    final up = device.state == LinkState.connected;
    final lang = device.aurora['language'] as String?;
    if (up && (!_wasConnected || lang != _auroraLang)) unawaited(I18n.instance.refresh(device.request));
    _wasConnected = up;
    _auroraLang = lang;
  }

  Future<void> setUiLanguage(String code) => I18n.instance.setChoice(code, device.request);

  Future<void> init() async {
    _prefs = await SharedPreferences.getInstance();
    await I18n.instance.load();
    mic = _prefs.getBool('mic') ?? true;
    speaker = _prefs.getBool('speaker') ?? true;
    background = _prefs.getBool('background') ?? true;
    location = _prefs.getBool('location') ?? true;
    device = Device(Store(), name: _prefs.getString('name') ?? 'Phone')
      ..settingsSchema = {
        'type': 'object',
        'properties': {
          'mic': {'type': 'boolean', 'title': 'Microphone', 'description': 'Push-to-talk button'},
          'speaker': {'type': 'boolean', 'title': 'Speaker', 'description': 'Play replies and announcements aloud'},
        },
      }
      ..settingsValues = (() => {'mic': mic, 'speaker': speaker})
      ..applySettings = _applySettings
      ..tools = [_locateTool]
      ..onCall = _onCall
      ..onSay = _onSay
      ..onHush = (() => _stopAudio())
      ..onAudio = ((audio, end) {
        if (audio != null && speaker) _enqueue(audio);
      })
      ..onPhase = ((p) {
        phase = p;
        notifyListeners();
      });
    device.addListener(notifyListeners);
    device.addListener(_uiPack);
    live = Live(device)..start();
    device.addListener(live.poll);
    device.addListener(_keepAlive);
    WidgetsBinding.instance.addObserver(this);
    if (Platform.isIOS) _iosCalls();
    await _notes.initialize(
        settings: InitializationSettings(
            android: const AndroidInitializationSettings('@mipmap/ic_launcher'),
            iOS: DarwinInitializationSettings(requestAlertPermission: true, requestSoundPermission: true,
                notificationCategories: [
                  DarwinNotificationCategory('aurora', actions: [
                    DarwinNotificationAction.text('reply', 'Reply', buttonTitle: 'Send',
                        placeholder: "Write to Aurora"),
                  ]),
                  DarwinNotificationCategory('aurora_yesno', actions: [
                    DarwinNotificationAction.plain('yes', 'Yes'),
                    DarwinNotificationAction.plain('no', 'No'),
                    DarwinNotificationAction.text('reply', 'Reply', buttonTitle: 'Send'),
                  ]),
                ])),
        onDidReceiveNotificationResponse: notificationAction,
        onDidReceiveBackgroundNotificationResponse: notificationActionInBackground);
    await _notes
        .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
        ?.requestNotificationsPermission();
    if (location) await _askLocation();
    await device.start();
    _keepAlive();
  }

  // location ----------------------------------------------------------------------------------------------------

  static const _locateTool = {
    'name': 'locate',
    'description': 'The phone\'s location now: lat, lon, accuracy_m, place (street, district, city), battery.',
    'inputSchema': {'type': 'object', 'properties': {}},
    'risk': 'low',
    '_meta': {'aurora/service': true},
  };

  /// Location permission while the app is in use (asked once, in the foreground). True when granted.
  Future<bool> _askLocation() async {
    var p = await Geolocator.checkPermission();
    if (p == LocationPermission.denied) p = await Geolocator.requestPermission();
    // iOS asks "Always" in a second step, once the app has "While Using" (geolocator does not: AppDelegate.swift);
    // once asked, Settings offers "Always" too
    if (Platform.isIOS && background && p == LocationPermission.whileInUse && _prefs.getBool('askedAlways') != true) {
      await _prefs.setBool('askedAlways', true);
      await _ios.invokeMethod('askAlways').catchError((e) => debugPrint('askAlways: $e'));
    }
    final ok = p == LocationPermission.whileInUse || p == LocationPermission.always;
    _locationOk = ok;
    alwaysOk = ok;
    return ok;
  }

  bool _locationOk = false;

  void setLocation(bool on) async {
    location = on;
    await _prefs.setBool('location', on);
    if (on) await _askLocation();
    _kept = false;          // the foreground service is started again with or without its location type
    _keepAlive();
    notifyListeners();
  }

  Future<Object?> _onCall(String tool, Map<String, dynamic> args) async {
    if (tool != 'locate') throw 'unknown tool $tool';
    if (!location) return {'error': 'the user switched location off in the phone app'};
    final p = await Geolocator.checkPermission();
    if (p != LocationPermission.whileInUse && p != LocationPermission.always) {
      return {'error': 'no location permission on the phone'};
    }
    if (!await Geolocator.isLocationServiceEnabled()) return {'error': 'location is off on the phone'};
    final pos = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)));
    final out = <String, Object?>{
      'lat': pos.latitude, 'lon': pos.longitude, 'accuracy_m': pos.accuracy.round(),
      'at': pos.timestamp.toUtc().toIso8601String(),
    };
    try {
      // the phone's own geocoder (Apple / Google), as Home Assistant's companion app did
      final m = (await Geocoding(locale: Locale((device.aurora['language'] as String?) ?? 'en'))
              .placemarkFromCoordinates(pos.latitude, pos.longitude))
          .firstOrNull;
      if (m != null) {
        out['place'] = <String?>[m.street, m.subLocality, m.locality ?? m.subAdministrativeArea, m.administrativeArea]
            .whereType<String>().where((x) => x.isNotEmpty).toSet().join(', ');
      }
    } catch (e) {
      debugPrint('geocode: $e');
    }
    try {
      out['battery'] = await Battery().batteryLevel;
    } catch (_) {}
    return out;
  }

  bool _kept = false;
  bool _watching = false;

  /// The foreground service runs while the phone is paired and "Stay connected in the background" is on.
  void _keepAlive() {
    final want = background && device.identity != null;
    if (Platform.isIOS) {
      _keepAliveIos(want);
      return;
    }
    if (want == _kept || !Platform.isAndroid) return;
    _kept = want;
    // with location: the service may read the location while the app is in the background (Android 14+)
    _keepalive.invokeMethod(want ? 'start' : 'stop', {'location': location && _locationOk})
        .catchError((e) => debugPrint('keepalive: $e'));
  }

  /// iOS keeps no connection open in the background without push (a paid account). Instead it wakes the app when the
  /// phone moves (significant location changes: a new cell tower, ~500 m; no lasting location arrow, little battery;
  /// needs "Always"); woken, the app connects for half a minute and the hub sends what it kept (user, 2026-11-20).
  Future<void> _keepAliveIos(bool want) async {
    if (want == _watching) return;
    if (want && await Geolocator.checkPermission() != LocationPermission.always) {
      alwaysOk = false;
      notifyListeners();
      return;
    }
    alwaysOk = true;
    _watching = want;
    await _ios.invokeMethod(want ? 'watch' : 'unwatch').catchError((e) => debugPrint('watch: $e'));
  }

  /// Native → Dart on iOS: "wake" (moved, a few seconds in the background).
  void _iosCalls() {
    _ios.setMethodCallHandler((call) async {
      if (call.method == 'wake') device.wake();
      if (call.method == 'sleep' && !foreground) device.rest();
      return null;
    });
  }

  void setBackground(bool on) async {
    background = on;
    _prefs.setBool('background', on);
    if (on && Platform.isIOS) await _askLocation();
    _keepAlive();
    notifyListeners();
  }

  /// iOS: the app's page in Settings (Location › Always).
  Future<void> openSettings() => Geolocator.openAppSettings();

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    foreground = state == AppLifecycleState.resumed;
    // iOS: in the background the app is suspended within seconds; closed, the hub keeps what comes meanwhile
    if (Platform.isIOS && state == AppLifecycleState.paused) device.rest();
    if (Platform.isIOS && foreground) device.wake();
    live.visible = foreground;
    if (foreground) {
      live.poll();
      // back from Settings with "Always" given
      if (Platform.isIOS && background && !_watching) _askLocation().then((_) => _keepAlive());
    }
  }

  Map<String, dynamic> _applySettings(Map<String, dynamic> changed) {
    if (changed['mic'] is bool) mic = changed['mic'];
    if (changed['speaker'] is bool) speaker = changed['speaker'];
    _prefs.setBool('mic', mic);
    _prefs.setBool('speaker', speaker);
    notifyListeners();
    return {'mic': mic, 'speaker': speaker};
  }

  void setSwitch(String key, bool on) {
    _applySettings({key: on});
    device.settingsChanged();
  }

  Future<void> rename(String name) async {
    await _prefs.setString('name', name);
    device.rename(name);
    notifyListeners();
  }

  // talking ---------------------------------------------------------------------------------------------------

  Future<void> send(String text, {bool voice = false, List<int>? image}) async {
    text = text.trim();
    if (text.isEmpty && image == null) return;
    messages.add(Message(true, image != null ? '[image] $text'.trim() : text, image: image));
    final waiting = Message(false, '…', pending: true);
    messages.add(waiting);
    notifyListeners();
    try {
      final canVoice = device.identity?.scopes.contains('listen') ?? false;
      await device.ready();
      final a = await device.ask(text, voice: voice && canVoice, speak: speaker, image: image);
      messages[messages.indexOf(waiting)] = Message(false, a.text.isEmpty ? '(no answer)' : a.text);
      if (a.audio != null && speaker) await _play(a.audio!);
    } catch (e) {
      messages[messages.indexOf(waiting)] = Message(false, tx('Failed: $e'));
    }
    notifyListeners();
  }

  Future<void> startListening() async {
    if (!mic || listening) return;
    await _stopAudio();
    speechReady = speechReady || await _speech.initialize(onError: (e) => debugPrint('stt: ${e.errorMsg}'));
    if (!speechReady) {
      messages.add(Message(false, tx('Speech recognition could not start on this phone (microphone permission?)')));
      notifyListeners();
      return;
    }
    heard = '';
    listening = true;
    device.phase('listening');
    notifyListeners();
    // Aurora's language (the hub sends it with the welcome), the phone's first matching recognizer locale
    final lang = (device.aurora['language'] as String?)?.toLowerCase() ?? 'en';
    final locales = await _speech.locales();
    final match = locales.where((l) => l.localeId.toLowerCase().startsWith(lang)).map((l) => l.localeId).firstOrNull;
    await _speech.listen(
        listenOptions: SpeechListenOptions(
            localeId: match ?? (lang == 'en' ? 'en_US' : lang), partialResults: true, cancelOnError: true,
            listenMode: ListenMode.dictation),
        onResult: (r) {
          heard = r.recognizedWords;
          notifyListeners();
        },
        onSoundLevelChange: (db) {
          // dB from about -2 (quiet) to 10 (loud), platform dependent
          level = ((db + 2) / 12).clamp(0, 1).toDouble();
          notifyListeners();
        });
  }

  Future<void> stopListening() async {
    if (!listening) return;
    await _speech.stop();
    await Future.delayed(const Duration(milliseconds: 350));   // the last words arrive just after stop
    listening = false;
    level = 0;
    device.phase('idle');
    final text = heard;
    heard = '';
    notifyListeners();
    if (text.trim().isNotEmpty) await send(text, voice: true);
  }

  // Aurora speaking on its own (a finished task, a reminder) --------------------------------------------------

  /// A notification's button: its written answer, or Yes / No, goes to Aurora as the user's message.
  void notificationAction(NotificationResponse r) {
    final words = r.actionId == 'yes' ? 'yes' : r.actionId == 'no' ? 'no' : (r.input ?? '').trim();
    if (words.isNotEmpty) send(words);
  }

  Future<void> _onSay(String text, List<int>? audio, bool interim) async {
    if (!interim) {
      messages.add(Message(false, text, announce: true));
      notifyListeners();
    }
    if (!foreground && !interim) {
      await _notes.show(
          id: DateTime.now().millisecondsSinceEpoch ~/ 1000 % 100000,
          title: 'Aurora',
          body: text,
          notificationDetails: _details(asks: live.s['confirm'] is String));
    }
    if (audio != null && speaker) await _play(audio);
  }

  /// A notification that can be answered: Reply (a written answer), and Yes / No when Aurora waits for one.
  static NotificationDetails _details({bool asks = false}) => NotificationDetails(
      // Aurora's own chime (aurora.wav: res/raw, ios/Runner); an Android channel's sound is fixed, hence a new id
      android: AndroidNotificationDetails('aurora_chime', 'Aurora',
          sound: const RawResourceAndroidNotificationSound('aurora'), playSound: true,
          channelDescription: "Aurora's announcements", importance: Importance.high, priority: Priority.high,
          actions: [
            if (asks) const AndroidNotificationAction('yes', 'Yes'),
            if (asks) const AndroidNotificationAction('no', 'No'),
            const AndroidNotificationAction('reply', 'Reply',
                inputs: [AndroidNotificationActionInput(label: "Write to Aurora")]),
          ]),
      iOS: DarwinNotificationDetails(categoryIdentifier: asks ? 'aurora_yesno' : 'aurora', sound: 'aurora.wav'));

  // What Aurora says plays one after another: the parts of a long answer come while the first one plays.
  final List<List<int>> _queue = [];
  bool _playing = false;
  StreamSubscription<void>? _done;

  Future<void> _play(List<int> wav) async => _enqueue(wav);

  void _enqueue(List<int> wav) {
    _queue.add(wav);
    if (!_playing) unawaited(_next());
  }

  Future<void> _next() async {
    if (_queue.isEmpty) {
      _playing = false;
      return;
    }
    _playing = true;
    final wav = _queue.removeAt(0);
    _done ??= _player.onPlayerComplete.listen((_) => unawaited(_next()));
    try {
      await _player.play(BytesSource(Uint8List.fromList(wav), mimeType: 'audio/wav'));
    } catch (e) {
      debugPrint('play: $e');
      unawaited(_next());
    }
  }

  Future<void> _stopAudio() async {
    _queue.clear();
    _playing = false;
    await _player.stop();
  }

  void hush() async {
    _stopAudio();
    if (!await device.ready()) return;
    if (device.canManage) live.hush().catchError((_) {});
  }
}
