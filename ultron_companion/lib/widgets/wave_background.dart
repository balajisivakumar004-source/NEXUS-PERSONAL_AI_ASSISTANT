import 'dart:math' as math;
import 'package:flutter/material.dart';

class WaveBackgroundWrapper extends StatefulWidget {
  final Widget child;
  final int activeIndex;

  const WaveBackgroundWrapper({
    Key? key,
    required this.child,
    required this.activeIndex,
  }) : super(key: key);

  @override
  State<WaveBackgroundWrapper> createState() => _WaveBackgroundWrapperState();
}

class _WaveBackgroundWrapperState extends State<WaveBackgroundWrapper>
    with SingleTickerProviderStateMixin {
  late AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 10),
    )..repeat();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _controller,
      builder: (context, child) {
        return Container(
          color: const Color(0xFF090A10), // Obsidian Dark Background
          child: Stack(
            children: [
              // Animated Flowing Top Cosmic Ambient Waves
              Positioned(
                top: 0,
                left: 0,
                right: 0,
                height: MediaQuery.of(context).size.height * 0.45,
                child: CustomPaint(
                  painter: _CosmicWavePainter(
                    animationValue: _controller.value,
                    pageOffset: widget.activeIndex * 0.3,
                  ),
                ),
              ),
              // Screen Content
              widget.child,
            ],
          ),
        );
      },
    );
  }
}

class _CosmicWavePainter extends CustomPainter {
  final double animationValue;
  final double pageOffset;

  _CosmicWavePainter({
    required this.animationValue,
    required this.pageOffset,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final double w = size.width;
    final double h = size.height;

    // Outer Purple/Blue Ambient Glow Blob
    final glowPaint = Paint()
      ..shader = RadialGradient(
        colors: [
          const Color(0xFF5B21B6).withOpacity(0.35),
          const Color(0xFF1E1B4B).withOpacity(0.20),
          Colors.transparent,
        ],
        radius: 0.85,
      ).createShader(Rect.fromLTWH(0, 0, w, h));

    canvas.drawRect(Rect.fromLTWH(0, 0, w, h), glowPaint);

    // Wave 1: Deep Cyan/Purple Wave Line
    final wavePaint1 = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.8
      ..shader = LinearGradient(
        colors: [
          const Color(0xFF8B5CF6).withOpacity(0.6),
          const Color(0xFF06B6D4).withOpacity(0.8),
          const Color(0xFF3B82F6).withOpacity(0.4),
        ],
      ).createShader(Rect.fromLTWH(0, 0, w, h));

    final path1 = Path();
    final double shift1 = (animationValue * 2 * math.pi) + pageOffset;
    path1.moveTo(0, h * 0.35);

    for (double x = 0; x <= w; x += 10) {
      final y = math.sin((x / w * 2.5 * math.pi) + shift1) * 28 + (h * 0.32);
      path1.lineTo(x, y);
    }
    canvas.drawPath(path1, wavePaint1);

    // Wave 2: Subtle Upper Violet Wave Line
    final wavePaint2 = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.2
      ..shader = LinearGradient(
        colors: [
          const Color(0xFFEC4899).withOpacity(0.4),
          const Color(0xFF8B5CF6).withOpacity(0.7),
          const Color(0xFF10B981).withOpacity(0.5),
        ],
      ).createShader(Rect.fromLTWH(0, 0, w, h));

    final path2 = Path();
    final double shift2 = (animationValue * -2.2 * math.pi) + (pageOffset * 0.8);
    path2.moveTo(0, h * 0.25);

    for (double x = 0; x <= w; x += 10) {
      final y = math.cos((x / w * 3.0 * math.pi) + shift2) * 22 + (h * 0.22);
      path2.lineTo(x, y);
    }
    canvas.drawPath(path2, wavePaint2);

    // Wave 3: Flowing Translucent Gradient Fill Wave
    final fillPaint = Paint()
      ..style = PaintingStyle.fill
      ..shader = LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [
          const Color(0xFF4C1D95).withOpacity(0.18),
          const Color(0xFF0284C7).withOpacity(0.08),
          Colors.transparent,
        ],
      ).createShader(Rect.fromLTWH(0, 0, w, h));

    final pathFill = Path();
    pathFill.moveTo(0, 0);
    pathFill.lineTo(0, h * 0.28);
    for (double x = 0; x <= w; x += 15) {
      final y = math.sin((x / w * 2.0 * math.pi) + shift1 * 0.5) * 18 + (h * 0.28);
      pathFill.lineTo(x, y);
    }
    pathFill.lineTo(w, 0);
    pathFill.close();
    canvas.drawPath(pathFill, fillPaint);
  }

  @override
  bool shouldRepaint(covariant _CosmicWavePainter oldDelegate) {
    return oldDelegate.animationValue != animationValue ||
        oldDelegate.pageOffset != pageOffset;
  }
}
