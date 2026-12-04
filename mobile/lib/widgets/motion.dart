import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/*
  The app's motion, kept small and consistent (no bounces, nothing over ~0.5 s):

    Appear     a card fades in and rises 12 px the first time it shows; [delay] staggers a list
    CountUp    a number counts up to its value the first time it shows, then eases between values
    Pressable  a tappable card dips to 97% while pressed, with a light haptic on tap

  Every effect is off when the phone's "reduce motion" setting is on.
*/

bool reduceMotion(BuildContext context) => MediaQuery.maybeOf(context)?.disableAnimations ?? false;

class Appear extends StatefulWidget {
  const Appear({super.key, required this.child, this.delay = Duration.zero});

  final Widget child;
  final Duration delay;

  /// A delay for the [index]-th item of a list: 60 ms apart, capped so long lists don't drag.
  static Duration stagger(int index) => Duration(milliseconds: 60 * index.clamp(0, 6));

  @override
  State<Appear> createState() => _AppearState();
}

class _AppearState extends State<Appear> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 380));
  late final Animation<double> _t = CurvedAnimation(parent: _c, curve: Curves.easeOutCubic);
  bool _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    if (reduceMotion(context)) {
      _c.value = 1;
    } else {
      Future.delayed(widget.delay, () {
        if (mounted) _c.forward();
      });
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _t,
      child: widget.child,
      builder: (context, child) => Opacity(
        opacity: _t.value,
        child: Transform.translate(offset: Offset(0, 12 * (1 - _t.value)), child: child),
      ),
    );
  }
}

/// A number that counts up; text that isn't a whole number (e.g. "4.3 / 5", "—") shows as it is.
class CountUp extends StatelessWidget {
  const CountUp(this.value, {super.key, this.style});

  final String value;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final digits = value.replaceAll(',', '');
    final n = int.tryParse(digits);
    if (n == null || n < 0 || reduceMotion(context)) return Text(value, style: style);
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: n.toDouble()),
      duration: Duration(milliseconds: n == 0 ? 1 : 700),
      curve: Curves.easeOutCubic,
      builder: (_, v, _) {
        final shown = v.round();
        return Text(value.contains(',') ? _commas(shown) : '$shown', style: style);
      },
    );
  }

  static String _commas(int n) {
    final s = '$n';
    final out = StringBuffer();
    for (var i = 0; i < s.length; i++) {
      if (i > 0 && (s.length - i) % 3 == 0) out.write(',');
      out.write(s[i]);
    }
    return out.toString();
  }
}

/// Wraps a tappable card: it dips slightly while pressed. The card keeps its own tap handling;
/// [haptic] adds a light tap feel for the main actions.
class Pressable extends StatefulWidget {
  const Pressable({super.key, required this.child, this.haptic = false});

  final Widget child;
  final bool haptic;

  @override
  State<Pressable> createState() => _PressableState();
}

class _PressableState extends State<Pressable> {
  bool _down = false;

  void _set(bool v) {
    if (_down != v && mounted) setState(() => _down = v);
  }

  @override
  Widget build(BuildContext context) {
    if (reduceMotion(context)) return widget.child;
    return Listener(
      onPointerDown: (_) {
        _set(true);
        if (widget.haptic) HapticFeedback.lightImpact();
      },
      onPointerUp: (_) => _set(false),
      onPointerCancel: (_) => _set(false),
      child: AnimatedScale(
        scale: _down ? 0.97 : 1,
        duration: Duration(milliseconds: _down ? 90 : 160),
        curve: Curves.easeOut,
        child: widget.child,
      ),
    );
  }
}
