import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:permission_handler/permission_handler.dart';

import '../main.dart';
import '../services/permissions.dart';
import '../services/session.dart';
import '../services/survey_queue.dart';
import 'admin_screens.dart';
import 'change_password_screen.dart';
import 'org_screens.dart';
import '../services/name_input.dart';
import '../widgets/brand_mark.dart';

/*
  First launch:  Splash -> Welcome slides (once) -> Log in -> Permissions -> Home
  (Accounts are created by the admin on the web Team page.)
  Later:         Splash -> Home  (or the step still missing)
*/

const appName = 'ShelfVoice';
const appTagline = 'Customer feedback, captured in the field';

/// Where to go after the splash (or after signing in).
Widget nextScreen() {
  // The welcome slides show once after installing; later, straight to Log in.
  if (!Session.signedIn) return AppProfile.introSeen ? const AuthScreen(signup: false) : const WelcomeScreen();
  // The server refuses everything until a required new password is chosen.
  if (Session.mustChangePassword) return const ChangePasswordScreen();
  // The organization doesn't record surveys: no microphone/camera step.
  if (Session.isClient) return const OrgShell();
  // Admins get the admin dashboard (Home, History, Catalog, Team); they don't take
  // surveys, so no Survey tab and no microphone/camera step. When iAppsControl decides the pages,
  // the pages given to the person choose the app (Permissions.adminApp).
  if (Session.isAdmin || Session.isExecutive) {
    if (Permissions.adminApp(isAdmin: Session.isAdmin)) return const AdminShell();
    if (!AppProfile.permissionsDone) return const PermissionsScreen();
    return const HomeShell();
  }
  // Unknown role: never open a dashboard by guessing (Session refuses such sign-ins).
  return const WelcomeScreen();
}

Route<void> _fadeTo(Widget page) => PageRouteBuilder(
      transitionDuration: const Duration(milliseconds: 450),
      pageBuilder: (_, __, ___) => page,
      transitionsBuilder: (_, a, __, child) => FadeTransition(opacity: a, child: child),
    );

void goReplacingAll(BuildContext context, Widget page) {
  Navigator.of(context).pushAndRemoveUntil(_fadeTo(page), (_) => false);
}

/* ================================================================
   Logo
   ================================================================ */

class AppLogo extends StatelessWidget {
  const AppLogo({super.key, this.size = 88});

  final double size;

  /// The application logo (assets/logo.png): the same mark as the launcher icon and the web.
  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(size * 0.22),
        boxShadow: [
          BoxShadow(color: AppColors.navy900.withValues(alpha: 0.30), blurRadius: size * 0.35, offset: Offset(0, size * 0.10)),
        ],
      ),
      child: Image.asset('assets/logo.png', width: size, height: size, semanticLabel: 'ShelfVoice'),
    );
  }
}

