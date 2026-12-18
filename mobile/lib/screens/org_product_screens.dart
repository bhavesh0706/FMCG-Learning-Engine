import 'package:flutter/material.dart';

import '../main.dart';
import '../widgets/design.dart';
import '../services/org_api.dart';
import 'org_screens.dart';
import 'report_screens.dart' show ToneBar;
import 'next_update_screens.dart' show RecipeExtrasView, ReportDownloads, ActionPlansView;
import '../widgets/search_dropdown.dart';
import 'survey_snapshot.dart';
import 'project_screens.dart' show ProductSetupBar, openProjectFor;
import '../services/lov.dart';

/* ============================================================
   One product (organization): Report · Recipe · Questions · Rounds · Compare
   ============================================================ */

// Survey questions are edited in the project (one shared set per product): no tab here.
const _tabs = ['standards', 'recipe', 'report', 'plans', 'rounds', 'compare'];

class OrgProductPage extends StatefulWidget {
  const OrgProductPage({super.key, required this.productId, required this.name, this.initialTab = 'report'});

  final int productId;
  final String name;
  final String initialTab;

  @override
  State<OrgProductPage> createState() => _OrgProductPageState();
}

class _OrgProductPageState extends State<OrgProductPage> {
  Json? _detail;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await OrgApi.product(widget.productId);
      if (mounted) setState(() {
        _detail = d;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final product = asJson(_detail?['product']);
    final name = str(product['name'], widget.name.isEmpty ? 'Product' : widget.name);
    final latest = intOf(_detail?['latest_version']);
    final start = _tabs.indexOf(widget.initialTab).clamp(0, _tabs.length - 1);
    return DefaultTabController(
      length: _tabs.length,
      initialIndex: start,
      child: Scaffold(
        backgroundColor: AppColors.bg,
        appBar: AppBar(
          title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, overflow: TextOverflow.ellipsis),
            if (_detail != null)
              Text(
                [str(product['category_name']), if (latest > 0) 'Recipe v$latest is the latest'].where((s) => s.isNotEmpty).join(' · '),
                style: TextStyle(fontSize: 12, color: AppColors.muted, fontWeight: FontWeight.w500),
              ),
          ]),
          bottom: const TabBar(
            isScrollable: true,
            tabAlignment: TabAlignment.start,
            tabs: [Tab(text: 'Standards'), Tab(text: 'Recipe'), Tab(text: 'Report'), Tab(text: 'Plans'), Tab(text: 'Survey runs'), Tab(text: 'Compare')],
          ),
        ),
        body: _error != null && _detail == null
            ? ErrorRetry(message: _error!, onRetry: _load)
            : _detail == null
                ? const Center(child: CircularProgressIndicator())
                : Column(children: [
                    // the product's setup steps, and Done -> project creation (rebuilt after every reload)
                    ProductSetupBar(key: ValueKey('${intOf(_detail?['latest_version'])}-${asJsonList(_detail?['rounds']).length}'), productId: widget.productId),
                    Expanded(
                      child: TabBarView(children: [
                    // This product's recipe standards (results, add / edit / remove)
                    // Standards, Recipe, Questions: the current setup, or (chosen above) what a survey used.
                    _WithTabSteps(next: (1, 'Recipe'), child: SurveyScoped(
                      productId: widget.productId,
                      detail: _detail!,
                      kind: 'standards',
                      child: RefreshIndicator(
                        onRefresh: _load,
                        child: ListView(
                          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
                          children: [
                            RecipeExtrasView(productId: widget.productId, canEdit: true, standardsOnly: true),
                            const SizedBox(height: 12),
                            ApprovedIngredientsPanel(productId: widget.productId),
                          ],
                        ),
                      ),
                    )),
                    _WithTabSteps(back: (0, 'Recipe standards'), next: (2, 'Report'), child: SurveyScoped(productId: widget.productId, detail: _detail!, kind: 'recipe',
                        snapshotView: (d) => _RecipeTab(productId: widget.productId, onSaved: _load, snapshot: {...asJson(d['recipe']), '_costing': d['costing']}),
                        child: _RecipeGate(productId: widget.productId, child: _RecipeTab(productId: widget.productId, onSaved: _load)))),
                    _ReportTab(productId: widget.productId),
                    ActionPlansView(productId: widget.productId),
                    _RoundsTab(productId: widget.productId, detail: _detail!, onChanged: _load),
                    RoundCompareView(productId: widget.productId),
                  ])),
                  ]),
      ),
    );
  }
}

// ---------------------------------------------------------------- small pieces

Widget _section(String title) => Padding(
      padding: const EdgeInsets.fromLTRB(2, 18, 2, 8),
      child: Text(title, style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5, color: AppColors.ink)),
    );

/// Horizontal bar with a label and a count ("5 ★ ▇▇▇ 3").
class _CountBar extends StatelessWidget {
  const _CountBar({required this.label, required this.count, required this.total});

  final String label;
  final int count;
  final int total;

  @override
  Widget build(BuildContext context) {
    final f = total <= 0 ? 0.0 : count / total;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(children: [
        SizedBox(width: 92, child: Text(label, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12.5, color: AppColors.ink2))),
        Expanded(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(value: f, minHeight: 8, backgroundColor: AppColors.line, color: AppColors.brand),
          ),
        ),
        const SizedBox(width: 8),
        SizedBox(width: 64, child: Text('$count · ${(f * 100).round()}%', textAlign: TextAlign.right, style: TextStyle(fontSize: 12, color: AppColors.muted))),
      ]),
    );
  }
}

Widget _bullet(String text, {IconData icon = Icons.circle, Color? color, String? trailing}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Padding(padding: const EdgeInsets.only(top: 3), child: Icon(icon, size: icon == Icons.circle ? 7 : 16, color: color ?? AppColors.brand)),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: TextStyle(height: 1.4, color: AppColors.ink))),
        if (trailing != null) Text(trailing, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800, color: AppColors.ink2)),
      ]),
    );

// ---------------------------------------------------------------- report

class _ReportTab extends StatefulWidget {
  const _ReportTab({required this.productId});

  final int productId;

  @override
  State<_ReportTab> createState() => _ReportTabState();
}

class _ReportTabState extends State<_ReportTab> {
  int? _round;

