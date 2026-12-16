import 'package:flutter/material.dart';

import '../main.dart';
import '../widgets/design.dart';
import '../services/api_service.dart';
import '../services/connectivity_service.dart';
import '../services/session.dart';
import '../services/offline_catalog.dart';
import '../services/survey_queue.dart';
import 'onboarding_screens.dart';
import 'report_screens.dart';
import 'survey_flow.dart';
import 'product_checks_screen.dart';
import 'next_update_screens.dart' show AnalyticsView, ReportReviewsView;
import '../widgets/motion.dart';

/* ================================================================
   Shared bits
   ================================================================ */

Future<void> openSurvey(BuildContext context, {RecentProduct? product}) {
  return Navigator.of(context).push(MaterialPageRoute(builder: (_) => SurveyFlowScreen(startProduct: product)));
}

bool _isToday(DateTime d) {
  final n = DateTime.now();
  return d.year == n.year && d.month == n.month && d.day == n.day;
}

String _dayLabel(DateTime d) {
  final today = DateTime.now();
  final day = DateTime(d.year, d.month, d.day);
  final diff = DateTime(today.year, today.month, today.day).difference(day).inDays;
  if (diff == 0) return 'Today';
  if (diff == 1) return 'Yesterday';
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${d.day} ${months[d.month - 1]} ${d.year}';
}

String _clock(DateTime d) {
  final h = d.hour % 12 == 0 ? 12 : d.hour % 12;
  return '$h:${d.minute.toString().padLeft(2, '0')} ${d.hour < 12 ? 'am' : 'pm'}';
}

class StatusChip extends StatelessWidget {
  const StatusChip({super.key, required this.entry});

  final HistoryEntry entry;

  @override
  Widget build(BuildContext context) {
    String label;
    Color fg;
    Color bg;
    if (entry.noRecording) {
      label = 'No recording';
      fg = AppColors.muted;
      bg = AppColors.neutralSoft;
    } else if (entry.serverStatus == 'needs_review') {
      // Product check: the feedback seems to be about another product (kept out of reports until reviewed).
      label = 'Product to verify';
      fg = AppColors.warn;
      bg = AppColors.warnSoft;
    } else if (entry.serverStatus == 'invalid') {
      label = 'Marked invalid';
      fg = AppColors.neg;
      bg = AppColors.negSoft;
    } else if (entry.serverStatus == 'rejected') {
      // Rejected by an Admin: kept, but out of every count and report (maybe to be taken again)
      label = 'Rejected';
      fg = AppColors.neg;
      bg = AppColors.negSoft;
    } else {
      switch (entry.status) {
        case SurveyStatus.waiting:
          label = 'Waiting to upload';
          fg = AppColors.warn;
          bg = AppColors.warnSoft;
        case SurveyStatus.uploading:
          label = 'Uploading';
          fg = AppColors.info;
          bg = AppColors.infoSoft;
        case SurveyStatus.analyzing:
          label = 'Analyzing';
          fg = AppColors.info;
          bg = AppColors.infoSoft;
        case SurveyStatus.analyzed:
          final tone = toneFromLabel(entry.sentiment ?? '');
          if (!Session.canViewHistory || (entry.sentiment ?? '').isEmpty) {
            // No hint of the feedback without the history permission.
            label = 'Analyzed';
            fg = AppColors.pos;
            bg = AppColors.posSoft;
          } else {
            label = tone.label;
            fg = toneColor(tone.tone);
            bg = toneSoft(tone.tone);
          }
        case SurveyStatus.failed:
          label = 'Failed';
          fg = AppColors.neg;
          bg = AppColors.negSoft;
      }
    }
    final busy = entry.status == SurveyStatus.uploading || entry.status == SurveyStatus.analyzing;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (busy) ...[
            SizedBox(width: 10, height: 10, child: CircularProgressIndicator(strokeWidth: 2, color: fg)),
            const SizedBox(width: 6),
          ],
          Text(label, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: fg)),
        ],
      ),
    );
  }
}

/* ================================================================
   Home
   ================================================================ */

class MobileHomePage extends StatelessWidget {
  const MobileHomePage({super.key, required this.onOpenHistory});

