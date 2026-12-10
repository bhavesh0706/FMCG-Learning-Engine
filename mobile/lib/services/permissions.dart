import 'package:flutter/material.dart';

/// Phase 2: which pages (menus) and actions iAppsControl allows the signed-in person.
///
/// When iAppsControl decides the pages ("full": staff, enforce), a person's pages are exactly the
/// menus it gives them (by role, or to that one employee), and the tab labels come from its Menu
/// Management ("nav"), the way HRMS works.
///
/// The server sends them with sign-in, session renewal and /auth/me ("permissions"). They are
/// kept with the session on the phone, so they also apply offline. Only "enforce" hides
/// anything; when iAppsControl isn't used, or couldn't be asked, everything stays visible.
/// The server checks every request itself as well: a hidden button is a convenience.
class AppPermissions {
  const AppPermissions({
    required this.mode,
    required this.known,
    this.menus = const {},
    this.actions = const {},
    this.controlledMenus = const {},
    this.controlledActions = const {},
    this.full = false,
    this.nav = const [],
  });

  final String mode; // off | report | enforce
  final bool known;
  final Set<String> menus;
  final Set<String> actions;
  final Set<String> controlledMenus;
  final Set<String> controlledActions;
  final bool full;
  final List<NavEntry> nav;

  bool get _enforced => mode == 'enforce' && known;

  /// iAppsControl decides this person's pages completely.
  bool get isFull => _enforced && full;

  /// The page's label from Menu Management (Display Text), when iAppsControl decides the pages.
  String? label(String menu) {
    if (!isFull) return null;
    for (final n in nav) {
      if (n.menu == menu) return n.label;
    }
    return null;
  }

  /// May this person open the page with this iAppsControl menu name?
  bool canOpen(String menu) => !_enforced || !controlledMenus.contains(menu) || menus.contains(menu);

  /// May this person use the action with this iAppsControl permission code?
  bool canDo(String code) => !_enforced || !controlledActions.contains(code) || actions.contains(code);

  static Set<String> _set(Object? v) => v is List ? v.map((e) => '$e').toSet() : <String>{};

  /// null when the server sent none (iAppsControl isn't used).
  static AppPermissions? fromJson(Object? j) {
    if (j is! Map) return null;
    return AppPermissions(
      mode: '${j['mode'] ?? 'off'}',
      known: j['known'] == true,
      menus: _set(j['menus']),
      actions: _set(j['actions']),
      controlledMenus: _set(j['controlled_menus']),
      controlledActions: _set(j['controlled_actions']),
      full: j['full'] == true,
      nav: j['nav'] is List ? [for (final n in j['nav'] as List) if (n is Map) NavEntry.fromJson(n)] : const [],
    );
  }

  Map<String, dynamic> toJson() => {
        'mode': mode,
        'known': known,
        'menus': menus.toList(),
        'actions': actions.toList(),
        'controlled_menus': controlledMenus.toList(),
        'controlled_actions': controlledActions.toList(),
        'full': full,
        'nav': [for (final n in nav) n.toJson()],
      };
}

/// One menu from iAppsControl's Menu Management: a page, or the group (header) above pages.
class NavEntry {
  const NavEntry({required this.menu, required this.label, this.order = 0, this.icon, this.parent});

  final String menu;
  final String label;
  final int order;
  final String? icon;
  final String? parent;

  static NavEntry fromJson(Map j) => NavEntry(
        menu: '${j['menu'] ?? ''}',
        label: '${j['label'] ?? j['menu'] ?? ''}',
        order: j['order'] is int ? j['order'] as int : int.tryParse('${j['order']}') ?? 0,
        icon: j['icon'] == null ? null : '${j['icon']}',
        parent: j['parent'] == null ? null : '${j['parent']}',
      );

  Map<String, dynamic> toJson() => {'menu': menu, 'label': label, 'order': order, 'icon': icon, 'parent': parent};
}

/// The signed-in person's permissions (null: iAppsControl isn't used: everything allowed).
class Permissions {
  static final ValueNotifier<AppPermissions?> current = ValueNotifier<AppPermissions?>(null);

  static bool canOpen(String menu) => current.value?.canOpen(menu) ?? true;
  static bool canDo(String code) => current.value?.canDo(code) ?? true;

  /// iAppsControl decides the pages completely (staff, enforce).
  static bool get isFull => current.value?.isFull ?? false;

  /// Holds at least one admin page (iAppsControl decides): the phone opens the admin app for them.
  static bool get holdsAdminPage =>
      isFull && current.value!.menus.any((m) => m.startsWith('FMCG_ADMIN_'));

  /// Holds a survey page (Take survey / My surveys) (iAppsControl decides).
  static bool get holdsSurveyPage =>
      isFull && current.value!.menus.any((m) => m == kMenuSurveyTake || m == kMenuSurveyMine);

  /// Admin or survey person: whether the phone opens the admin app. When iAppsControl decides the
  /// pages, anyone given an admin page gets the admin app (with only their pages as tabs); someone
  /// given only survey pages gets the survey app. Otherwise the ShelfVoice role decides.
  static bool adminApp({required bool isAdmin}) => isFull ? holdsAdminPage || !holdsSurveyPage : isAdmin;

  /// The page on screen, as its menu: sent with every request (pageHeaders), so the server gives a
  /// page's requests the rights of that page when iAppsControl gave it to this person.
  static String? currentMenu;

  static Map<String, String> pageHeaders() => {'X-ShelfVoice-Page': ?currentMenu};
}

// Pages of the Admin / Survey person app and the Super Admin portal -> iAppsControl menus
const kMenuAdminHome = 'FMCG_ADMIN_HOME';
const kMenuAdminHistory = 'FMCG_ADMIN_HISTORY';
const kMenuAdminProjects = 'FMCG_ADMIN_PROJECTS';
const kMenuAdminCatalog = 'FMCG_ADMIN_CATALOG';
const kMenuAdminTeam = 'FMCG_ADMIN_TEAM';
const kMenuAdminMasters = 'FMCG_ADMIN_MASTERS';
const kMenuSurveyTake = 'FMCG_SURVEY_TAKE';
const kMenuSurveyRecord = 'FMCG_SURVEY_RECORD';
const kMenuSurveyMine = 'FMCG_SURVEY_MINE';
const kMenuSaOverview = 'FMCG_SA_OVERVIEW';
const kMenuSaCatalog = 'FMCG_SA_CATALOG';
const kMenuSaProducts = 'FMCG_SA_PRODUCTS';
const kMenuSaProjects = 'FMCG_SA_PROJECTS';
const kMenuSaRecipes = 'FMCG_SA_RECIPES';
const kMenuSaSurveys = 'FMCG_SA_SURVEYS';
const kMenuSaAnalytics = 'FMCG_SA_ANALYTICS';
const kMenuSaUpdates = 'FMCG_SA_UPDATES';
const kMenuSaAccount = 'FMCG_SA_ACCOUNT';

/// [child] when the role includes [menu]; otherwise a short notice (phase 2). Rebuilds when the
/// permissions change (sign-in, refresh, sign-out).
Widget roleGate(String menu, Widget child) => ValueListenableBuilder<AppPermissions?>(
      valueListenable: Permissions.current,
      builder: (context, p, _) => (p?.canOpen(menu) ?? true)
          ? child
          : const Center(
              child: Padding(
                padding: EdgeInsets.all(32),
                child: Text(
                  "This section isn't part of your role. Ask the person who manages roles in iAppsControl to add it.",
                  textAlign: TextAlign.center,
                ),
              ),
            ),
    );
