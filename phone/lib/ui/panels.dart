// The panels Aurora puts on the screen (hub/app/panels.py, docs/SCREEN.md), drawn on the phone the way the HUD draws
// them (web/apps/hud/src/panels): a glass card with who sent it, its icon and title, Pin and ✕, then its blocks.
// The hub sends them in the "live" answer (Hub.panels_for_app); a tap goes back as the ADP op "panel".

import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../adp/device.dart';
import '../i18n.dart';
import '../live.dart';
import 'hud.dart';

typedef PanelOp = Future<Object?> Function(Map<String, dynamic> body);

Color toneColor(Object? t) => switch (t) {
      'ok' => const Color(0xFF34D399),
      'warn' => const Color(0xFFFBBF24),
      'bad' => const Color(0xFFF87171),
      'info' => sky,
      _ => accent,
    };

IconData panelIcon(Object? name) => switch (name) {
      'music' => Icons.music_note_rounded,
      'package' => Icons.inventory_2_outlined,
      'bolt' => Icons.bolt_rounded,
      'home' => Icons.home_outlined,
      'light' => Icons.lightbulb_outline_rounded,
      'thermo' => Icons.thermostat_rounded,
      'door' => Icons.door_front_door_outlined,
      'camera' => Icons.videocam_outlined,
      'calendar' => Icons.calendar_today_outlined,
      'mail' => Icons.mail_outline_rounded,
      'chat' => Icons.chat_bubble_outline_rounded,
      'pc' => Icons.desktop_windows_outlined,
      'phone' => Icons.smartphone_rounded,
      'check' => Icons.check_rounded,
      'alert' => Icons.warning_amber_rounded,
      'info' => Icons.info_outline_rounded,
      'sun' => Icons.wb_sunny_outlined,
      'cloud' => Icons.cloud_outlined,
      'rain' => Icons.umbrella_outlined,
      'snow' => Icons.ac_unit_rounded,
      'wind' => Icons.air_rounded,
      'drop' => Icons.water_drop_outlined,
      'battery' => Icons.battery_std_rounded,
      'wifi' => Icons.wifi_rounded,
      'lock' => Icons.lock_outline_rounded,
      'timer' => Icons.timer_outlined,
      'cart' => Icons.shopping_cart_outlined,
      'car' => Icons.directions_car_outlined,
      'person' => Icons.person_outline_rounded,
      'star' => Icons.star_outline_rounded,
      'fan' => Icons.mode_fan_off_outlined,
      'plug' => Icons.power_outlined,
      _ => Icons.auto_awesome_outlined,
    };

/// A glass card: the HUD's panel surface (translucent night, a soft lilac edge, a deep shadow).
class Glass extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final bool own;
  final Color? tone;
  const Glass({super.key, required this.child, this.padding = EdgeInsets.zero, this.own = false, this.tone});

  @override
  Widget build(BuildContext context) => Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(24),
          gradient: own
              ? const LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [Color(0xBFD7B8FF), Color(0x597B30C0), Color(0x8C8FB4FF)])
              : null,
          color: own ? null : const Color(0x24D7B8FF),
          boxShadow: const [BoxShadow(color: Color(0x66000000), blurRadius: 40, offset: Offset(0, 18))],
        ),
        padding: EdgeInsets.all(own ? 1.5 : 1),
        child: Container(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(23),
            color: const Color(0xF0170E26),
            border: tone != null ? Border(top: BorderSide(color: tone!, width: 2)) : null,
          ),
          clipBehavior: Clip.antiAlias,
          padding: padding,
          child: child,
        ),
      );
}

class PanelCard extends StatelessWidget {
  final Map<String, dynamic> p;
  final PanelOp op;
  final Device device;
  final double skew;              // hub clock minus ours
  final bool compact;             // in the row of kept cards
  const PanelCard(this.p, {super.key, required this.op, required this.device, this.skew = 0, this.compact = false});

  String get pkey => (p['key'] ?? '') as String;