  final VoidCallback onOpenHistory;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([SurveyQueue.items, ServerHistory.items, Session.stats, Session.user]),
      builder: (context, _) {
        final items = SurveyQueue.items.value;
        final history = buildHistory(items, ServerHistory.items.value);
        // Everything on the server, plus this phone's surveys not uploaded yet.
        // My own numbers from the server, plus my surveys still waiting on this phone.
        final notOnServer = items.where((s) => s.responseId == null).length;
        final mine = Session.stats.value;
        final total = (mine?.total ?? 0) + notOnServer;
        final todayCount = (mine?.today ?? 0) + items.where((s) => s.responseId == null && _isToday(s.createdAt)).length;
        final allowed = Session.canViewHistory;
        // Without the history permission: this phone's surveys from today, status only.
        final todayHere = items.where((s) => _isToday(s.createdAt)).toList();
        final waiting = items.where((s) => s.needsUpload).toList();
        final active = items.where((s) => s.status == SurveyStatus.uploading || s.status == SurveyStatus.analyzing).toList();
        final failed = items.where((s) => s.status == SurveyStatus.failed).length;

        return RefreshIndicator(
          color: AppColors.brand,
          onRefresh: () async {
            await Future.wait([
              Session.refreshMe(),
              Session.refreshStats(),
              ServerHistory.refresh(),
              SurveyQueue.reconcileWithServer(),
              AppProfile.refreshRecentProducts(),
            ]);
            SurveyQueue.process(includeFailed: true); // runs on; may follow analyses for minutes
          },
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
            children: [
              ValueListenableBuilder<String>(
                valueListenable: AppProfile.executiveName,
                builder: (context, name, _) {
                  final first = name.trim().split(' ').first;
                  return Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              first.isEmpty ? 'Hello' : 'Hi $first',
                              style: const TextStyle(fontFamily: kDisplayFont, fontSize: 26, fontWeight: FontWeight.w800, letterSpacing: -0.5),
                            ),
                            Text(_todayText(), style: TextStyle(fontSize: 14, color: AppColors.muted)),
                          ],
                        ),
                      ),
                    ],
                  );
                },
              ),
              const SizedBox(height: 16),

              // Today's numbers
              KpiGrid(cards: [
                KpiCard(
                  label: 'My surveys',
                  icon: Icons.assignment_turned_in_outlined,
                  value: mine == null && notOnServer == 0 ? '…' : '$total',
                ),
                KpiCard(
                  label: 'Today',
                  icon: Icons.today_outlined,
                  tone: KpiTone.teal,
                  value: mine == null && notOnServer == 0 ? '…' : '$todayCount',
                ),
                KpiCard(
                  label: 'To upload',
                  icon: Icons.cloud_upload_outlined,
                  tone: waiting.isEmpty ? KpiTone.pos : KpiTone.act,
                  value: '${waiting.length}',
                  note: waiting.isEmpty ? 'Everything is uploaded' : 'Uploads when you are online',
                ),
              ]),
              const SizedBox(height: 14),

              // Main action (dips when pressed, with a light haptic)
              Appear(
                delay: const Duration(milliseconds: 180),
                child: Pressable(
                  haptic: true,
                  child: Material(
                    color: AppColors.hero,
                    borderRadius: BorderRadius.circular(20),
                    clipBehavior: Clip.antiAlias,
                    child: InkWell(
                      onTap: () => openSurvey(context),
                      child: const Padding(
                        padding: EdgeInsets.all(20),
                        child: Row(
                          children: [
                            CircleAvatar(
                              radius: 28,
                              backgroundColor: Color(0x24FFFFFF),
                              child: Icon(Icons.add_rounded, color: Colors.white, size: 32),
                            ),
                            SizedBox(width: 16),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text('Start a survey',
                                      style: TextStyle(color: Colors.white, fontFamily: kDisplayFont, fontSize: 20, fontWeight: FontWeight.w800)),
                                  SizedBox(height: 2),
                                  Text('Product, customer, questions, recording',
                                      style: TextStyle(color: AppColors.mist, fontSize: 14)),
                                ],
                              ),
                            ),
                            Icon(Icons.chevron_right_rounded, color: Colors.white),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),

              // The projects kicked off for this survey person
              const _AssignedToYou(),

              // Uploads waiting
              if (waiting.isNotEmpty) ...[
                const SizedBox(height: 14),
                _Banner(
                  color: AppColors.warnSoft,
                  border: AppColors.warnLine,
                  icon: Icons.cloud_upload_outlined,
                  iconColor: AppColors.warn,
                  title: '${waiting.length} ${waiting.length == 1 ? 'survey' : 'surveys'} waiting to upload',
                  text: failed > 0
                      ? '$failed failed. Check History for the reason.'
                      : 'They upload automatically when the connection is back.',
                  action: TextButton(
                    onPressed: () => SurveyQueue.process(includeFailed: true),
                    child: const Text('Upload now'),
                  ),
                ),
              ],

              // Uploading / analyzing now
              if (active.isNotEmpty) ...[
                const SizedBox(height: 14),
                ValueListenableBuilder<Map<String, double>>(
                  valueListenable: SurveyQueue.progress,
                  builder: (context, progress, _) => Column(
                    children: [
                      for (final s in active)
                        _Banner(
                    color: AppColors.infoSoft,
                    border: AppColors.infoLine,
                    icon: s.status == SurveyStatus.analyzing ? Icons.auto_awesome_outlined : Icons.cloud_upload_outlined,
                    iconColor: AppColors.info,
                    title: '${s.status == SurveyStatus.analyzing ? 'Analyzing' : 'Uploading'} · ${s.productName}',
                    text: s.status == SurveyStatus.analyzing
                        ? '${s.respondentLabel}: this takes a few minutes. You can keep surveying.'
                        : s.respondentLabel,
                    progress: s.status == SurveyStatus.uploading ? progress[s.id] : null,
                  ),
                    ],
                  ),
                ),
              ],

              // Recent products
              ValueListenableBuilder<List<RecentProduct>>(
                valueListenable: AppProfile.recentProducts,
                builder: (context, recent, _) {
                  if (recent.isEmpty) return const SizedBox.shrink();
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const SizedBox(height: 24),
                      const Text('Survey again', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
                      const SizedBox(height: 10),
                      for (final p in recent)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: Material(
                            color: AppColors.surface,
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(14),
                              side: BorderSide(color: AppColors.line),
                            ),
                            child: ListTile(
                              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                              leading: Icon(Icons.shopping_bag_outlined, color: AppColors.brand),
                              title: Text(p.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                              subtitle: Text(p.categoryName),
                              trailing: Icon(Icons.add_circle_outline_rounded, color: AppColors.brand),
                              onTap: () => openSurvey(context, product: p),
                            ),
                          ),
                        ),
                    ],
                  );
                },
              ),

              // Latest results
              if (allowed && history.isNotEmpty) ...[
                const SizedBox(height: 18),
                Row(
                  children: [
                    const Expanded(child: Text('Latest surveys', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800))),
                    TextButton(onPressed: onOpenHistory, child: const Text('View all')),
                  ],
                ),
                for (final e in history.take(3)) SurveyTile(entry: e),
              ] else if (!allowed && todayHere.isNotEmpty) ...[
                const SizedBox(height: 18),
                const Text('Today on this phone', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
                const SizedBox(height: 10),
                for (final e in buildHistory(todayHere, const [])) SurveyTile(entry: e, showDetails: false),
              ],
            ],
          ),
        );
      },
    );
  }

  String _todayText() {
    final d = DateTime.now();
    const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    return '${days[d.weekday - 1]}, ${d.day} ${months[d.month - 1]}';
  }
}

