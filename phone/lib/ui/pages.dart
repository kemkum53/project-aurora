// The pages behind the home screen: the conversation, what runs and waits (Jobs), the devices (Devices). Opened from
// the home screen's top bar; the live state comes from the hub (live.dart, scope "manage").

import 'dart:async';

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../live.dart';
import '../main.dart' show app;
import 'hud.dart';

export 'jobs.dart' show JobsPage;

class Turn {
  final bool mine;
  final String text;
  final DateTime? at;
  final String src;
  final bool pending, announce;
  final bool system;            // a note from Aurora itself ("Background task finished"), not the user's words
  Turn(this.mine, this.text, this.at, this.src, {this.pending = false, this.announce = false, this.system = false});
}

class TurnView extends StatelessWidget {
  final Turn t;
  const TurnView(this.t, {super.key});
  @override
  Widget build(BuildContext context) {
    final w = MediaQuery.of(context).size.width * .8;
    if (t.system) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(24, 14, 24, 2),
        child: Row(children: [
          const Expanded(child: Divider(color: line)),
          const SizedBox(width: 10),
          const Icon(Icons.check_circle_rounded, size: 15, color: accent),
          const SizedBox(width: 6),
          Flexible(child: Text(t.text, overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: accent, fontSize: 13, fontWeight: FontWeight.w600))),
          const SizedBox(width: 6),
          Text(hm(t.at), style: const TextStyle(color: dim, fontSize: 11.5)),
          const SizedBox(width: 10),
          const Expanded(child: Divider(color: line)),
        ]),
      );
    }
    if (t.mine) {
      return Align(
        alignment: Alignment.centerRight,
        child: Container(
          constraints: BoxConstraints(maxWidth: w),
          margin: const EdgeInsets.fromLTRB(40, 5, 14, 5),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(color: violet.withValues(alpha: .35),
              borderRadius: const BorderRadius.only(topLeft: Radius.circular(18), topRight: Radius.circular(18),
                  bottomLeft: Radius.circular(18), bottomRight: Radius.circular(4))),
          child: Text(t.text, style: const TextStyle(color: textC, fontSize: 15, height: 1.35)),
        ),
      );
    }
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(maxWidth: w),
        margin: const EdgeInsets.fromLTRB(14, 5, 40, 5),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          t.pending
              ? const Padding(padding: EdgeInsets.symmetric(vertical: 6), child: Dots())
              : Text(t.text, style: TextStyle(color: t.announce ? amber : textC, fontSize: 15, height: 1.4)),
          if (!t.pending)
            Padding(
              padding: const EdgeInsets.only(top: 3),
              child: Text('${hm(t.at)} · ${t.announce ? tx('announcement') : t.src.toLowerCase()}',
                  style: const TextStyle(color: dim, fontSize: 11.5)),
            ),
        ]),
      ),
    );
  }
}

/// The conversation: the hub's shared history (every device) and, newer than it, what this phone said and heard
/// that the history does not hold yet, plus Aurora's own announcements.
List<Turn> conversation() {
  final live = app.live;
  final out = <Turn>[];
  double newest = 0;
  if (live.has) {
    for (final t in live.history) {
      final at = numOf(t['at']);
      newest = at > newest ? at : newest;
      final d = when(at);
      final src = live.nameOf(t['sat'] as String?);
      final user = (t['user'] ?? '') as String;
      final note = taskNote(user);
      out.add(note != null ? Turn(false, note, d, src, system: true) : Turn(true, user, d, src));
      out.add(Turn(false, clean((t['assistant'] ?? '') as String), d, src));
    }
  }
  // what the hub's history already holds is not shown twice (the phone's own copy of the question and answer)
  final told = {for (final t in out) t.text.trim()};
  final newestLocal = newest - live.skew;
  for (final m in app.messages) {
    final at = m.at.millisecondsSinceEpoch / 1000;
    final dup = !m.pending && !m.announce && told.contains(clean(m.text).trim());
    if (!live.has || m.pending || m.announce || (!dup && at > newestLocal - 300)) {
      out.add(Turn(m.mine, m.text, m.at, m.announce ? 'announcement' : 'this phone', pending: m.pending, announce: m.announce));
    }
  }
  out.sort((a, b) => (a.at ?? DateTime(0)).compareTo(b.at ?? DateTime(0)));
  return out;
}

class ConversationPage extends StatefulWidget {
  const ConversationPage({super.key});
  @override
  State<ConversationPage> createState() => _ConversationPageState();
}

class _ConversationPageState extends State<ConversationPage> {
  final _scroll = ScrollController();
  int _shown = -1;              // turns at the last scroll to the end

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: Listenable.merge([app, app.live]),
        builder: (context, _) {
          final turns = conversation();
          // To the end on opening and when a turn comes, but only if the user is reading the end: the live state is
          // polled every few seconds and pulled them down while they scrolled up
          if (turns.length != _shown) {
            final first = _shown < 0;
            _shown = turns.length;
            WidgetsBinding.instance.addPostFrameCallback((_) {
              if (!_scroll.hasClients) return;
              final p = _scroll.position;
              if (first || p.maxScrollExtent - p.pixels < 400) _scroll.jumpTo(p.maxScrollExtent);
            });
          }
          return turns.isEmpty
              ? const Empty('NO CONVERSATION YET')
              : ListView.builder(
                  controller: _scroll,
                  padding: const EdgeInsets.fromLTRB(0, 10, 0, 40),
                  itemCount: turns.length,
                  itemBuilder: (_, i) => TurnView(turns[i]));
        },
      );
}