  @override
  Widget build(BuildContext context) {
    return Loaded<Json>(
      key: ValueKey('report-$_round'),
      load: () => OrgApi.report(widget.productId, round: _round),
      builder: (context, data, reload) {
        final current = asJson(data['round']);
        final rounds = <int, Json>{};
        for (final r in [...asJsonList(data['rounds']), if (current.isNotEmpty) current]) {
          rounds[intOf(r['number'])] = r;
        }
        final numbers = rounds.keys.toList()..sort((a, b) => b.compareTo(a));
        final report = asJson(data['report']);
        final stats = asJson(report['stats']);
        final nv = asJson(report['narrative']);
        final n = intOf(stats['response_count']);
        final selected = _round ?? intOf(current['number']);
        return ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
          children: [
            if (n > 0) Padding(padding: const EdgeInsets.only(bottom: 10), child: ReportDownloads(productId: widget.productId, round: selected)),
            if (numbers.isNotEmpty)
              SearchDropdownField<int>(
                isExpanded: true,
                value: numbers.contains(selected) ? selected : numbers.first,
                decoration: const InputDecoration(labelText: 'Survey'),
                items: [
                  for (final k in numbers)
                    DropdownMenuItem(
                      value: k,
                      child: Text('Survey $k · ${str(rounds[k]!['status']) == 'live' ? 'collecting' : 'completed'} · recipe v${intOf(rounds[k]!['recipe_version'])}'),
                    ),
                ],
                onChanged: (v) => setState(() => _round = v),
              ),
            if (data['updating'] == true) ...[
              const SizedBox(height: 10),
              const Align(alignment: Alignment.centerLeft, child: Pill('Updating with the latest responses…')),
            ],
            if (report.isEmpty)
              const EmptyNote(
                icon: Icons.assessment_outlined,
                title: 'No analyzed responses yet',
                text: 'The report appears after the first analyzed response of this survey.',
              )
            else ...[
              const SizedBox(height: 12),
              KpiGrid(cards: [
                KpiCard(label: 'Consumers', icon: Icons.groups_outlined, tone: KpiTone.teal, value: '$n'),
                KpiCard(
                  label: 'Average rating',
                  icon: Icons.star_outline_rounded,
                  tone: KpiTone.act,
                  valueWidget: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(ratingText(stats['overall_rating']),
                        style: TextStyle(fontFamily: kDisplayFont, fontSize: 26, fontWeight: FontWeight.w800, height: 1.05, color: AppColors.ink)),
                    const SizedBox(height: 4),
                    RatingStars(rating: (numOrNull(stats['overall_rating']) ?? 0).toDouble(), size: 13),
                  ]),
                ),
              ]),
              const SizedBox(height: 8),
              Panel(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Consumer sentiment', style: TextStyle(fontSize: 12, color: AppColors.muted)),
                  const SizedBox(height: 8),
                  ToneBar(counts: asJson(stats['sentiment_distribution'])),
                  const SizedBox(height: 8),
                  Wrap(spacing: 12, children: [
                    for (final t in ['positive', 'mixed', 'negative'])
                      Text('${intOf(asJson(stats['sentiment_distribution'])[t])} $t', style: TextStyle(fontSize: 12.5, color: AppColors.ink2)),
                  ]),
                ]),
              ),
              if (str(nv['conclusion']).isNotEmpty) ...[
                const SizedBox(height: 10),
                Panel(
                  color: AppColors.hero,
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Client summary', style: TextStyle(fontSize: 12, color: Colors.white.withValues(alpha: 0.75))),
                    const SizedBox(height: 4),
                    Text(str(nv['conclusion']), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, height: 1.4)),
                  ]),
                ),
              ],
              _section('Rating distribution'),
              Panel(
                child: Column(children: [
                  for (final s in ['5', '4', '3', '2', '1'])
                    _CountBar(label: '$s ★', count: intOf(asJson(stats['rating_distribution'])[s]), total: n),
                ]),
              ),
              ..._narrative(nv, n),
              ..._questions(asJsonList(stats['questions'])),
            ],
          ],
        );
      },
    );
  }

  List<Widget> _narrative(Json nv, int n) {
    final out = <Widget>[];
    void points(String title, String key, IconData icon, Color color) {
      final items = asJsonList(nv[key]).where((m) => str(m['point']).isNotEmpty).toList();
      if (items.isEmpty) return;
      out.add(_section(title));
      out.add(Panel(
        child: Column(children: [
          for (final m in items) _bullet(str(m['point']), icon: icon, color: color, trailing: '${intOf(m['customers'])} of $n'),
        ]),
      ));
    }

    void strings(String title, String key) {
      final items = (nv[key] is List ? (nv[key] as List) : const []).map((e) => '$e').where((e) => e.trim().isNotEmpty).toList();
      if (items.isEmpty) return;
      out.add(_section(title));
      out.add(Panel(child: Column(children: [for (final s in items) _bullet(s)])));
    }

    points('Common positive points', 'common_positives', Icons.check_rounded, AppColors.pos);
    points('Recurring issues', 'recurring_issues', Icons.priority_high_rounded, AppColors.neg);
    strings('Recommended actions', 'recommended_actions');
    strings('Suggestions from customers', 'suggestions');
    return out;
  }

  List<Widget> _questions(List<Json> qs) {
    if (qs.isEmpty) return const [];
    return [
      _section('Survey answers'),
      for (final q in qs) ...[
        Panel(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(str(q['question']), style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.ink)),
            const SizedBox(height: 6),
            if (numOrNull(q['average']) != null)
              Text('Average ${ratingText(q['average'])} / 5', style: TextStyle(fontSize: 12.5, color: AppColors.ink2)),
            if (q['distribution'] is Map) ...[
              const SizedBox(height: 4),
              for (final e in asJson(q['distribution']).entries)
                _CountBar(
                  label: str(q['type']) == 'rating' ? '${e.key} ★' : e.key,
                  count: intOf(e.value),
                  total: intOf(q['answered']),
                ),
            ],
            for (final t in (q['text_answers'] is List ? (q['text_answers'] as List) : const []).take(5))
              _bullet('“$t”', icon: Icons.format_quote_rounded, color: AppColors.muted),
            const SizedBox(height: 4),
            Text('${intOf(q['answered'])} answered', style: TextStyle(fontSize: 11.5, color: AppColors.muted)),
          ]),
        ),
        const SizedBox(height: 8),
      ],
    ];
  }
}

// ---------------------------------------------------------------- recipe

/// Back / Next under a tab (Recipe standards <-> Recipe): write rules, then the recipe, then back to add a rule.
/// Labels name the tab they open.
class _WithTabSteps extends StatelessWidget {
  const _WithTabSteps({required this.child, this.back, this.next});

  final Widget child;
  final (int, String)? back;
  final (int, String)? next;

  @override
  Widget build(BuildContext context) {
    void go(int i) => DefaultTabController.of(context).animateTo(i);
    return Column(children: [
      Expanded(child: child),
      Container(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 12),
        decoration: BoxDecoration(color: AppColors.surface, border: Border(top: BorderSide(color: AppColors.line))),
        child: SafeArea(
          top: false,
          child: Row(children: [
            if (back != null)
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () => go(back!.$1),
                  icon: const Icon(Icons.arrow_back_rounded, size: 18),
                  label: Text('Back: ${back!.$2}', overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700)),
                ),
              )
            else
              const Spacer(),
            const SizedBox(width: 10),
            if (next != null)
              Expanded(
                child: FilledButton(
                  onPressed: () => go(next!.$1),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    Flexible(child: Text('Next: ${next!.$2}', overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700))),
                    const SizedBox(width: 6),
                    const Icon(Icons.arrow_forward_rounded, size: 18),
                  ]),
                ),
              ),
          ]),
        ),
      ),
    ]);
  }
}

/// Same as the web: the recipe can be written only once the recipe standards are complete. Every
/// approved ingredient needs a Must contain, a Usage % and a Cost at most rule, and the product
/// needs one overall recipe-cost rule. Checked each time the Recipe tab opens.
class _RecipeGate extends StatefulWidget {
  const _RecipeGate({required this.productId, required this.child});

  final int productId;
  final Widget child;

  @override
  State<_RecipeGate> createState() => _RecipeGateState();
}

class _RecipeGateState extends State<_RecipeGate> {
  List<(String, String)>? _missing; // (ingredient or '' for the whole recipe, rule type)

  static const _perIngredient = {
    'required_ingredient': 'Must contain',
    'ingredient_share': 'Usage % of the batch',
    'ingredient_cost_per_kg': 'Cost at most',
  };

  String _k(String s) => s.trim().toLowerCase();

  @override
  void initState() {
    super.initState();
    _check();
  }

  Future<void> _check() async {
    try {
      final full = await OrgApi.recipeFull(widget.productId);
      final r = await OrgApi.request('GET', '/recipe-standards?product_id=${widget.productId}');
      final approved = [for (final n in (full['approved_ingredients'] as List? ?? const [])) '$n'];
      final have = {
        for (final s in asJsonList(r['standards']))
          if (s['is_active'] != false) '${str(s['kind'])}|${_k(str(s['ingredient']))}'
      };
      final missing = <(String, String)>[];
      if (approved.isEmpty) missing.add(('', 'Add the approved ingredients'));
      for (final n in approved) {
        _perIngredient.forEach((kind, label) {
          if (!have.contains('$kind|${_k(n)}')) missing.add((n, label));
        });
      }
      // The ingredients' Usage % must add up to exactly 100% of the batch: not less, not more.
      final shares = [
        for (final s in asJsonList(r['standards']))
          if (s['is_active'] != false && str(s['kind']) == 'ingredient_share') s
      ];
      if (shares.isNotEmpty) {
        double total = 0;
        for (final s in shares) {
          total += ((s['max_value'] ?? s['min_value'] ?? 0) as num).toDouble();
        }
        total = (total * 100).round() / 100;
        if (total != 100) {
          String fmt(double v) => v == v.roundToDouble() ? v.toInt().toString() : v.toString();
          final gap = ((100 - total).abs() * 100).round() / 100;
          missing.add(('', 'Usage % adds up to ${fmt(total)}%: it must total exactly 100% (${fmt(gap)}% ${total < 100 ? 'still to give' : 'too much'})'));
        }
      }
      if (!have.any((h) => h.startsWith('max_cost_per_kg|'))) missing.add(('', 'Recipe cost at most'));
      if (mounted) setState(() => _missing = missing);
    } catch (_) {
      if (mounted) setState(() => _missing = const []); // the server still checks the recipe
    }
  }

  @override
  Widget build(BuildContext context) {
    final m = _missing;
    if (m == null) return const Center(child: CircularProgressIndicator());
    if (m.isEmpty) return widget.child;
    final groups = <String, List<String>>{};
    for (final (name, label) in m) {
      groups.putIfAbsent(name, () => []).add(label);
    }
    return RefreshIndicator(
      onRefresh: _check,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 16, 16, 32), children: [
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: const Color(0xFFFFF7EC), border: Border.all(color: const Color(0xFFF2C99A)), borderRadius: BorderRadius.circular(14)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Add These Rules To Continue To The Recipe',
                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: Color(0xFF8A5A1F))),
            const SizedBox(height: 4),
            Text('Every approved ingredient needs a Must Contain, a Usage % and a Cost At Most rule, the Usage % rules must add up to exactly 100%, and the product needs one overall recipe-cost rule.',
                style: TextStyle(fontSize: 13, color: AppColors.muted)),
            const SizedBox(height: 10),
            for (final e in groups.entries)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text.rich(TextSpan(children: [
                  TextSpan(text: e.key.isEmpty ? 'Whole recipe: ' : '${e.key}: ', style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.ink)),
                  TextSpan(text: e.value.join(' · '), style: const TextStyle(color: Color(0xFF8A5A1F))),
                ])),
              ),
            const SizedBox(height: 8),
            Row(children: [
              FilledButton(onPressed: () => DefaultTabController.of(context).animateTo(0), child: const Text('Go To Recipe Standards')),
              const SizedBox(width: 8),
              TextButton(onPressed: _check, child: const Text('Check Again')),
            ]),
          ]),
        ),
      ]),
    );
  }
}