  @override
  Widget build(BuildContext context) {
    final blocks = ((p['blocks'] as List?) ?? const []).whereType<List>().where((b) => b.length == 2).toList();
    final tone = p['tone'];
    final own = p['own'] == true;
    return Glass(
      own: own,
      tone: tone == 'warn' || tone == 'bad' ? toneColor(tone) : null,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
        _header(),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            for (final (i, b) in blocks.indexed) ...[
              if (i > 0) const SizedBox(height: 12),
              _block(context, b[0] as String, Map<String, dynamic>.from((b[1] as Map?) ?? const {})),
            ],
          ]),
        ),
      ]),
    );
  }

  Widget _header() {
    final pinned = p['pinned'] == true;
    final sender = (p['sender'] ?? '') as String;
    final own = p['own'] == true;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 10, 4, 2),
      child: Row(children: [
        Container(width: 12, height: 12, decoration: BoxDecoration(borderRadius: BorderRadius.circular(4),
            gradient: const LinearGradient(colors: [Color(0xFFD7B8FF), Color(0xFFB57CFF), Color(0xFF7B30C0)]))),
        const SizedBox(width: 7),
        Text(own ? 'Aurora' : sender, style: const TextStyle(color: Color(0xFFD7B8FF), fontSize: 12.5,
            fontWeight: FontWeight.w600)),
        const SizedBox(width: 9),
        Icon(panelIcon(p['icon']), size: 17, color: accent),
        const SizedBox(width: 7),
        Expanded(child: Text((p['title'] ?? '') as String, overflow: TextOverflow.ellipsis,
            style: const TextStyle(color: textC, fontSize: 15.5, fontWeight: FontWeight.w500))),
        if (p['kind'] != 'pop')
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: tx(pinned ? 'Unpin' : 'Pin'),
            onPressed: () => op({'op': 'pin', 'key': pkey, 'on': !pinned}),
            icon: Icon(pinned ? Icons.push_pin_rounded : Icons.push_pin_outlined, size: 18,
                color: pinned ? accent : dim),
          ),
        IconButton(
          visualDensity: VisualDensity.compact,
          tooltip: tx('Close'),
          onPressed: () => op({'op': 'hide', 'key': pkey}),
          icon: const Icon(Icons.close_rounded, size: 19, color: dim),
        ),
      ]),
    );
  }

  Widget _block(BuildContext context, String kind, Map<String, dynamic> b) => switch (kind) {
        'text' => Text((b['value'] ?? '') as String,
            style: TextStyle(color: textC, height: 1.4, fontWeight: b['size'] == 'big' ? FontWeight.w300 : FontWeight.w400,
                fontSize: switch (b['size']) { 'big' => 30.0, 'small' => 13.5, _ => 16.0 })),
        'stat' => _Stat(b),
        'gauge' => _Gauge(b),
        'progress' => _Progress(b),
        'track' => _Track(b),
        'list' => _ListBlock(b),
        'agenda' => _Agenda(b),
        'table' => _Table(b),
        'tiles' => _Tiles(b),
        'toggles' => _Toggles(b, (id) => op({'op': 'press', 'key': pkey, 'button': id})),
        'status' => _Status(b),
        'message' => _Message(b),
        'media' => _Media(b),
        'chart' => _Chart(b),
        'timer' => _Timer(b, key: ValueKey('$pkey-timer'), skew: skew,
            act: (a, [s = 0]) => op({'op': 'timer', 'key': pkey, 'action': a, 'seconds': s})),
        'buttons' => _Buttons(b, (id) => op({'op': 'press', 'key': pkey, 'button': id})),
        'image' => _Picture(b, panelKey: pkey, device: device),
        'qr' => _Status({'text': (b['label'] ?? b['value'] ?? '') as String, 'tone': 'info', 'icon': 'info'}),
        _ => const SizedBox.shrink(),
      };
}

// the blocks ----------------------------------------------------------------------------------------------------

const _label = TextStyle(color: dim, fontSize: 12.5, fontWeight: FontWeight.w500);

class _Stat extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Stat(this.b);
  @override
  Widget build(BuildContext context) => Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        if (b['icon'] != null) ...[
          Icon(panelIcon(b['icon']), color: toneColor(b['tone']), size: 26),
          const SizedBox(width: 12),
        ],
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text((b['label'] ?? '') as String, style: _label),
            Text('${b['value'] ?? ''}', style: TextStyle(color: b['tone'] == null ? textC : toneColor(b['tone']),
                fontSize: 30, fontWeight: FontWeight.w300, height: 1.15)),
            if (b['note'] != null) Text(b['note'] as String, style: _label),
          ]),
        ),
      ]);
}