/// Newest project first: by the plan's start date (latest at the top), undated ones last (web: RoleTodo.jsx newestFirst).
List<Map<String, dynamic>> newestFirst(List<Map<String, dynamic>> plans) => [...plans]
  ..sort((a, b) {
    final byStart = '${b['start_date'] ?? ''}'.compareTo('${a['start_date'] ?? ''}');
    return byStart != 0 ? byStart : '${a['product_name'] ?? ''}'.compareTo('${b['product_name'] ?? ''}');
  });

/// A project's timeline: how far [today] is from its start to its end (0–1), or null without both dates.
double? timelineProgress(Map<String, dynamic> p, DateTime today) {
  final start = DateTime.tryParse('${p['start_date'] ?? ''}');
  final end = DateTime.tryParse('${p['end_date'] ?? p['due_date'] ?? ''}');
  if (start == null || end == null || end.isBefore(start)) return null;
  final span = end.difference(start).inMinutes;
  if (span <= 0) return today.isBefore(start) ? 0 : 1;
  return (today.difference(start).inMinutes / span).clamp(0.0, 1.0);
}

/// The words at the end of a project's timeline (web: RoleTodo.jsx timelineStatus):
/// "21 days left", "Last day", "Starts in 2 days" or "Ended 30 Nov". Kind: 0 running, 1 soon / not started, 2 ended.
(String, int)? timelineStatus(Map<String, dynamic> p, DateTime now, String Function(dynamic) day) {
  final start = DateTime.tryParse('${p['start_date'] ?? ''}');
  final end = DateTime.tryParse('${p['end_date'] ?? p['due_date'] ?? ''}');
  if (start == null || end == null || end.isBefore(start)) return null;
  final today = DateTime(now.year, now.month, now.day);
  final left = DateTime(end.year, end.month, end.day).difference(today).inDays;
  final startsIn = DateTime(start.year, start.month, start.day).difference(today).inDays;
  String days(int n) => '$n day${n == 1 ? '' : 's'}';
  if (startsIn > 0) return (startsIn == 1 ? 'Starts tomorrow' : 'Starts in ${days(startsIn)}', 1);
  if (left < 0) return ('Ended ${day(p['end_date'] ?? p['due_date'])}', 2);
  if (left == 0) return ('Last day', 1);
  return ('${days(left)} left', left <= 3 ? 1 : 0);
}

/// Home: "Assigned to you", the survey person's to-do like the Super Admin's "Complete your setup"
/// (web: RoleTodo.jsx AssignedToYou). Projects kicked off with plans assigned to this person, and how
/// many responses are still theirs to take. From the downloaded copy, so it works offline too.
class _AssignedToYou extends StatefulWidget {
  const _AssignedToYou();

  @override
  State<_AssignedToYou> createState() => _AssignedToYouState();
}

class _AssignedToYouState extends State<_AssignedToYou> {
  List<Map<String, dynamic>> _plans = const [];