class _RecipeTab extends StatelessWidget {
  const _RecipeTab({required this.productId, required this.onSaved, this.snapshot});

  final int productId;
  final VoidCallback onSaved;
  /// An earlier survey's recipe: the same view, read-only (no edit buttons).
  final Json? snapshot;

  @override
  Widget build(BuildContext context) {
    final readOnly = snapshot != null;
    return Loaded<Json>(
      load: () => readOnly ? Future.value(<String, dynamic>{'recipe': snapshot}) : OrgApi.recipeFull(productId),
      builder: (context, data, reload) {
        final recipe = asJson(data['recipe']);
        // Locked once a consumer responded to this version: only "Add new recipe version" then
        final locked = !readOnly && data['version_locked'] == true;
        final latest = intOf(data['latest_version']);
        final ingredients = asJsonList(recipe['ingredients']);
        Future<void> edit({bool newVersion = false}) async {
          final saved = await Navigator.of(context).push<bool>(
            MaterialPageRoute(builder: (_) => RecipeEditorPage(productId: productId, recipe: recipe, newVersion: newVersion, fromVersion: latest)),
          );
          if (saved == true) {
            await reload();
            onSaved();
          }
        }

        return ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
          children: [
            Text(
              readOnly
                  ? 'The recipe this survey tested (read-only).'
                  : 'The report\'s recommendations refer to these ingredients. Saving a change creates a new version and tells the research team.',
              style: TextStyle(color: AppColors.muted, height: 1.4),
            ),
            const SizedBox(height: 12),
            if (ingredients.isEmpty)
              Panel(
                child: Column(children: [
                  const EmptyNote(icon: Icons.menu_book_outlined, title: 'No recipe yet', text: 'Add how the product is made.'),
                  if (!readOnly) FilledButton.icon(onPressed: edit, icon: const Icon(Icons.add), label: const Text('Add recipe')),
                ]),
              )
            else ...[
              Panel(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Expanded(child: Text('Batch size', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink))),
                    if (!readOnly && !locked) TextButton(onPressed: edit, child: const Text('Edit')),
                  ]),
                  Text(str(recipe['batch_size'], 'Not set'), style: TextStyle(color: AppColors.ink2)),
                ]),
              ),
              const SizedBox(height: 8),
              Panel(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Ingredients · ${ingredients.length}', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                  const SizedBox(height: 6),
                  for (final i in ingredients)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 5),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text(str(i['name']), style: TextStyle(color: AppColors.ink, fontWeight: FontWeight.w600)),
                            if (str(i['notes']).isNotEmpty) Text(str(i['notes']), style: TextStyle(fontSize: 12, color: AppColors.muted)),
                          ]),
                        ),
                        Text('${str(i['quantity'])} ${str(i['unit'])}'.trim(), style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                      ]),
                    ),
                ]),
              ),
              const SizedBox(height: 8),
              // Costing (Cost per KG x Usage %), standards, attachments, earlier steps (read-only)
              if (!readOnly) RecipeExtrasView(productId: productId, canEdit: true)
              // An earlier version: its own Cost per KG and Cost in Use.
              else RecipeExtrasView(productId: productId, data: {'costing': snapshot!['_costing']}, costingOnly: true),
              const SizedBox(height: 8),
              if (str(recipe['process']).isNotEmpty) ...[
                const SizedBox(height: 8),
                Panel(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Production process', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                    const SizedBox(height: 4),
                    Text(str(recipe['process']), style: TextStyle(color: AppColors.ink2, height: 1.45)),
                  ]),
                ),
              ],
              if (str(recipe['notes']).isNotEmpty) ...[
                const SizedBox(height: 8),
                Panel(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Notes', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                    const SizedBox(height: 4),
                    Text(str(recipe['notes']), style: TextStyle(color: AppColors.ink2)),
                  ]),
                ),
              ],
              const SizedBox(height: 14),
              if (!readOnly && !locked) FilledButton.icon(onPressed: edit, icon: const Icon(Icons.edit_outlined), label: const Text('Edit recipe')),
              if (locked) ...[
                Text('Recipe v$latest is locked: consumers have responded to it. To change the recipe, add a new version.',
                    style: TextStyle(color: AppColors.muted)),
                const SizedBox(height: 8),
                FilledButton.icon(
                  onPressed: () => edit(newVersion: true),
                  icon: const Icon(Icons.add),
                  label: const Text('Add new recipe version'),
                ),
              ],
            ],
          ],
        );
      },
    );
  }
}

/// Full-screen recipe editor; saving creates a new recipe version on the server.
// ---------------------------------------------------------------- batch tolerance
// The ingredients weigh at least the batch size and at most a little more: each 100 kg band has
// its own % (the server checks the same: services/recipe_tools.batch_check).
const _toleranceBands = [(100, 2.0), (200, 1.8), (300, 1.6), (400, 1.5), (500, 1.4), (600, 1.3), (700, 1.2), (800, 1.1), (900, 1.0), (1000, 0.9)];
const _toleranceAbove = 0.8;

/// Units of measure and ingredient densities, from Master (GET /lov), as on the web and server:
/// each unit's factor to its base (kg or L) is Master > Measurement unit (extra.to_base, extra.base);
/// between kg and litres, each ingredient's density (kg per L) is Master > Ingredient (extra.density, 1 = water).
class RecipeUnits {
  RecipeUnits(Lov lov) {
    for (final u in lov.values('MEASUREMENT_UNIT')) {
      final f = u.extra['to_base'];
      if (f is num && f > 0) _units[u.code.toLowerCase()] = (f.toDouble(), '${u.extra['base'] ?? 'kg'}');
    }
    _spellings.forEach((spelling, code) {
      final hit = _units[code.toLowerCase()];
      if (hit != null) _units.putIfAbsent(spelling, () => hit);
    });
    for (final i in lov.values('INGREDIENT')) {
      final d = i.extra['density'];
      if (d is num && d > 0) {
        _density[_key(i.code)] = d.toDouble();
        _density[_key(i.label)] = d.toDouble();
      }
    }
  }

  static final empty = RecipeUnits(Lov.empty);

  // Other ways people write a master unit (the same list as the web's services/units.js).
  static const _spellings = {
    'kgs': 'kg', 'kilo': 'kg', 'kilos': 'kg', 'kilogram': 'kg', 'kilograms': 'kg', 'gm': 'g', 'gms': 'g', 'gram': 'g',
    'grams': 'g', 'milligram': 'mg', 'milligrams': 'mg', 'ug': 'µg', 'microgram': 'µg', 'micrograms': 'µg',
    't': 'MT', 'ton': 'MT', 'tons': 'MT', 'tonne': 'MT', 'tonnes': 'MT', 'ltr': 'L', 'ltrs': 'L', 'litre': 'L',
    'litres': 'L', 'liter': 'L', 'liters': 'L', 'millilitre': 'mL', 'milliliter': 'mL', 'ul': 'µL',
    'kilolitre': 'kL', 'kiloliter': 'kL',
  };
  final Map<String, (double, String)> _units = {};
  final Map<String, double> _density = {};

  static String _key(String s) => s.trim().replaceAll(RegExp(r'\s+'), ' ').toLowerCase();

  /// (factor to its base, base) of a unit, or null when it isn't a master unit.
  (double, String)? unit(String u) => _units[u.trim().toLowerCase()];

  /// `qty` `unit` of `ingredient` in `base` ("kg" or "L"), through its density between kg and L.
  double? inBase(double qty, String unit, String base, String ingredient) {
    final u = this.unit(unit);
    if (u == null) return null;
    final own = qty * u.$1;
    if (u.$2 == base) return own;
    final d = _density[_key(ingredient)] ?? 1.0;
    return base == 'L' ? own / d : own * d;
  }
}

/// 102 -> "102", 304.8 -> "304.8" (at most 3 decimals).
String _kg(double v) => (v * 1000).round() % 1000 == 0 ? '${v.round()}' : '${(v * 1000).round() / 1000}';