class Dots extends StatefulWidget {
  const Dots();
  @override
  State<Dots> createState() => DotsState();
}

class DotsState extends State<Dots> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 900))..repeat();
  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: _c,
        builder: (_, _) => Row(mainAxisSize: MainAxisSize.min, children: [
          for (var i = 0; i < 3; i++)
            Container(
              margin: const EdgeInsets.only(right: 5),
              width: 6,
              height: 6,
              decoration: BoxDecoration(shape: BoxShape.circle,
                  color: amber.withValues(alpha: ((_c.value * 3 - i) % 3) < 1 ? 1 : .3)),
            ),
        ]),
      );
}

/// The reply, typed out like the HUD's caption.
class Typewriter extends StatefulWidget {
  final String text;
  final TextStyle style;
  final int? maxLines;          // null: the whole answer (the home screen scrolls)
  final TextAlign align;
  const Typewriter(this.text, {super.key, required this.style, this.maxLines, this.align = TextAlign.center});
  @override
  State<Typewriter> createState() => _TypewriterState();
}

class _TypewriterState extends State<Typewriter> {
  int shown = 0;
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _run();
  }

  @override
  void didUpdateWidget(Typewriter old) {
    super.didUpdateWidget(old);
    if (old.text != widget.text) {
      shown = 0;
      _run();
    }
  }

  void _run() {
    _t?.cancel();
    _t = Timer.periodic(const Duration(milliseconds: 25), (t) {
      if (shown >= widget.text.length) return t.cancel();
      setState(() => shown = (shown + 2).clamp(0, widget.text.length));
    });
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Text(widget.text.substring(0, shown.clamp(0, widget.text.length)),
      textAlign: widget.align, maxLines: widget.maxLines,
      overflow: widget.maxLines == null ? null : TextOverflow.ellipsis, style: widget.style);
}

class Pill extends StatelessWidget {
  final String text;
  final Color color;
  const Pill(this.text, this.color);
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
        decoration: BoxDecoration(color: color.withValues(alpha: .08), border: Border.all(color: color.withValues(alpha: .5))),
        child: Text(tx(text), style: monoStyle(9.5, color: color, spacing: 1.8)),
      );
}

// JOBS -----------------------------------------------------------------------------------------------------------

const waitLabel = {'question': 'QUESTION', 'secret': 'SECRET', 'approval': 'APPROVAL'};
const stateLabel = {'running': 'RUNNING', 'done': 'DONE', 'stopped': 'STOPPED', 'timeout': 'TIMED OUT', 'error': 'ERROR'};
const kindLabel = {'do': 'DO', 'project': 'PROJECT', 'research': 'RESEARCH', 'script': 'FAST TASK'};

String shortGoal(Object? g) {
  final w = (g ?? '').toString().replaceAll(RegExp(r'\s+'), ' ').trim().split(' ');
  return w.take(7).join(' ') + (w.length > 7 ? '…' : '');
}

String mins(double now, Object? started) {
  final m = ((now - numOf(started)) / 60).round().clamp(0, 100000);
  return m < 60 ? '$m min' : '${m ~/ 60} h ${m % 60} min';
}

/// The hub's replies may carry markdown and «secret:…» marks: plain text for the phone.
String clean(String s) {
  // a finished task as the hub keeps it: "[pc task result] <summary cut at 400 characters>" then the whole report:
  // the report when there is one (the summary alone was cut mid-word)
  final task = RegExp(r'^\[pc task result\]\s*([^\n]*)\n?([\s\S]*)$').firstMatch(s);
  if (task != null) {
    final summary = task.group(1)!.trim(), report = task.group(2)!.trim();
    s = report.length > summary.length ? report : summary;
  }
  return _clean(s);
}

/// "(Background task finished: Logo edge cleanup — do: …)" is the hub's note that a task ended, filed as the user's
/// turn: its label and "finished", for a quiet line. null for the user's own words.
String? taskNote(String user) {
  final m = RegExp(r'^\(Background task finished:?\s*([\s\S]*?)\)?$').firstMatch(user.trim());
  if (m == null) return null;
  var label = m.group(1)!.split(' — ').first.split(' - do:').first.trim();
  if (label.length > 50) label = '${label.substring(0, 47)}…';
  return tx(label.isEmpty ? 'Background task finished' : '$label finished');
}

String _clean(String s) => s
    .replaceFirst(RegExp(r'^\[tools used:[^\]]*\]\s*'), '')
    .replaceAll(RegExp(r'[*_`#>]+'), '')
    .replaceAll(RegExp(r'\s+\n'), '\n')
    .trim();

