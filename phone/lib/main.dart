// Aurora on the phone, kept simple (2026-11-20): one screen with the logo that shows what Aurora is doing, the last
// words, a field and a big talk button. The conversation, what runs and waits (Jobs) and the devices open from the
// top bar. The live state needs the "manage" scope.

import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:home_widget/home_widget.dart';
import 'package:image_picker/image_picker.dart';

import 'adp/device.dart';
import 'app.dart';
import 'i18n.dart';
import 'ui/hud.dart';
import 'ui/panels.dart';
import 'ui/pages.dart';
import 'ui/waits.dart';
import 'widget.dart';

final app = AppState();

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await app.init();
  runApp(const AuroraApp());
  // the home screen widget: kept up to date, its TALK opens the app listening
  unawaited(WidgetSync(app).start(() => app.startListening()));
}

class AuroraApp extends StatelessWidget {
  const AuroraApp({super.key});

  @override
  // A new interface language rebuilds the whole app (its texts come from tx() while building).
  Widget build(BuildContext context) => ListenableBuilder(
      listenable: I18n.instance,
      builder: (context, _) => MaterialApp(
        key: ValueKey('ui-${I18n.instance.language}-${I18n.instance.choice}'),
        title: 'Aurora',
        debugShowCheckedModeBanner: false,
        theme: hudTheme(),
        home: ListenableBuilder(
            listenable: app,
            builder: (context, _) => app.device.identity == null ? const PairScreen() : const Home()),
      ));
}

// pairing ----------------------------------------------------------------------------------------------------

class PairScreen extends StatefulWidget {
  const PairScreen({super.key});
  @override
  State<PairScreen> createState() => _PairScreenState();
}

class _PairScreenState extends State<PairScreen> {
  // empty for a first pairing (the label shows an example); the old address when pairing again
  late final _addr = TextEditingController(text: app.device.pairingAddr ?? '');
  final _name = TextEditingController(text: 'Phone');

  // Each screen listens to the app itself: built as a const child of the home's builder it was never rebuilt,
  // and the pairing code did not show (2026-11-19).
  @override
  Widget build(BuildContext context) => ListenableBuilder(listenable: app, builder: (context, _) => _build(context));

  InputDecoration _field(String label) => InputDecoration(
        labelText: tx(label),
        filled: true,
        fillColor: surface,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide.none),
      );

  Widget _build(BuildContext context) {
    final d = app.device;
    final pairing = d.state == LinkState.pairing;
    return Scaffold(
      body: HudBackground(
        child: SafeArea(
          child: ListView(padding: const EdgeInsets.all(28), children: [
            const SizedBox(height: 30),
            const SizedBox(height: 200, child: Reactor(phase: 'idle', size: 150)),
            const SizedBox(height: 12),
            Center(child: Text(tx('Aurora'), style: TextStyle(fontSize: 30, fontWeight: FontWeight.w700, color: textC))),
            const SizedBox(height: 6),
            Center(child: Text(tx('Connect this phone to Aurora'), style: TextStyle(color: dim, fontSize: 15))),
            const SizedBox(height: 30),
            TextField(controller: _addr, enabled: !pairing, decoration: _field('Hub address (e.g. 192.168.1.10)')),
            const SizedBox(height: 12),
            TextField(controller: _name, enabled: !pairing, decoration: _field('Name of this phone')),
            const SizedBox(height: 24),
            if (!pairing)
              _Cta('Connect', () async {
                await app.rename(_name.text.trim().isEmpty ? 'Phone' : _name.text.trim());
                d.pair(_addr.text);
              }),
            if (pairing && d.code == null) const Center(child: CircularProgressIndicator(color: accent)),
            if (pairing && d.code != null) ...[
              Text(tx("Approve on Aurora's home screen (or Settings › Devices) when it shows the same code:"),
                  textAlign: TextAlign.center, style: const TextStyle(color: dim)),
              const SizedBox(height: 14),
              Center(child: Text('${d.code!.substring(0, 3)} ${d.code!.substring(3)}',
                  style: const TextStyle(fontSize: 40, letterSpacing: 6, fontWeight: FontWeight.w700, color: accent))),
              const SizedBox(height: 14),
              Center(child: Mini('Cancel', onTap: d.cancelPairing)),
            ],
            if (d.error != null && !pairing)
              Padding(padding: const EdgeInsets.only(top: 16), child: Text(d.error!, style: const TextStyle(color: red))),
          ]),
        ),
      ),
    );
  }
}

