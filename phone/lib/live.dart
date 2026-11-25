// What Aurora is doing, as the HUD shows it: devices, tasks, what waits for the user, the conversation. Asked from
// the hub over the ADP channel (request "live", scope "manage") about once a second while the app is on screen.

import 'dart:async';

import 'package:flutter/foundation.dart';

import 'adp/device.dart';

class Live extends ChangeNotifier {
  final Device device;
  Live(this.device);

  Map<String, dynamic> s = {};
  DateTime? at;                 // when the last state came
  int latencyMs = 0;
  String? error;
  bool visible = true;          // the app is on screen
  static const backgroundS = 30;
  Timer? _timer;
  bool _busy = false;
  double skew = 0;              // hub clock minus ours, seconds

  void start() {
    _timer ??= Timer.periodic(const Duration(milliseconds: 1200), (_) => poll());
    poll();
  }

  void stop() {
    _timer?.cancel();
    _timer = null;
  }

  Future<void> poll() async {
    if (_busy || device.state != LinkState.connected || !device.canManage) return;
    // off screen: only for the home screen widget, every BACKGROUND_S
    if (!visible && at != null && DateTime.now().difference(at!).inSeconds < backgroundS) return;
    _busy = true;
    final t0 = DateTime.now();
    try {
      final r = await device.request('live');
      if (r is Map) {
        s = Map<String, dynamic>.from(r);
        at = DateTime.now();
        latencyMs = at!.difference(t0).inMilliseconds;
        skew = numOf(s['now']) - at!.millisecondsSinceEpoch / 1000;
        error = null;
        notifyListeners();
      }
    } catch (e) {
      error = '$e';
      notifyListeners();
    } finally {
      _busy = false;
    }
  }

  bool get has => s.isNotEmpty && at != null && DateTime.now().difference(at!).inSeconds < 15;

  // the parts ----------------------------------------------------------------------------------------------------

  double get now => numOf(s['now']);
  List<Map<String, dynamic>> list(String k) =>
      ((s[k] as List?) ?? const []).whereType<Map>().map((m) => Map<String, dynamic>.from(m)).toList();
  List<Map<String, dynamic>> get devices => list('devices');
  List<Map<String, dynamic>> get agents => list('agents');
  List<Map<String, dynamic>> get waits => list('waits');
  List<Map<String, dynamic>> get history => list('history');
  List<Map<String, dynamic>> get schedules => list('schedules');
  List<Map<String, dynamic>> get activity => list('activity');
  Map<String, dynamic> get phases => Map<String, dynamic>.from((s['phases'] as Map?) ?? const {});
  Map<String, dynamic> get heard => Map<String, dynamic>.from((s['heard'] as Map?) ?? const {});

  String phaseOf(String id) => ((phases[id] as Map?)?['phase'] ?? 'idle') as String;

  String nameOf(String? id) {
    if (id == null || id.isEmpty) return '';
    final d = devices.where((d) => d['id'] == id).firstOrNull;
    return (d?['name'] as String?) ?? const {'ui': 'Screen', 'web': 'Web', 'schedule': 'Scheduled', 'phone': 'Phone'}[id] ?? id;
  }

  /// The device Aurora is busy with now: (id, phase); ("", idle) when all are quiet.
  (String, String) focus(String me) {
    String best = '', ph = 'idle';
    const rank = {'speaking': 3, 'thinking': 2, 'listening': 1};
    for (final e in phases.entries) {
      final p = ((e.value as Map?)?['phase'] ?? 'idle') as String;
      final r = rank[p] ?? 0, br = rank[ph] ?? 0;
      if (r > br || (r == br && r > 0 && e.key == me)) {
        best = e.key;
        ph = p;
      }
    }
    return (best, ph);
  }

  // steering -----------------------------------------------------------------------------------------------------

  Future<void> stopTask(String id) async {
    await device.request('agent_stop', {'task': id});
    await poll();
  }

  Future<void> setMic(String id, bool on) async {
    await device.request('mic', {'id': id, 'on': on});
    Future.delayed(const Duration(milliseconds: 800), poll);
  }

  Future<void> hush() => device.request('hush');

  Future<void> forget() async {
    await device.request('forget');
    await poll();
  }
}

double numOf(Object? v) => v is num ? v.toDouble() : 0;

/// An event time: epoch seconds or milliseconds, or an ISO string.
DateTime? when(Object? v) {
  if (v is num) return DateTime.fromMillisecondsSinceEpoch((v > 1e12 ? v : v * 1000).round());
  if (v is String) return DateTime.tryParse(v)?.toLocal();
  return null;
}