class _Gauge extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Gauge(this.b);
  @override
  Widget build(BuildContext context) {
    final v = numOf(b['value']), mx = max(1.0, numOf(b['max']));
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 14),
      decoration: BoxDecoration(color: const Color(0x14B57CFF), borderRadius: BorderRadius.circular(16)),
      child: Column(children: [
        SizedBox(
          width: 120,
          height: 66,
          child: CustomPaint(
            painter: _Arc((v / mx).clamp(0, 1).toDouble(), toneColor(b['tone'] ?? 'x')),
            child: Align(
              alignment: const Alignment(0, .9),
              child: Text('${_n(v)}${b['unit'] ?? ''}',
                  style: const TextStyle(color: textC, fontSize: 22, fontWeight: FontWeight.w400)),
            ),
          ),
        ),
        const SizedBox(height: 4),
        Text((b['label'] ?? '') as String, style: _label),
      ]),
    );
  }
}

class _Arc extends CustomPainter {
  final double f;
  final Color c;
  _Arc(this.f, this.c);
  @override
  void paint(Canvas canvas, Size s) {
    final r = Rect.fromCircle(center: Offset(s.width / 2, s.height), radius: s.width / 2 - 6);
    final track = Paint()
      ..color = const Color(0x24B57CFF)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 7
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(r, pi, pi, false, track);
    canvas.drawArc(r, pi, pi * f, false, track..color = c);
  }

  @override
  bool shouldRepaint(_Arc o) => o.f != f || o.c != c;
}

class _Progress extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Progress(this.b);
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (b['label'] != null) Padding(padding: const EdgeInsets.only(bottom: 6), child: Text(b['label'] as String, style: _label)),
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: LinearProgressIndicator(value: numOf(b['value']).clamp(0, 1).toDouble(), minHeight: 8,
              backgroundColor: const Color(0x24B57CFF), color: toneColor(b['tone'] ?? 'x')),
        ),
      ]);
}

class _Track extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Track(this.b);
  @override
  Widget build(BuildContext context) {
    final steps = ((b['steps'] as List?) ?? const []).map((e) => '$e').toList();
    final at = numOf(b['at']).toInt();
    return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (final (i, s) in steps.indexed)
        Expanded(
          child: Column(children: [
            Row(children: [
              Expanded(child: Container(height: 2, color: i == 0 ? Colors.transparent : (i <= at ? accent : line))),
              Container(
                width: i == at ? 14 : 10,
                height: i == at ? 14 : 10,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: i < at ? const Color(0xFF34D399) : (i == at ? accent : Colors.transparent),
                  border: Border.all(color: i <= at ? Colors.transparent : dim, width: 1.5),
                  boxShadow: i == at ? [BoxShadow(color: accent.withValues(alpha: .6), blurRadius: 10)] : null,
                ),
              ),
              Expanded(child: Container(height: 2, color: i == steps.length - 1 ? Colors.transparent : (i < at ? accent : line))),
            ]),
            const SizedBox(height: 6),
            Text(s, textAlign: TextAlign.center, maxLines: 2, overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 11.5, color: i == at ? textC : dim,
                    fontWeight: i == at ? FontWeight.w600 : FontWeight.w400)),
          ]),
        ),
    ]);
  }
}

class _ListBlock extends StatelessWidget {
  final Map<String, dynamic> b;
  const _ListBlock(this.b);
  @override
  Widget build(BuildContext context) {
    final items = ((b['items'] as List?) ?? const []).map((e) => '$e').toList();
    final notes = ((b['notes'] as List?) ?? const []).map((e) => '${e ?? ''}').toList();
    Set<int> set(String k) => ((b[k] as List?) ?? const []).whereType<num>().map((e) => e.toInt()).toSet();
    final done = set('done'), failed = set('failed'), skipped = set('skipped');
    final cur = b['current'] is num ? (b['current'] as num).toInt() : -1;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      for (final (i, s) in items.indexed)
        Container(
          padding: const EdgeInsets.symmetric(vertical: 9),
          decoration: BoxDecoration(border: i == 0 ? null : const Border(top: BorderSide(color: Color(0x1FB57CFF)))),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(
              width: 26,
              child: Padding(
                padding: const EdgeInsets.only(top: 2),
                child: done.contains(i)
                    ? const Icon(Icons.check_circle_rounded, size: 17, color: Color(0xFF34D399))
                    : failed.contains(i)
                        ? const Icon(Icons.cancel_rounded, size: 17, color: Color(0xFFF87171))
                        : b['numbered'] == true
                            ? Text('${i + 1}', style: const TextStyle(color: accent, fontWeight: FontWeight.w600))
                            : Icon(Icons.circle, size: 7, color: i == cur ? accent : dim),
              ),
            ),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(s, style: TextStyle(color: skipped.contains(i) ? dim : textC, fontSize: 15, height: 1.35,
                    fontWeight: i == cur ? FontWeight.w600 : FontWeight.w400,
                    decoration: skipped.contains(i) ? TextDecoration.lineThrough : null)),
                if (i < notes.length && notes[i].isNotEmpty)
                  Padding(padding: const EdgeInsets.only(top: 2), child: Text(notes[i], style: _label)),
              ]),
            ),
          ]),
        ),
    ]);
  }
}

