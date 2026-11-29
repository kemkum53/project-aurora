// An ADP v1 device (docs/adp-v1.md) for the phone: pairing on /adp/v1/pair, then the channel on /adp/v1/channel
// with the device certificate (mutual TLS 1.3). The same messages as packages/adp/adp/device.py, Level 1:
// ask (typed and spoken), notify, phase, settings; the hub's answer, say, hush, phase, config, scopes.

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'crypto.dart';
import 'store.dart';

const subprotocol = 'adp.v1';
const port = 8097;

class AdpError implements Exception {
  final String code, message;
  AdpError(this.code, this.message);
  @override
  String toString() => message;
}

// hubChanged: the hub's certificate is from another home CA (Aurora was set up again at that address); the pairing
// is kept (a wrong certificate alone must not unpair) until the user pairs again (repair).
enum LinkState { unpaired, pairing, connecting, connected, offline, hubChanged }

class Identity {
  final String deviceId, hubName, hubAddr;
  final List<String> scopes;
  final Cert cert, hubCa;
  Identity(this.deviceId, this.hubName, this.hubAddr, this.scopes, this.cert, this.hubCa);
}

class Answer {
  final String text;
  final List<int>? audio;
  Answer(this.text, this.audio);
}

class Device extends ChangeNotifier {
  final Store store;
  final String kind, sw;
  String name;
  Device(this.store, {this.kind = 'phone', required this.name, String? sw}) : sw = sw ?? _sw();

  /// The app and the phone's system, e.g. "aurora-phone 0.1 · iOS 27.0.1", shown on the hub's device card.
  static String _sw() {
    var os = Platform.operatingSystem;
    if (Platform.isIOS) {
      os = 'iOS ${RegExp(r'[\d.]+').firstMatch(Platform.operatingSystemVersion)?.group(0) ?? ''}'.trim();
    } else if (Platform.isAndroid) {
      os = 'Android';
    }
    return 'aurora-phone 0.1 · $os';
  }

  /// A new name from the app's settings: told the hub in a fresh hello (ADP §6, `name`).
  void rename(String to) {
    name = to;
    _ws?.close();
  }

  LinkState state = LinkState.unpaired;
  String? code, error;
  Identity? identity;
  Map<String, dynamic> aurora = {};                 // Aurora's switches for this device (listen, speak)
  final _answers = <String, Completer<Answer>>{};
  final _replies = <String, Completer<Object?>>{};
  WebSocket? _ws;
  final bool _stopping = false;
  bool _running = false;
  Completer<void> _poke = Completer<void>();
  // iOS is about to suspend the app: the connection is closed (the hub keeps announcements instead of sending
  // them into a frozen socket) and no new one is made until wake()
  bool _resting = false;
  String? _pairAddr;
  /// The hub being paired with now (shown in the address field while pairing again).
  String? get pairingAddr => _pairAddr;

  // what the app does with the hub's messages
  void Function(String text, List<int>? audio, bool interim)? onSay;
  // a spoken answer or announcement sent after its text, part by part (audio.out.queue); end: no more parts
  void Function(List<int>? audio, bool end)? onAudio;
  void Function()? onHush;
  void Function(String phase)? onPhase;
  Map<String, dynamic> Function()? settingsValues;
  Map<String, dynamic> Function(Map<String, dynamic> changed)? applySettings;
  Map<String, dynamic> settingsSchema = {};
  // the phone's tools (MCP shape) and what runs them; "aurora/service" ones are for the hub, not the assistant
  List<Map<String, dynamic>> tools = [];
  Future<Object?> Function(String tool, Map<String, dynamic> args)? onCall;

  List<String> get wants => const ['ask', 'listen', 'notify', 'manage'];

  Map<String, dynamic> manifest() => {
        'level': 1,
        'kind': kind,
        'name': name,
        'sw': sw,
        'ui': '',
        'tools': tools,
        'events': <Object>[],
        'wants': wants,
        // push-to-talk: the phone recognises speech itself and plays the hub's WAV answers
        'audio': {
          'in': {'wake': 'none', 'stt': 'local'},
          // queue: the voice may come after the text, in parts played one after another
          'out': {'plays': ['wav'], 'queue': true},
        },
        if (settingsSchema.isNotEmpty) 'settings': settingsSchema,
      };