class _Cta extends StatelessWidget {
  final String label;
  final VoidCallback onTap;
  const _Cta(this.label, this.onTap);
  @override
  Widget build(BuildContext context) => DecoratedBox(
        decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(18)),
        child: Material(
          color: Colors.transparent,
          child: InkWell(
            borderRadius: BorderRadius.circular(18),
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
              child: Center(child: Text(tx(label), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700,
                  color: Colors.white))),
            ),
          ),
        ),
      );
}

// home -------------------------------------------------------------------------------------------------------------

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  final _text = TextEditingController();
  List<int>? _image;            // a picture to send with the next message

  Future<void> _pick(ImageSource source) async {
    final f = await ImagePicker().pickImage(source: source, maxWidth: 1600, maxHeight: 1600, imageQuality: 85);
    if (f == null) return;
    final bytes = await f.readAsBytes();
    setState(() => _image = bytes);
  }

  void _submit() {
    final text = _text.text;
    if (text.trim().isEmpty && _image == null) return;
    app.send(text, image: _image);
    _text.clear();
    setState(() => _image = null);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: Listenable.merge([app, app.live]),
        builder: (context, _) => _build(context),
      );

  Widget _build(BuildContext context) {
    final live = app.live, d = app.device;
    final me = d.identity?.deviceId ?? 'phone';
    var (sat, phase) = live.focus(me);
    if (app.listening) (sat, phase) = (me, 'listening');
    if (phase == 'idle' && app.phase != 'idle') phase = app.phase;
    final waits = allWaits();
    final running = live.agents.where((a) => a['state'] == 'running').length;

    // the last words: what was heard (or is being heard) and what Aurora answered or announced after it
    final turns = conversation();
    final opener = turns.lastWhere((t) => t.mine || t.system, orElse: () => Turn(true, '', null, ''));
    final lastAurora = turns.lastWhere((t) => !t.mine && !t.system, orElse: () => Turn(false, '', null, ''));
    final note = !app.listening && opener.system ? opener.text : '';
    final heard = app.listening ? app.heard : (opener.system ? '' : opener.text);
    var reply = lastAurora.pending ? '' : lastAurora.text;
    if (phase == 'speaking' && live.s['speech'] is Map) reply = (((live.s['speech'] as Map)['text']) ?? '') as String;
    // a talk is "on" for two minutes after its last words: then the screen is home again (the clock, the kept cards)
    final lastAt = lastAurora.at ?? opener.at;
    final talking = phase != 'idle' || app.listening ||
        (lastAt != null && DateTime.now().difference(lastAt).inSeconds < 120 && (heard.isNotEmpty || reply.isNotEmpty));

    final panels = (live.s['panels'] as List? ?? const []).whereType<Map>().map((m) => Map<String, dynamic>.from(m)).toList();
    final replyPanel = panels.where((p) => p['kind'] == 'reply').lastOrNull;
    final kept = panels.where((p) => p['kind'] == 'keep' || p['pinned'] == true).toList()
      ..sort((a, b) => (b['pinned'] == true ? 1 : 0) - (a['pinned'] == true ? 1 : 0));
    final pops = panels.where((p) => p['kind'] == 'pop').toList();

    return Scaffold(
      resizeToAvoidBottomInset: true,
      body: HudBackground(
        animated: true,
        phase: phase,
        child: SafeArea(
          child: Column(children: [
            _topBar(context, phase, sat, me, running, waits.length),
            if (d.state == LinkState.connected && !d.canManage) const _NeedsManage(),
            if (d.state == LinkState.hubChanged) _HubChanged(d),
            for (final w in waits.take(2)) WaitCard(w, key: ValueKey('${w['kind']}${w['requestId'] ?? w['text']}')),
            for (final p in pops.take(2)) _Notice(p),
            Expanded(
              child: ListView(padding: const EdgeInsets.fromLTRB(16, 6, 16, 16), children: [
                AnimatedSwitcher(
                  duration: const Duration(milliseconds: 450),
                  switchInCurve: Curves.easeOutCubic,
                  transitionBuilder: (c, a) => FadeTransition(opacity: a,
                      child: SlideTransition(position: Tween(begin: const Offset(0, .04), end: Offset.zero).animate(a), child: c)),
                  child: talking
                      ? _talk(context, phase, heard, reply, note, replyPanel)
                      : _idle(context, phase, d.state == LinkState.connected),
                ),
                if (kept.isNotEmpty) ...[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(6, 22, 6, 10),
                    child: Text(tx('On the screen'), style: const TextStyle(color: dim, fontSize: 13,
                        fontWeight: FontWeight.w600, letterSpacing: .4)),
                  ),
                  for (final p in kept)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 14),
                      child: PanelCard(p, key: ValueKey(p['key']), op: _panelOp, device: d, skew: live.skew),
                    ),
                ],
              ]),
            ),
            _inputBar(phase),
          ]),
        ),
      ),
    );
  }

  Future<Object?> _panelOp(Map<String, dynamic> body) async {
    try {
      final r = await app.device.request('panel', body);
      await app.live.poll();
      return r;
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
      return null;
    }
  }

  /// No talk going on: the clock and the date, big and light, and Aurora's face, quiet.
  Widget _idle(BuildContext context, String phase, bool connected) {
    final now = DateTime.now();
    return Column(key: const ValueKey('idle'), children: [
      const SizedBox(height: 18),
      SizedBox(height: 150, child: Reactor(phase: phase, level: app.level, size: 96)),
      Text(hm(now), style: const TextStyle(color: textC, fontSize: 64, fontWeight: FontWeight.w200, height: 1.05,
          fontFeatures: [FontFeature.tabularFigures()])),
      Text(_date(context, now), style: const TextStyle(color: dim, fontSize: 17, fontWeight: FontWeight.w300)),
      const SizedBox(height: 18),
      Text(connected ? tx('Ask something') : tx('Connecting…'), style: const TextStyle(color: dim, fontSize: 15)),
      const SizedBox(height: 6),
    ]);
  }

  /// A talk: Aurora's face, the user's words small, Aurora's answer big and light, and the panel it brought.
  Widget _talk(BuildContext context, String phase, String heard, String reply, String note, Map<String, dynamic>? panel) =>
      Column(key: const ValueKey('talk'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SizedBox(height: 132, child: Reactor(phase: phase, level: app.level, size: 84)),
        if (note.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(children: [
              const Icon(Icons.check_circle_rounded, size: 16, color: accent),
              const SizedBox(width: 6),
              Flexible(child: Text(note, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: accent, fontSize: 14, fontWeight: FontWeight.w600))),
            ]),
          ),
        if (heard.isNotEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            child: Text('“$heard”', maxLines: 3, overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: Color(0xFFB9A6DA), fontSize: 15, height: 1.4)),
          ),
        if (reply.isNotEmpty) ...[
          const SizedBox(height: 8),
          GestureDetector(
            onTap: () => _open(context, 'Chat'),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: Typewriter(reply,
                  maxLines: reply.length > 280 ? 7 : null,
                  align: TextAlign.start,
                  style: TextStyle(color: textC, fontSize: reply.length > 160 ? 18 : 24, height: 1.35,
                      fontWeight: FontWeight.w300)),
            ),
          ),
          if (reply.length > 280)
            Align(alignment: Alignment.centerLeft, child: TextButton(
                onPressed: () => _open(context, 'Chat'),
                child: Text(tx('See all ›'), style: const TextStyle(color: accent, fontSize: 14.5)))),
        ],
        if (panel != null) ...[
          const SizedBox(height: 16),
          PanelCard(panel, key: ValueKey(panel['key']), op: _panelOp, device: app.device, skew: app.live.skew),
        ],
      ]);

  static String _date(BuildContext context, DateTime d) {
    const days = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];
    const months = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim',
      'Kasım', 'Aralık'];
    return I18n.instance.language == 'tr'
        ? '${d.day} ${months[d.month - 1]} ${days[d.weekday - 1]}'
        : MaterialLocalizations.of(context).formatFullDate(d);
  }

  Widget _topBar(BuildContext context, String phase, String sat, String me, int running, int waiting) {
    final connected = app.device.state == LinkState.connected;
    final say = phase == 'idle' ? (connected ? tx('Waiting') : tx('Connecting…')) : tx(phaseSay[phase] ?? '');
    final where = sat.isNotEmpty && sat != me && phase != 'idle' ? ' · ${app.live.nameOf(sat)}' : '';
    final col = connected ? phaseColor(phase) : red;
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 8, 8, 4),
      child: Row(children: [
        Container(
          padding: const EdgeInsets.fromLTRB(10, 7, 14, 7),
          decoration: BoxDecoration(color: const Color(0xB3170E26), borderRadius: BorderRadius.circular(20),
              border: Border.all(color: const Color(0x24D7B8FF))),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Image.asset('assets/logo-small.png', width: 20, height: 20),
            const SizedBox(width: 8),
            Container(width: 7, height: 7, decoration: BoxDecoration(shape: BoxShape.circle, color: col,
                boxShadow: [BoxShadow(color: col.withValues(alpha: .7), blurRadius: 6)])),
            const SizedBox(width: 7),
            Text('$say$where', style: const TextStyle(color: textC, fontSize: 13.5, fontWeight: FontWeight.w600)),
          ]),
        ),
        const Spacer(),
        _IconBadge(Icons.chat_bubble_outline_rounded, null, () => _open(context, 'Chat')),
        _IconBadge(Icons.bolt_rounded, waiting > 0 ? '$waiting' : (running > 0 ? '$running' : null),
            () => _open(context, 'Jobs'), color: waiting > 0 ? amber : accent),
        _IconBadge(Icons.devices_other_rounded, null, () => _open(context, 'Devices')),
        _IconBadge(Icons.tune_rounded, null, () => Navigator.of(context)
            .push(MaterialPageRoute(builder: (_) => const SettingsPage()))),
      ]),
    );
  }

  void _open(BuildContext context, String which) => Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => Scaffold(
          extendBodyBehindAppBar: true,
          appBar: AppBar(title: Text(tx(which)), backgroundColor: Colors.transparent, surfaceTintColor: Colors.transparent),
          body: HudBackground(
            child: SafeArea(
              child: switch (which) {
                'Jobs' => const JobsPage(),
                'Devices' => const DevicesPage(),
                _ => const ConversationPage(),
              },
            ),
          ),
        ),
      ));

  Widget _inputBar(String phase) => Padding(
        padding: const EdgeInsets.fromLTRB(14, 4, 14, 12),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          if (_image != null)
            Align(
              alignment: Alignment.centerLeft,
              child: Padding(
                padding: const EdgeInsets.only(left: 8, bottom: 8),
                child: Stack(clipBehavior: Clip.none, children: [
                  ClipRRect(borderRadius: BorderRadius.circular(12),
                      child: Image.memory(Uint8List.fromList(_image!), width: 72, height: 72, fit: BoxFit.cover)),
                  Positioned(right: -10, top: -10, child: IconButton.filledTonal(
                      iconSize: 16, visualDensity: VisualDensity.compact,
                      onPressed: () => setState(() => _image = null), icon: const Icon(Icons.close_rounded))),
                ]),
              ),
            ),
          Row(children: [
            Expanded(
              child: Container(
                decoration: BoxDecoration(color: const Color(0xD9170E26), borderRadius: BorderRadius.circular(28),
                    border: Border.all(color: const Color(0x33D7B8FF)),
                    boxShadow: const [BoxShadow(color: Color(0x55000000), blurRadius: 24, offset: Offset(0, 8))]),
                child: Row(children: [
                  Expanded(
                    child: TextField(
                      controller: _text,
                      textInputAction: TextInputAction.send,
                      style: const TextStyle(color: textC, fontSize: 16),
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(
                          hintText: tx(app.listening ? 'Listening…' : 'Write to Aurora'),
                          hintStyle: const TextStyle(color: dim),
                          border: InputBorder.none,
                          contentPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16)),
                      onSubmitted: (_) => _submit(),
                    ),
                  ),
                  PopupMenuButton<ImageSource>(
                    tooltip: tx('Image'),
                    icon: const Icon(Icons.add_photo_alternate_outlined, color: dim, size: 22),
                    color: surface,
                    onSelected: _pick,
                    itemBuilder: (_) => [
                      PopupMenuItem(value: ImageSource.gallery, child: Text(tx('Gallery'))),
                      PopupMenuItem(value: ImageSource.camera, child: Text(tx('Camera'))),
                    ],
                  ),
                  if (_text.text.trim().isNotEmpty || _image != null)
                    IconButton(tooltip: tx('Send'), onPressed: _submit,
                        icon: const Icon(Icons.send_rounded, color: accent, size: 22))
                  else if (phase == 'speaking')
                    IconButton(tooltip: tx('Hush'), onPressed: app.hush,
                        icon: const Icon(Icons.volume_off_rounded, color: dim, size: 22)),
                ]),
              ),
            ),
            const SizedBox(width: 12),
            // push-to-talk: hold to speak and release to send, or tap to start and tap to send
            GestureDetector(
              onLongPressStart: (_) => app.startListening(),
              onLongPressEnd: (_) => app.stopListening(),
              onTap: () => app.listening ? app.stopListening() : app.startListening(),
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 200),
                width: 60,
                height: 60,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(20),
                  gradient: app.listening || !app.mic ? null : brandGradient,
                  color: app.listening ? sky : (app.mic ? null : line),
                  boxShadow: [
                    BoxShadow(color: (app.listening ? sky : violet).withValues(alpha: .55),
                        blurRadius: app.listening ? 22 + 20 * app.level : 18),
                  ],
                ),
                child: Icon(app.listening ? Icons.graphic_eq_rounded : Icons.mic_rounded, size: 28,
                    color: app.listening ? bg : Colors.white),
              ),
            ),
          ]),
        ]),
      );
}