class _Agenda extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Agenda(this.b);
  @override
  Widget build(BuildContext context) => Column(children: [
        for (final it in ((b['items'] as List?) ?? const []).whereType<Map>())
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 7),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SizedBox(width: 58, child: Text('${it['time'] ?? ''}', style: const TextStyle(color: accent,
                  fontWeight: FontWeight.w600, fontFeatures: [FontFeature.tabularFigures()]))),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${it['text'] ?? ''}', style: const TextStyle(color: textC, fontSize: 15)),
                  if (it['note'] != null) Text('${it['note']}', style: _label),
                ]),
              ),
            ]),
          ),
      ]);
}

class _Table extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Table(this.b);
  @override
  Widget build(BuildContext context) {
    final head = (b['head'] as List?)?.map((e) => '$e').toList();
    final rows = ((b['rows'] as List?) ?? const []).whereType<List>().map((r) => r.map((e) => '$e').toList()).toList();
    return Table(
      defaultVerticalAlignment: TableCellVerticalAlignment.middle,
      children: [
        if (head != null)
          TableRow(children: [for (final h in head) Padding(padding: const EdgeInsets.only(bottom: 6), child: Text(h, style: _label))]),
        for (final r in rows)
          TableRow(
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: Color(0x1FB57CFF)))),
            children: [for (final c in r) Padding(padding: const EdgeInsets.symmetric(vertical: 7),
                child: Text(c, style: const TextStyle(color: textC, fontSize: 14)))],
          ),
      ],
    );
  }
}

class _Tiles extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Tiles(this.b);
  @override
  Widget build(BuildContext context) {
    final items = ((b['items'] as List?) ?? const []).whereType<Map>().toList();
    return Row(children: [
      for (final (i, it) in items.indexed) ...[
        if (i > 0) const SizedBox(width: 8),
        Expanded(
          child: Container(
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 6),
            decoration: BoxDecoration(color: const Color(0x14B57CFF), borderRadius: BorderRadius.circular(14)),
            child: Column(children: [
              Icon(panelIcon(it['icon']), size: 20, color: toneColor(it['tone'])),
              const SizedBox(height: 6),
              Text('${it['value'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: textC, fontSize: 17, fontWeight: FontWeight.w500)),
              Text('${it['label'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis, style: _label),
            ]),
          ),
        ),
      ],
    ]);
  }
}

class _Toggles extends StatelessWidget {
  final Map<String, dynamic> b;
  final void Function(String id) press;
  const _Toggles(this.b, this.press);
  @override
  Widget build(BuildContext context) => Column(children: [
        for (final it in ((b['items'] as List?) ?? const []).whereType<Map>())
          Row(children: [
            Icon(panelIcon(it['icon'] ?? 'light'), size: 19, color: it['on'] == true ? const Color(0xFFFBD38D) : dim),
            const SizedBox(width: 10),
            Expanded(child: Text('${it['label'] ?? ''}', style: TextStyle(color: it['on'] == true ? textC : dim, fontSize: 15))),
            Switch(value: it['on'] == true, onChanged: (_) => press('${it['id']}')),
          ]),
      ]);
}

class _Status extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Status(this.b);
  @override
  Widget build(BuildContext context) {
    final c = toneColor(b['tone']);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(color: c.withValues(alpha: .1), borderRadius: BorderRadius.circular(14),
          border: Border.all(color: c.withValues(alpha: .3))),
      child: Row(children: [
        Icon(b['tone'] == 'ok' ? Icons.check_circle_outline_rounded
            : b['tone'] == 'bad' ? Icons.error_outline_rounded
            : b['tone'] == 'warn' ? Icons.warning_amber_rounded : Icons.info_outline_rounded, size: 18, color: c),
        const SizedBox(width: 10),
        Expanded(child: Text('${b['text'] ?? ''}', style: const TextStyle(color: textC, fontSize: 14.5))),
      ]),
    );
  }
}

