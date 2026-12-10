"""
Phase 2: iAppsControl decides which pages and actions each person may use
(services/iappscontrol_permissions.py, checked in api/access.py).

The fake iAppsControl (test_iac_sync.FakeIac) controls three actions:
  GET  /auth/me/surveys               fmcg.mine.view       held by FMCG_SURVEYOR
  GET  /admin/users                   fmcg.team.view       held by FMCG_ADMIN
  POST /api/admin/users/:id/sign-out  fmcg.team.sign_out   held by nobody (until a test grants it)
Tests can also give one employee menus and actions directly (direct_menus / direct_functions).
"""

import httpx
import pytest
from conftest import auth, make_user

from app import config
from app.database.models import IacUserSync
from app.services import iappscontrol_permissions as perms
from app.services import iappscontrol_sync as sync
from test_iac_sync import FakeIac, _run  # noqa: F401  (fixture helpers shared with the sync tests)
from app.services.iappscontrol_client import IacClient


@pytest.fixture()
def iac(monkeypatch, db):
    fake = FakeIac()
    monkeypatch.setattr(config, "IAC_SYNC_ENABLED", True)
    monkeypatch.setattr(config, "IAC_SERVICE_USER", "SVC_SHELFVOICE")
    monkeypatch.setattr(config, "IAC_PERMISSIONS", "enforce")
    monkeypatch.setattr(config, "IAC_PERMISSIONS_CACHE_SECONDS", 120)
    db.query(IacUserSync).delete()
    db.commit()
    fake.client = IacClient("http://iac.test", "SVC_SHELFVOICE", "svc-pass", "FMCG",
                            transport=httpx.MockTransport(fake.handler))
    perms.set_client(fake.client)
    perms.forget()
    perms._report.clear()
    yield fake
    perms.set_client(None)
    perms.forget()
    db.query(IacUserSync).delete()
    db.commit()


def _synced(db, iac, role):
    """A ShelfVoice account, copied to the fake iAppsControl with its FMCG role."""
    user = make_user(db, role=role)
    _run(iac)
    assert db.query(IacUserSync).filter(IacUserSync.user_id == user.id).one().status == "synced"
    return user


def test_off_changes_nothing(client, db, monkeypatch):
    monkeypatch.setattr(config, "IAC_PERMISSIONS", "off")
    user = make_user(db, role="executive")
    r = client.get("/auth/me", headers=auth(user))
    assert r.status_code == 200 and "permissions" not in r.json()
    assert client.get("/auth/me/surveys", headers=auth(user)).status_code == 200


def test_an_action_held_through_the_role_is_allowed(client, db, iac):
    executive = _synced(db, iac, "executive")
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 200
    admin = _synced(db, iac, "admin")
    assert client.get("/admin/users", headers=auth(admin)).status_code == 200


def test_an_action_the_role_lacks_is_refused_with_its_code(client, db, iac):
    iac.role_functions[21] = []  # FMCG_SURVEYOR no longer holds "My surveys"
    executive = _synced(db, iac, "executive")
    r = client.get("/auth/me/surveys", headers=auth(executive))
    assert r.status_code == 403
    assert r.json()["code"] == "iac_permission" and r.json()["permission"] == "fmcg.mine.view"
    entry = perms.report()["entries"][0]
    assert entry["outcome"] == "refused" and entry["user_id"] == executive.id


def test_placeholders_and_the_api_prefix_in_iappscontrol_endpoints_match(client, db, iac):
    admin = _synced(db, iac, "admin")
    target = make_user(db, role="executive")
    r = client.post(f"/admin/users/{target.id}/sign-out", headers=auth(admin))
    assert r.status_code == 403 and r.json()["permission"] == "fmcg.team.sign_out"
    iac.role_functions[22] = [502, 503]  # granted in iAppsControl
    perms.forget()
    assert client.post(f"/admin/users/{target.id}/sign-out", headers=auth(admin)).status_code == 200


def test_endpoints_iappscontrol_does_not_list_are_not_restricted_by_it(client, db, iac):
    executive = _synced(db, iac, "executive")
    assert client.get("/auth/me/stats", headers=auth(executive)).status_code == 200


def _rec(db, user):
    db.expire_all()
    return db.query(IacUserSync).filter(IacUserSync.user_id == user.id).one().iac_record_no


def _give_team_page(db, iac, user):
    """In iAppsControl: this one employee is given the Team page and its list (User -> Menu Permission)."""
    rec = _rec(db, user)
    iac.direct_menus[rec] = ["FMCG_ADMIN_TEAM"]
    iac.direct_functions[rec] = [502]
    perms.forget()


