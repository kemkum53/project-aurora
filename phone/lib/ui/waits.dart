// What Aurora waits for from the user, answered from the phone:
// - a yes/no question of Aurora's own (an action waiting for "yes"): Yes / No
// - a PC plugin's question (one with a "reply" tool): its choices as buttons, or a short typed answer
// - anything else a plugin waits for (a permission, a secret): only shown, it is answered in its app ("app").

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../main.dart' show app;
import 'hud.dart';

/// Aurora's own question waiting for "yes" (hub: confirm), as a wait.
Map<String, dynamic>? confirmWait() {
  final say = app.live.s['confirm'];
  return say is String && say.isNotEmpty ? {'kind': 'confirm', 'text': say} : null;
}

/// Every wait, Aurora's own question first.
List<Map<String, dynamic>> allWaits() => [?confirmWait(), ...app.live.waits];

class WaitCard extends StatefulWidget {
  final Map<String, dynamic> w;
  const WaitCard(this.w, {super.key});
  @override
  State<WaitCard> createState() => _WaitCardState();
}

class _WaitCardState extends State<WaitCard> {
  final _answer = TextEditingController();
  bool busy = false;
  String? note;

  /// "The X chat asks: Which colour? Options: Purple, Blue." -> (the question, [Purple, Blue])
  (String, List<String>) _parse(String text) {
    final m = RegExp(r'^(.*?)\s*Options:\s*(.+?)\.?$').firstMatch(text);
    if (m == null) return (text, const []);
    return (m.group(1)!, m.group(2)!.split(',').map((s) => s.trim()).where((s) => s.isNotEmpty).toList());
  }

  Future<void> _reply(String answer) async {
    if (answer.trim().isEmpty) return;
    setState(() => busy = true);
    final w = widget.w;
    try {
      if (w['kind'] == 'confirm') {
        await app.send(answer);                       // the hub takes "yes" / "no" as the answer
      } else {
        await app.device.request('wait_answer', {'id': w['id'], 'answer': answer.trim(), if (w['pc'] != null) 'pc': w['pc']});
        await app.live.poll();
      }
      note = 'Sent';
    } catch (e) {
      note = 'Failed: $e';
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final w = widget.w;
    final kind = (w['kind'] ?? '').toString();
    final (question, options) = _parse((w['text'] ?? '').toString());
    final answerable = kind == 'confirm' || (w['reply'] != null && w['id'] != null);
    return Container(
      margin: const EdgeInsets.fromLTRB(16, 6, 16, 0),
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      decoration: BoxDecoration(color: amber.withValues(alpha: .1), borderRadius: BorderRadius.circular(18),
          border: Border.all(color: amber.withValues(alpha: .5))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(kind == 'confirm' ? Icons.help_outline_rounded : Icons.front_hand_rounded, color: amber, size: 22),
          const SizedBox(width: 10),
          Expanded(child: Text(question, style: const TextStyle(color: Color(0xFFFFE3C4), fontSize: 14.5, height: 1.35))),
        ]),
        if (!answerable)
          Padding(padding: const EdgeInsets.only(top: 6, left: 32),
              child: Text((w['app'] ?? 'PC').toString(), style: const TextStyle(color: dim, fontSize: 12.5)))
        else if (note != null)
          Padding(padding: const EdgeInsets.only(top: 8, left: 32),
              child: Text(note!, style: const TextStyle(color: dim, fontSize: 13)))
        else ...[
          const SizedBox(height: 10),
          if (kind == 'confirm')
            Row(children: [
              Expanded(child: _Btn('Yes', busy ? null : () => _reply('yes'), filled: true)),
              const SizedBox(width: 10),
              Expanded(child: _Btn('No', busy ? null : () => _reply('no'))),
            ])
          else ...[
            if (options.isNotEmpty)
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final o in options) _Btn(o, busy ? null : () => _reply(o), filled: true),
              ]),
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: TextField(
                controller: _answer,
                enabled: !busy,
                textInputAction: TextInputAction.send,
                onSubmitted: _reply,
                style: const TextStyle(color: textC),
                decoration: InputDecoration(
                  hintText: tx('Write an answer'), isDense: true, filled: true, fillColor: bg.withValues(alpha: .5),
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
                  suffixIcon: IconButton(icon: const Icon(Icons.send_rounded, color: amber),
                      onPressed: busy ? null : () => _reply(_answer.text)),
                ),
              ),
            ),
          ],
        ],
      ]),
    );
  }
}

class _Btn extends StatelessWidget {
  final String label;
  final VoidCallback? onTap;
  final bool filled;
  const _Btn(this.label, this.onTap, {this.filled = false});
  @override
  Widget build(BuildContext context) => filled
      ? FilledButton(onPressed: onTap, style: FilledButton.styleFrom(backgroundColor: amber, foregroundColor: bg),
          child: Text(tx(label)))
      : OutlinedButton(onPressed: onTap, style: OutlinedButton.styleFrom(foregroundColor: amber,
          side: BorderSide(color: amber.withValues(alpha: .6))), child: Text(tx(label)));
}
