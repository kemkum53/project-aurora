// Jobs: what waits for the user, the work that runs and ended, the schedules. One line each; a tap opens the work's
// details (every step, the whole result, Stop) or a schedule's editor (name, what to do, when, on/off, delete).

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../live.dart';
import '../main.dart' show app;
import 'hud.dart';
import 'pages.dart' show clean, mins, shortGoal, stateLabel, kindLabel;
import 'waits.dart';

class JobsPage extends StatelessWidget {
  const JobsPage({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(listenable: app.live, builder: (context, _) {
        final live = app.live;
        final waits = allWaits();
        final run = live.agents.where((a) => a['state'] == 'running').toList();
        final done = live.agents.where((a) => a['state'] != 'running').toList();
        return ListView(padding: const EdgeInsets.only(top: 6, bottom: 30), children: [
          for (final w in waits) WaitCard(w, key: ValueKey('${w['kind']}${w['requestId'] ?? w['text']}')),
          _Group('Running', run.isEmpty
              ? [const _None('Nothing running now')]
              : [for (final a in run) _TaskRow(a)]),
          if (done.isNotEmpty) _Group('Finished', [for (final a in done) _TaskRow(a)]),
          _Group('Scheduled', live.schedules.isEmpty
              ? [const _None('None')]
              : [for (final s in live.schedules) _ScheduleRow(s)]),
        ]);
      });
}

String _title(String t) => tx(t.isEmpty ? t : t[0] + t.substring(1).toLowerCase());

class _Group extends StatelessWidget {
  final String title;
  final List<Widget> children;
  const _Group(this.title, this.children);
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(padding: const EdgeInsets.fromLTRB(6, 4, 6, 8),
              child: Text(tx(title), style: const TextStyle(color: accent, fontSize: 13.5, fontWeight: FontWeight.w700))),
          Container(
            decoration: BoxDecoration(color: glassFill, borderRadius: BorderRadius.circular(20), border: Border.all(color: glassEdge), boxShadow: glassShadow),
            clipBehavior: Clip.antiAlias,
            child: Column(children: children),
          ),
        ]),
      );
}

class _None extends StatelessWidget {
  final String text;
  const _None(this.text);
  @override
  Widget build(BuildContext context) =>
      ListTile(title: Text(tx(text), style: const TextStyle(color: dim)));
}

// a work: one line, a tap for everything ---------------------------------------------------------------------------

class _TaskRow extends StatelessWidget {
  final Map<String, dynamic> a;
  const _TaskRow(this.a);
  @override
  Widget build(BuildContext context) {
    final st = (a['state'] ?? '').toString();
    final runs = st == 'running', bad = st == 'error' || st == 'timeout';
    final ev = ((a['events'] as List?) ?? const []).whereType<Map>().lastOrNull;
    return ListTile(
      leading: Icon(runs ? Icons.autorenew_rounded : bad ? Icons.error_outline_rounded : Icons.check_circle_outline_rounded,
          color: runs ? accent : bad ? red : dim),
      title: Text((a['label'] ?? shortGoal(a['goal'])).toString(), maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: runs && ev != null
          ? Text('${ev['label']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: accent))
          : null,
      trailing: Text(runs ? mins(app.live.now, a['started']) : _title(stateLabel[st] ?? ''),
          style: const TextStyle(color: dim, fontSize: 12.5)),
      onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => TaskPage(a['task'].toString()))),
    );
  }
}

class TaskPage extends StatefulWidget {
  final String id;
  const TaskPage(this.id, {super.key});
  @override
  State<TaskPage> createState() => _TaskPageState();
}

class _TaskPageState extends State<TaskPage> {
  bool confirm = false;

  @override
  Widget build(BuildContext context) => ListenableBuilder(listenable: app.live, builder: (context, _) {
        final live = app.live;
        final a = live.agents.where((x) => x['task'].toString() == widget.id).firstOrNull;
        return Scaffold(
          appBar: AppBar(title: Text(a == null ? tx('Job') : (a['label'] ?? shortGoal(a['goal'])).toString()),
              backgroundColor: bg, surfaceTintColor: Colors.transparent),
          body: HudBackground(child: a == null ? Center(child: Text(tx('This job is no longer in the list'), style: TextStyle(color: dim)))
              : _body(a)),
        );
      });