def test_a_page_given_to_one_employee_works_for_them_only(client, db, iac):
    executive = _synced(db, iac, "executive")
    other = _synced(db, iac, "executive")
    assert client.get("/admin/users", headers=auth(executive)).status_code == 403
    _give_team_page(db, iac, executive)
    r = client.get("/admin/users", headers=auth(executive))
    assert r.status_code == 200, r.text
    assert client.get("/admin/users", headers=auth(other)).status_code == 403  # not given to them


def test_an_employee_without_the_page_is_refused_even_as_admin(client, db, iac):
    iac.role_functions[22] = []  # FMCG_ADMIN no longer holds the Team list
    admin = _synced(db, iac, "admin")
    r = client.get("/admin/users", headers=auth(admin))
    assert r.status_code == 403 and r.json()["permission"] == "fmcg.team.view"


def test_report_mode_never_gives_more_only_records_it(client, db, iac, monkeypatch):
    monkeypatch.setattr(config, "IAC_PERMISSIONS", "report")
    executive = _synced(db, iac, "executive")
    _give_team_page(db, iac, executive)
    r = client.get("/admin/users", headers=auth(executive))
    assert r.status_code == 403 and r.json().get("code") != "iac_permission"  # ShelfVoice's admin rule
    assert perms.report()["entries"][0]["outcome"] == "would_allow"


def test_a_pages_other_requests_run_as_admin_only_from_a_page_the_person_holds(client, db, iac):
    executive = _synced(db, iac, "executive")
    page = {"X-ShelfVoice-Page": "FMCG_ADMIN_TEAM"}
    # /product-feedback/unlinked: admin-only, not an action in iAppsControl, guarded again in its handler
    assert client.get("/product-feedback/unlinked", headers={**auth(executive), **page}).status_code == 403
    _give_team_page(db, iac, executive)
    assert client.get("/product-feedback/unlinked", headers=auth(executive)).status_code == 403  # no page sent
    assert client.get("/product-feedback/unlinked",
                      headers={**auth(executive), "X-ShelfVoice-Page": "FMCG_ADMIN_HISTORY"}).status_code == 403
    assert client.get("/product-feedback/unlinked", headers={**auth(executive), **page}).status_code == 200


def test_the_super_admin_portal_stays_for_the_organization(client, db, iac):
    iac.functions.append({"RECORD_NO": 504, "MENU_NAME": "FMCG_SA_OVERVIEW", "API_ENDPOINT": "/org/overview",
                          "HTTP_METHOD": "GET", "PERMISSION_CODE": "fmcg.sa.overview.view", "STATUS": "ACTIVE"})
    executive = _synced(db, iac, "executive")
    rec = _rec(db, executive)
    iac.direct_menus[rec] = ["FMCG_SA_OVERVIEW"]
    iac.direct_functions[rec] = [504]
    perms.forget()
    assert client.get("/org/overview", headers=auth(executive)).status_code == 403


def test_an_employee_with_no_role_left_has_no_pages(client, db, iac):
    executive = _synced(db, iac, "executive")
    rec = _rec(db, executive)
    iac.user_roles = [x for x in iac.user_roles if x["user"] != rec]  # role taken away in iAppsControl
    perms.forget()
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 403
    p = client.get("/auth/me", headers=auth(executive)).json()["permissions"]
    assert p["full"] is True and p["menus"] == [] and p["nav"] == []


def test_report_mode_only_records(client, db, iac, monkeypatch):
    monkeypatch.setattr(config, "IAC_PERMISSIONS", "report")
    iac.role_functions[21] = []
    executive = _synced(db, iac, "executive")
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 200
    admin = make_user(db, role="admin")  # not linked: ShelfVoice's rules alone, recorded as unknown
    report = client.get("/admin/iac/permission-report", headers=auth(admin)).json()
    assert report["mode"] == "report" and report["totals"]["would_refuse"] == 1
    assert report["entries"][-1]["permission_code"] == "fmcg.mine.view"


def test_iappscontrol_down_reuses_the_last_answer_and_never_locks_out(client, db, iac, monkeypatch):
    iac.role_functions[21] = []
    executive = _synced(db, iac, "executive")
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 403
    monkeypatch.setattr(config, "IAC_PERMISSIONS_CACHE_SECONDS", 10)
    monkeypatch.setattr(perms.time, "monotonic", lambda: 10 ** 9)  # every cached answer is now old
    iac.down = True
    # the last answer received is reused: still refused
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 403
    # someone iAppsControl never answered for: ShelfVoice's own rules decide
    other = _synced_while_down(db, iac)
    assert client.get("/auth/me/surveys", headers=auth(other)).status_code == 200
    assert perms.report()["entries"][0]["outcome"] == "unknown"


def _synced_while_down(db, iac):
    iac.down = False
    user = _synced(db, iac, "executive")
    iac.down = True
    return user