/// (checked, ok, message) for a batch size (quantity, unit) and (name, quantity, unit) rows, every
/// ingredient counted in the batch's unit (kg, or L for a batch in litres).
({bool checked, bool ok, String message}) batchCheck((double, String)? batchSize, Iterable<(String, String, String)> rows,
    RecipeUnits units) {
  final b = batchSize == null ? null : units.unit(batchSize.$2);
  final batch = b == null ? null : batchSize!.$1 * b.$1;
  final base = b?.$2 ?? 'kg';
  var total = 0.0;
  var weighed = false;
  for (final (name, qty, unit) in rows) {
    final q = double.tryParse(RegExp(r'-?\d+(?:\.\d+)?').firstMatch(qty.replaceAll(',', ''))?.group(0) ?? '');
    final amount = q == null ? null : units.inBase(q, unit.trim().isEmpty ? 'kg' : unit, base, name);
    if (name.trim().isNotEmpty && amount != null) {
      total += amount;
      weighed = true;
    }
  }
  final size = batch;
  if (size == null || size <= 0 || !weighed) return (checked: false, ok: true, message: '');
  final grams = (total * 1000).round(); // whole grams: no floating-point dust (0.1 + 0.2)
  final kg = grams / 1000;
  (int, double)? band;
  for (final b in _toleranceBands) {
    if (size <= b.$1) {
      band = b;
      break;
    }
  }
  final pct = band?.$2 ?? _toleranceAbove;
  final allowed = (size * (1 + pct / 100) * 1000).round() / 1000;
  final short = ((size - kg) * 1000).round() / 1000;
  final over = ((kg - allowed) * 1000).round() / 1000;
  final u = base;
  final bandText = band != null ? 'batches up to ${band.$1} $u' : 'batches over ${_toleranceBands.last.$1} $u';
  if (short <= 0 && over <= 0) {
    return (checked: true, ok: true, message: 'Ingredients total ${_kg(kg)} $u: within the ${_kg(size)} $u batch (up to ${_kg(allowed)} $u allowed, +$pct%).');
  }
  return (
    checked: true,
    ok: false,
    message: short > 0
        ? 'Ingredients total ${_kg(kg)} $u, ${_kg(short)} $u less than the ${_kg(size)} $u batch. '
            'Add ${_kg(short)} $u (up to ${_kg(allowed)} $u is allowed), or change the batch size.'
        : 'Ingredients total ${_kg(kg)} $u, more than the ${_kg(size)} $u batch allows: up to ${_kg(allowed)} $u '
            '(+$pct% tolerance for $bandText). Reduce the quantities or change the batch size.',
  );
}

class RecipeEditorPage extends StatefulWidget {
  const RecipeEditorPage({super.key, required this.productId, required this.recipe, this.newVersion = false, this.fromVersion = 0});

  final int productId;
  /// The recipe to start from: the current version (also for a new version: the whole previous one)
  final Json recipe;
  /// "Add new recipe version": saved as the next version (the previous one and its feedback are kept)
  final bool newVersion;
  final int fromVersion;

  @override
  State<RecipeEditorPage> createState() => _RecipeEditorPageState();
}

class _RecipeEditorPageState extends State<RecipeEditorPage> {
  String _rs(dynamic v) => AppCurrency.money(v);

  /// The new version's cost and profit against the current one; a version over the cost limit or
  /// below the minimum margin is released only after "Release anyway".
  Future<bool?> _confirmRelease(Json cmp) {
    final o = asJson(cmp['old']), n = asJson(cmp['new']);
    final warnings = asJsonList(cmp['warnings']);
    final needs = cmp['needs_approval'] == true;
    return showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Release recipe v${widget.fromVersion + 1}?'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Compared with v${widget.fromVersion}', style: TextStyle(color: AppColors.muted)),
          const SizedBox(height: 8),
          Text('Batch cost: ${_rs(o['batch_cost'])} → ${_rs(n['batch_cost'])}'),
          Text('Cost per kg: ${_rs(o['cost_per_kg'])} → ${_rs(n['cost_per_kg'])}'),
          if (n['margin_pct'] != null) Text('Margin: ${o['margin_pct'] ?? '—'}% → ${n['margin_pct']}%'),
          for (final w in warnings) ...[
            const SizedBox(height: 6),
            Text(str(w['message']), style: TextStyle(color: str(w['code']) == 'costs_incomplete' ? AppColors.muted : AppColors.neg)),
          ],
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.of(ctx).pop(true), child: Text(needs ? 'Release anyway' : 'Release')),
        ],
      ),
    );
  }

  late final TextEditingController _batch = TextEditingController(text: str(widget.recipe['batch_size']));
  late final TextEditingController _notes = TextEditingController(text: str(widget.recipe['notes']));
  late final TextEditingController _process = TextEditingController(text: str(widget.recipe['process']));
  final List<List<TextEditingController>> _ingredients = []; // name, quantity, unit, notes, cost per kg
  // Rows removed while editing: disposed when the editor closes (their fields may
  // still be on screen during the frame that removes them).
  final List<TextEditingController> _removed = [];
  bool _saving = false;
  String? _error;
  /// Recipe standards: the ingredients this recipe may use (empty = any ingredient may be typed).
  List<String> _approved = const [];
  /// Units and ingredient densities from Master (for the batch total).
  RecipeUnits _units = RecipeUnits.empty;
  // Recipe standards per ingredient: Usage % of the batch and Cost per KG (fill a row in).
  List<Json> _presets = const [];
  Json? _presetOf(String name) => _presets.where((p) => _k(str(p['ingredient'])) == _k(name)).firstOrNull;
  // The batch size in its own unit: the saved batch_qty/batch_unit, else the first "100 kg" in the text.
  (double, String)? get _batchSize {
    final q = widget.recipe['batch_qty'], u = str(widget.recipe['batch_unit']);
    if (q is num && q > 0 && u.isNotEmpty && _batch.text == str(widget.recipe['batch_size'])) return (q.toDouble(), u);
    final m = RegExp(r'(\d+(?:\.\d+)?)\s*([a-zA-Z]+)').firstMatch(_batch.text.replaceAll(',', ''));
    return m == null ? null : (double.parse(m.group(1)!), m.group(2)!);
  }

  String _fmt(double v) => v.toStringAsFixed(3).replaceAll(RegExp(r'\.?0+$'), '');

  /// Choosing an ingredient fills its Quantity (batch × Usage %) and Cost per KG from the
  /// recipe standards. Both stay editable.
  void _pick(int k, String name) {
    final row = _ingredients[k];
    row[0].text = name;
    final p = _presetOf(name);
    final pct = p?['usage_pct'], cpk = p?['cost_per_kg'], b = _batchSize;
    if (pct is num && b != null) {
      row[1].text = _fmt(b.$1 * pct / 100);
      row[2].text = b.$2;
    }
    if (cpk is num) row[4].text = _fmt(cpk.toDouble());
  }

  String _k(String s) => s.trim().toLowerCase();
  Set<String> get _used => {for (final r in _ingredients) if (r[0].text.trim().isNotEmpty) _k(r[0].text)};

  Future<void> _loadApproved() async {
    try {
      final lov = Lov.parse(await OrgApi.request('GET', '/lov'));
      if (mounted) setState(() => _units = RecipeUnits(lov));
    } catch (_) {
      // Offline: the server checks the batch again when the recipe is saved.
    }
    try {
      final full = await OrgApi.recipeFull(widget.productId);
      if (mounted) {
        setState(() {
          _approved = [for (final n in (full['approved_ingredients'] as List? ?? const [])) '$n'];
          _presets = asJsonList(full['presets']);
        });
      }
    } catch (_) {
      // Offline or older server: free typing as before.
    }
  }

  @override
  void initState() {
    super.initState();
    _loadApproved();
    for (final i in asJsonList(widget.recipe['ingredients'])) {
      _ingredients.add([for (final k in ['name', 'quantity', 'unit', 'notes', 'cost_per_kg']) TextEditingController(text: str(i[k]))]);
    }
    if (_ingredients.isEmpty) _addIngredient();
  }

  @override
  void dispose() {
    for (final c in [_batch, _notes, _process, ..._ingredients.expand((r) => r), ..._removed]) {
      c.dispose();
    }
    super.dispose();
  }

  void _addIngredient() => setState(() => _ingredients.add(List.generate(5, (_) => TextEditingController())));

  ({bool checked, bool ok, String message}) _check() =>
      batchCheck(_batchSize, [for (final r in _ingredients) (r[0].text, r[1].text, r[2].text)], _units);

  Future<void> _save() async {
    FocusManager.instance.primaryFocus?.unfocus(); // Save works with the keyboard open
    final check = _check();
    if (!check.ok) {
      setState(() => _error = check.message);
      return;
    }
    final names = [for (final r in _ingredients) if (r[0].text.trim().isNotEmpty) _k(r[0].text)];
    final dup = names.where((n) => names.where((m) => m == n).length > 1).firstOrNull;
    if (dup != null) {
      setState(() => _error = '“$dup” is in the recipe twice: add each ingredient once.');
      return;
    }
    String? t(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();
    final body = <String, dynamic>{
      'batch_size': t(_batch),
      'notes': t(_notes),
      'process': t(_process),
      'ingredients': [
        for (final r in _ingredients)
          if (r[0].text.trim().isNotEmpty)
            {
              'name': r[0].text.trim(),
              'quantity': t(r[1]),
              'unit': t(r[2]),
              'notes': t(r[3]),
              'cost_per_kg': double.tryParse(r[4].text.trim().replaceAll(',', '')),
            },
      ],
      'steps': [], // no Steps in new versions (earlier versions keep theirs, read-only)
      if (widget.newVersion) 'new_version': true,
    };
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      if (widget.newVersion) {
        // Is the new version still viable? The server's comparison with the current version
        final cmp = await OrgApi.compareRecipe(widget.productId, body);
        if (!mounted) return;
        final approved = await _confirmRelease(cmp);
        if (approved != true) return;
        body['approve_financials'] = asJson(cmp)['needs_approval'] == true;
      }
      final res = await OrgApi.saveRecipe(widget.productId, body);
      if (!mounted) return;
      showMessage(context, widget.newVersion
          ? 'Saved as recipe v${intOf(res['version'])}. Recipe v${widget.fromVersion} and its feedback are kept.'
          : res['version_updated_in_place'] == true
              ? 'Recipe v${intOf(res['version'])} updated (no consumer responses yet, so no new version).'
              : 'Recipe saved.');
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() {
        _saving = false;
        _error = '$e';
      });
    }
  }

  Widget _field(TextEditingController c, String label, {int lines = 1, String? hint, TextInputType? keyboard}) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: TextField(
            controller: c,
            minLines: lines,
            maxLines: lines == 1 ? 1 : 4,
            keyboardType: keyboard,
            decoration: InputDecoration(labelText: label, hintText: hint)),
      );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.bg,
      appBar: AppBar(title: Text(widget.newVersion ? 'New recipe v${widget.fromVersion + 1}' : 'Edit recipe')),
      // The Save bar is part of the body (not bottomNavigationBar), so it stays above
      // the keyboard: the body shrinks to the space the keyboard leaves.
      body: Column(children: [
        Expanded(
          child: ListView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        children: [
          _field(_batch, 'Batch size', hint: '100 kg batch = about 1000 servings of 100 g'),
          _section('Ingredients'),
          for (var k = 0; k < _ingredients.length; k++)
            Panel(
              padding: const EdgeInsets.fromLTRB(12, 12, 4, 4),
              child: Column(children: [
                Row(children: [
                  Expanded(
                    child: _approved.isEmpty
                        ? _field(_ingredients[k][0], 'Ingredient ${k + 1}')
                        // Recipe standards list the approved ingredients: choose one, each only once.
                        : Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: SearchDropdownField<String>(
                              isExpanded: true,
                              value: _ingredients[k][0].text.trim().isEmpty ? null : _ingredients[k][0].text.trim(),
                              decoration: InputDecoration(labelText: 'Ingredient ${k + 1}'),
                              items: [
                                // Only ingredients not yet in the recipe (and this row's own one).
                                for (final n in _approved)
                                  if (!_used.contains(_k(n)) || _k(n) == _k(_ingredients[k][0].text))
                                    DropdownMenuItem(value: n, child: Text(n)),
                                if (_ingredients[k][0].text.trim().isNotEmpty && !_approved.any((n) => _k(n) == _k(_ingredients[k][0].text)))
                                  DropdownMenuItem(value: _ingredients[k][0].text.trim(), child: Text('${_ingredients[k][0].text.trim()} (not approved)')),
                              ],
                              onChanged: (v) => setState(() => _pick(k, v ?? '')),
                            ),
                          ),
                  ),
                  IconButton(
                    tooltip: 'Remove ingredient',
                    onPressed: () => setState(() => _removed.addAll(_ingredients.removeAt(k))),
                    icon: Icon(Icons.close, color: AppColors.muted),
                  ),
                ]),
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: Row(children: [
                    Expanded(child: _field(_ingredients[k][1], 'Quantity')),
                    const SizedBox(width: 8),
                    Expanded(child: _field(_ingredients[k][2], 'Unit', hint: 'kg, g, ml, %')),
                    const SizedBox(width: 8),
                    Expanded(child: _field(_ingredients[k][4], 'Cost per KG (${AppCurrency.symbol})', hint: '45', keyboard: const TextInputType.numberWithOptions(decimal: true))),
                  ]),
                ),
                Padding(padding: const EdgeInsets.only(right: 8), child: _field(_ingredients[k][3], 'Why it\'s there (optional)')),
                if (_presetOf(_ingredients[k][0].text) case final p?)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(4, 0, 8, 8),
                    child: Text(
                      'From the recipe standards: ${[
                        if (p['usage_pct'] is num) '${_fmt((p['usage_pct'] as num).toDouble())}% of the batch${_batchSize == null ? ' (enter the batch size to fill the quantity)' : ''}',
                        if (p['cost_per_kg'] is num) '${AppCurrency.symbol}${_fmt((p['cost_per_kg'] as num).toDouble())} per kg',
                      ].join(' · ')} · you can change both.',
                      style: const TextStyle(color: AppColors.steel, fontSize: 12.5),
                    ),
                  ),
              ]),
            ),
          Wrap(spacing: 8, children: [
            TextButton.icon(
              onPressed: _approved.isNotEmpty && _approved.every((n) => _used.contains(_k(n))) ? null : _addIngredient,
              icon: const Icon(Icons.add),
              label: const Text('Add ingredient'),
            ),
          ]),
          _section('Production process'),
          _field(_process, 'Write the process step by step (optional; files can be attached too)', lines: 6),
          _section('Notes'),
          _field(_notes, 'Storage, shelf life, packaging (optional)', lines: 3),
          if (_error != null) Text(_error!, style: TextStyle(color: AppColors.neg)),
        ],
      ),
        ),
        // Ingredients total against the batch size, updated while typing
        AnimatedBuilder(
          animation: Listenable.merge([_batch, for (final r in _ingredients) ...r.take(3)]),
          builder: (context, _) {
            final check = _check();
            if (!check.checked) return const SizedBox.shrink();
            return Container(
              width: double.infinity,
              margin: const EdgeInsets.fromLTRB(16, 6, 16, 0),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: check.ok ? AppColors.posSoft : AppColors.negSoft,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(check.message,
                  style: TextStyle(fontSize: 13, height: 1.35, color: check.ok ? AppColors.pos : AppColors.neg,
                      fontWeight: check.ok ? FontWeight.w500 : FontWeight.w700)),
            );
          },
        ),
        SafeArea(
          top: false,
          bottom: MediaQuery.viewInsetsOf(context).bottom == 0, // keyboard open: sit right on it
          minimum: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: SizedBox(
            width: double.infinity,
            child: FilledButton(
              onPressed: _saving ? null : _save,
              child: Text(_saving ? 'Saving…' : 'Save as a new version'),
            ),
          ),
        ),
      ]),
    );
  }
}