/// A popup Aurora or a device sent (a doorbell, a finished job): one line at the top, ✕ closes it.
class _Notice extends StatelessWidget {
  final Map<String, dynamic> p;
  const _Notice(this.p);
  @override
  Widget build(BuildContext context) {
    final blocks = ((p['blocks'] as List?) ?? const []).whereType<List>();
    String text = '';
    for (final b in blocks) {
      final m = (b.length > 1 ? b[1] : null) as Map?;
      text = '${m?['text'] ?? m?['value'] ?? ''}';
      if (text.isNotEmpty) break;
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 4, 14, 4),
      child: Glass(
        tone: toneColor(p['tone']),
        child: Row(children: [
          const SizedBox(width: 12),
          Container(
            width: 38,
            height: 38,
            decoration: BoxDecoration(color: const Color(0x26B57CFF), borderRadius: BorderRadius.circular(12)),
            child: Icon(panelIcon(p['icon']), color: accent, size: 20),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 10),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${p['title'] ?? ''}', style: const TextStyle(color: textC, fontWeight: FontWeight.w600, fontSize: 15)),
                if (text.isNotEmpty)
                  Text('${p['sender'] ?? ''} · $text', maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: dim, fontSize: 13)),
              ]),
            ),
          ),
          IconButton(
            onPressed: () => app.device.request('panel', {'op': 'hide', 'key': p['key']}).then((_) => app.live.poll()),
            icon: const Icon(Icons.close_rounded, color: dim, size: 19),
          ),
        ]),
      ),
    );
  }
}

