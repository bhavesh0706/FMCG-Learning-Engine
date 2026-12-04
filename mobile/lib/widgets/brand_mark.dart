import 'dart:math' as math;

import 'package:flutter/material.dart';

/*
  The ShelfVoice logo, drawn in code so it can be animated (branding/source/shelfvoice-mark.svg
  is the same drawing): a navy tile, a white speech bubble with a sound wave (the consumer's
  voice) and an amber shelf (the product).

    ShelfVoiceMark(size: 120)                          the still logo
    ShelfVoiceMark(size: 120, bubble: .., shelf: .., bars: ..)   one frame of an animation
*/

const kBrandNavy = Color(0xFF001D39);
const kBrandBlue = Color(0xFF0A4174);
const kBrandBlueLight = Color(0xFF0E4C86);
const kBrandAmber = Color(0xFFF5A623);

/// The five bars of the sound wave: x position, and full height (in the 1024 drawing).
const _barX = [340.0, 418.0, 496.0, 574.0, 652.0];
const _barH = [104.0, 184.0, 268.0, 184.0, 104.0];

class ShelfVoiceMark extends StatelessWidget {
  const ShelfVoiceMark({
    super.key,
    this.size = 96,
    this.tile = true,
    this.bubble = 1,
    this.shelf = 1,
    this.bars = const [1, 1, 1, 1, 1],
    this.shadow = true,
  });

  final double size;

  /// Draw the navy tile behind the bubble.
  final bool tile;

  /// 0..1: the bubble grows out of its tail.
  final double bubble;

  /// 0..1: the shelf draws from left to right.
  final double shelf;

  /// Height of each bar, as a share of its full height (the wave).
  final List<double> bars;

  final bool shadow;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: tile && shadow
          ? BoxDecoration(
              borderRadius: BorderRadius.circular(size * 0.226),
              boxShadow: [BoxShadow(color: kBrandNavy.withValues(alpha: 0.35), blurRadius: size * 0.3, offset: Offset(0, size * 0.08))],
            )
          : null,
      child: CustomPaint(
        size: Size.square(size),
        painter: _MarkPainter(tile: tile, bubble: bubble, shelf: shelf, bars: bars),
      ),
    );
  }
}

class _MarkPainter extends CustomPainter {
  _MarkPainter({required this.tile, required this.bubble, required this.shelf, required this.bars});

  final bool tile;
  final double bubble;
  final double shelf;
  final List<double> bars;

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / 1024;
    canvas.save();
    canvas.scale(k);
    if (tile) {
      final r = RRect.fromRectAndRadius(const Rect.fromLTWH(0, 0, 1024, 1024), const Radius.circular(232));
      canvas.drawRRect(
        r,
        Paint()
          ..shader = const LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [kBrandBlueLight, kBrandNavy])
              .createShader(const Rect.fromLTWH(0, 0, 1024, 1024)),
      );
    }
    canvas.translate(0, -24);

    // The speech bubble, growing out of its tail
    final b = bubble.clamp(0.0, 1.2);
    if (b > 0) {
      canvas.save();
      const anchor = Offset(370, 790);
      canvas.translate(anchor.dx, anchor.dy);
      canvas.scale(b);
      canvas.translate(-anchor.dx, -anchor.dy);
      final path = Path()
        ..addRRect(RRect.fromRectAndRadius(const Rect.fromLTRB(204, 224, 820, 680), const Radius.circular(112)))
        ..moveTo(370, 660)
        ..lineTo(486, 660)
        ..lineTo(370, 790)
        ..close();
      canvas.drawPath(path, Paint()..color = Colors.white);

      // The sound wave
      for (var i = 0; i < 5; i++) {
        final h = math.max(52.0, _barH[i] * bars[i].clamp(0.0, 1.3));
        final rect = RRect.fromRectAndRadius(
          Rect.fromCenter(center: Offset(_barX[i] + 26, 452), width: 52, height: h),
          const Radius.circular(26),
        );
        canvas.drawRRect(rect, Paint()..color = i == 2 ? kBrandAmber : kBrandBlue);
      }
      canvas.restore();
    }

    // The shelf, drawn left to right
    final s = shelf.clamp(0.0, 1.0);
    if (s > 0) {
      canvas.drawRRect(
        RRect.fromRectAndRadius(Rect.fromLTWH(204, 812, math.max(52, 616 * s), 52), const Radius.circular(26)),
        Paint()..color = kBrandAmber,
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_MarkPainter old) =>
      old.bubble != bubble || old.shelf != shelf || old.tile != tile || !_same(old.bars, bars);

  static bool _same(List<double> a, List<double> b) {
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }
}

/// A live-voice sound wave at time [t] (seconds): each bar moves on its own phase.
List<double> voiceWave(double t, {double strength = 1}) => [
      for (var i = 0; i < 5; i++)
        1 - strength * (0.62 * (0.5 + 0.5 * math.sin(t * 2 * math.pi * 1.7 + i * 1.25))),
    ];