// ---------------------------------------------------------------- survey questions

const _typeLabels = {
  'rating': 'Rating 1–5',
  'yes_no': 'Yes / No',
  'single_choice': 'Single choice (one answer)',
  'multiple_choice': 'Multiple choice (many answers)',
  'preference': 'Preference (Sample A vs B)',
  'text': 'Text answer',
};
const _optionTypes = {'single_choice', 'multiple_choice', 'preference'};

/// Question types from Master (GET /lov QUESTION_TYPE): built-in and added ones, with the built-in
/// type each added one works like. Falls back to the six built-in types until the lists load.
class _QuestionTypes {
  _QuestionTypes._();
  // Labels of saved questions (built-in names until Master loads; display only).
  static final labels = Map<String, String>.of(_typeLabels);
  static final base = <String, String>{};
  /// The dropdown's choices: exactly Master > Question type (empty until it loads; nothing written in the code).
  static final choices = <String, String>{};

  static Future<void> load() async {
    try {
      final lov = Lov.parse(await OrgApi.request('GET', '/lov'));
      final values = lov.values('QUESTION_TYPE');
      if (values.isEmpty) return;
      labels
        ..clear()
        ..addEntries(values.where((v) => v.code.isNotEmpty).map((v) => MapEntry(v.code, v.label)));
      choices
        ..clear()
        ..addEntries(values.where((v) => v.code.isNotEmpty).map((v) => MapEntry(v.code, v.label)));
      base
        ..clear()
        ..addEntries(values.where((v) => v.behavesLike != null).map((v) => MapEntry(v.code, v.behavesLike!)));
    } catch (_) {
      // Offline or older server: keep the built-in list.
    }
  }

  static String baseOf(String code) => base[code] ?? code;
  static String labelOf(Json q) {
    final name = str(q['type_code']) == 'other' && str(q['type_label']).isNotEmpty
        ? 'Other: ${str(q['type_label'])}'
        : labels[str(q['type_code'])] ?? labels[str(q['question_type'])] ?? _typeLabels[str(q['question_type'])] ?? str(q['question_type']);
    return q['allow_other'] == true ? '$name + Other' : name;
  }
}

class ProductQuestionsTab extends StatelessWidget {
  const ProductQuestionsTab({required this.productId, this.snapshot});

  final int productId;
  /// The questions an earlier survey asked: the same view, read-only.
  final List<Json>? snapshot;