/* ================================================================
   1. Splash: the animated ShelfVoice logo (about 1.6 s; a tap skips it)
      tile springs in -> bubble pops out of its tail -> the sound wave moves
      like a live voice -> the shelf draws left to right -> name and tagline.
      With "reduce motion" on, the still logo shows briefly instead.
   ================================================================ */

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});

  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen> with SingleTickerProviderStateMixin {
  static const _total = Duration(milliseconds: 1600);
  late final AnimationController _c = AnimationController(vsync: this, duration: _total);
  bool _left = false;

  double _part(double from, double to, [Curve curve = Curves.easeOut]) =>
      curve.transform(((_c.value - from) / (to - from)).clamp(0.0, 1.0));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_c.isAnimating || _c.value > 0) return;
    if (MediaQuery.of(context).disableAnimations) {
      _c.value = 1;
      Future.delayed(const Duration(milliseconds: 500), _leave);
    } else {
      _c.forward().whenComplete(() => Future.delayed(const Duration(milliseconds: 120), _leave));
    }
  }

  void _leave() {
    if (_left || !mounted) return;
    _left = true;
    Navigator.of(context).pushReplacement(_fadeTo(nextScreen()));
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: kBrandNavy,
        body: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: _leave, // tap to skip
          child: AnimatedBuilder(
            animation: _c,
            builder: (context, _) {
              final t = _c.value * _total.inMilliseconds / 1000; // seconds
              final tileIn = _part(0, 0.32, Curves.easeOutBack);
              final bubble = _part(0.14, 0.42, Curves.easeOutBack);
              // live voice while it plays, settling to the logo at the end
              final settle = _part(0.78, 0.98, Curves.easeInOut);
              final bars = voiceWave(t, strength: (1 - settle) * _part(0.3, 0.45));
              final shelf = _part(0.4, 0.7, Curves.easeInOutCubic);
              final name = _part(0.52, 0.8);
              final tag = _part(0.68, 0.95);
              final glow = _part(0.1, 0.6);
              return Container(
                decoration: const BoxDecoration(
                  gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [kBrandNavy, Color(0xFF062B52)]),
                ),
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    // a soft amber glow behind the logo
                    Positioned.fill(
                      child: Opacity(
                        opacity: 0.55 * glow,
                        child: const DecoratedBox(
                          decoration: BoxDecoration(
                            gradient: RadialGradient(
                              center: Alignment(0, -0.18),
                              radius: 0.6,
                              colors: [Color(0x40F5A623), Color(0x000A4174)],
                            ),
                          ),
                        ),
                      ),
                    ),
                    Center(child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Opacity(
                          opacity: tileIn.clamp(0.0, 1.0),
                          child: Transform.scale(
                            scale: 0.55 + 0.45 * tileIn,
                            child: ShelfVoiceMark(size: 132, bubble: bubble, shelf: shelf, bars: bars),
                          ),
                        ),
                        const SizedBox(height: 28),
                        Opacity(
                          opacity: name,
                          child: Transform.translate(
                            offset: Offset(0, 18 * (1 - name)),
                            child: const Text.rich(
                              TextSpan(children: [
                                TextSpan(text: 'Shelf', style: TextStyle(color: Colors.white)),
                                TextSpan(text: 'Voice', style: TextStyle(color: kBrandAmber)),
                              ]),
                              style: TextStyle(fontFamily: kDisplayFont, fontSize: 34, fontWeight: FontWeight.w800, letterSpacing: -0.5),
                            ),
                          ),
                        ),
                        const SizedBox(height: 8),
                        Opacity(
                          opacity: tag,
                          child: Transform.translate(
                            offset: Offset(0, 10 * (1 - tag)),
                            child: const Text(appTagline, style: TextStyle(color: AppColors.mist, fontSize: 15, fontWeight: FontWeight.w500)),
                          ),
                        ),
                      ],
                    )),
                  ],
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}

/* ================================================================
   Shared layout: navy header with logo, curved sheet, footer link
   ================================================================ */

class _SheetScaffold extends StatelessWidget {
  const _SheetScaffold({required this.title, required this.subtitle, required this.child, this.footer, this.onBack});

  final String title;
  final String subtitle;
  final Widget child;
  final Widget? footer;
  final VoidCallback? onBack;