// settings: a page of its own, in sections, room for more ------------------------------------------------------

class SettingsPage extends StatelessWidget {
  const SettingsPage({super.key});

  /// The phone's name in Aurora (its device card, "you asked from Phone"): sent to the hub at once.
  Future<void> _rename(BuildContext context) async {
    final field = TextEditingController(text: app.device.name);
    final name = await showDialog<String>(
        context: context,
        builder: (c) => AlertDialog(
              title: Text(tx('Phone name')),
              content: TextField(controller: field, autofocus: true, maxLength: 40,
                  onSubmitted: (v) => Navigator.pop(c, v)),
              actions: [
                TextButton(onPressed: () => Navigator.pop(c), child: Text(tx('Cancel'))),
                TextButton(onPressed: () => Navigator.pop(c, field.text), child: Text(tx('Save'))),
              ],
            ));
    final clean = (name ?? '').trim();
    if (clean.isNotEmpty && clean != app.device.name) await app.rename(clean);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(tx('Settings')), backgroundColor: bg, surfaceTintColor: Colors.transparent),
        body: HudBackground(
          child: ListenableBuilder(
            listenable: app,
            builder: (context, _) {
              final id = app.device.identity;
              return ListView(padding: const EdgeInsets.only(top: 6, bottom: 24), children: [
                _Section(tx('Sound'), [
                  SwitchListTile(title: Text(tx('Microphone')), value: app.mic, onChanged: (v) => app.setSwitch('mic', v)),
                  SwitchListTile(title: Text(tx('Spoken replies')), value: app.speaker,
                      onChanged: (v) => app.setSwitch('speaker', v)),
                ]),
                _Section(tx('Privacy'), [
                  SwitchListTile(title: Text(tx('Location')), value: app.location, onChanged: app.setLocation),
                ]),
                _Section(Platform.isAndroid ? 'Background and widget' : 'Background', [
                  SwitchListTile(title: Text(tx('Stay connected in the background')), value: app.background,
                      onChanged: app.setBackground),
                  if (Platform.isIOS && app.background && !app.alwaysOk)
                    ListTile(
                        leading: const Icon(Icons.location_on_outlined, color: amber),
                        title: Text(tx('Location: Always needed')),
                        trailing: const Icon(Icons.chevron_right_rounded, color: dim),
                        onTap: app.openSettings),
                  if (Platform.isAndroid)
                    ListTile(
                        leading: const Icon(Icons.widgets_outlined, color: accent),
                        title: Text(tx('Add widget')),
                        onTap: () => HomeWidget.requestPinWidget(
                            qualifiedAndroidName: 'dev.aurora.aurora_phone.AuroraWidget')),
                  ]),
                _Section(tx('Connection'), [
                  ListTile(
                      leading: const Icon(Icons.smartphone_rounded, color: accent),
                      title: Text(app.device.name),
                      subtitle: Text(tx('Name of this phone')),
                      trailing: const Icon(Icons.edit_outlined, color: dim, size: 20),
                      onTap: () => _rename(context)),
                  ListTile(
                      leading: Icon(Icons.circle, size: 12,
                          color: app.device.state == LinkState.connected ? const Color(0xFF6FE3B0) : red),
                      title: Text(id?.hubName ?? 'Aurora'),
                      subtitle: Text(id?.hubAddr ?? '-')),
                  ListTile(
                      leading: const Icon(Icons.link_off, color: red),
                      title: Text(tx('Unpair'), style: TextStyle(color: red)),
                      onTap: () async {
                        final ok = await showDialog<bool>(
                            context: context,
                            builder: (c) => AlertDialog(
                                  title: Text(tx('Unpair this phone?')),
                                  actions: [
                                    TextButton(onPressed: () => Navigator.pop(c, false), child: Text(tx('Cancel'))),
                                    TextButton(onPressed: () => Navigator.pop(c, true),
                                        child: Text(tx('Unpair'), style: TextStyle(color: red))),
                                  ],
                                ));
                        if (ok == true && context.mounted) {
                          Navigator.pop(context);
                          app.device.unpair();
                        }
                      }),
                ]),
                _Section(tx('Interface'), [
                  ListTile(
                    leading: const Icon(Icons.translate_rounded, color: accent),
                    title: Text(tx('Interface language')),
                    subtitle: Text(tx("Only the app's own language. Aurora's language and model are set in Aurora's settings.")),
                    trailing: DropdownButton<String>(
                      value: I18n.instance.choice,
                      underline: const SizedBox(),
                      dropdownColor: surface,
                      items: [
                        DropdownMenuItem(value: '', child: Text(tx('Same as Aurora'))),
                        for (final e in I18n.instance.languages.entries) DropdownMenuItem(value: e.key, child: Text(e.value)),
                      ],
                      onChanged: (v) => app.setUiLanguage(v ?? ''),
                    ),
                  ),
                ]),
                _Section(tx('About'), [
                  ListTile(
                      leading: Image.asset('assets/logo-small.png', width: 32, height: 32),
                      title: Text(tx('Aurora')),
                      subtitle: Text(app.device.sw)),
                ]),
              ]);
            },
          ),
        ),
      );
}