  Widget _body(Map<String, dynamic> a) {
    final live = app.live;
    final st = (a['state'] ?? '').toString();
    final runs = st == 'running';
    final evs = ((a['events'] as List?) ?? const []).whereType<Map>().toList();
    final result = clean((a['summary'] ?? '').toString());
    final facts = [
      _title(stateLabel[st] ?? st),
      if (runs) mins(live.now, a['started']),
      _title(kindLabel[a['kind']] ?? (a['kind'] ?? '').toString()),
      live.nameOf(a['pc'] as String?),
    ].where((x) => x.isNotEmpty).join(' · ');
    return ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 30), children: [
      Text(facts, style: TextStyle(color: runs ? accent : dim, fontWeight: FontWeight.w600)),
      const SizedBox(height: 14),
      _Box('Goal', SelectableText((a['goal'] ?? '').toString(), style: const TextStyle(color: textC, height: 1.45))),
      if (result.isNotEmpty) _Box('Result', SelectableText(result, style: const TextStyle(color: textC, height: 1.45))),
      if (evs.isNotEmpty)
        _Box('Steps', Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          for (final e in evs.reversed.take(60))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                SizedBox(width: 44, child: Text(hm(when(e['at'])), style: const TextStyle(color: dim, fontSize: 12.5))),
                Expanded(child: Text(
                    '${e['label']}${(e['detail'] ?? '').toString().isNotEmpty ? ' · ${e['detail']}' : ''}',
                    style: const TextStyle(color: textC, fontSize: 13.5, height: 1.35))),
              ]),
            ),
        ])),
      if (runs)
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: FilledButton.icon(
            style: FilledButton.styleFrom(backgroundColor: confirm ? red : red.withValues(alpha: .18),
                foregroundColor: confirm ? Colors.white : red, padding: const EdgeInsets.symmetric(vertical: 14)),
            icon: const Icon(Icons.stop_circle_outlined),
            label: Text(tx(confirm ? 'Sure? Stop' : 'Stop')),
            onPressed: () async {
              if (!confirm) {
                setState(() => confirm = true);
                Future.delayed(const Duration(seconds: 3), () => mounted ? setState(() => confirm = false) : null);
                return;
              }
              await live.stopTask(widget.id);
              if (mounted) setState(() => confirm = false);
            },
          ),
        ),
    ]);
  }
}

class _Box extends StatelessWidget {
  final String title;
  final Widget child;
  const _Box(this.title, this.child);
  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: surface, borderRadius: BorderRadius.circular(18), border: Border.all(color: line)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tx(title), style: const TextStyle(color: accent, fontSize: 13, fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          child,
        ]),
      );
}

// a schedule: one line with its switch, a tap to edit ----------------------------------------------------------------

const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

String whenText(Map w) {
  if (w['on'] != null) return tx(w['on'] == 'leave' ? 'When I leave home' : 'When I get home');
  if (w['morning'] != null) return tx('Every morning after ${w['morning']}');
  if (w['daily'] != null) {
    final d = (w['days'] as List?)?.whereType<int>().toList();
    return '${d != null && d.length < 7 ? d.map((i) => _days[i]).join(' ') : tx('Every day')} ${w['daily']}';
  }
  if (w['every_min'] != null) return tx('Every ${w['every_min']} min · ${w['from']}–${w['to']}');
  if (w['at'] != null) {
    final t = when(w['at']);
    return tx(t == null ? 'Once' : 'Once · ${t.day}.${t.month} ${hm(t)}');
  }
  return '';
}

class _ScheduleRow extends StatelessWidget {
  final Map<String, dynamic> s;
  const _ScheduleRow(this.s);
  @override
  Widget build(BuildContext context) {
    final on = s['enabled'] != false;
    return ListTile(
      title: Text((s['title'] ?? '').toString(), style: TextStyle(color: on ? textC : dim)),
      subtitle: Text(whenText((s['when'] as Map?) ?? const {}), style: const TextStyle(color: dim)),
      trailing: Switch(value: on, onChanged: (v) => _save(context, s['id'].toString(), {'enabled': v})),
      onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ScheduleEditPage(s))),
    );
  }
}

Future<bool> _save(BuildContext context, String id, Map<String, dynamic> fields) async {
  try {
    final r = await app.device.request('schedule_update', {'id': id, 'fields': fields});
    await app.live.poll();
    return r is Map && r['ok'] == true;
  } catch (e) {
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tx('Could not save: $e'))));
    }
    return false;
  }
}

class ScheduleEditPage extends StatefulWidget {
  final Map<String, dynamic> s;
  const ScheduleEditPage(this.s, {super.key});
  @override
  State<ScheduleEditPage> createState() => _ScheduleEditPageState();
}

class _ScheduleEditPageState extends State<ScheduleEditPage> {
  late final _title = TextEditingController(text: (widget.s['title'] ?? '').toString());
  late final _do = TextEditingController(text: (widget.s['do'] ?? '').toString());
  late Map<String, dynamic> w = Map<String, dynamic>.from((widget.s['when'] as Map?) ?? const {});
  late bool on = widget.s['enabled'] != false;
  bool busy = false;

  String get kind => w['on'] != null ? 'on_${w['on']}' : w['morning'] != null ? 'morning' : w['daily'] != null ? 'daily'
      : w['every_min'] != null ? 'every' : w['at'] != null ? 'at' : 'daily';

  TimeOfDay _time(String? hhmm) {
    final p = (hhmm ?? '08:00').split(':');
    return TimeOfDay(hour: int.tryParse(p[0]) ?? 8, minute: int.tryParse(p.length > 1 ? p[1] : '0') ?? 0);
  }

  String _fmt(TimeOfDay t) => '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