  @override
  Widget build(BuildContext context) {
    final h = MediaQuery.sizeOf(context).height;
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: AppColors.navy900,
        body: SafeArea(
          bottom: false,
          child: Column(
            children: [
              SizedBox(
                height: h * 0.2,
                child: Stack(
                  children: [
                    const Center(child: AppLogo(size: 72)),
                    if (onBack != null)
                      Positioned(
                        left: 4,
                        top: 4,
                        child: IconButton(
                          onPressed: onBack,
                          tooltip: 'Back',
                          icon: const Icon(Icons.arrow_back_rounded, color: Colors.white),
                        ),
                      ),
                  ],
                ),
              ),
              Expanded(
                child: Container(
                  width: double.infinity,
                  decoration: BoxDecoration(
                    color: AppColors.surface,
                    borderRadius: const BorderRadius.only(topLeft: Radius.circular(40), topRight: Radius.circular(40)),
                  ),
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.fromLTRB(24, 30, 24, 24),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(title,
                            textAlign: TextAlign.center,
                            style: TextStyle(fontFamily: kDisplayFont, fontSize: 28, fontWeight: FontWeight.w800, letterSpacing: -0.5, color: AppColors.ink)),
                        const SizedBox(height: 8),
                        Text(subtitle,
                            textAlign: TextAlign.center,
                            style: TextStyle(fontSize: 15, height: 1.45, color: AppColors.muted)),
                        const SizedBox(height: 28),
                        child,
                      ],
                    ),
                  ),
                ),
              ),
              if (footer != null)
                Container(
                  width: double.infinity,
                  color: AppColors.surface,
                  child: SafeArea(top: false, child: Padding(padding: const EdgeInsets.only(bottom: 12), child: footer!)),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/* ================================================================
   2. Welcome: three slides, shown once after installing
      Record -> Analyse -> Improve, each with a small animated picture.
      Later sign-ins go straight to Log in (AppProfile.introSeen).
   ================================================================ */

class _Slide {
  const _Slide(this.title, this.text, this.art);
  final String title;
  final String text;
  final int art; // 0 record, 1 analyse, 2 improve
}

const _slides = [
  _Slide("Record the consumer's voice",
      'Pick the product, ask the questions and record what the consumer says, right where they are. It works offline too.', 0),
  _Slide('AI turns it into insight',
      'Every recording is transcribed and analysed, in any Indian language: ratings, what they liked, what to fix.', 1),
  _Slide('Improve every recipe',
      'Reports show what to keep and what to change, product by product, so every new version gets better.', 2),
];

class WelcomeScreen extends StatefulWidget {
  const WelcomeScreen({super.key});

  @override
  State<WelcomeScreen> createState() => _WelcomeScreenState();
}

class _WelcomeScreenState extends State<WelcomeScreen> with SingleTickerProviderStateMixin {
  final _pages = PageController();
  late final AnimationController _loop = AnimationController(vsync: this, duration: const Duration(milliseconds: 2400))..repeat();
  int _page = 0;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.of(context).disableAnimations) {
      _loop.stop();
      _loop.value = 0.75;
    }
  }

  @override
  void dispose() {
    _loop.dispose();
    _pages.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    AppProfile.introSeen = true;
    await AppProfile.save();
    if (!mounted) return;
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AuthScreen(signup: false)));
  }

  void _next() {
    if (_page == _slides.length - 1) {
      _start();
    } else {
      _pages.nextPage(duration: const Duration(milliseconds: 380), curve: Curves.easeOutCubic);
    }
  }

  @override
  Widget build(BuildContext context) {
    final last = _page == _slides.length - 1;
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: kBrandNavy,
        body: Column(
          children: [
            // the picture, on navy
            Expanded(
              flex: 11,
              child: Container(
                decoration: const BoxDecoration(
                  gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [kBrandNavy, Color(0xFF0A3A69)]),
                ),
                child: SafeArea(
                  bottom: false,
                  child: Stack(
                    children: [
                      PageView.builder(
                        controller: _pages,
                        itemCount: _slides.length,
                        onPageChanged: (i) => setState(() => _page = i),
                        itemBuilder: (_, i) => Center(
                          child: AnimatedBuilder(animation: _loop, builder: (_, _) => _SlideArt(kind: _slides[i].art, t: _loop.value)),
                        ),
                      ),
                      Positioned(
                        left: 20,
                        top: 12,
                        child: Row(children: [
                          const ShelfVoiceMark(size: 30, shadow: false),
                          const SizedBox(width: 9),
                          const Text.rich(TextSpan(children: [
                            TextSpan(text: 'Shelf', style: TextStyle(color: Colors.white)),
                            TextSpan(text: 'Voice', style: TextStyle(color: kBrandAmber)),
                          ]), style: TextStyle(fontFamily: kDisplayFont, fontSize: 18, fontWeight: FontWeight.w800)),
                        ]),
                      ),
                      if (!last)
                        Positioned(
                          right: 8,
                          top: 4,
                          child: TextButton(
                            onPressed: _start,
                            style: TextButton.styleFrom(foregroundColor: Colors.white70),
                            child: const Text('Skip', style: TextStyle(fontWeight: FontWeight.w700)),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
            // the words and buttons, on a white sheet
            Expanded(
              flex: 9,
              child: Container(
                width: double.infinity,
                decoration: BoxDecoration(
                  color: AppColors.surface,
                  borderRadius: const BorderRadius.only(topLeft: Radius.circular(32), topRight: Radius.circular(32)),
                ),
                child: SafeArea(
                  top: false,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(26, 28, 26, 16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        AnimatedSwitcher(
                          duration: const Duration(milliseconds: 280),
                          transitionBuilder: (child, a) => FadeTransition(
                            opacity: a,
                            child: SlideTransition(position: Tween(begin: const Offset(0, 0.12), end: Offset.zero).animate(a), child: child),
                          ),
                          child: Column(
                            key: ValueKey(_page),
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Text(_slides[_page].title,
                                  textAlign: TextAlign.center,
                                  style: TextStyle(fontFamily: kDisplayFont, fontSize: 26, height: 1.15, fontWeight: FontWeight.w800, color: AppColors.ink)),
                              const SizedBox(height: 10),
                              Text(_slides[_page].text,
                                  textAlign: TextAlign.center, style: TextStyle(fontSize: 15, height: 1.5, color: AppColors.muted)),
                            ],
                          ),
                        ),
                        const Spacer(),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            for (var i = 0; i < _slides.length; i++)
                              AnimatedContainer(
                                duration: const Duration(milliseconds: 250),
                                margin: const EdgeInsets.symmetric(horizontal: 4),
                                width: i == _page ? 26 : 8,
                                height: 8,
                                decoration: BoxDecoration(
                                  color: i == _page ? kBrandBlue : AppColors.line,
                                  borderRadius: BorderRadius.circular(4),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 18),
                        FilledButton(
                          onPressed: _next,
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            Text(last ? 'Get started' : 'Next'),
                            const SizedBox(width: 8),
                            const Icon(Icons.arrow_forward_rounded, size: 20),
                          ]),
                        ),
                        const SizedBox(height: 10),
                        Text(
                          'No account yet? Your admin creates it and gives you your login details.',
                          textAlign: TextAlign.center,
                          style: TextStyle(fontSize: 12.5, height: 1.4, color: AppColors.muted),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The small animated picture of a welcome slide; [t] loops 0..1.
class _SlideArt extends StatelessWidget {
  const _SlideArt({required this.kind, required this.t});
  final int kind;
  final double t;

  @override
  Widget build(BuildContext context) {
    switch (kind) {
      case 0:
        return _record();
      case 1:
        return _analyse();
      default:
        return _improve();
    }
  }

  // Record: a microphone with ripples going out, and the live sound wave
  Widget _record() {
    return SizedBox(
      width: 250,
      height: 250,
      child: Stack(
        alignment: Alignment.center,
        children: [
          for (var i = 0; i < 3; i++)
            Builder(builder: (_) {
              final p = (t + i / 3) % 1;
              return Container(
                width: 110 + 140 * p,
                height: 110 + 140 * p,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: kBrandAmber.withValues(alpha: 0.55 * (1 - p)), width: 2),
                ),
              );
            }),
          ShelfVoiceMark(size: 118, bars: voiceWave(t * 2.4)),
        ],
      ),
    );
  }

  // Analyse: the recording becomes a transcript, a rating and a sparkle of AI
  Widget _analyse() {
    final stars = (t * 6).clamp(0.0, 4.4); // fills to 4.4 then holds
    return SizedBox(
      width: 280,
      height: 230,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Positioned(left: 0, top: 18, child: ShelfVoiceMark(size: 92, bars: voiceWave(t * 2.4))),
          Positioned(
            right: 0,
            top: 64,
            child: Container(
              width: 186,
              padding: const EdgeInsets.fromLTRB(14, 14, 14, 14),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(18),
                boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.25), blurRadius: 24, offset: const Offset(0, 12))],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final w in [0.95, 0.8, 0.6])
                    Container(
                      margin: const EdgeInsets.only(bottom: 7),
                      height: 7,
                      width: 158 * w * (0.25 + 0.75 * ((t * 3).clamp(0.0, 1.0))),
                      decoration: BoxDecoration(color: const Color(0xFFDBE4EC), borderRadius: BorderRadius.circular(4)),
                    ),
                  const SizedBox(height: 4),
                  Row(children: [
                    for (var i = 0; i < 5; i++)
                      Icon(
                        stars >= i + 0.75 ? Icons.star_rounded : (stars > i + 0.25 ? Icons.star_half_rounded : Icons.star_outline_rounded),
                        size: 22,
                        color: kBrandAmber,
                      ),
                    const SizedBox(width: 6),
                    Text(stars.toStringAsFixed(1),
                        style: const TextStyle(fontWeight: FontWeight.w800, color: kBrandNavy, fontSize: 15)),
                  ]),
                ],
              ),
            ),
          ),
          Positioned(
            right: 14,
            top: 28,
            child: Transform.scale(
              scale: 0.85 + 0.25 * (0.5 + 0.5 * math.sin(t * 2 * math.pi * 2)),
              child: const Icon(Icons.auto_awesome_rounded, color: kBrandAmber, size: 34),
            ),
          ),
        ],
      ),
    );
  }

  // Improve: a recipe card whose chart rises, then a check mark and the next version
  Widget _improve() {
    final grow = Curves.easeOutCubic.transform((t * 1.6).clamp(0.0, 1.0));
    final done = Curves.easeOutBack.transform(((t - 0.55) * 4).clamp(0.0, 1.0));
    return SizedBox(
      width: 270,
      height: 230,
      child: Stack(
        clipBehavior: Clip.none,
        alignment: Alignment.center,
        children: [
          Container(
            width: 220,
            height: 176,
            padding: const EdgeInsets.fromLTRB(18, 16, 18, 16),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(20),
              boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.25), blurRadius: 24, offset: const Offset(0, 12))],
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(children: [
                  const Text('Recipe', style: TextStyle(fontWeight: FontWeight.w800, color: kBrandNavy, fontSize: 15)),
                  const Spacer(),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(color: const Color(0xFFE4EFF7), borderRadius: BorderRadius.circular(999)),
                    child: Text(done > 0.5 ? 'v2' : 'v1',
                        style: const TextStyle(fontWeight: FontWeight.w800, color: kBrandBlue, fontSize: 12)),
                  ),
                ]),
                const Spacer(),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    for (final (i, h) in [(0, 0.38), (1, 0.52), (2, 0.7), (3, 1.0)])
                      Container(
                        width: 30,
                        height: 96 * h * grow + 6,
                        decoration: BoxDecoration(
                          color: i == 3 ? kBrandAmber : kBrandBlue.withValues(alpha: 0.35 + 0.18 * i),
                          borderRadius: BorderRadius.circular(8),
                        ),
                      ),
                  ],
                ),
              ],
            ),
          ),
          Positioned(
            right: 8,
            top: 6,
            child: Transform.scale(
              scale: done,
              child: Container(
                width: 52,
                height: 52,
                decoration: BoxDecoration(
                  color: const Color(0xFF1E8A5A),
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white, width: 3),
                ),
                child: const Icon(Icons.check_rounded, color: Colors.white, size: 30),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/* ================================================================
   3. Log in / Create account
   ================================================================ */

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key, required this.signup});

  final bool signup;

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

