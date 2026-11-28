// Aurora's look on the phone, from its logo (logo/logo-source.png): a deep purple night, the logo's lilac and violet,
// the lavender of its banner for text, the blue of its highlight while listening. Plain, rounded, quiet: the user
// wanted the phone simpler than the HUD (2026-11-20).

import 'dart:math';

import 'package:flutter/material.dart';

import '../i18n.dart';

// the palette (names kept from the HUD theme the pages were written with)
const accent = Color(0xFFB57CFF);       // the logo's lilac: the main colour
const violet = Color(0xFF7B30C0);       // the logo's body
const deep = Color(0xFF4A1878);         // the banner's word mark
const sky = Color(0xFF8FB4FF);          // the logo's blue highlight: listening
const amber = Color(0xFFFFB86B);        // waits for the user, thinking
const red = Color(0xFFFF6B8A);
const bg = Color(0xFF0D0716);
const surface = Color(0xFF170E26);
const line = Color(0xFF2E1D4A);
const textC = Color(0xFFEEE4FF);        // the banner's lavender
const dim = Color(0xFF9A88B8);
const panel = surface;
// the HUD's glass: a translucent night over the sky, a soft lilac edge, a deep shadow
const glassFill = Color(0xD9170E26);
const glassEdge = Color(0x29D7B8FF);
const glassShadow = [BoxShadow(color: Color(0x55000000), blurRadius: 30, offset: Offset(0, 12))];
const cyan = accent;                    // old name, the pages still use it

const brandGradient = LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight,
    colors: [Color(0xFFC890FF), Color(0xFF8E44D8), Color(0xFF5A1E96)]);

/// Small labels: the HUD's spaced capitals, softened.
TextStyle monoStyle(double size, {Color color = dim, double spacing = 2.5, FontWeight weight = FontWeight.w600}) =>
    TextStyle(fontSize: size + 1, letterSpacing: spacing * 0.35, color: color, fontWeight: weight);

List<Shadow> glow(Color c, [double r = 10]) => [Shadow(color: c.withValues(alpha: .45), blurRadius: r)];

ThemeData hudTheme() => ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: bg,
      colorScheme: const ColorScheme.dark(primary: accent, secondary: violet, surface: surface, error: red,
          onPrimary: Color(0xFF1B0B33)),
      useMaterial3: true,
      textTheme: const TextTheme(bodyMedium: TextStyle(color: textC, fontSize: 15)),
      switchTheme: SwitchThemeData(
        thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Colors.white : dim),
        trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? violet : line),
        trackOutlineColor: WidgetStateProperty.all(Colors.transparent),
      ),
      bottomSheetTheme: const BottomSheetThemeData(backgroundColor: surface, showDragHandle: true,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28)))),
      dividerColor: line,
    );

/// A rounded card with a soft edge (kept as CutCorners for the pages that used the HUD's cut corners).
class CutCorners extends RoundedRectangleBorder {
  const CutCorners({double cut = 14, Color color = line})
      : super(borderRadius: const BorderRadius.all(Radius.circular(22)), side: const BorderSide(color: line));
}

/// A section: a quiet title, an optional note and action, then its content.
class Frame extends StatelessWidget {
  final String title;
  final String? note;
  final Widget? action;
  final Widget child;
  final EdgeInsetsGeometry margin;
  final bool fill;
  const Frame({super.key, required this.title, this.note, this.action, required this.child,
      this.margin = const EdgeInsets.fromLTRB(16, 0, 16, 14), this.fill = false});

  @override
  Widget build(BuildContext context) => Container(
        margin: margin,
        decoration: BoxDecoration(color: glassFill, borderRadius: BorderRadius.circular(22), border: Border.all(color: glassEdge), boxShadow: glassShadow),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: fill ? MainAxisSize.max : MainAxisSize.min,
            children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 14, 12, 6),
            child: Row(children: [
              Text(_title(title), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: dim,
                  letterSpacing: .4)),
              if (note != null) ...[
                const SizedBox(width: 8),
                Flexible(child: Text(note!.toLowerCase(), overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 12.5, color: accent))),
              ],
              const Spacer(),
              ?action,
            ]),
          ),
          child,
        ]),
      );

  /// "SCHEDULED" -> "Scheduled": lower case, first letter kept.
  static String _title(String t) =>
      tx(t.isEmpty ? t : t[0] + t.substring(1).toLowerCase());
}

/// A small outlined button.
class Mini extends StatelessWidget {
  final String label;
  final VoidCallback? onTap;
  final Color color;
  const Mini(this.label, {super.key, this.onTap, this.color = dim});

  @override
  Widget build(BuildContext context) => InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(20),
              border: Border.all(color: (color == dim ? accent : color).withValues(alpha: .45))),
          child: Text(Frame._title(label), style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600,
              color: color == dim ? accent : color)),
        ),
      );
}

class Empty extends StatelessWidget {
  final String text;
  const Empty(this.text, {super.key});
  @override
  Widget build(BuildContext context) => Padding(padding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
      child: Text(Frame._title(text), style: const TextStyle(color: dim, fontSize: 14)));
}

const phaseLabel = {'idle': 'IDLE', 'listening': 'LISTENING', 'thinking': 'THINKING', 'speaking': 'SPEAKING'};
const phaseSay = {'idle': '', 'listening': 'Listening…', 'thinking': 'Thinking…', 'speaking': 'Speaking'};

Color phaseColor(String p) => switch (p) { 'thinking' => amber, 'listening' => sky, _ => accent };

// the logo, alive -------------------------------------------------------------------------------------------------