class _Message extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Message(this.b);
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Text('${b['from'] ?? ''}', style: const TextStyle(color: accent, fontWeight: FontWeight.w600)),
          const Spacer(),
          Text('${b['time'] ?? ''}', style: _label),
        ]),
        const SizedBox(height: 4),
        Text('${b['text'] ?? ''}', style: const TextStyle(color: textC, fontSize: 15, height: 1.4)),
      ]);
}

class _Media extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Media(this.b);
  @override
  Widget build(BuildContext context) => Row(children: [
        Container(
          width: 52,
          height: 52,
          decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(12)),
          child: const Icon(Icons.graphic_eq_rounded, color: Colors.white),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${b['title'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: textC, fontSize: 15, fontWeight: FontWeight.w600)),
            Text('${b['artist'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis, style: _label),
            if (b['progress'] is num) ...[
              const SizedBox(height: 7),
              ClipRRect(borderRadius: BorderRadius.circular(3), child: LinearProgressIndicator(
                  value: numOf(b['progress']).clamp(0, 1).toDouble(), minHeight: 3,
                  backgroundColor: const Color(0x24B57CFF), color: accent)),
            ],
          ]),
        ),
      ]);
}

class _Chart extends StatelessWidget {
  final Map<String, dynamic> b;
  const _Chart(this.b);
  @override
  Widget build(BuildContext context) {
    final v = ((b['values'] as List?) ?? const []).map<double>(numOf).toList();
    if (v.isEmpty) return const SizedBox.shrink();
    return SizedBox(height: 90, child: CustomPaint(painter: _Bars(v, b['kind'] == 'line')));
  }
}

class _Bars extends CustomPainter {
  final List<double> v;
  final bool line;
  _Bars(this.v, this.line);
  @override
  void paint(Canvas canvas, Size s) {
    final mx = v.reduce(max), mn = min(0.0, v.reduce(min));
    final span = (mx - mn) == 0 ? 1 : mx - mn;
    final w = s.width / v.length;
    final p = Paint()..color = accent;
    if (line) {
      final path = Path();
      for (final (i, x) in v.indexed) {
        final o = Offset(w * (i + .5), s.height - (x - mn) / span * s.height);
        i == 0 ? path.moveTo(o.dx, o.dy) : path.lineTo(o.dx, o.dy);
      }
      canvas.drawPath(path, p..style = PaintingStyle.stroke..strokeWidth = 2.5..strokeCap = StrokeCap.round);
      return;
    }
    for (final (i, x) in v.indexed) {
      final h = (x - mn) / span * s.height;
      canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromLTWH(w * i + w * .18, s.height - h, w * .64, h),
          const Radius.circular(4)), p..shader = brandGradient.createShader(Rect.fromLTWH(0, 0, s.width, s.height)));
    }
  }

  @override
  bool shouldRepaint(_Bars o) => true;
}

class _Buttons extends StatelessWidget {
  final Map<String, dynamic> b;
  final void Function(String id) press;
  const _Buttons(this.b, this.press);
  @override
  Widget build(BuildContext context) => Wrap(spacing: 8, runSpacing: 8, children: [
        for (final it in ((b['items'] as List?) ?? const []).whereType<Map>())
          OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: textC, side: const BorderSide(color: Color(0x66B57CFF)),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14))),
            onPressed: () => press('${it['id']}'),
            child: Text('${it['label'] ?? ''}'),
          ),
      ]);
}

/// A timer: its ring and seconds counted down here between the hub's answers; Pause, +1 min, Stop.
class _Timer extends StatefulWidget {
  final Map<String, dynamic> b;
  final double skew;
  final void Function(String action, [int seconds]) act;
  const _Timer(this.b, {super.key, required this.skew, required this.act});
  @override
  State<_Timer> createState() => _TimerState();
}

class _TimerState extends State<_Timer> with SingleTickerProviderStateMixin {
  late final AnimationController _t = AnimationController(vsync: this, duration: const Duration(seconds: 1))..repeat();
  DateTime _got = DateTime.now();
  double _left = 0;

  @override
  void initState() {
    super.initState();
    _take();
  }

  @override
  void didUpdateWidget(_Timer old) {
    super.didUpdateWidget(old);
    if (old.b['left'] != widget.b['left'] || old.b['running'] != widget.b['running']) _take();
  }