/// Sign-in wording (web: LoginPage.jsx SIGN_IN_COPY). There is no "Signing in as"
/// choice: the account's role on the server decides the screens (nextScreen()).
const _signInTitle = 'Sign in';
const _signInSub = 'Enter your mobile number or email and your password. You go straight to the screens of your account.';
const _signInLabel = 'Number or EMail';
const _signInFoot = 'Accounts are created by your admin or the research team. The website uses the same login.';

class _AuthScreenState extends State<AuthScreen> {
  late bool _signup = widget.signup;
  final _name = TextEditingController();
  final _id = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  bool _hide = true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_name, _id, _password, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _validate() {
    if (_signup && _name.text.trim().length < 2) return 'Enter your full name.';
    final id = _id.text.trim();
    if (id.contains('@')) {
      if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(id)) return 'Enter a valid email address.';
    } else {
      var digits = id.replaceAll(RegExp(r'\D'), '');
      if (digits.length == 12 && digits.startsWith('91')) digits = digits.substring(2);
      if (digits.length != 10) return 'Enter a 10-digit mobile number or an email address.';
    }
    // Empty password: sign-in with the mobile number on a phone that already holds that number's session
    if (_password.text.isEmpty && (_signup || id.contains('@'))) return 'Enter your password.';
    if (_signup) {
      final p = _password.text;
      if (p.length < 8 || !RegExp(r'[A-Za-z]').hasMatch(p) || !RegExp(r'\d').hasMatch(p)) {
        return 'Use at least 8 characters with letters and numbers.';
      }
      if (_confirm.text != p) return "The passwords don't match.";
    }
    return null;
  }

  Future<void> _submit() async {
    FocusScope.of(context).unfocus();
    final problem = _validate();
    if (problem != null) {
      setState(() => _error = problem);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_signup) {
        await Session.signup(_name.text, _id.text, _password.text);
      } else {
        await Session.login(_id.text, _password.text);
      }
      // Remembered for older screens that still read it; it never decides access.
      final signedInRole = Session.user.value?.role;
      if (signedInRole != null && const {'executive', 'admin', 'client'}.contains(signedInRole)) {
        AppProfile.loginRole = signedInRole;
        await AppProfile.save();
      }
      if (!mounted) return;
      // Survey history exists for survey persons and admins (not the organization,
      // and nothing works before a required password change).
      if (!Session.isClient && !Session.mustChangePassword) ServerHistory.refresh();
      goReplacingAll(context, nextScreen());
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _forgot() async {
    // Test servers (simple mode): straight to the 3 boxes for every role, like the web.
    // Live server: Admins and Super Admins reset by email; survey persons ask their admin.
    var simple = false;
    try {
      simple = await Session.passwordResetMode() == 'simple';
    } catch (_) {
      // Server unreachable: show the help below; the reset screen reports the problem itself.
    }
    if (!mounted) return;
    final byEmail = simple ? true : await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Forgot your password?'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Admin or Super Admin', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
          const SizedBox(height: 2),
          const Text('Get a reset code by email.'),
          const SizedBox(height: 14),
          Text('Survey person', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
          const SizedBox(height: 2),
          const Text('Ask your admin to reset it on the Team page, then sign in with the new password.'),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('Close')),
          FilledButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('Reset by email')),
        ],
      ),
    );
    if (byEmail != true || !mounted) return;
    final done = await Navigator.of(context).push<String>(MaterialPageRoute(
      builder: (_) => ResetPasswordScreen(roleName: 'Admin or Super Admin', initialIdentifier: _id.text.trim()),
    ));
    if (done != null && mounted) {
      setState(() {
        _id.text = done;
        _password.clear();
        _error = null;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Password changed. Sign in with your new password.')),
      );
    }
  }

  Widget _field(TextEditingController c, String label,
      {TextInputType? keyboard, bool password = false, List<String>? autofill, TextInputAction action = TextInputAction.next}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: TextField(
        controller: c,
        keyboardType: keyboard,
        obscureText: password && _hide,
        autofillHints: autofill,
        textInputAction: action,
        textCapitalization: c == _name ? TextCapitalization.words : TextCapitalization.none,
        inputFormatters: c == _name ? nameInputFormatters : null,
        onSubmitted: action == TextInputAction.done ? (_) => _submit() : null,
        onChanged: (_) {
          if (_error != null) setState(() => _error = null);
        },
        decoration: InputDecoration(
          labelText: label,
          suffixIcon: password
              ? IconButton(
                  tooltip: _hide ? 'Show password' : 'Hide password',
                  icon: Icon(_hide ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                  onPressed: () => setState(() => _hide = !_hide),
                )
              : null,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return _SheetScaffold(
      title: _signup ? 'Create account' : _signInTitle,
      subtitle: _signup ? 'Your name is added to every survey you do.' : _signInSub,
      onBack: Navigator.of(context).canPop() ? () => Navigator.of(context).maybePop() : null,
      // Accounts are created by the admin (web Team page) or the research team; self sign-up is off.
      footer: Text(
        _signup ? 'No account yet? Ask your admin to add you.' : _signInFoot,
        textAlign: TextAlign.center,
        style: TextStyle(fontSize: 13.5, color: AppColors.muted),
      ),
      child: AutofillGroup(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_signup) _field(_name, 'Full name', keyboard: TextInputType.name, autofill: const [AutofillHints.name]),
            _field(_id, _signup ? 'Number or EMail' : _signInLabel,
                keyboard: TextInputType.emailAddress,
                autofill: const [AutofillHints.telephoneNumber, AutofillHints.email]),
            _field(_password, _signup ? 'Password (8+ letters and numbers)' : 'Password',
                password: true,
                autofill: [_signup ? AutofillHints.newPassword : AutofillHints.password],
                action: _signup ? TextInputAction.next : TextInputAction.done),
            if (_signup) _field(_confirm, 'Confirm password', password: true, action: TextInputAction.done),
            if (!_signup)
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(onPressed: _forgot, child: const Text('Forgot password?')),
              ),
            if (_error != null)
              Container(
                margin: const EdgeInsets.only(top: 4, bottom: 12),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: AppColors.negSoft, borderRadius: BorderRadius.circular(12)),
                child: Text(_error!, style: TextStyle(color: AppColors.neg, fontSize: 14, height: 1.35)),
              ),
            const SizedBox(height: 8),
            FilledButton(
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5, color: AppColors.onBrand))
                  : Text(_signup ? 'Create account' : 'Log in'),
            ),
          ],
        ),
      ),
    );
  }
}