  // starting --------------------------------------------------------------------------------------------------

  Future<void> start() async {
    identity = await store.loadIdentity();
    _set(identity == null ? LinkState.unpaired : LinkState.connecting);
    if (_running) return;
    _running = true;
    unawaited(_loop());
  }

  Future<void> _loop() async {
    var backoff = 1.0;
    final rnd = Random();
    while (!_stopping) {
      try {
        if (_pairAddr != null) {
          await _pair(_pairAddr!);
          backoff = 1;
          continue;
        }
        if (identity == null) {
          await Future.delayed(const Duration(milliseconds: 500));
          continue;
        }
        if (_resting) {
          await _poke.future;
          _poke = Completer<void>();
          continue;
        }
        await _channel();
        backoff = 1;
      } catch (e) {
        error = e.toString();
        if (_pairAddr != null && e is AdpError) {
          _pairAddr = null;
          _set(LinkState.unpaired);
        } else if (e is AdpError && e.code == 'hub_changed') {
          _set(LinkState.hubChanged);
        } else if (identity != null) {
          _set(LinkState.offline);
        }
        debugPrint('adp: $e');
      }
      if (_stopping) break;
      await Future.any([
        Future.delayed(Duration(milliseconds: (backoff * 1000 * (0.8 + rnd.nextDouble() * 0.4)).round())),
        _poke.future,
      ]);
      if (_poke.isCompleted) {
        _poke = Completer<void>();
        backoff = 1;
      } else {
        backoff = min(60, backoff * 2);
      }
    }
  }

  /// iOS woke the app for a moment (it moved: AppDelegate.swift): a connection from before the sleep is likely dead,
  /// so a fresh one now, not after the backoff; the hub sends what it kept meanwhile.
  void wake() {
    if (identity == null) return;
    if (_resting) {
      _resting = false;
      if (!_poke.isCompleted) _poke.complete();
      return;
    }
    final ws = _ws;
    if (ws != null) {
      ws.close();
    } else if (!_poke.isCompleted) {
      _poke.complete();
    }
  }

  /// Connected now, or within `wait` (an iOS app woken by a notification's or the widget's button connects first).
  Future<bool> ready({Duration wait = const Duration(seconds: 12)}) async {
    if (state == LinkState.connected) return true;
    if (identity == null) return false;
    wake();
    final done = Completer<bool>();
    void check() {
      if (state == LinkState.connected && !done.isCompleted) done.complete(true);
    }

    addListener(check);
    try {
      return await done.future.timeout(wait, onTimeout: () => false);
    } finally {
      removeListener(check);
    }
  }

  /// iOS suspends the app (in the background, or a wake's half minute is over): close the connection, stay closed.
  void rest() {
    if (identity == null || _resting) return;
    _resting = true;
    _ws?.close();
  }

  void _set(LinkState s) {
    state = s;
    if (s == LinkState.connected) error = null;
    notifyListeners();
  }

  /// Start pairing with the hub at `addr` (its LAN or Tailscale address).
  void pair(String addr) {
    _pairAddr = addr.trim();
    code = null;
    error = null;
    _set(LinkState.pairing);
  }

  void cancelPairing() {
    _pairAddr = null;
    _set(identity == null ? LinkState.unpaired : LinkState.connecting);
  }

  /// Aurora was set up again (hubChanged): forget the old pairing here (the old hub is gone) and pair with the hub
  /// at the same address; the code shows as for a first pairing.
  Future<void> repair() async {
    final addr = identity?.hubAddr;
    await unpair();
    if (addr != null && addr.isNotEmpty) pair(addr);
  }

  Future<void> unpair() async {
    await store.forgetIdentity();
    identity = null;
    await _ws?.close();
    _set(LinkState.unpaired);
  }

  // pairing (§5) ----------------------------------------------------------------------------------------------