  @override
  Widget build(BuildContext context) {
    final readOnly = snapshot != null;
    return Loaded<List<Json>>(
      load: () => readOnly ? Future.value(snapshot!) : OrgApi.questions(productId),
      builder: (context, all, reload) {
        final qs = readOnly
            ? all
            : (all.where((q) => q['is_active'] != false).toList()..sort((a, b) => intOf(a['position']).compareTo(intOf(b['position']))));
        final n = qs.length;
        final (tone, status) = n < 5
            ? ('warn', '$n of 5–10 questions · add ${5 - n} more before it can be surveyed')
            : n > 10
                ? ('warn', '$n questions · at most 10 can be asked')
                : ('ok', '$n of 5–10 questions · ready for surveys');

        Future<void> run(Future<void> Function() action, String done) async {
          try {
            await action();
            await reload();
            if (context.mounted) showMessage(context, done);
          } catch (e) {
            if (context.mounted) showMessage(context, '$e', error: true);
          }
        }

        Future<void> move(int index, int by) => run(() async {
              final ids = qs.map((q) => intOf(q['id'])).toList();
              final id = ids.removeAt(index);
              ids.insert(index + by, id);
              await OrgApi.reorderQuestions(productId, ids);
            }, 'Order saved.');

        Future<void> edit([Json? q]) async {
          final saved = await showModalBottomSheet<bool>(
            context: context,
            isScrollControlled: true,
            useSafeArea: true,
            builder: (_) => QuestionEditorSheet(productId: productId, question: q),
          );
          if (saved == true) {
            await reload();
            if (context.mounted) showMessage(context, q == null ? 'Question added. Survey persons see it straight away.' : 'Question saved.');
          }
        }

        return ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
          children: [
            Text(
              readOnly
                  ? 'The questions this survey asked, in this order (read-only).'
                  : 'Survey persons ask these questions, in this order. Keep them the same between surveys you want to compare.',
              style: TextStyle(color: AppColors.muted, height: 1.4),
            ),
            const SizedBox(height: 10),
            if (!readOnly) Align(alignment: Alignment.centerLeft, child: Pill(status, tone: tone)),
            const SizedBox(height: 10),
            for (var k = 0; k < qs.length; k++) ...[
              Panel(
                padding: const EdgeInsets.fromLTRB(12, 10, 4, 10),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  CircleAvatar(
                    radius: 12,
                    backgroundColor: AppColors.brandSoft,
                    child: Text('${k + 1}', style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w800, color: AppColors.brand)),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(str(qs[k]['text']), style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.ink)),
                      const SizedBox(height: 3),
                      Text(
                        [
                          _QuestionTypes.labelOf(qs[k]),
                          if (qs[k]['required'] == true) 'required',
                          if (qs[k]['options'] is List) (qs[k]['options'] as List).join(' / '),
                          if (readOnly && qs[k]['still_asked'] == false) 'no longer asked',
                        ].join(' · '),
                        style: TextStyle(fontSize: 12, color: AppColors.muted),
                      ),
                    ]),
                  ),
                  if (!readOnly) PopupMenuButton<String>(
                    tooltip: 'Question actions',
                    onSelected: (a) async {
                      if (a == 'edit') await edit(qs[k]);
                      if (a == 'up') await move(k, -1);
                      if (a == 'down') await move(k, 1);
                      if (a == 'remove') {
                        final ok = await confirmAction(
                          context,
                          title: 'Remove this question?',
                          message: 'New surveys won\'t ask it. Answers already collected are kept.',
                          confirmLabel: 'Remove',
                          cancelLabel: 'Keep',
                        );
                        if (ok) await run(() => OrgApi.removeQuestion(intOf(qs[k]['id'])), 'Question removed.');
                      }
                    },
                    itemBuilder: (_) => [
                      const PopupMenuItem(value: 'edit', child: Text('Edit')),
                      if (k > 0) const PopupMenuItem(value: 'up', child: Text('Move up')),
                      if (k < qs.length - 1) const PopupMenuItem(value: 'down', child: Text('Move down')),
                      const PopupMenuItem(value: 'remove', child: Text('Remove')),
                    ],
                  ),
                ]),
              ),
              const SizedBox(height: 8),
            ],
            const SizedBox(height: 6),
            FilledButton.icon(onPressed: () => edit(), icon: const Icon(Icons.add), label: const Text('Add question')),
          ],
        );
      },
    );
  }
}

class QuestionEditorSheet extends StatefulWidget {
  const QuestionEditorSheet({super.key, required this.productId, this.question});

  final int productId;
  final Json? question;

  @override
  State<QuestionEditorSheet> createState() => _QuestionEditorSheetState();
}

class _QuestionEditorSheetState extends State<QuestionEditorSheet> {
  late final TextEditingController _text = TextEditingController(text: str(widget.question?['text']));
  late final TextEditingController _options = TextEditingController(
    text: widget.question?['options'] is List ? (widget.question!['options'] as List).join('\n') : '',
  );
  // The chosen type: a built-in code or one added in Master (its behaviour: _QuestionTypes.baseOf).
  late String _type = (_QuestionTypes.labels.containsKey(str(widget.question?['type_code'])))
      ? str(widget.question?['type_code'])
      : str(widget.question?['question_type'], 'rating');
  String get _base => _QuestionTypes.baseOf(_type);

  @override
  void initState() {
    super.initState();
    _QuestionTypes.load().then((_) { if (mounted) setState(() {}); });
  }
  late bool _required = widget.question?['required'] != false;
  // Answer type "Other": the answer type written for this question.
  late final TextEditingController _typeLabel = TextEditingController(text: str(widget.question?['type_label']));
  // Choice / Multiple choice: also offer "Other (please specify)".
  late bool _allowOther = widget.question?['allow_other'] == true;
  bool get _canOfferOther => _base == 'single_choice' || _base == 'multiple_choice';
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _text.dispose();
    _options.dispose();
    _typeLabel.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final options = _options.text.split('\n').map((s) => s.trim()).where((s) => s.isNotEmpty).toList();
    if (_text.text.trim().length < 5) {
      setState(() => _error = 'Write the question (at least 5 characters).');
      return;
    }
    if ((_base == 'single_choice' || _base == 'multiple_choice') && options.length < 2) {
      setState(() => _error = 'Add at least two answer options, one per line.');
      return;
    }
    if (_type == 'other' && _typeLabel.text.trim().length < 2) {
      setState(() => _error = 'Write the answer type, e.g. Age in years.');
      return;
    }
    final body = <String, dynamic>{
      'text': _text.text.trim(),
      'question_type': _type,
      'required': _required,
      'type_label': _type == 'other' ? _typeLabel.text.trim() : null,
      'allow_other': _canOfferOther && _allowOther,
      'options': _optionTypes.contains(_base) ? (_base == 'preference' && options.isEmpty ? null : options) : null,
    };
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      if (widget.question == null) {
        await OrgApi.addQuestion(widget.productId, body);
      } else {
        await OrgApi.updateQuestion(intOf(widget.question!['id']), body);
      }
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() {
        _saving = false;
        _error = '$e';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 8, 20, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: SingleChildScrollView(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text(widget.question == null ? 'Add a question' : 'Edit question',
              style: TextStyle(fontFamily: kDisplayFont, fontSize: 18, fontWeight: FontWeight.w800, color: AppColors.ink)),
          const SizedBox(height: 14),
          TextField(controller: _text, minLines: 2, maxLines: 4, decoration: const InputDecoration(labelText: 'Question')),
          const SizedBox(height: 12),
          SearchDropdownField<String>(
            isExpanded: true,
            value: _type,
            decoration: const InputDecoration(labelText: 'Answer type'),
            // Only Master > Question type; a saved question keeps its own type even if Master dropped it.
            items: [
              for (final e in _QuestionTypes.choices.entries) DropdownMenuItem(value: e.key, child: Text(e.value)),
              if (!_QuestionTypes.choices.containsKey(_type))
                DropdownMenuItem(value: _type, child: Text(_QuestionTypes.labels[_type] ?? _typeLabels[_type] ?? _type)),
            ],
            onChanged: (v) => setState(() => _type = v ?? 'rating'),
          ),
          if (_optionTypes.contains(_base)) ...[
            const SizedBox(height: 12),
            TextField(
              controller: _options,
              minLines: _base == 'preference' ? 2 : 3,
              maxLines: 6,
              decoration: InputDecoration(
                labelText: _base == 'preference' ? 'The two samples (empty = Sample A, Sample B)' : 'Answer options',
                hintText: _base == 'preference' ? 'Sample A\nSample B' : 'One per line',
              ),
            ),
          ],
          if (_type == 'other') ...[
            const SizedBox(height: 12),
            TextField(
              controller: _typeLabel,
              maxLength: 80,
              decoration: const InputDecoration(
                labelText: 'Write the answer type',
                hintText: 'e.g. Age in years, Favourite brand',
                helperText: 'The respondent answers in their own words.',
              ),
            ),
          ],
          if (_canOfferOther)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              value: _allowOther,
              onChanged: (v) => setState(() => _allowOther = v),
              title: const Text('Add an “Other (please specify)” option'),
            ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _required,
            onChanged: (v) => setState(() => _required = v),
            title: const Text('Required'),
          ),
          if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(_error!, style: TextStyle(color: AppColors.neg))),
          FilledButton(onPressed: _saving ? null : _save, child: Text(_saving ? 'Saving…' : (widget.question == null ? 'Add question' : 'Save'))),
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('Cancel')),
        ]),
      ),
    );
  }
}

// ---------------------------------------------------------------- rounds

class _RoundsTab extends StatelessWidget {
  const _RoundsTab({required this.productId, required this.detail, required this.onChanged});