/* ================================================================
   4. Permissions
   ================================================================ */

class _PermissionInfo {
  const _PermissionInfo(this.permission, this.icon, this.title, this.why, {this.required = false});

  final Permission permission;
  final IconData icon;
  final String title;
  final String why;
  final bool required;
}

const _permissions = [
  _PermissionInfo(Permission.microphone, Icons.mic_rounded, 'Microphone', "Record the customer's voice feedback.", required: true),
  _PermissionInfo(Permission.camera, Icons.videocam_rounded, 'Camera', 'Record video feedback showing the product.'),
  _PermissionInfo(Permission.locationWhenInUse, Icons.location_on_rounded, 'Location',
      'Add where each survey was done. Only while the app is open.'),
  _PermissionInfo(Permission.notification, Icons.notifications_rounded, 'Notifications',
      'Tell you when a survey has been uploaded and analyzed.'),
];

class PermissionsScreen extends StatefulWidget {
  const PermissionsScreen({super.key, this.fromSettings = false});

  /// Opened again from Settings: just go back when done.
  final bool fromSettings;

  @override
  State<PermissionsScreen> createState() => _PermissionsScreenState();
}

class _PermissionsScreenState extends State<PermissionsScreen> with WidgetsBindingObserver {
  final Map<Permission, PermissionStatus> _status = {};
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refresh();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  // Back from the phone's Settings app: read the statuses again.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _refresh();
  }

  Future<void> _refresh() async {
    for (final p in _permissions) {
      _status[p.permission] = await p.permission.status;
    }
    if (mounted) setState(() {});
  }

  Future<void> _request(_PermissionInfo p) async {
    final current = _status[p.permission];
    if (current != null && current.isPermanentlyDenied) {
      await openAppSettings();
      return;
    }
    final result = await p.permission.request();
    if (mounted) setState(() => _status[p.permission] = result);
  }

  Future<void> _allowAllAndContinue() async {
    setState(() => _busy = true);
    for (final p in _permissions) {
      final s = _status[p.permission];
      if (s == null || (!s.isGranted && !s.isPermanentlyDenied && !s.isRestricted)) {
        final r = await p.permission.request();
        _status[p.permission] = r;
        if (mounted) setState(() {});
      }
    }
    if (mounted) setState(() => _busy = false);
    await _finish();
  }

  Future<void> _finish() async {
    AppProfile.permissionsDone = true;
    await AppProfile.save();
    if (!mounted) return;
    if (widget.fromSettings) {
      Navigator.of(context).pop();
    } else {
      goReplacingAll(context, const HomeShell());
    }
  }

  @override
  Widget build(BuildContext context) {
    final allGranted = _permissions.every((p) => _status[p.permission]?.isGranted == true);
    return _SheetScaffold(
      title: 'Allow access',
      subtitle: 'These let you record feedback and tag surveys. You can change them any time in Settings.',
      onBack: widget.fromSettings ? () => Navigator.of(context).pop() : null,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final p in _permissions) _PermissionCard(info: p, status: _status[p.permission], onAllow: () => _request(p)),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _busy ? null : (allGranted ? _finish : _allowAllAndContinue),
            child: Text(allGranted ? 'Continue' : (_busy ? 'Asking…' : 'Allow and continue')),
          ),
          if (!allGranted) ...[
            const SizedBox(height: 6),
            TextButton(onPressed: _busy ? null : _finish, child: const Text('Not now')),
          ],
        ],
      ),
    );
  }
}