  // Reload when the app gets back online, signs in to the server, or Home is pulled to refresh
  // (stats change), so an offline copy from earlier is replaced by the server's current list.
  late final List<Listenable> _triggers = [
    ConnectivityService.online, Session.offlineMode, Session.needsOnlineSignIn, Session.user, Session.stats,
  ];

  @override
  void initState() {
    super.initState();
    for (final t in _triggers) {
      t.addListener(_load);
    }
    _load();
  }

  @override
  void dispose() {
    for (final t in _triggers) {
      t.removeListener(_load);
    }
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final plans = newestFirst(await OfflineCatalog.myActionPlans());
      if (mounted) setState(() => _plans = plans);
    } catch (_) {
      // nothing downloaded yet and offline: the section stays hidden
    }
  }

  static int _int(dynamic v) => v is num ? v.toInt() : int.tryParse('${v ?? ''}') ?? 0;

  static String _day(dynamic iso) {
    final d = DateTime.tryParse('${iso ?? ''}');
    if (d == null) return '';
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return '${d.day} ${months[d.month - 1]} ${d.year}';
  }

  @override
  Widget build(BuildContext context) {
    if (_plans.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: 24),
      const Text('Assigned to you', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
      const SizedBox(height: 2),
      Text('${_plans.length} project${_plans.length == 1 ? '' : 's'} kicked off for you · take their consumer responses',
          style: TextStyle(fontSize: 13, color: AppColors.muted)),
      const SizedBox(height: 10),
      for (final p in _plans) _card(context, p),
    ]);
  }

  Widget _card(BuildContext context, Map<String, dynamic> p) {
    final project = p['project'] is Map ? Map<String, dynamic>.from(p['project'] as Map) : const <String, dynamic>{};
    final target = _int(p['my_target']);
    final done = _int(p['my_done']);
    final left = target > 0 ? (target - done).clamp(0, target) : null;
    final finished = left == 0;
    final cities = (p['cities'] is List ? (p['cities'] as List) : const []).map((c) => '$c').toList();
    final until = _day(p['due_date'] ?? p['end_date']);
    final timeline = timelineProgress(p, DateTime.now());
    final title = project.isEmpty ? '${p['product_name'] ?? ''}' : '${project['code']} · ${project['name']}';
    void take() => openSurvey(context,
        product: RecentProduct(
            id: _int(p['product_id']), name: '${p['product_name'] ?? ''}', categoryId: _int(p['category_id']), categoryName: '${p['category_name'] ?? ''}'));
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: AppColors.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: BorderSide(color: AppColors.line)),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: finished ? null : take,
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(title, style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                    const SizedBox(height: 2),
                    Text(
                        [
                          '${p['product_name'] ?? ''}',
                          '${p['category_name'] ?? ''}',
                          if (p['recipe_version'] != null) 'recipe v${p['recipe_version']}',
                          '${p['plan_name'] ?? ''}',
                        ].where((x) => x.isNotEmpty).join(' · '),
                        style: TextStyle(fontSize: 12.5, color: AppColors.muted)),
                  ]),
                ),
                const SizedBox(width: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
                  decoration: BoxDecoration(color: finished ? AppColors.posSoft : AppColors.warnSoft, borderRadius: BorderRadius.circular(99)),
                  child: Text(finished ? 'Done' : 'Collecting',
                      style: TextStyle(color: finished ? AppColors.pos : AppColors.warn, fontSize: 11.5, fontWeight: FontWeight.w700)),
                ),
              ]),
              if (target > 0) ...[
                const SizedBox(height: 10),
                ClipRRect(
                  borderRadius: BorderRadius.circular(99),
                  child: LinearProgressIndicator(
                    value: done / target,
                    minHeight: 6,
                    backgroundColor: AppColors.line,
                    color: AppColors.brand,
                    semanticsLabel: '$done of $target responses taken',
                  ),
                ),
              ],
              const SizedBox(height: 8),
              Text(
                [
                  target > 0 ? '$done of $target responses taken${finished ? '' : ' · $left to go'}' : '$done responses taken',
                  cities.isEmpty ? 'any city' : cities.join(', '),
                  if (until.isNotEmpty && timeline == null) 'until $until',
                ].join(' · '),
                style: TextStyle(fontSize: 12.5, color: AppColors.muted),
              ),
              // The project's timeline: start → end, with today marked
              if (timeline != null) ...[
                const SizedBox(height: 8),
                Builder(builder: (context) {
                  final st = timelineStatus(p, DateTime.now(), _day);
                  final tone = st == null || st.$2 == 0 ? AppColors.brand : st.$2 == 1 ? AppColors.warn : AppColors.neg;
                  final soft = st == null || st.$2 == 0 ? AppColors.brandSoft : st.$2 == 1 ? AppColors.warnSoft : AppColors.negSoft;
                  final running = st != null && !st.$1.startsWith('Starts') && !st.$1.startsWith('Ended');
                  return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (running) const SizedBox(height: 8), // room for "Today" above the dot
                Row(children: [
                  Text(_day(p['start_date']), style: TextStyle(fontSize: 11.5, color: AppColors.muted)),
                  const SizedBox(width: 8),
                  Expanded(
                    child: LayoutBuilder(builder: (context, box) {
                      final x = box.maxWidth * timeline;
                      return SizedBox(
                        height: 12,
                        child: Stack(clipBehavior: Clip.none, alignment: Alignment.centerLeft, children: [
                          Container(height: 6, decoration: BoxDecoration(color: AppColors.line, borderRadius: BorderRadius.circular(99))),
                          Container(width: x, height: 6, decoration: BoxDecoration(color: tone.withValues(alpha: 0.55), borderRadius: BorderRadius.circular(99))),
                          Positioned(
                            left: (x - 5).clamp(0.0, box.maxWidth - 10),
                            child: Container(width: 10, height: 10, decoration: BoxDecoration(color: tone, shape: BoxShape.circle)),
                          ),
                          // "Today" above the dot while the project is running
                          if (running)
                            Positioned(
                              left: (x - 16).clamp(0.0, box.maxWidth - 32),
                              top: -13,
                              child: SizedBox(width: 32, child: Text('Today', textAlign: TextAlign.center,
                                  style: TextStyle(fontSize: 9.5, fontWeight: FontWeight.w700, color: tone))),
                            ),
                        ]),
                      );
                    }),
                  ),
                  const SizedBox(width: 8),
                  Text(_day(p['end_date'] ?? p['due_date']), style: TextStyle(fontSize: 11.5, color: AppColors.muted)),
                ]),
                if (st != null) ...[
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(color: soft, borderRadius: BorderRadius.circular(99)),
                    child: Text(st.$1, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: tone)),
                  ),
                ],
                  ]);
                }),
              ],
              if (!finished) ...[
                const SizedBox(height: 8),
                Align(alignment: Alignment.centerRight, child: FilledButton(onPressed: take, child: const Text('Take responses'))),
              ],
            ]),
          ),
        ),
      ),
    );
  }
}