  InputDecoration _field(String label) => InputDecoration(
      labelText: tx(label), filled: true, fillColor: surface,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide.none));

  @override
  Widget build(BuildContext context) {
    final timeKey = kind == 'morning' ? 'morning' : 'daily';
    return Scaffold(
      appBar: AppBar(title: Text(tx('Scheduled job')), backgroundColor: bg, surfaceTintColor: Colors.transparent, actions: [
        IconButton(icon: const Icon(Icons.delete_outline_rounded, color: red), onPressed: busy ? null : _delete),
      ]),
      body: HudBackground(
        child: ListView(padding: const EdgeInsets.fromLTRB(20, 10, 20, 30), children: [
          TextField(controller: _title, decoration: _field('Name')),
          const SizedBox(height: 12),
          TextField(controller: _do, minLines: 3, maxLines: 8, decoration: _field('What to do')),
          const SizedBox(height: 16),
          if (kind == 'at')
            Text(whenText(w), style: const TextStyle(color: dim))
          else ...[
            DropdownButtonFormField<String>(
              initialValue: kind,
              decoration: _field('When'),
              dropdownColor: surface,
              items: [
                DropdownMenuItem(value: 'daily', child: Text(tx('Every day, at a time'))),
                DropdownMenuItem(value: 'morning', child: Text(tx('Every morning, when it first sees me'))),
                DropdownMenuItem(value: 'on_leave', child: Text(tx('When I leave home'))),
                DropdownMenuItem(value: 'on_arrive', child: Text(tx('When I get home'))),
                DropdownMenuItem(value: 'every', child: Text(tx('At intervals'))),
              ],
              onChanged: (k) => setState(() {
                final t = w['daily'] ?? w['morning'] ?? '08:00';
                w = switch (k) {
                  'morning' => {'morning': t},
                  'on_leave' => {'on': 'leave'},
                  'on_arrive' => {'on': 'arrive'},
                  'every' => {'every_min': 60, 'from': '09:00', 'to': '23:00'},
                  _ => {'daily': t, 'days': [0, 1, 2, 3, 4, 5, 6]},
                };
              }),
            ),
            if (kind == 'daily' || kind == 'morning')
              ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                title: Text(tx('Time')),
                trailing: Text(w[timeKey]?.toString() ?? '08:00',
                    style: const TextStyle(color: accent, fontSize: 18, fontWeight: FontWeight.w600)),
                onTap: () async {
                  final t = await showTimePicker(context: context, initialTime: _time(w[timeKey]?.toString()));
                  if (t != null) setState(() => w[timeKey] = _fmt(t));
                },
              ),
            if (kind == 'daily')
              Wrap(spacing: 6, children: [
                for (var i = 0; i < 7; i++)
                  FilterChip(
                    label: Text(_days[i]),
                    selected: ((w['days'] as List?) ?? const [0, 1, 2, 3, 4, 5, 6]).contains(i),
                    onSelected: (v) => setState(() {
                      final d = List<int>.from((w['days'] as List?) ?? const [0, 1, 2, 3, 4, 5, 6]);
                      v ? d.add(i) : d.remove(i);
                      d.sort();
                      w['days'] = d;
                    }),
                  ),
              ]),
            if (kind == 'every')
              ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                title: Text(tx('Interval')),
                trailing: DropdownButton<int>(
                  value: (w['every_min'] as num?)?.toInt() ?? 60,
                  dropdownColor: surface,
                  items: [for (final m in const [15, 30, 60, 120, 240]) DropdownMenuItem(value: m, child: Text('$m min'))],
                  onChanged: (m) => setState(() => w['every_min'] = m),
                ),
              ),
          ],
          const SizedBox(height: 6),
          SwitchListTile(contentPadding: const EdgeInsets.symmetric(horizontal: 4), title: Text(tx('On')),
              value: on, onChanged: (v) => setState(() => on = v)),
          const SizedBox(height: 18),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: violet, padding: const EdgeInsets.symmetric(vertical: 15)),
            onPressed: busy ? null : _store,
            child: Text(tx('Save'), style: TextStyle(fontSize: 16, color: Colors.white)),
          ),
        ]),
      ),
    );
  }

  Future<void> _store() async {
    setState(() => busy = true);
    final fields = <String, dynamic>{'title': _title.text.trim(), 'do': _do.text.trim(), 'enabled': on,
      if (kind != 'at') 'when': w};
    final ok = await _save(context, widget.s['id'].toString(), fields);
    if (!mounted) return;
    setState(() => busy = false);
    if (ok) Navigator.pop(context);
  }

  Future<void> _delete() async {
    final yes = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(title: Text(tx('Delete it?')), actions: [
              TextButton(onPressed: () => Navigator.pop(c, false), child: Text(tx('Cancel'))),
              TextButton(onPressed: () => Navigator.pop(c, true), child: Text(tx('Delete'), style: TextStyle(color: red))),
            ]));
    if (yes != true) return;
    try {
      await app.device.request('schedule_remove', {'id': widget.s['id'].toString()});
      await app.live.poll();
      if (mounted) Navigator.pop(context);
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tx('Could not delete: $e'))));
    }
  }
}