class _PermissionCard extends StatelessWidget {
  const _PermissionCard({required this.info, required this.status, required this.onAllow});

  final _PermissionInfo info;
  final PermissionStatus? status;
  final VoidCallback onAllow;

  @override
  Widget build(BuildContext context) {
    final granted = status?.isGranted == true || status?.isLimited == true;
    final blocked = status?.isPermanentlyDenied == true;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: granted ? AppColors.posSoft : AppColors.bg,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: granted ? AppColors.pos.withValues(alpha: 0.4) : AppColors.line),
      ),
      child: Row(
        children: [
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(color: granted ? AppColors.pos : AppColors.brandSoft, borderRadius: BorderRadius.circular(12)),
            child: Icon(granted ? Icons.check_rounded : info.icon, color: granted ? Colors.white : AppColors.brand),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Text(info.title, style: TextStyle(fontSize: 15.5, fontWeight: FontWeight.w700, color: AppColors.ink)),
                    if (info.required) ...[
                      const SizedBox(width: 6),
                      Text('needed', style: TextStyle(fontSize: 12, color: AppColors.warn, fontWeight: FontWeight.w700)),
                    ],
                  ],
                ),
                const SizedBox(height: 2),
                Text(info.why, style: TextStyle(fontSize: 13, height: 1.35, color: AppColors.muted)),
              ],
            ),
          ),
          const SizedBox(width: 8),
          if (granted)
            Text('Allowed', style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.pos))
          else
            TextButton(onPressed: onAllow, child: Text(blocked ? 'Settings' : 'Allow')),
        ],
      ),
    );
  }
}