  final int productId;
  final Json detail;
  final Future<void> Function() onChanged;

  @override
  Widget build(BuildContext context) {
    final live = asJson(detail['live_round']);
    final rounds = asJsonList(detail['rounds'])..sort((a, b) => intOf(b['number']).compareTo(intOf(a['number'])));
    final past = rounds.where((r) => str(r['status']) != 'live').toList();
    final canStart = detail['can_start_round'] == true;

    // Surveys start from the project of the recipe version, where its readiness is checked
    Future<void> start() async {
      await openProjectFor(context, productId, intOf(detail['latest_version']));
      await onChanged();
    }

    Future<void> end() async {
      final n = intOf(live['number']);
      final ok = await confirmAction(
        context,
        title: 'End Survey $n?',
        message: 'No new responses will join it. Its report keeps the ${intOf(live['done'])} responses collected so far.',
        confirmLabel: 'End survey',
        cancelLabel: 'Keep collecting',
      );
      if (!ok) return;
      try {
        await OrgApi.endRound(productId, n);
        await onChanged();
        if (context.mounted) showMessage(context, 'Survey $n ended.');
      } catch (e) {
        if (context.mounted) showMessage(context, '$e', error: true);
      }
    }

    // A survey started by mistake: the latest one, while nobody has answered it.
    final latestNumber = rounds.isEmpty ? null : intOf(rounds.first['number']);
    Future<void> remove(Json r) async {
      final n = intOf(r['number']);
      final ok = await confirmAction(
        context,
        title: 'Delete Survey $n?',
        message: 'Survey $n has no responses yet. It is removed with its action plans and team assignments; '
            'the recipe and its versions stay.',
        confirmLabel: 'Delete',
        cancelLabel: 'Keep it',
      );
      if (!ok) return;
      try {
        await OrgApi.deleteRound(productId, n);
        await onChanged();
        if (context.mounted) showMessage(context, 'Survey $n was deleted.');
      } catch (e) {
        if (context.mounted) showMessage(context, '$e', error: true);
      }
    }

    Widget card(Json r, {bool isLive = false}) {
      final done = intOf(r['done']), target = intOf(r['target']);
      return Panel(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text('Survey ${intOf(r['number'])}', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5, color: AppColors.ink))),
            Pill(isLive ? 'Collecting' : (str(r['closed_reason']) == 'ended' ? 'Ended' : 'Complete'), tone: isLive ? 'ok' : 'muted'),
          ]),
          const SizedBox(height: 4),
          Text(
            [
              'Recipe v${intOf(r['recipe_version'])}',
              if (asJson(r['project'])['code'] != null) '${asJson(r['project'])['code']}',
              '$done submitted of $target · ${(target - done).clamp(0, target)} remaining',
              if (str(r['started_at']).isNotEmpty) 'from ${str(r['started_at']).substring(0, 10)}',
              if (numOrNull(r['rating']) != null) '${ratingText(r['rating'])} ★',
              if (str(r['note']).isNotEmpty) '“${str(r['note'])}”',
            ].join(' · '),
            style: TextStyle(fontSize: 12.5, color: AppColors.muted),
          ),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: target <= 0 ? 0 : (done / target).clamp(0, 1).toDouble(),
              minHeight: 7,
              backgroundColor: AppColors.line,
              color: AppColors.brand,
            ),
          ),
          if (isLive || (intOf(r['number']) == latestNumber && done == 0)) ...[
            const SizedBox(height: 10),
            Wrap(spacing: 8, runSpacing: 8, children: [
              if (isLive) OutlinedButton(onPressed: end, child: const Text('End survey')),
              if (intOf(r['number']) == latestNumber && done == 0)
                OutlinedButton(
                  onPressed: () => remove(r),
                  style: OutlinedButton.styleFrom(foregroundColor: AppColors.neg),
                  child: const Text('Delete'),
                ),
            ]),
          ],
        ]),
      );
    }

    return RefreshIndicator(
      onRefresh: onChanged,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
        children: [
          Text(
            'A survey is one batch of consumer responses for one recipe version. Start a new survey after changing the recipe, then compare.',
            style: TextStyle(color: AppColors.muted, height: 1.4),
          ),
          const SizedBox(height: 12),
          if (live.isNotEmpty) ...[card(live, isLive: true), const SizedBox(height: 8)],
          for (final r in past) ...[card(r), const SizedBox(height: 8)],
          if (rounds.isEmpty) const EmptyNote(icon: Icons.flag_outlined, title: 'No surveys yet', text: 'Start the first survey to collect consumer feedback.'),
          const SizedBox(height: 6),
          if (live.isEmpty && asJsonList(detail['standards_failed']).isNotEmpty) ...[
            StandardsBlocked(failures: asJsonList(detail['standards_failed']), version: intOf(detail['latest_version'])),
            const SizedBox(height: 8),
          ],
          FilledButton.icon(onPressed: canStart ? start : null, icon: const Icon(Icons.play_arrow_rounded), label: const Text('Open project to start')),
          if (!canStart && live.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text('Survey ${intOf(live['number'])} is collecting. End it to start a new one.',
                  textAlign: TextAlign.center, style: TextStyle(fontSize: 12.5, color: AppColors.muted)),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- compare

/// Two rounds side by side with the recipe changes (organization's Compare tab and
/// the admin's "Compare rounds"; /org/products/{id}/compare is open to admins too).
class RoundCompareView extends StatefulWidget {
  const RoundCompareView({super.key, required this.productId});

  final int productId;

  @override
  State<RoundCompareView> createState() => _RoundCompareViewState();
}

class _RoundCompareViewState extends State<RoundCompareView> {
  // Separate surveys (Survey 1 and Survey 2 may test the same recipe); never a survey with itself.
  List<int>? _picked; // null: the two latest
  int? get _a => _picked != null && _picked!.length >= 2 ? _picked![0] : null;
  int? get _b => _picked != null && _picked!.length >= 2 ? _picked![1] : null;

  @override
  Widget build(BuildContext context) {
    return Loaded<Json>(
      key: ValueKey('compare-${_picked?.join(',')}'),
      load: () => _picked != null && _picked!.length < 2
          ? OrgApi.compare(widget.productId).then((d) => {...d, 'need_two': true})
          : OrgApi.compare(widget.productId, a: _a, b: _b, surveys: _picked),
      builder: (context, data, reload) {
        if (data['enough_rounds'] != true) {
          return ListView(children: const [
            EmptyNote(
              icon: Icons.compare_arrows,
              title: 'Compare needs two surveys',
              text: 'Start a second survey (for example after changing the recipe) to compare them side by side.',
            ),
          ]);
        }
        final rounds = asJsonList(data['rounds']);
        final a = asJson(data['a']), b = asJson(data['b']);
        final picked = _picked ?? [intOf(a['number']), intOf(b['number'])];
        final chips = Wrap(spacing: 6, runSpacing: 6, children: [
          for (final r in rounds)
            FilterChip(
              label: Text('Survey ${intOf(r['number'])} · v${intOf(r['recipe_version'])}'
                  '${asJson(r['project'])['code'] != null ? ' · ${asJson(r['project'])['code']}' : ''}'),
              selected: picked.contains(intOf(r['number'])),
              onSelected: (on) => setState(() {
                final next = [...picked];
                on ? next.add(intOf(r['number'])) : next.remove(intOf(r['number']));
                next.sort();
                _picked = next;
              }),
            ),
        ]);
        if (data['need_two'] == true) {
          return ListView(padding: const EdgeInsets.all(16), children: [
            chips,
            const SizedBox(height: 12),
            Text('Choose at least two different surveys.', style: TextStyle(color: AppColors.muted)),
          ]);
        }
        final many = asJsonList(data['surveys']);
        if (picked.length > 2 && many.isNotEmpty) {
          String v(dynamic x, [String suffix = '']) => x == null ? '—' : '${numOrNull(x) is double ? (numOrNull(x) as double).toStringAsFixed(1) : x}$suffix';
          return ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 28), children: [
            chips,
            const SizedBox(height: 12),
            for (final s in many)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Panel(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Survey ${intOf(s['number'])} · Recipe v${intOf(s['recipe_version'])}',
                        style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                    const SizedBox(height: 4),
                    Text('Submitted responses ${v(asJson(s['numbers'])['consumers'])} · Rating ${v(asJson(s['numbers'])['rating'])} · '
                        'Positive ${v(asJson(s['numbers'])['positive_pct'], '%')} · Negative ${v(asJson(s['numbers'])['negative_pct'], '%')}',
                        style: TextStyle(color: AppColors.ink2)),
                  ]),
                ),
              ),
            Text("Each survey keeps its own responses; surveys of the same recipe aren't merged.", style: TextStyle(fontSize: 12.5, color: AppColors.muted)),
          ]);
        }
        final na = asJson(a['numbers']), nb = asJson(b['numbers']);
        final changes = (data['recipe_changes'] is List ? data['recipe_changes'] as List : const []).map((e) => '$e').toList();

        TableRow row(String label, dynamic x, dynamic y, {String suffix = '', bool higherIsBetter = true}) {
          final dx = numOrNull(x), dy = numOrNull(y);
          final better = dx != null && dy != null && dy != dx && ((dy > dx) == higherIsBetter);
          final worse = dx != null && dy != null && dy != dx && !better;
          String f(num? v) => v == null ? '—' : (v is int || v == v.roundToDouble() ? '${v.round()}$suffix' : '${v.toStringAsFixed(1)}$suffix');
          return TableRow(children: [
            Padding(padding: const EdgeInsets.symmetric(vertical: 7), child: Text(label, style: TextStyle(color: AppColors.ink2))),
            Padding(padding: const EdgeInsets.symmetric(vertical: 7), child: Text(f(dx), textAlign: TextAlign.right, style: TextStyle(color: AppColors.ink))),
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 7),
              child: Text(f(dy),
                  textAlign: TextAlign.right,
                  style: TextStyle(
                    fontWeight: FontWeight.w800,
                    color: better ? AppColors.pos : (worse ? AppColors.neg : AppColors.ink),
                  )),
            ),
          ]);
        }

        final optional = <TableRow>[
          if (na['would_buy_pct'] != null || nb['would_buy_pct'] != null) row('Would buy', na['would_buy_pct'], nb['would_buy_pct'], suffix: '%'),
          if (na['preferred_pct'] != null || nb['preferred_pct'] != null) row('Preferred', na['preferred_pct'], nb['preferred_pct'], suffix: '%'),
          if (na['top_score_pct'] != null || nb['top_score_pct'] != null) row('Top score', na['top_score_pct'], nb['top_score_pct'], suffix: '%'),
          if (na['ideal_price'] != null || nb['ideal_price'] != null) row('Ideal price', na['ideal_price'], nb['ideal_price']),
        ];

        return ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
          children: [
            chips,
            const SizedBox(height: 12),
            Panel(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(str(data['headline'], 'Survey ${intOf(a['number'])} and Survey ${intOf(b['number'])}'),
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5, color: AppColors.ink)),
                const SizedBox(height: 8),
                Table(
                  columnWidths: const {0: FlexColumnWidth(2), 1: FlexColumnWidth(1), 2: FlexColumnWidth(1)},
                  children: [
                    TableRow(children: [
                      const SizedBox(),
                      Text('Survey ${intOf(a['number'])}', textAlign: TextAlign.right, style: TextStyle(fontSize: 12, color: AppColors.muted)),
                      Text('Survey ${intOf(b['number'])}', textAlign: TextAlign.right, style: TextStyle(fontSize: 12, color: AppColors.muted)),
                    ]),
                    row('Consumers', na['consumers'], nb['consumers']),
                    row('Average rating', na['rating'], nb['rating']),
                    row('Positive consumers', na['positive_pct'], nb['positive_pct'], suffix: '%'),
                    row('Negative consumers', na['negative_pct'], nb['negative_pct'], suffix: '%', higherIsBetter: false),
                    ...optional,
                  ],
                ),
              ]),
            ),
            const SizedBox(height: 8),
            Panel(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Recipe used: v${intOf(a['recipe_version'])} → v${intOf(b['recipe_version'])}',
                    style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
                const SizedBox(height: 6),
                if (data['same_recipe'] == true)
                  Text('Both surveys used the same recipe.', style: TextStyle(color: AppColors.muted))
                else
                  for (final c in changes) _bullet(c),
              ]),
            ),
          ],
        );
      },
    );
  }
}