class _Banner extends StatelessWidget {
  const _Banner({
    required this.color,
    required this.border,
    required this.icon,
    required this.iconColor,
    required this.title,
    required this.text,
    this.action,
    this.progress,
  });

  final Color color;
  final Color border;
  final IconData icon;
  final Color iconColor;
  final String title;
  final String text;
  final Widget? action;
  final double? progress;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(14, 12, 8, 12),
      decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(16), border: Border.all(color: border)),
      child: Row(
        children: [
          Icon(icon, color: iconColor),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
                const SizedBox(height: 2),
                Text(text, style: TextStyle(fontSize: 13.5, height: 1.35, color: AppColors.ink2)),
                if (progress != null) ...[
                  const SizedBox(height: 8),
                  LinearProgressIndicator(value: progress, minHeight: 4, color: iconColor, backgroundColor: AppColors.surface),
                ],
              ],
            ),
          ),
          if (action != null) action!,
        ],
      ),
    );
  }
}

/* ================================================================
   One survey in a list
   ================================================================ */

class SurveyTile extends StatelessWidget {
  const SurveyTile({super.key, required this.entry, this.showDetails = true});

  final HistoryEntry entry;

  /// False without the history permission: product, customer and status only.
  final bool showDetails;

  @override
  Widget build(BuildContext context) {
    final e = entry;
    final local = e.local;
    final canOpen = showDetails && e.status == SurveyStatus.analyzed && e.feedbackId != null;
    final showError = local != null && (local.status == SurveyStatus.failed || (local.status == SurveyStatus.waiting && local.error != null));
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: AppColors.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: BorderSide(color: AppColors.line)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: canOpen
              ? () => Navigator.of(context).push(
                    MaterialPageRoute(builder: (_) => FeedbackDetailPage(
                        id: e.feedbackId!,
                        responseId: e.key.startsWith('server-') ? int.tryParse(e.key.substring(7)) : null)),
                  )
              : null,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(e.productName,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w700)),
                          const SizedBox(height: 2),
                          Text(
                            [e.respondentLabel, if (e.area.isNotEmpty) e.area, _clock(e.createdAt)].join(' · '),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 13, color: AppColors.muted),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    StatusChip(entry: e),
                  ],
                ),
                if (showDetails && e.status == SurveyStatus.analyzed && e.rating != null && e.rating! > 0) ...[
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      RatingStars(rating: e.rating!, size: 16),
                      const SizedBox(width: 6),
                      Text(e.rating!.toStringAsFixed(1), style: const TextStyle(fontWeight: FontWeight.w700)),
                      const Spacer(),
                      if (canOpen) ...[
                        Text('View', style: TextStyle(color: AppColors.brand, fontWeight: FontWeight.w700)),
                        Icon(Icons.chevron_right_rounded, color: AppColors.brand, size: 20),
                      ],
                    ],
                  ),
                ],
                if (showDetails && e.status == SurveyStatus.analyzed && (e.summary ?? '').isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text(e.summary!,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 13.5, height: 1.4, color: AppColors.ink2)),
                ],
                if (e.noRecording) ...[
                  const SizedBox(height: 6),
                  Text('Details and answers were saved, but no recording was analyzed.',
                      style: TextStyle(fontSize: 13, color: AppColors.muted)),
                ],
                if (local != null && showError) ...[
                  const SizedBox(height: 8),
                  Text(local.error ?? 'Upload failed.',
                      style: TextStyle(
                        fontSize: 13,
                        color: local.status == SurveyStatus.failed ? AppColors.neg : AppColors.warnDeep,
                      )),
                  Row(
                    children: [
                      TextButton.icon(
                        onPressed: () => SurveyQueue.retry(local.id),
                        icon: const Icon(Icons.refresh_rounded, size: 18),
                        label: const Text('Try again'),
                      ),
                      if (local.status == SurveyStatus.failed)
                        TextButton(
                          onPressed: () async {
                            final ok = await confirmAction(
                              context,
                              title: 'Delete this survey?',
                              message: "It couldn't be uploaded, so its answers and recording will be lost.",
                            );
                            if (ok) await SurveyQueue.remove(local.id);
                          },
                          style: TextButton.styleFrom(foregroundColor: AppColors.record),
                          child: const Text('Delete'),
                        ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/* ================================================================
   History: all surveys from the server + this phone's pending ones
   ================================================================ */

/// History. Executives: only their own surveys. Admins: everyone's surveys + product reports.
class MobileHistoryPage extends StatelessWidget {
  const MobileHistoryPage({super.key});

  @override
  Widget build(BuildContext context) {
    if (!Session.isAdmin) return const SurveyHistoryList(ownOnly: true);
    return DefaultTabController(
      length: 5,
      child: Column(
        children: [
          Container(
            color: AppColors.surface,
            child: TabBar(
              // 5 tabs: scroll sideways on narrow phones instead of squeezing the labels
              isScrollable: true,
              tabAlignment: TabAlignment.start,
              labelColor: AppColors.brand,
              unselectedLabelColor: AppColors.muted,
              indicatorColor: AppColors.brand,
              indicatorWeight: 3,
              labelStyle: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
              tabs: [
                Tab(text: 'Surveys'),
                Tab(text: 'Products'),
                Tab(text: 'Verification'), // web: Survey history > Product verification
                Tab(text: 'Analytics'), // reports from a prompt, across products
                Tab(text: 'Approvals'), // web: Survey history > Report approvals
              ],
            ),
          ),
          const Expanded(
            child: TabBarView(
              children: [
                SurveyHistoryList(),
                ProductReportsList(),
                ProductChecksView(),
                AnalyticsView(),
                ReportReviewsView(),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class SurveyHistoryList extends StatefulWidget {
  const SurveyHistoryList({super.key, this.ownOnly = false});

  /// Executives: the server already returns only their surveys, so no All/Mine switch.
  final bool ownOnly;

  @override
  State<SurveyHistoryList> createState() => _SurveyHistoryListState();
}

class _SurveyHistoryListState extends State<SurveyHistoryList> {
  String _product = 'All';
  bool _mineOnly = false;

  @override
  void initState() {
    super.initState();
    ServerHistory.refresh();
  }

  Future<void> _refresh() async {
    await Future.wait([ServerHistory.refresh(), SurveyQueue.process(includeFailed: true)]);
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([
        SurveyQueue.items,
        ServerHistory.items,
        ServerHistory.loading,
        ServerHistory.error,
        AppProfile.executiveName,
      ]),
      builder: (context, _) {
        final me = AppProfile.executiveName.value.trim().toLowerCase();
        var all = buildHistory(SurveyQueue.items.value, ServerHistory.items.value);
        if (_mineOnly && !widget.ownOnly) {
          all = all.where((e) => e.local != null || (me.isNotEmpty && e.executiveName.trim().toLowerCase() == me)).toList();
        }
        final products = ['All', ...{for (final e in all) e.productName}];
        if (!products.contains(_product)) _product = 'All';
        final list = all.where((e) => _product == 'All' || e.productName == _product).toList();

        final groups = <String, List<HistoryEntry>>{};
        for (final e in list) {
          groups.putIfAbsent(_dayLabel(e.createdAt), () => []).add(e);
        }
        final loading = ServerHistory.loading.value && ServerHistory.items.value.isEmpty;
        final serverError = ServerHistory.error.value;

        return RefreshIndicator(
          color: AppColors.brand,
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
            children: [
              if (ServerHistory.loading.value)
                Padding(
                  padding: EdgeInsets.only(bottom: 8),
                  child: LinearProgressIndicator(minHeight: 2, color: AppColors.brand, backgroundColor: AppColors.brandSoft),
                ),
              if (widget.ownOnly)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text('My surveys',
                      style: TextStyle(fontFamily: kDisplayFont, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: -0.3, color: AppColors.ink)),
                )
              // Admins manage the team and products and don't take surveys: every
              // survey of the team, no "Mine" switch.
              else if (Session.isAdmin)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text('Every survey by the team',
                      style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppColors.ink2)),
                )
              else
              SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: false, label: Text('All surveys'), icon: Icon(Icons.groups_outlined)),
                  ButtonSegment(value: true, label: Text('Mine'), icon: Icon(Icons.person_outline)),
                ],
                selected: {_mineOnly},
                showSelectedIcon: false,
                onSelectionChanged: (v) => setState(() => _mineOnly = v.first),
              ),
              if (!widget.ownOnly && _mineOnly && me.isEmpty)
                Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text('Set your name in Settings to see your surveys from other devices.',
                      style: TextStyle(fontSize: 13, color: AppColors.muted)),
                ),
              if (products.length > 2) ...[
                const SizedBox(height: 10),
                SizedBox(
                  height: 40,
                  child: ListView(
                    scrollDirection: Axis.horizontal,
                    children: [
                      for (final p in products)
                        Padding(
                          padding: const EdgeInsets.only(right: 8),
                          child: ChoiceChip(
                            label: Text(p),
                            selected: _product == p,
                            onSelected: (_) => setState(() => _product = p),
                            selectedColor: AppColors.brandSoft,
                          ),
                        ),
                    ],
                  ),
                ),
              ],
              if (serverError != null) ...[
                const SizedBox(height: 10),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: AppColors.warnSoft, borderRadius: BorderRadius.circular(12)),
                  child: Row(
                    children: [
                      Icon(Icons.cloud_off_rounded, size: 18, color: AppColors.warn),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text("Can't reach the server. Showing only surveys saved on this phone.",
                            style: TextStyle(fontSize: 13.5, color: AppColors.warnDeep)),
                      ),
                      TextButton(onPressed: ServerHistory.refresh, child: const Text('Retry')),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 4),
              if (loading)
                Padding(
                  padding: EdgeInsets.only(top: 40),
                  child: Center(child: CircularProgressIndicator(color: AppColors.brand)),
                )
              else if (list.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 40),
                  child: Column(
                    children: [
                      Icon(Icons.history_rounded, size: 44, color: AppColors.muted),
                      const SizedBox(height: 10),
                      Text(_mineOnly || widget.ownOnly ? 'No surveys by you yet' : 'No surveys yet',
                          style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
                      const SizedBox(height: 4),
                      Text(
                          Session.isAdmin
                              ? "The survey executives' submitted surveys appear here with their analysis."
                              : 'Submitted surveys appear here with their analysis.',
                          textAlign: TextAlign.center, style: TextStyle(color: AppColors.muted)),
                      // Only survey persons take surveys.
                      if (Session.isExecutive) ...[
                        const SizedBox(height: 16),
                        FilledButton.icon(
                          onPressed: () => openSurvey(context),
                          icon: const Icon(Icons.add_rounded),
                          label: const Text('Start a survey'),
                        ),
                      ],
                    ],
                  ),
                ),
              for (final entry in groups.entries) ...[
                Padding(
                  padding: const EdgeInsets.only(top: 14, bottom: 8),
                  child: Text(
                    '${entry.key} · ${entry.value.length}',
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w800, color: AppColors.muted, letterSpacing: 0.3),
                  ),
                ),
                for (final e in entry.value) SurveyTile(entry: e),
              ],
            ],
          ),
        );
      },
    );
  }
}

/* ================================================================
   Settings
   ================================================================ */

class MobileSettingsPage extends StatefulWidget {
  const MobileSettingsPage({super.key, this.asTab = false});

  /// Shown as a tab of the survey person's bottom bar: no own top bar, a page heading instead.
  final bool asTab;

  @override
  State<MobileSettingsPage> createState() => _MobileSettingsPageState();
}

class _MobileSettingsPageState extends State<MobileSettingsPage> {
  int? _bytes;

  @override
  void initState() {
    super.initState();
    SurveyQueue.storageBytes().then((b) {
      if (mounted) setState(() => _bytes = b);
    });
  }

  Future<void> _setTheme(String mode) async {
    AppProfile.themeMode.value = mode; // the app repaints in the new mode
    await AppProfile.save();
  }

  Future<void> _logout() async {
    final waiting = SurveyQueue.pendingCount;
    final ok = await confirmAction(
      context,
      title: 'Log out?',
      message: waiting > 0
          ? '$waiting ${waiting == 1 ? 'survey is' : 'surveys are'} still waiting to upload. They stay on this phone and upload after you log in again.'
          : 'You can log in again any time with your mobile number or email.',
      confirmLabel: 'Log out',
      cancelLabel: 'Stay',
    );
    if (!ok || !mounted) return;
    await Session.logout();
    if (mounted) goReplacingAll(context, const WelcomeScreen());
  }

  Widget _section(String title) => Padding(
        padding: const EdgeInsets.only(top: 18, bottom: 8),
        child: Text(title.toUpperCase(),
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800, letterSpacing: 0.8, color: AppColors.brand)),
      );

  @override
  Widget build(BuildContext context) {
    final mb = _bytes == null ? '…' : '${(_bytes! / (1024 * 1024)).toStringAsFixed(1)} MB';
    final user = Session.user.value;
    return Scaffold(
      appBar: widget.asTab ? null : AppBar(title: const Text('Settings', style: TextStyle(fontWeight: FontWeight.w700))),
      body: ListView(
        padding: EdgeInsets.fromLTRB(16, widget.asTab ? 16 : 4, 16, 32),
        children: [
          if (widget.asTab)
            const Padding(
              padding: EdgeInsets.only(bottom: 16),
              child: Text('Settings', style: TextStyle(fontFamily: kDisplayFont, fontSize: 26, fontWeight: FontWeight.w800, letterSpacing: -0.5)),
            ),
          // Account
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: AppColors.surface,
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: AppColors.line),
            ),
            child: Row(
              children: [
                CircleAvatar(
                  radius: 26,
                  backgroundColor: AppColors.brandSoft,
                  child: Text(
                    (user?.name.trim().isNotEmpty ?? false) ? user!.name.trim()[0].toUpperCase() : '?',
                    style: TextStyle(fontFamily: kDisplayFont, fontSize: 22, fontWeight: FontWeight.w800, color: AppColors.brand),
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(user?.name ?? 'Not signed in',
                          style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800, color: AppColors.ink)),
                      Text(user?.contact ?? '', style: TextStyle(fontSize: 13.5, color: AppColors.muted)),
                      Text(Session.roleLabel,
                          style: TextStyle(fontSize: 12.5, color: AppColors.muted)),
                    ],
                  ),
                ),
              ],
            ),
          ),

          _section('Appearance'),
          ValueListenableBuilder<String>(
            valueListenable: AppProfile.themeMode,
            builder: (context, mode, _) => SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'system', label: Text('System'), icon: Icon(Icons.brightness_auto_rounded)),
                ButtonSegment(value: 'light', label: Text('Light'), icon: Icon(Icons.light_mode_rounded)),
                ButtonSegment(value: 'dark', label: Text('Dark'), icon: Icon(Icons.dark_mode_rounded)),
              ],
              selected: {mode},
              showSelectedIcon: false,
              onSelectionChanged: (v) => _setTheme(v.first),
            ),
          ),

          _section('Phone'),
          // Recording permissions and the upload queue concern survey persons only.
          if (Session.isExecutive)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(Icons.verified_user_outlined, color: AppColors.muted),
            title: Text('Permissions', style: TextStyle(color: AppColors.ink, fontWeight: FontWeight.w600)),
            subtitle: Text('Microphone, camera, location, notifications', style: TextStyle(color: AppColors.muted)),
            trailing: Icon(Icons.chevron_right_rounded, color: AppColors.muted),
            onTap: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const PermissionsScreen(fromSettings: true)),
            ),
          ),
          _InfoRow(icon: Icons.dns_outlined, label: 'Server', value: ApiConfig.baseUrl),
          if (Session.isExecutive) ...[
          _InfoRow(icon: Icons.sd_storage_outlined, label: 'Recordings waiting on this phone', value: mb),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () async {
              final ok = await confirmAction(
                context,
                title: 'Clear analyzed surveys?',
                message: 'They are removed from this phone only. Everything stays on the server.',
                confirmLabel: 'Clear',
                cancelLabel: 'Keep',
              );
              if (ok) await SurveyQueue.clearAnalyzed();
            },
            icon: const Icon(Icons.cleaning_services_outlined),
            label: const Text('Clear analyzed surveys from this phone'),
          ),
          ],

          _section('Account'),
          OutlinedButton.icon(
            onPressed: _logout,
            style: OutlinedButton.styleFrom(foregroundColor: AppColors.neg, side: BorderSide(color: AppColors.negLine)),
            icon: const Icon(Icons.logout_rounded),
            label: const Text('Log out'),
          ),
          const SizedBox(height: 24),
          Text(
            'Personal details and recordings are deleted from this phone as soon as a survey has uploaded.',
            style: TextStyle(fontSize: 13, height: 1.45, color: AppColors.muted),
          ),
          const SizedBox(height: 6),
          Text('$appName · version 1.0', style: TextStyle(fontSize: 12.5, color: AppColors.muted)),
        ],
      ),
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({required this.icon, required this.label, required this.value});

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: Icon(icon, color: AppColors.muted),
      title: Text(label, style: TextStyle(fontSize: 14, color: AppColors.muted)),
      subtitle: Text(value, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: AppColors.ink)),
    );
  }
}