/* ============================================================
   Forgot password (Admin and Super Admin)
   ============================================================
   The server decides the flow (Session.passwordResetMode):
     simple  outside production: mobile number or email + new password + repeat
     email   a 6-digit code is emailed first, then code + new password + repeat
   Pops with the mobile number or email so the login screen can fill it in.
*/

class ResetPasswordScreen extends StatefulWidget {
  const ResetPasswordScreen({super.key, required this.roleName, this.initialIdentifier = ''});

  final String roleName;
  final String initialIdentifier;

  @override
  State<ResetPasswordScreen> createState() => _ResetPasswordScreenState();
}

class _ResetPasswordScreenState extends State<ResetPasswordScreen> {
  String? _mode; // null while asking the server
  int _step = 1;
  late final TextEditingController _id = TextEditingController(text: widget.initialIdentifier);
  final _code = TextEditingController();
  final _next = TextEditingController();
  final _repeat = TextEditingController();
  bool _hide = true;
  bool _busy = false;
  String? _error;
  String? _info;

  bool get _simple => _mode == 'simple';

  @override
  void initState() {
    super.initState();
    _loadMode();
  }

  Future<void> _loadMode() async {
    setState(() => _error = null);
    try {
      final mode = await Session.passwordResetMode();
      if (!mounted) return;
      setState(() {
        _mode = mode;
        _step = mode == 'simple' ? 2 : 1;
        if (mode == 'email' && !_id.text.contains('@')) _id.clear();
      });
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  void dispose() {
    for (final c in [_id, _code, _next, _repeat]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _problem() {
    final id = _id.text.trim();
    if (_simple && id.length < 3) return 'Enter your mobile number or email.';
    if (!_simple && !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(id)) return 'Enter your work email.';
    if (_step == 1) return null;
    if (!_simple && !RegExp(r'^\d{6}$').hasMatch(_code.text.trim())) return 'Enter the 6-digit code from the email.';
    final p = _next.text;
    if (p.length < 8 || !RegExp(r'[A-Za-z]').hasMatch(p) || !RegExp(r'\d').hasMatch(p)) {
      return 'Use at least 8 characters with letters and numbers.';
    }
    if (_repeat.text != p) return "The two new passwords don't match.";
    return null;
  }

  Future<void> _submit() async {
    FocusScope.of(context).unfocus();
    final problem = _problem();
    if (problem != null) {
      setState(() => _error = problem);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_step == 1) {
        final info = await Session.requestPasswordCode(_id.text);
        if (!mounted) return;
        setState(() {
          _info = info;
          _step = 2;
          _busy = false;
        });
        return;
      }
      if (_simple) {
        await Session.resetPasswordSimple(_id.text, _next.text);
      } else {
        await Session.resetPasswordWithCode(_id.text, _code.text, _next.text);
      }
      if (mounted) Navigator.of(context).pop(_id.text.trim());
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = '$e';
        });
      }
    }
  }