/// Aurora's face: its logo in a soft halo that breathes when idle, opens up (blue) while listening, turns warm and
/// faster while thinking and beats while speaking.
class Reactor extends StatefulWidget {
  final String phase;
  final double level;          // 0..1, the microphone while listening
  final double size;
  const Reactor({super.key, required this.phase, this.level = 0, this.size = 170});
  @override
  State<Reactor> createState() => _ReactorState();
}

class _ReactorState extends State<Reactor> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(seconds: 60))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => RepaintBoundary(
        child: AnimatedBuilder(
          animation: _c,
          builder: (_, child) {
            final t = _c.value * 60;
            final p = widget.phase;
            final beat = switch (p) {
              'speaking' => .5 + .5 * sin(t * 9) * sin(t * 3.7),
              'listening' => widget.level.clamp(0, 1).toDouble() * .8 + .2 * (.5 + .5 * sin(t * 4)),
              'thinking' => .5 + .5 * sin(t * 5),
              _ => .5 + .5 * sin(t * 1.2),
            };
            return CustomPaint(
              painter: _Halo(t, phaseColor(p), beat, p),
              child: Center(
                child: Transform.rotate(
                  angle: p == 'thinking' ? t * 1.2 : 0,
                  child: Transform.scale(
                    scale: 1 + (p == 'idle' ? .015 : .04) * beat,
                    child: child,
                  ),
                ),
              ),
            );
          },
          child: Image.asset('assets/logo.png', width: widget.size, height: widget.size, filterQuality: FilterQuality.medium),
        ),
      );
}

class _Halo extends CustomPainter {
  final double t, beat;
  final Color col;
  final String phase;
  _Halo(this.t, this.col, this.beat, this.phase);

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = min(size.width, size.height) / 2;
    canvas.drawCircle(c, r * (.62 + .08 * beat), Paint()
      ..shader = RadialGradient(colors: [col.withValues(alpha: .38 + .2 * beat), col.withValues(alpha: 0)])
          .createShader(Rect.fromCircle(center: c, radius: r)));
    if (phase != 'idle') {
      // a thin ring that turns: something is going on
      final ring = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.2
        ..strokeCap = StrokeCap.round
        ..shader = SweepGradient(colors: [col.withValues(alpha: 0), col, col.withValues(alpha: 0)],
            transform: GradientRotation(t * (phase == 'thinking' ? 3 : 1.5)))
            .createShader(Rect.fromCircle(center: c, radius: r * .5));
      canvas.drawCircle(c, r * (.5 + .03 * beat), ring);
    }
  }

  @override
  bool shouldRepaint(_Halo old) => true;
}

/// The background: the HUD's sky (web/apps/hud/src/sky): the night of the logo with stars, a violet glow rising
/// from below and a blue one to the side. animated: the glows drift slowly (the home screen); the pages keep it still.
class HudBackground extends StatefulWidget {
  final Widget child;
  final bool animated;
  final String phase;
  const HudBackground({super.key, required this.child, this.animated = false, this.phase = 'idle'});
  @override
  State<HudBackground> createState() => _HudBackgroundState();
}

class _HudBackgroundState extends State<HudBackground> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 40));

  @override
  void initState() {
    super.initState();
    if (widget.animated) _c.repeat();
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Stack(fit: StackFit.expand, children: [
        RepaintBoundary(
          child: AnimatedBuilder(
            animation: _c,
            builder: (_, _) => CustomPaint(painter: _Sky(_c.value, widget.phase)),
          ),
        ),
        widget.child,
      ]);
}

class _Sky extends CustomPainter {
  final double t;
  final String phase;
  _Sky(this.t, this.phase);
  static final _stars = () {
    final r = Random(7);
    return [for (var i = 0; i < 90; i++) (r.nextDouble(), r.nextDouble(), .5 + r.nextDouble() * 1.1, .15 + r.nextDouble() * .5)];
  }();

  @override
  void paint(Canvas canvas, Size s) {
    final full = Offset.zero & s;
    canvas.drawRect(full, Paint()..color = bg);
    final a = t * 2 * pi;
    final warm = switch (phase) { 'listening' => sky, 'thinking' => amber, _ => const Color(0xFF7C3AED) };
    void blob(Offset c, double r, Color col, double alpha) => canvas.drawCircle(c, r, Paint()
      ..shader = RadialGradient(colors: [col.withValues(alpha: alpha), col.withValues(alpha: 0)])
          .createShader(Rect.fromCircle(center: c, radius: r)));
    blob(Offset(s.width * (.3 + .08 * sin(a)), s.height * (1.02 + .02 * cos(a))), s.width * 1.0, warm,
        phase == 'idle' ? .42 : .5);
    blob(Offset(s.width * (.95 + .06 * cos(a * 2)), s.height * (.78 + .04 * sin(a))), s.width * .7, const Color(0xFF6078FF), .22);
    blob(Offset(s.width * (.1 + .05 * sin(a * 3)), s.height * .12), s.width * .55, const Color(0xFF4A1878), .35);
    final star = Paint()..color = const Color(0xFFE9DDFF);
    for (final (x, y, r, o) in _stars) {
      canvas.drawCircle(Offset(x * s.width, y * s.height * .85), r,
          star..color = const Color(0xFFE9DDFF).withValues(alpha: o * (.75 + .25 * sin(a * 6 + x * 40))));
    }
  }

  @override
  bool shouldRepaint(_Sky o) => o.t != t || o.phase != phase;
}

IconData deviceIcon(String? kind) => switch (kind) {
      'camera' => Icons.videocam_outlined,
      'pc' => Icons.desktop_windows_outlined,
      'phone' => Icons.smartphone,
      'satellite' => Icons.speaker_outlined,
      _ => Icons.sensors,
    };

String hm(DateTime? d) =>
    d == null ? '' : '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
