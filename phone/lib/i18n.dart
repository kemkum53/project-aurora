// The app's own language (Settings › Interface language). The code is written in English; every text on screen
// goes through tx(). The texts come from Aurora's language packs (packages/lang/locales/<code>/phone_ui.json),
// asked from the hub (ADP request `ui`) and kept on the phone, so they work offline and before pairing.
// The interface language is the phone's own setting; Aurora's language and model are set in Aurora's settings.
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

class I18n extends ChangeNotifier {
  static final I18n instance = I18n._();
  I18n._();

  String language = 'en';                 // the language the texts are in
  String choice = '';                     // the user's choice; '' = Aurora's language
  Map<String, String> languages = {};     // the packs to choose from {code: native name}
  Map<String, String> _strings = {};
  List<(RegExp, List<String>, String)> _patterns = [];

  /// The texts kept from last time (at start, before the hub is reachable).
  Future<void> load() async {
    final p = await SharedPreferences.getInstance();
    choice = p.getString('ui_choice') ?? '';
    final raw = p.getString('ui_pack');
    if (raw != null) {
      try {
        _apply(jsonDecode(raw) as Map<String, dynamic>, notify: false);
      } catch (_) {}
    }
  }

  /// Ask the hub for the texts of the chosen language (or Aurora's) and keep them.
  Future<void> refresh(Future<Object?> Function(String op, Map<String, dynamic> args) request) async {
    try {
      final r = await request('ui', {'language': choice});
      if (r is! Map) return;
      final m = Map<String, dynamic>.from(r);
      (await SharedPreferences.getInstance()).setString('ui_pack', jsonEncode(m));
      _apply(m);
    } catch (_) {}
  }

  Future<void> setChoice(String code, Future<Object?> Function(String, Map<String, dynamic>) request) async {
    choice = code;
    (await SharedPreferences.getInstance()).setString('ui_choice', code);
    await refresh(request);
  }

  void _apply(Map<String, dynamic> m, {bool notify = true}) {
    language = (m['language'] as String?) ?? 'en';
    languages = Map<String, String>.from((m['languages'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ?? {});
    _strings = Map<String, String>.from((m['strings'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ?? {});
    final keys = _strings.keys.where((k) => RegExp(r'\{\w+\}').hasMatch(k)).toList()
      ..sort((a, b) => b.length - a.length);           // "{n} of {m} on" before "{n} on"
    _patterns = [
      for (final k in keys)
        (
          RegExp('^${RegExp.escape(k).replaceAllMapped(RegExp(r'\\\{\w+\\\}|\{\w+\}'), (_) => '([^·]+?)')}\$'),
          [for (final m in RegExp(r'\{(\w+)\}').allMatches(k)) m.group(1)!],
          _strings[k]!,
        )
    ];
    if (notify) notifyListeners();
  }

  String? _one(String s) {
    final hit = _strings[s];
    if (hit != null) return hit;
    for (final (re, names, out) in _patterns) {
      final m = re.firstMatch(s);
      if (m == null) continue;
      var o = out;
      for (var i = 0; i < names.length; i++) {
        final v = m.group(i + 1)!;
        o = o.replaceAll('{${names[i]}}', _one(v) ?? v);
      }
      return o;
    }
    return null;
  }

  String tr(String s) {
    if (_strings.isEmpty || s.isEmpty) return s;
    final whole = _one(s);
    if (whole != null) return whole;
    if (s.contains(' · ')) return s.split(' · ').map((p) => _one(p) ?? p).join(' · ');
    return s;
  }
}

/// The text in the app's interface language (English when there is no translation).
String tx(String s) => I18n.instance.tr(s);