  Future<void> _resend() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final info = await Session.requestPasswordCode(_id.text);
      if (mounted) setState(() => _info = info);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _input(TextEditingController c, String label,
      {TextInputType? keyboard, bool secret = false, bool readOnly = false, String? hint, int? maxLength,
      TextInputAction action = TextInputAction.next}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: TextField(
        controller: c,
        keyboardType: keyboard,
        obscureText: secret && _hide,
        readOnly: readOnly,
        maxLength: maxLength,
        textInputAction: action,
        onSubmitted: action == TextInputAction.done ? (_) => _submit() : null,
        decoration: InputDecoration(
          labelText: label,
          hintText: hint,
          counterText: '',
          suffixIcon: secret
              ? IconButton(
                  tooltip: _hide ? 'Show passwords' : 'Hide passwords',
                  icon: Icon(_hide ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                  onPressed: () => setState(() => _hide = !_hide),
                )
              : null,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final subtitle = _mode == null
        ? 'One moment…'
        : _simple
            ? 'Enter your mobile number or email, then your new password twice.'
            : _step == 1
                ? "${widget.roleName} account: we'll email you a 6-digit code to set a new password."
                : 'Enter the code from the email and choose your new password.';
    return _SheetScaffold(
      title: 'Reset your password',
      subtitle: subtitle,
      onBack: () => Navigator.of(context).maybePop(),
      footer: TextButton(onPressed: _busy ? null : () => Navigator.of(context).maybePop(), child: const Text('Back to sign in')),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_mode == null && _error == null)
            const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          if (_mode != null) ...[
            _input(_id, _simple ? 'Number or EMail' : 'Work email',
                keyboard: TextInputType.emailAddress, readOnly: !_simple && _step == 2,
                hint: _simple ? '98765 43210 or name@company.com' : 'name@company.com',
                action: _step == 1 ? TextInputAction.done : TextInputAction.next),
            if (_step == 2) ...[
              if (_info != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: Text(_info!, style: TextStyle(color: AppColors.muted, height: 1.4)),
                ),
              if (!_simple) _input(_code, 'Code from the email', keyboard: TextInputType.number, hint: '6 digits', maxLength: 6),
              _input(_next, 'New password', secret: true, hint: '8+ characters, letters and numbers'),
              _input(_repeat, 'Re-enter new password', secret: true, action: TextInputAction.done),
            ],
          ],
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(_error!, style: TextStyle(color: AppColors.neg)),
            ),
          if (_mode == null && _error != null)
            OutlinedButton(onPressed: _loadMode, child: const Text('Try again'))
          else if (_mode != null)
            FilledButton(
              onPressed: _busy ? null : _submit,
              child: Text(_busy ? 'Please wait…' : _step == 1 ? 'Email me a code' : 'Set new password'),
            ),
          if (_mode == 'email' && _step == 2)
            TextButton(onPressed: _busy ? null : _resend, child: const Text('Send a new code')),
        ],
      ),
    );
  }
}