  Future<HttpClient> _client(SecurityContext ctx, bool Function(X509Certificate) accept) async {
    final c = HttpClient(context: ctx)
      ..connectionTimeout = const Duration(seconds: 10)
      ..badCertificateCallback = (cert, host, p) => accept(cert);
    return c;
  }

  Future<void> _pair(String addr) async {
    final key = await store.deviceKey();
    final nonceD = randomBytes(16);
    List<int>? serverDer;
    final ctx = SecurityContext(withTrustedRoots: false)..minimumTlsProtocolVersion = TlsProtocolVersion.tls1_3;
    final client = await _client(ctx, (cert) {
      serverDer = cert.der;                         // checked against the hub's authority below; the code covers it
      return true;
    });
    final ws = await WebSocket.connect(_url(addr, '/adp/v1/pair'), protocols: [subprotocol], customClient: client);
    try {
      final replies = StreamIterator(ws);
      Future<Map<String, dynamic>> next() async {
        if (!await replies.moveNext().timeout(const Duration(seconds: 15))) throw AdpError('closed', 'the hub closed');
        return jsonDecode(replies.current as String) as Map<String, dynamic>;
      }

      ws.add(jsonEncode({
        't': 'pair_request',
        'body': {'v': 1, 'kind': kind, 'name': name, 'ui': '', 'sw': sw, 'level': 1, 'wants': wants,
          'key': b64(key.publicDer), 'nonce': b64(nonceD)},
      }));
      final ans = await next();
      if (ans['t'] != 'pair_answer') throw AdpError(ans['code'] ?? 'bad_request', ans['message'] ?? 'no answer');
      final body = ans['body'] as Map<String, dynamic>;
      final ca = Cert.fromDer(unb64(body['hub_ca']));
      if (serverDer == null || !Cert.fromDer(serverDer!).issuedBy(ca)) {
        throw AdpError('denied', "the hub's certificate is not from its authority");
      }
      final pairId = body['pair_id'] as String;
      code = pairingCode(ca.der, key.publicDer, nonceD, unb64(body['nonce']));
      notifyListeners();
      while (_pairAddr == addr) {
        final minute = DateTime.now().millisecondsSinceEpoch ~/ 60000;
        ws.add(jsonEncode({'t': 'pair_poll', 'sig': b64(key.sign(['adp-v1-poll', pairId, minute]))}));
        final st = await next();
        if (st['t'] == 'error') throw AdpError(st['code'] ?? 'denied', st['message'] ?? 'refused');
        final b = (st['body'] ?? {}) as Map<String, dynamic>;
        if (b['status'] == 'rejected') throw AdpError('denied', 'Pairing was rejected');
        if (b['status'] == 'approved') {
          final cert = Cert.fromDer(unb64(b['cert']));
          if (!cert.issuedBy(ca) || b64(cert.spki) != b64(key.publicDer)) {
            throw AdpError('denied', 'the certificate is not for this device');
          }
          identity = Identity(b['device_id'], (body['hub_name'] ?? 'Aurora') as String, addr,
              List<String>.from(b['scopes'] ?? const []), cert, ca);
          await store.saveIdentity(identity!);
          _pairAddr = null;
          code = null;
          _set(LinkState.connecting);
          return;
        }
        await Future.delayed(const Duration(seconds: 2));
      }
    } finally {
      await ws.close();
    }
  }

  // the channel (§4, §6) --------------------------------------------------------------------------------------