/// Recipe standards that stop a survey round from starting (web: OrgPortal.jsx
/// StandardsBlocked). Every applicable standard must be met; the server checks again
/// on every start and there is no override.
class StandardsBlocked extends StatelessWidget {
  const StandardsBlocked({super.key, required this.failures, this.version = 0});

  final List<Map<String, dynamic>> failures;
  final int version;

  @override
  Widget build(BuildContext context) {
    final n = failures.length;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.negSoft,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AppColors.neg),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text("A survey can't start: $n recipe standard${n == 1 ? ' is' : 's are'} not met${version > 0 ? ' by recipe v$version' : ''}.",
            style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.neg)),
        const SizedBox(height: 4),
        Text('Change the recipe (or the standard) until every standard is met.', style: TextStyle(color: AppColors.ink, fontSize: 13)),
        for (final f in failures) ...[
          const Divider(height: 18),
          Text(str(f['name']), style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.ink)),
          Text('Ingredient: ${str(f['ingredient'], 'Whole recipe')}', style: TextStyle(fontSize: 13, color: AppColors.muted)),
          Text('Expected: ${str(f['expected'])}', style: TextStyle(fontSize: 13, color: AppColors.muted)),
          Text('Actual: ${str(f['actual'])}', style: TextStyle(fontSize: 13, color: AppColors.muted)),
          Text(str(f['reason']), style: TextStyle(fontSize: 13, color: AppColors.neg)),
        ],
      ]),
    );
  }
}

/// Recipe standards: the ingredients this product's recipe may use. Once listed, the recipe editor
/// offers only these (each once) and the server refuses others (PUT /products/{id}/approved-ingredients).
class ApprovedIngredientsPanel extends StatefulWidget {
  const ApprovedIngredientsPanel({super.key, required this.productId});

  final int productId;

  @override
  State<ApprovedIngredientsPanel> createState() => _ApprovedIngredientsPanelState();
}

class _ApprovedIngredientsPanelState extends State<ApprovedIngredientsPanel> {
  List<String> _list = const [];
  Set<String> _inRecipe = const {};
  final _text = TextEditingController();
  bool _busy = false;
  String? _error;

  String _k(String s) => s.trim().toLowerCase();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final full = await OrgApi.recipeFull(widget.productId);
      if (!mounted) return;
      setState(() {
        _list = [for (final n in (full['approved_ingredients'] as List? ?? const [])) '$n'];
        _inRecipe = {for (final i in asJsonList(asJson(full['recipe'])['ingredients'])) _k(str(i['name']))};
      });
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _save(List<String> next) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await OrgApi.request('PUT', '/products/${widget.productId}/approved-ingredients', body: {'ingredients': next});
      if (mounted) setState(() => _list = [for (final n in (r['ingredients'] as List? ?? const [])) '$n']);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Same as the web: an ingredient with rules in Configured Rules can't be removed until those rules
  /// are removed; otherwise the removal is confirmed first.
  Future<void> _remove(String n) async {
    List<Json> rules = const [];
    try {
      final r = await OrgApi.request('GET', '/recipe-standards?product_id=${widget.productId}');
      rules = [for (final s in asJsonList(r['standards'])) if (_k(str(s['ingredient'])) == _k(n)) s];
    } catch (_) {}
    if (!mounted) return;
    if (rules.isNotEmpty) {
      final names = rules.map((s) => '“${str(s['name'])}”').join(', ');
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Remove the rules for $n first'),
          content: Text('$n still has ${rules.length == 1 ? 'a rule' : '${rules.length} rules'} in Configured Rules: $names. '
              'Remove ${rules.length == 1 ? 'that rule' : 'those rules'}, then remove the ingredient.'),
          actions: [FilledButton(onPressed: () => Navigator.pop(ctx), child: const Text('OK'))],
        ),
      );
      return;
    }
    final ok = await confirmAction(context,
        title: 'Remove “$n”?',
        message: _inRecipe.contains(_k(n))
            ? 'The current recipe uses it: the next recipe version must leave it out.'
            : '$n will no longer be approved for this product.',
        confirmLabel: 'Remove',
        cancelLabel: 'Keep');
    if (!ok) return;
    _save(_list.where((a) => a != n).toList());
  }

  void _add() {
    final names = _text.text.split(RegExp(r'[,\n]')).map((n) => n.trim()).where((n) => n.isNotEmpty);
    final fresh = names.where((n) => !_list.any((a) => _k(a) == _k(n))).toList();
    _text.clear();
    if (fresh.isNotEmpty) _save([..._list, ...fresh]);
  }

  @override
  Widget build(BuildContext context) {
    return Panel(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Approved Ingredients (${_list.length})', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5, color: AppColors.ink)),
        const SizedBox(height: 4),
        Text(
          _list.isEmpty
              ? 'No list yet: any ingredient can be typed in the recipe. Add ingredients to limit the recipe to them.'
              : 'The recipe can use only these ingredients, each once.',
          style: TextStyle(fontSize: 13, color: AppColors.muted),
        ),
        const SizedBox(height: 8),
        Wrap(spacing: 6, runSpacing: 6, children: [
          for (final n in _list)
            InputChip(
              label: Text(_inRecipe.contains(_k(n)) ? '$n · in recipe' : n),
              onDeleted: _busy ? null : () => _remove(n),
            ),
        ]),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(
            child: TextField(
              controller: _text,
              onSubmitted: (_) => _add(),
              decoration: const InputDecoration(labelText: 'Add ingredients', hintText: 'Sugar, Salt, Turmeric Powder', isDense: true),
            ),
          ),
          const SizedBox(width: 8),
          FilledButton(onPressed: _busy ? null : _add, child: const Text('Add')),
        ]),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(_error!, style: TextStyle(color: AppColors.neg))),
      ]),
    );
  }
}