// DEVICES --------------------------------------------------------------------------------------------------------

class DevicesPage extends StatelessWidget {
  const DevicesPage({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(listenable: app.live, builder: (context, _) => _build(context));

  Widget _build(BuildContext context) {
    final live = app.live;
    final devs = live.devices;
    final withMic = devs.where((d) => d['mic'] != null && d['online'] == true).toList();
    final anyOn = withMic.any((d) => d['mic'] == true);
    return ListView(padding: const EdgeInsets.only(top: 4, bottom: 12), children: [
      Frame(
        title: 'DEVICES',
        note: '${devs.where((d) => d['online'] == true).length}/${devs.length}',
        action: withMic.isEmpty
            ? null
            : Mini(anyOn ? 'MUTE' : 'LISTEN', color: anyOn ? dim : red, onTap: () {
                for (final d in withMic) {
                  live.setMic(d['id'] as String, !anyOn);
                }
              }),
        child: devs.isEmpty ? const Empty('NONE') : Column(children: [for (final d in devs) _DeviceRow(d)]),
      ),
      Frame(
        title: 'SYSTEM',
        child: Column(children: [
          _Stat('SPEECH RECOGNITION', (live.s['stt'] ?? '-').toString()),
          _Stat('WAKE WORD', (live.s['wake_word'] ?? '-').toString()),
          _Stat('LATENCY', live.has ? '${live.latencyMs} ms' : '-'),
          _Stat('TOOLS, LAST 1 MIN', '${live.activity.where((a) => live.now - numOf(a['at']) < 60).length}'),
          _Stat('LOCATION', (live.s['presence'] ?? '-').toString()),
          const SizedBox(height: 6),
        ]),
      ),
    ]);
  }
}

class _DeviceRow extends StatelessWidget {
  final Map<String, dynamic> d;
  const _DeviceRow(this.d);
  @override
  Widget build(BuildContext context) {
    final live = app.live;
    final id = (d['id'] ?? '').toString();
    final online = d['online'] == true, hasMic = d['mic'] != null, listening = d['mic'] == true;
    final ph = live.phaseOf(id);
    var sub = !online ? 'not connected' : d['desk'] == true ? 'at the desk' : d['idle_s'] != null
        ? 'idle ${(numOf(d['idle_s']) / 60).round()} min' : 'connected';
    if (online && hasMic && !listening) sub = 'listening off';
    if ((d['place'] ?? '').toString().isNotEmpty) sub = '${d['place']} · $sub';
    final chip = !online ? 'OFF' : (hasMic && !listening && ph == 'idle') ? 'MUTED' : (phaseLabel[ph] ?? ph);
    final active = ph != 'idle';
    return Opacity(
      opacity: online ? 1 : .45,
      child: Container(
        padding: const EdgeInsets.fromLTRB(14, 11, 10, 11),
        decoration: BoxDecoration(border: Border(bottom: BorderSide(color: cyan.withValues(alpha: .07)))),
        child: Row(children: [
          Container(
            width: 36,
            height: 36,
            decoration: BoxDecoration(shape: BoxShape.circle, border: Border.all(color: cyan.withValues(alpha: active ? .9 : .3)),
                boxShadow: active ? [BoxShadow(color: cyan.withValues(alpha: .5), blurRadius: 12)] : null),
            child: Icon(deviceIcon(d['kind'] as String?), size: 18, color: cyan),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text((d['name'] ?? id).toString(), style: const TextStyle(fontSize: 14.5, color: Colors.white)),
              const SizedBox(height: 2),
              Text(tx(sub.toUpperCase()), maxLines: 1, overflow: TextOverflow.ellipsis, style: monoStyle(9, spacing: 1.6, weight: FontWeight.w400)),
            ]),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 4),
            decoration: BoxDecoration(
                color: (ph == 'speaking' || ph == 'listening') ? cyan.withValues(alpha: .15) : null,
                border: Border.all(color: phaseColor(ph).withValues(alpha: .4))),
            child: Text(tx(chip), style: monoStyle(9, color: ph == 'thinking' ? amber : cyan, spacing: 1.8)),
          ),
          const SizedBox(width: 8),
          if (hasMic)
            InkWell(
              customBorder: const CircleBorder(),
              onTap: online ? () => live.setMic(id, !listening) : null,
              child: Container(
                width: 32,
                height: 32,
                decoration: BoxDecoration(shape: BoxShape.circle,
                    border: Border.all(color: (listening ? cyan : red).withValues(alpha: .5))),
                child: Icon(listening ? Icons.mic_none : Icons.mic_off, size: 16, color: listening ? cyan : red),
              ),
            )
          else
            const SizedBox(width: 32),
        ]),
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  final String k, v;
  const _Stat(this.k, this.v);
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(14, 8, 14, 0),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(k, style: monoStyle(10, spacing: 1.8)),
          const SizedBox(width: 12),
          Expanded(child: Text(v, textAlign: TextAlign.right, style: const TextStyle(color: textC, fontSize: 12.5))),
        ]),
      );
}