  Future<void> _channel() async {
    final id = identity!;
    final key = await store.deviceKey();
    _set(LinkState.connecting);
    final ctx = SecurityContext(withTrustedRoots: false)
      ..minimumTlsProtocolVersion = TlsProtocolVersion.tls1_3
      ..useCertificateChainBytes(utf8.encode(certPem(id.cert.der)))
      ..usePrivateKeyBytes(utf8.encode(key.privatePem));
    // The hub's certificate must come from the pinned authority; its names are not checked (LAN, Tailscale).
    var foreign = false;                            // the hub answered with a certificate of another authority
    final client = await _client(ctx, (cert) {
      final ok = Cert.fromDer(cert.der).issuedBy(id.hubCa);
      if (!ok) foreign = true;
      return ok;
    });
    final WebSocket ws;
    try {
      ws = await WebSocket.connect(_url(id.hubAddr, '/adp/v1/channel'), protocols: [subprotocol],
          customClient: client);
    } catch (e) {
      if (foreign) throw AdpError('hub_changed', "the hub's certificate is from another home CA: Aurora was set up again");
      rethrow;
    }
    ws.pingInterval = const Duration(seconds: 20);
    final m = manifest();
    final mhash = b64(sha256(utf8.encode(jsonEncode(m))));
    ws.add(jsonEncode({'t': 'hello', 'versions': [1], 'sw': sw, 'manifest_hash': mhash, 'name': name,
      if (settingsValues != null) 'settings': settingsValues!()}));
    final it = StreamIterator(ws);
    if (!await it.moveNext().timeout(const Duration(seconds: 15))) throw AdpError('closed', 'no welcome');
    final first = jsonDecode(it.current as String) as Map<String, dynamic>;
    if (first['t'] == 'revoked') {
      await unpair();
      throw AdpError('revoked', 'Aurora has unpaired this phone');
    }
    if (first['t'] != 'welcome') throw AdpError('bad_request', first['message'] ?? 'no welcome');
    if (first['need_manifest'] == true) _send(ws, {'t': 'manifest', 'id': _id(), 'manifest': m});
    aurora = Map<String, dynamic>.from(first['aurora'] ?? const {});
    if (first['scopes'] is List) _setScopes(List<String>.from(first['scopes']));   // given on the card since pairing
    _ws = ws;
    _set(LinkState.connected);
    try {
      while (await it.moveNext()) {
        final raw = it.current;
        if (raw is! String) continue;
        _onMessage(ws, jsonDecode(raw) as Map<String, dynamic>);
      }
    } finally {
      _ws = null;
      for (final c in _answers.values) {
        if (!c.isCompleted) c.completeError(AdpError('offline', 'Lost the connection to Aurora'));
      }
      _answers.clear();
      for (final c in _replies.values) {
        if (!c.isCompleted) c.completeError(AdpError('offline', 'Lost the connection to Aurora'));
      }
      _replies.clear();
      if (ws.closeCode == 4403) {
        await unpair();
      } else if (identity != null) {
        _set(LinkState.offline);
      }
    }
  }

  void _onMessage(WebSocket ws, Map<String, dynamic> msg) {
    switch (msg['t']) {
      case 'answer':
        final c = _answers.remove(msg['re']);
        final a = msg['audio'];
        c?.complete(Answer((msg['text'] ?? '') as String, a is String && a.isNotEmpty ? base64.decode(a) : null));
      case 'reply':
        final c = _replies.remove(msg['re']);
        if (msg['ok'] == true) {
          c?.complete(msg['data']);
        } else {
          final e = (msg['error'] ?? const {}) as Map;
          c?.completeError(AdpError((e['code'] ?? 'failed') as String, (e['message'] ?? 'error') as String));
        }
      case 'audio':
        final a = msg['audio'];
        onAudio?.call(a is String && a.isNotEmpty ? base64.decode(a) : null, msg['end'] == true);
      case 'say':
        final a = msg['audio'];
        onSay?.call((msg['text'] ?? '') as String, a is String && a.isNotEmpty ? base64.decode(a) : null,
            msg['interim'] == true);
      case 'hush':
        onHush?.call();
      case 'phase':
        onPhase?.call((msg['phase'] ?? '') as String);
      case 'config':
        final values = Map<String, dynamic>.from(msg['values'] ?? const {});
        final prefs = {for (final k in values.keys.where((k) => k.startsWith('aurora_'))) k.substring(7): values[k]};
        if (prefs.isNotEmpty) {
          aurora = {...aurora, ...prefs};
          notifyListeners();
        }
        final own = {for (final k in values.keys.where((k) => !k.startsWith('aurora_'))) k: values[k]};
        if (own.isNotEmpty && applySettings != null) {
          _send(ws, {'t': 'settings', 'values': applySettings!(own)});
        }
      case 'scopes':
        if (msg['scopes'] is List) _setScopes(List<String>.from(msg['scopes']));
      case 'error':
        final c = _answers.remove(msg['re']);
        c?.completeError(AdpError((msg['code'] ?? 'failed') as String, (msg['message'] ?? 'error') as String));
      case 'call':
        unawaited(_call(ws, msg));
      case 'unpair':
        unpair();
      default:
        break;
    }
  }