class _Section extends StatelessWidget {
  final String title;
  final List<Widget> children;
  const _Section(this.title, this.children);
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(padding: const EdgeInsets.fromLTRB(6, 6, 6, 8),
              child: Text(tx(title), style: const TextStyle(color: accent, fontSize: 13.5, fontWeight: FontWeight.w700))),
          Container(
            decoration: BoxDecoration(color: glassFill, borderRadius: BorderRadius.circular(20), border: Border.all(color: glassEdge), boxShadow: glassShadow),
            clipBehavior: Clip.antiAlias,
            child: Column(children: children),
          ),
        ]),
      );
}

class _IconBadge extends StatelessWidget {
  final IconData icon;
  final String? badge;
  final VoidCallback onTap;
  final Color color;
  const _IconBadge(this.icon, this.badge, this.onTap, {this.color = accent});
  @override
  Widget build(BuildContext context) => IconButton(
        onPressed: onTap,
        icon: Badge(
          isLabelVisible: badge != null,
          label: Text(badge ?? ''),
          backgroundColor: color,
          textColor: bg,
          child: Icon(icon, color: dim, size: 24),
        ),
      );
}

/// Aurora was set up again at the same address: the old pairing no longer opens it; one tap pairs again.
class _HubChanged extends StatelessWidget {
  final Device d;
  const _HubChanged(this.d);
  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.fromLTRB(16, 4, 16, 6),
        padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
        decoration: BoxDecoration(color: amber.withValues(alpha: .08), borderRadius: BorderRadius.circular(16),
            border: Border.all(color: amber.withValues(alpha: .45))),
        child: Row(children: [
          Expanded(child: Text(tx('Aurora was set up again: pair this phone again.'),
              style: const TextStyle(color: Color(0xFFFFE3C4), fontSize: 13))),
          const SizedBox(width: 8),
          Mini(tx('Pair again'), onTap: () => d.repair()),
        ]),
      );
}

class _NeedsManage extends StatelessWidget {
  const _NeedsManage();
  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.fromLTRB(16, 4, 16, 6),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: amber.withValues(alpha: .08), borderRadius: BorderRadius.circular(16),
            border: Border.all(color: amber.withValues(alpha: .45))),
        child: const Text("No manage permission · Aurora › Settings › Devices",
            style: TextStyle(color: Color(0xFFFFE3C4), fontSize: 13)),
      );
}
