// The home screen widget (android/.../AuroraWidget.kt, ios/AuroraWidget/AuroraWidget.swift): what it shows comes from
// here, written whenever it changes (at most once a second); its HUSH / YES / NO buttons reach the running app
// (Android: a named port; iOS: AuroraIntent.swift through AppDelegate, the channel aurora/widget), TALK opens the
// app listening.

import 'dart:async';
import 'dart:io';
import 'dart:isolate';
import 'dart:ui';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:home_widget/home_widget.dart';

import 'adp/device.dart';
import 'app.dart';
import 'i18n.dart';
import 'live.dart';
import 'ui/pages.dart' show clean;

const _port = 'aurora_main';
const _android = 'dev.aurora.aurora_phone.AuroraWidget';
const _iosKind = 'AuroraWidget';
const _ios = MethodChannel('aurora/widget');

const _cyan = '#B57CFF', _amber = '#FFB86B', _red = '#FF6B8A', _dim = '#9A88B8';
const _phaseLabel = {'idle': 'IDLE', 'listening': 'LISTENING', 'thinking': 'THINKING', 'speaking': 'SPEAKING'};
const _waitLabel = {'question': 'QUESTION', 'secret': 'SECRET', 'approval': 'APPROVAL'};

/// A widget button pressed while the app is not on screen (a background isolate): the running app does it.
@pragma('vm:entry-point')
Future<void> widgetTapped(Uri? uri) async {
  IsolateNameServer.lookupPortByName(_port)?.send(uri?.host ?? '');
}

class WidgetSync {
  final AppState app;
  final ReceivePort _rx = ReceivePort();
  Map<String, String> _last = {};
  Timer? _soon;

  WidgetSync(this.app);

  Future<void> start(void Function() talk) async {
    IsolateNameServer.removePortNameMapping(_port);
    IsolateNameServer.registerPortWithName(_rx.sendPort, _port);
    _rx.listen((msg) {
      if (msg == 'hush') app.hush();
      if (msg == 'talk') talk();
      if (msg == 'yes') app.send('yes');
      if (msg == 'no') app.send('no');
      if (msg is String && msg.startsWith('say:')) app.send(msg.substring(4));
    });
    if (Platform.isIOS) {
      try {
        // the App Group the widget reads (its id follows the bundle id: ios/Aurora.xcconfig)
        final group = await _ios.invokeMethod<String>('group');
        if (group != null && group.isNotEmpty) await HomeWidget.setAppGroupId(group);
        _ios.setMethodCallHandler((call) async {
          if (call.method == 'action') _rx.sendPort.send(call.arguments);
          return true;
        });
        for (final a in await _ios.invokeListMethod<String>('pending') ?? const <String>[]) {
          _rx.sendPort.send(a);
        }
      } catch (e) {
        debugPrint('widget (iOS): $e');
      }
    } else {
      await HomeWidget.registerInteractivityCallback(widgetTapped);
    }
    // TALK: the app was opened (or brought back) by the widget
    final first = await HomeWidget.initiallyLaunchedFromHomeWidget();
    if (first?.host == 'talk') talk();
    HomeWidget.widgetClicked.listen((uri) {
      if (uri?.host == 'talk') talk();
    });
    app.addListener(_changed);
    app.live.addListener(_changed);
    _changed();
  }

  void _changed() {
    _soon ??= Timer(const Duration(milliseconds: 800), () {
      _soon = null;
      _write();
    });
  }

  Map<String, String> _state() {
    final d = app.device, live = app.live;
    final connected = d.state == LinkState.connected;
    final me = d.identity?.deviceId ?? 'phone';
    var (sat, phase) = live.focus(me);
    if (app.listening) phase = 'listening';
    final waits = live.waits;
    final running = live.agents.where((a) => a['state'] == 'running').toList();
    String status, statusColor, text;
    if (!connected) {
      status = tx('NOT CONNECTED');
      statusColor = _red;
      text = tx('Not connected to Aurora; it reconnects when you open the app.');
    } else if (waits.isNotEmpty) {
      final w = waits.first;
      status = '${tx('WAITING FOR YOU')} · ${_waitLabel[w['kind']] != null ? tx(_waitLabel[w['kind']]!) : (w['app'] ?? 'PC')}${waits.length > 1 ? ' (+${waits.length - 1})' : ''}';
      statusColor = _amber;
      text = (w['text'] ?? '').toString();
    } else if (running.isNotEmpty) {
      final a = running.first;
      final label = (a['label'] ?? a['goal'] ?? '').toString();
      status = '${running.length} RUNNING · ${label.toUpperCase()}';
      statusColor = _cyan;
      final ev = ((a['events'] as List?) ?? const []).whereType<Map>().lastOrNull;
      final goal = (a['goal'] ?? '').toString().replaceAll(RegExp(r'\s+'), ' ');
      final now = ev != null ? '${ev['label']}${(ev['detail'] ?? '').toString().isNotEmpty ? ' · ${ev['detail']}' : ''}'
          : 'Starting';
      text = 'Now: $now\n$goal';
    } else {
      status = tx('READY');
      statusColor = _dim;
      text = _lastWords();
    }
    return {
      'phase': '${tx(_phaseLabel[phase] ?? phase.toUpperCase())}${sat.isNotEmpty && phase != 'idle' ? ' · ${live.nameOf(sat).toUpperCase()}' : ''}',
      'phase_color': phase == 'thinking' ? _amber : phase == 'idle' ? _dim : _cyan,
      'status': status,
      'status_color': statusColor,
      'text': text.length > 220 ? '${text.substring(0, 217)}…' : text,
      'dot_color': connected ? _cyan : _red,
      // Aurora waits for "yes": the widget shows Yes / No instead of Talk / Hush
      'confirm': connected && app.live.s['confirm'] is String ? app.live.s['confirm'] as String : '',
    };
  }

  /// The newest of Aurora's own announcements and its last answer (the hub's history).
  String _lastWords() {
    final announce = app.messages.where((m) => m.announce).lastOrNull;
    final last = app.live.history.lastOrNull;
    final lastAt = last == null ? 0.0 : numOf(last['at']) - app.live.skew;
    if (announce != null && announce.at.millisecondsSinceEpoch / 1000 > lastAt) return announce.text;
    if (last != null) return clean((last['assistant'] ?? '').toString());
    return tx('Press TALK to ask something.');
  }

  Future<void> _write() async {
    final s = _state();
    if (mapEquals(s, _last)) return;
    _last = s;
    try {
      for (final e in s.entries) {
        await HomeWidget.saveWidgetData<String>(e.key, e.value);
      }
      await HomeWidget.updateWidget(qualifiedAndroidName: _android, iOSName: _iosKind);
    } catch (e) {
      debugPrint('widget: $e');
    }
  }
}