  // asking ----------------------------------------------------------------------------------------------------

  /// A user request: typed, or spoken (recognised on the phone). The answer, with audio when `speak`.
  Future<Answer> ask(String text, {bool voice = false, bool speak = true, List<int>? image}) {
    final ws = _ws;
    if (ws == null) return Future.error(AdpError('offline', 'Not connected to Aurora'));
    final id = _id();
    final c = Completer<Answer>();
    _answers[id] = c;
    _send(ws, {'t': 'ask', 'id': id, 'text': text, 'via': voice ? 'voice' : 'typed', 'speak': speak,
      if (aurora['language'] is String) 'lang': aurora['language'],
      if (image != null) 'image': base64.encode(image)});
    return c.future.timeout(const Duration(seconds: 150), onTimeout: () {
      _answers.remove(id);
      throw AdpError('timeout', 'Aurora did not answer');
    });
  }

  /// A request to the hub (ADP "request"): with "manage", the live state, stopping a task, muting.
  Future<Object?> request(String op, [Map<String, dynamic> args = const {}]) {
    final ws = _ws;
    if (ws == null) return Future.error(AdpError('offline', 'Not connected to Aurora'));
    final id = _id();
    final c = Completer<Object?>();
    _replies[id] = c;
    _send(ws, {'t': 'request', 'id': id, 'op': op, 'args': args});
    return c.future.timeout(const Duration(seconds: 20), onTimeout: () {
      _replies.remove(id);
      throw AdpError('timeout', 'Aurora did not answer');
    });
  }

  bool get canManage => identity?.scopes.contains('manage') ?? false;

  void phase(String p) {
    final ws = _ws;
    if (ws != null && (identity?.scopes.contains('listen') ?? false)) _send(ws, {'t': 'phase', 'phase': p});
  }

  void settingsChanged() {
    final ws = _ws;
    if (ws != null && settingsValues != null) _send(ws, {'t': 'settings', 'values': settingsValues!()});
  }

  void _send(WebSocket ws, Map<String, dynamic> msg) => ws.add(jsonEncode(msg));

  void _setScopes(List<String> scopes) {
    final id = identity;
    if (id == null || (id.scopes.length == scopes.length && id.scopes.toSet().containsAll(scopes))) return;
    identity = Identity(id.deviceId, id.hubName, id.hubAddr, scopes, id.cert, id.hubCa);
    unawaited(store.saveIdentity(identity!));
    notifyListeners();
  }

  /// A call from the hub to one of the phone's tools; the result is JSON text (MCP content).
  Future<void> _call(WebSocket ws, Map<String, dynamic> msg) async {
    final tool = (msg['tool'] ?? '') as String;
    Map<String, dynamic> reply;
    if (onCall == null || !tools.any((t) => t['name'] == tool)) {
      reply = {'ok': false, 'error': {'code': 'unknown_tool', 'message': 'the phone has no tool $tool'}};
    } else {
      try {
        final out = await onCall!(tool, Map<String, dynamic>.from(msg['args'] ?? const {}));
        reply = {'ok': true, 'content': [{'type': 'text', 'text': out is String ? out : jsonEncode(out)}]};
      } catch (e) {
        reply = {'ok': false, 'error': {'code': 'failed', 'message': '$e'}};
      }
    }
    try {
      _send(ws, {'t': 'result', 're': msg['id'], ...reply});
    } catch (_) {}   // the channel closed meanwhile
  }

  static String _id() => '${DateTime.now().microsecondsSinceEpoch.toRadixString(36)}${Random().nextInt(1 << 30)}';

  static String _url(String addr, String path) {
    final a = addr.contains('://') ? Uri.parse(addr).authority : addr;
    final host = a.contains(':') && !a.startsWith('[') ? a : '$a:$port';
    return 'wss://$host$path';
  }
}