  void _take() {
    _got = DateTime.now();
    _left = numOf(widget.b['left']);
  }

  @override
  void dispose() {
    _t.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final b = widget.b;
    final running = b['running'] == true, done = b['done'] == true;
    final total = max(1.0, numOf(b['seconds']));
    return AnimatedBuilder(
      animation: _t,
      builder: (context, _) {
        final left = running ? max(0.0, _left - DateTime.now().difference(_got).inMilliseconds / 1000) : _left;
        final s = left.ceil();
        final txt = done ? tx('Done') : '${s ~/ 60}:${(s % 60).toString().padLeft(2, '0')}';
        return Column(children: [
          SizedBox(
            width: 150,
            height: 150,
            child: CustomPaint(
              painter: _Ring(done ? 1 : left / total, done ? const Color(0xFF34D399) : const Color(0xFFC79BFF)),
              child: Center(child: Text(txt, style: TextStyle(color: done ? const Color(0xFF34D399) : textC,
                  fontSize: done ? 24 : 38, fontWeight: FontWeight.w200,
                  fontFeatures: const [FontFeature.tabularFigures()]))),
            ),
          ),
          if (b['label'] != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text('${b['label']}', style: _label)),
          const SizedBox(height: 10),
          Wrap(spacing: 8, children: [
            if (!done) Mini('+1 min', onTap: () => widget.act('add', 60)),
            if (!done) Mini(running ? 'Pause' : 'Resume', onTap: () => widget.act(running ? 'pause' : 'resume')),
            Mini('Stop', onTap: () => widget.act('stop')),
          ]),
        ]);
      },
    );
  }
}

class _Ring extends CustomPainter {
  final double f;
  final Color c;
  _Ring(this.f, this.c);
  @override
  void paint(Canvas canvas, Size s) {
    final r = Rect.fromCircle(center: s.center(Offset.zero), radius: s.width / 2 - 5);
    final p = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 6
      ..strokeCap = StrokeCap.round
      ..color = const Color(0x24B57CFF);
    canvas.drawArc(r, 0, 2 * pi, false, p);
    canvas.drawArc(r, -pi / 2, 2 * pi * f.clamp(0, 1), false, p..color = c);
  }

  @override
  bool shouldRepaint(_Ring o) => o.f != f || o.c != c;
}

/// A picture: inline (a drawn card's SVG, a small photo) or asked from the hub by the panel's key.
class _Picture extends StatefulWidget {
  final Map<String, dynamic> b;
  final String panelKey;
  final Device device;
  const _Picture(this.b, {required this.panelKey, required this.device});
  @override
  State<_Picture> createState() => _PictureState();
}

class _PictureState extends State<_Picture> {
  static final _cache = <String, (String, Uint8List)>{};
  (String, Uint8List)? _img;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(_Picture old) {
    super.didUpdateWidget(old);
    if (old.b['src'] != widget.b['src']) _load();
  }

  Future<void> _load() async {
    final src = '${widget.b['src'] ?? ''}';
    final m = RegExp(r'^data:(image/[\w+.-]+);base64,').firstMatch(src);
    if (m != null) {
      setState(() => _img = (m.group(1)!, base64Decode(src.substring(m.end))));
      return;
    }
    if (widget.b['by_key'] != true) return;
    final hit = _cache[widget.panelKey];
    if (hit != null) setState(() => _img = hit);
    try {
      final r = await widget.device.request('panel_image', {'key': widget.panelKey});
      if (r is Map && r['b64'] is String && mounted) {
        final got = ('${r['mime']}', base64Decode(r['b64'] as String));
        _cache[widget.panelKey] = got;
        setState(() => _img = got);
      }
    } catch (_) {/* the last one stays */}
  }

  @override
  Widget build(BuildContext context) {
    final img = _img;
    if (img == null) return const SizedBox(height: 120, child: Center(child: CircularProgressIndicator(color: accent)));
    final art = widget.b['art'] == true;
    final child = img.$1 == 'image/svg+xml'
        ? SvgPicture.memory(img.$2, fit: BoxFit.contain)
        : Image.memory(img.$2, fit: BoxFit.contain, gaplessPlayback: true);
    return ClipRRect(borderRadius: BorderRadius.circular(art ? 14 : 16), child: child);
  }
}

String _n(double v) => v == v.roundToDouble() ? v.toInt().toString() : v.toStringAsFixed(1);
