import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/services/permissions.dart';

void main() {
  final enforce = AppPermissions.fromJson({
    'mode': 'enforce',
    'known': true,
    'menus': ['FMCG_SURVEY_TAKE'],
    'actions': ['fmcg.survey.start'],
    'controlled_menus': ['FMCG_SURVEY_TAKE', 'FMCG_SURVEY_MINE'],
    'controlled_actions': ['fmcg.survey.start', 'fmcg.mine.view'],
  })!;

  tearDown(() => Permissions.current.value = null);

  test('everything is allowed when iAppsControl is not used', () {
    expect(AppPermissions.fromJson(null), isNull);
    expect(Permissions.canOpen(kMenuSurveyMine), isTrue);
    expect(Permissions.canDo('fmcg.mine.view'), isTrue);
  });

  test('enforce follows the role', () {
    Permissions.current.value = enforce;
    expect(Permissions.canOpen(kMenuSurveyTake), isTrue);
    expect(Permissions.canOpen(kMenuSurveyMine), isFalse);
    expect(Permissions.canDo('fmcg.mine.view'), isFalse);
  });

  test('pages iAppsControl does not control, report mode and unknown answers stay open', () {
    Permissions.current.value = enforce;
    expect(Permissions.canOpen(kMenuAdminTeam), isTrue);
    Permissions.current.value = AppPermissions.fromJson({...enforce.toJson(), 'mode': 'report'});
    expect(Permissions.canOpen(kMenuSurveyMine), isTrue);
    Permissions.current.value = AppPermissions.fromJson({...enforce.toJson(), 'known': false});
    expect(Permissions.canOpen(kMenuSurveyMine), isTrue);
  });

  test('saved with the session and read back the same (offline)', () {
    final again = AppPermissions.fromJson(enforce.toJson())!;
    expect(again.menus, enforce.menus);
    expect(again.controlledActions, enforce.controlledActions);
  });

  test('a page given to one employee: the admin app with only their pages, labels from Menu Management', () {
    // A survey person given only Team in iAppsControl
    Permissions.current.value = AppPermissions.fromJson({
      'mode': 'enforce', 'known': true, 'full': true,
      'menus': [kMenuAdminTeam], 'actions': ['fmcg.team.view'],
      'controlled_menus': [kMenuAdminTeam, kMenuSurveyTake, kMenuSurveyMine], 'controlled_actions': ['fmcg.team.view'],
      'nav': [
        {'menu': kMenuAdminTeam, 'label': 'People', 'order': 5, 'icon': 'users', 'parent': 'FMCG_ADMIN'},
        {'menu': 'FMCG_ADMIN', 'label': 'Admin Portal', 'order': 10, 'icon': null, 'parent': null},
      ],
    });
    expect(Permissions.isFull, isTrue);
    expect(Permissions.adminApp(isAdmin: false), isTrue);
    expect(Permissions.current.value!.label(kMenuAdminTeam), 'People');
    expect(Permissions.canOpen(kMenuSurveyTake), isFalse);
    // kept with the session (offline) and read back the same
    final again = AppPermissions.fromJson(Permissions.current.value!.toJson())!;
    expect(again.isFull, isTrue);
    expect(again.label(kMenuAdminTeam), 'People');
  });

  test('only survey pages: the survey app, also for an admin; otherwise the role decides', () {
    Permissions.current.value = AppPermissions.fromJson({
      'mode': 'enforce', 'known': true, 'full': true, 'menus': [kMenuSurveyTake, kMenuSurveyMine],
    });
    expect(Permissions.adminApp(isAdmin: true), isFalse);
    Permissions.current.value = AppPermissions.fromJson({'mode': 'report', 'known': true, 'full': false});
    expect(Permissions.adminApp(isAdmin: true), isTrue);
    expect(Permissions.adminApp(isAdmin: false), isFalse);
  });

  test('the page on screen goes with requests', () {
    Permissions.currentMenu = kMenuAdminTeam;
    expect(Permissions.pageHeaders(), {'X-ShelfVoice-Page': kMenuAdminTeam});
    Permissions.currentMenu = null;
    expect(Permissions.pageHeaders(), isEmpty);
  });
}