def test_an_account_not_linked_yet_keeps_shelfvoices_rules(client, db, iac):
    executive = make_user(db, role="executive")  # the sync hasn't copied it yet
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 200
    assert perms.report()["entries"][0]["why"] == "not linked to iAppsControl yet"


def test_sign_in_and_me_tell_the_apps_which_pages_and_actions_to_show(client, db, iac):
    executive = _synced(db, iac, "executive")
    p = client.get("/auth/me", headers=auth(executive)).json()["permissions"]
    assert p["mode"] == "enforce" and p["known"] is True
    assert p["roles"] == ["FMCG_SURVEYOR"]
    assert p["menus"] == ["FMCG_SURVEY_MINE"] and p["actions"] == ["fmcg.mine.view"]
    assert p["controlled_actions"] == ["fmcg.mine.view", "fmcg.team.sign_out", "fmcg.team.view"]
    assert set(p["controlled_menus"]) == {"FMCG_ADMIN", "FMCG_SURVEY", "FMCG_SURVEY_MINE", "FMCG_ADMIN_TEAM"}
    assert p["full"] is True
    # The sidebar as Menu Management describes it: the group above the page, labels, order, icons
    assert p["nav"] == [
        {"menu": "FMCG_SURVEY_MINE", "label": "My surveys", "order": 3, "icon": "list-checks", "type": "link",
         "parent": "FMCG_SURVEY"},
        {"menu": "FMCG_SURVEY", "label": "Survey", "order": 20, "icon": "clipboard-list", "type": "header",
         "parent": None},
    ]
    r = client.post("/auth/login", json={"identifier": executive.mobile, "password": "Passw0rd!"})
    assert r.status_code == 200, r.text
    assert r.json()["permissions"]["menus"] == ["FMCG_SURVEY_MINE"]


def test_answers_are_cached_and_a_role_change_applies_at_once(client, db, iac):
    admin = make_user(db, role="admin")
    executive = _synced(db, iac, "executive")
    for _ in range(3):
        client.get("/auth/me/surveys", headers=auth(executive))
    assert iac.access_calls == 1  # asked once, then reused
    client.put(f"/admin/users/{executive.id}", headers=auth(admin), json={"role": "admin"})
    _run(iac)  # the sync copies the new role and forgets the old answer
    db.refresh(executive)  # a role change signs the person out: sign in again
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 403
    assert client.get("/admin/users", headers=auth(executive)).status_code == 200

def test_a_fresh_check_shows_a_change_made_in_iappscontrol_at_once(client, db, iac):
    """The apps ask /auth/me?fresh=1 when shown again: no waiting for the cached answer to expire."""
    executive = _synced(db, iac, "executive")
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 200
    rec = _rec(db, executive)
    iac.user_roles = [x for x in iac.user_roles if x["user"] != rec]  # role taken away in iAppsControl
    # Without fresh the cached answer is still used (up to IAC_PERMISSIONS_CACHE_SECONDS) ...
    assert client.get("/auth/me", headers=auth(executive)).json()["permissions"]["menus"] != []
    # ... with fresh, iAppsControl is asked again and the server blocks at once.
    p = client.get("/auth/me?fresh=1", headers=auth(executive)).json()["permissions"]
    assert p["menus"] == [] and p["nav"] == []
    assert client.get("/auth/me/surveys", headers=auth(executive)).status_code == 403


def test_fresh_checks_are_limited_so_iappscontrol_is_not_flooded(client, db, iac):
    executive = _synced(db, iac, "executive")
    client.get("/auth/me", headers=auth(executive))
    before = iac.access_calls
    for _ in range(5):
        client.get("/auth/me?fresh=1", headers=auth(executive))
    assert iac.access_calls == before + 1  # one fresh answer, then the limit holds for 10 s


def test_unresponsive_iac_never_slows_sign_in(client, db, iac):
    """iAppsControl stops answering: sign-in and pages still answer at once (last known permissions,
    or ShelfVoice's own role), and iAppsControl is left alone for a while instead of asked each time."""
    import time

    user = _synced(db, iac, "executive")
    calls = {"n": 0}

    def hang(request):
        calls["n"] += 1
        raise httpx.ReadTimeout("iAppsControl is not answering", request=request)

    perms.set_client(IacClient("http://iac.test", "SVC_SHELFVOICE", "svc-pass", "FMCG",
                               transport=httpx.MockTransport(hang)))
    perms.forget()
    started = time.monotonic()
    for _ in range(5):
        assert client.get("/auth/me", headers=auth(user)).status_code == 200
    assert time.monotonic() - started < 3
    assert calls["n"] == 1  # asked once, then paused (PAUSE_AFTER_FAILURE_SECONDS)
