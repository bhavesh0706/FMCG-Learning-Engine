"""
Copying ShelfVoice accounts to iAppsControl (services/iappscontrol_sync.py).

A fake iAppsControl (same request and answer formats as the real one) runs in memory,
so no iAppsControl server is needed.
"""

import json
from datetime import datetime

import httpx
import pytest
from conftest import auth, make_user

from app import config
from app.database.models import IacUserSync, User
from app.services import iappscontrol_sync as sync
from app.services.iappscontrol_client import IacClient


class FakeIac:
    """The parts of the iAppsControl API the sync uses, with HRMS data already in it."""

    def __init__(self):
        self.down = False
        self.expire_next_token = False
        self.logins = 0
        self.apps = [{"RECORD_NO": 1, "APPL_ID": "HRMS", "APPL_NAME": "HRMS"},
                     {"RECORD_NO": 2, "APPL_ID": "FMCG", "APPL_NAME": "ShelfVoice"}]
        self.roles = [{"RECORD_NO": 10, "APPL_ID": "HRMS", "APPL_ROLE_NAME": "EMPLOYEE"},
                      {"RECORD_NO": 21, "APPL_ID": "FMCG", "APPL_ROLE_NAME": "FMCG_SURVEYOR"},
                      {"RECORD_NO": 22, "APPL_ID": "FMCG", "APPL_ROLE_NAME": "FMCG_ADMIN"},
                      {"RECORD_NO": 23, "APPL_ID": "FMCG", "APPL_ROLE_NAME": "FMCG_SUPER_ADMIN"}]
        self.users = [{"RECORD_NO": 1, "USER_ID": "SVC_SHELFVOICE", "USER_NAME": "Sync", "EMAIL": None,
                       "MOBILE_NO": None, "PHONE": None}]
        self.user_apps = []   # {"RECORD_NO", "user", "app"}
        self.user_roles = []  # {"RECORD_NO", "user", "role", "STATUS"}
        self.next_no = 100
        self.created = 0
        # Phase 2: actions (Menu Grid Entry) and which role holds which (Menu Permission)
        self.functions = [
            {"RECORD_NO": 501, "MENU_NAME": "FMCG_SURVEY_MINE", "API_ENDPOINT": "/auth/me/surveys",
             "HTTP_METHOD": "GET", "PERMISSION_CODE": "fmcg.mine.view", "STATUS": "ACTIVE"},
            {"RECORD_NO": 502, "MENU_NAME": "FMCG_ADMIN_TEAM", "API_ENDPOINT": "/admin/users",
             "HTTP_METHOD": "GET", "PERMISSION_CODE": "fmcg.team.view", "STATUS": "ACTIVE"},
            # typed with the /api prefix and a :id placeholder, as people do in iAppsControl
            {"RECORD_NO": 503, "MENU_NAME": "FMCG_ADMIN_TEAM", "API_ENDPOINT": "/api/admin/users/:id/sign-out",
             "HTTP_METHOD": "POST", "PERMISSION_CODE": "fmcg.team.sign_out", "STATUS": "ACTIVE"},
        ]
        self.role_functions = {21: [501], 22: [502], 23: []}
        self.role_menus = {21: ["FMCG_SURVEY_MINE"], 22: ["FMCG_ADMIN_TEAM"], 23: []}
        # Granted to one employee directly (User -> Menu / Route Permission): user record no -> list
        self.direct_menus = {}
        self.direct_functions = {}
        self.access_calls = 0
        # Menu Management (labels, order, icons, groups)
        self.menus = [
            {"RECORD_NO": 1, "MENU_NAME": "FMCG_ADMIN", "MENU_DISP_TEXT": "Admin Portal", "MENU_ORDER_SEQ": 10,
             "MENU_UI_TYPE": "header", "MENU_UI_ICON": "layout-dashboard", "PARENT_MENU_ID": None},
            {"RECORD_NO": 2, "MENU_NAME": "FMCG_SURVEY", "MENU_DISP_TEXT": "Survey", "MENU_ORDER_SEQ": 20,
             "MENU_UI_TYPE": "header", "MENU_UI_ICON": "clipboard-list", "PARENT_MENU_ID": None},
            {"RECORD_NO": 8, "MENU_NAME": "FMCG_ADMIN_TEAM", "MENU_DISP_TEXT": "People", "MENU_ORDER_SEQ": 5,
             "MENU_UI_TYPE": "link", "MENU_UI_ICON": "users", "PARENT_MENU_ID": 1},
            {"RECORD_NO": 12, "MENU_NAME": "FMCG_SURVEY_MINE", "MENU_DISP_TEXT": "My surveys", "MENU_ORDER_SEQ": 3,
             "MENU_UI_TYPE": "link", "MENU_UI_ICON": "list-checks", "PARENT_MENU_ID": 2},
        ]

    def _no(self):
        self.next_no += 1
        return self.next_no

    def hrms_employee(self, *, user_id, email=None, mobile=None):
        """An HRMS employee who already exists in iAppsControl, with an HRMS role."""
        rec = self._no()
        self.users.append({"RECORD_NO": rec, "USER_ID": user_id, "USER_NAME": user_id, "EMAIL": email,
                           "MOBILE_NO": mobile, "PHONE": None, "EMP_ID": user_id, "USER_STATUS": "ACTIVE"})
        self.user_apps.append({"RECORD_NO": self._no(), "user": rec, "app": 1})
        self.user_roles.append({"RECORD_NO": self._no(), "user": rec, "role": 10, "STATUS": "ACTIVE"})
        return rec

    def user(self, rec):
        return next((u for u in self.users if u["RECORD_NO"] == rec), None)

    def by_user_id(self, user_id):
        return next((u for u in self.users if u["USER_ID"].lower() == user_id.lower()), None)

    def roles_of(self, rec):
        names = {r["RECORD_NO"]: r for r in self.roles}
        return {(names[x["role"]]["APPL_ROLE_NAME"], x["STATUS"]) for x in self.user_roles if x["user"] == rec}

    def apps_of(self, rec):
        ids = {a["RECORD_NO"]: a["APPL_ID"] for a in self.apps}
        return {ids[x["app"]] for x in self.user_apps if x["user"] == rec}

    # ---- HTTP ----
    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else {}
        if path == "/api/auth/login":
            if body.get("USER_ID") != "SVC_SHELFVOICE" or body.get("password") != "svc-pass":
                return httpx.Response(401, json={"message": "Invalid User ID or password"})
            self.logins += 1
            return httpx.Response(200, json={"token": f"t{self.logins}"})
        if request.headers.get("Authorization") != f"Bearer t{self.logins}" or self.expire_next_token:
            self.expire_next_token = False
            return httpx.Response(401, json={"message": "Invalid or expired token"})

        if path == "/api/users" and method == "GET":
            return httpx.Response(200, json=self.users)
        if path == "/api/users" and method == "POST":
            assert body["PASSWORD"] and body["USER_ID"]
            if self.by_user_id(body["USER_ID"]):
                return httpx.Response(409, json={"message": "User ID already exists"})
            rec = self._no()
            self.created += 1
            self.users.append({"RECORD_NO": rec, "USER_ID": body["USER_ID"], "USER_NAME": body["USER_NAME"],
                               "EMAIL": body.get("EMAIL"), "MOBILE_NO": body.get("MOBILE_NO"), "PHONE": None,
                               "EMP_ID": None, "role": body.get("role"), "USER_STATUS": body.get("USER_STATUS")})
            return httpx.Response(201, json={"message": "User created successfully"})  # no RECORD_NO, like today
        if path.startswith("/api/users/record/") and method == "PUT":
            u = self.user(int(path.rsplit("/", 1)[1]))
            if not u:
                return httpx.Response(404, json={"message": "User not found"})
            for k in ("USER_NAME", "EMP_ID", "EMAIL", "PHONE", "MOBILE_NO", "ORG_ID", "ORG_NAME", "role",
                      "USER_STATUS", "USER_VALID_FROM_DT", "USER_VALID_TO_DT"):
                u[k] = body.get(k)  # like the real one: a field left out becomes NULL
            return httpx.Response(200, json={"message": "User updated successfully"})
        if path.startswith("/api/users/") and method == "GET":
            u = self.user(int(path.rsplit("/", 1)[1]))
            return httpx.Response(200, json=u) if u else httpx.Response(404, json={"message": "User not found"})
        if path == "/api/menu-functions/by-appl":
            assert request.url.params.get("applId") == "FMCG"
            return httpx.Response(200, json=self.functions)
        if path.startswith("/api/user-access/"):
            _, _, _, rec, appl = path.split("/")
            assert appl == "FMCG"
            self.access_calls += 1
            names = {r["RECORD_NO"]: r for r in self.roles}
            held = [x["role"] for x in self.user_roles if x["user"] == int(rec) and x["STATUS"] == "ACTIVE"
                    and names[x["role"]]["APPL_ID"] == "FMCG"]
            fns = {f["RECORD_NO"]: f for f in self.functions}
            menus = [m for r in held for m in self.role_menus.get(r, [])] + self.direct_menus.get(int(rec), [])
            services = [f for r in held for f in self.role_functions.get(r, [])] + self.direct_functions.get(int(rec), [])
            return httpx.Response(200, json={
                "roles": [{"RECORD_NO": r, "APPL_ROLE_NAME": names[r]["APPL_ROLE_NAME"]} for r in held],
                "menus": [{"MENU_NAME": m} for m in dict.fromkeys(menus)],
                "services": [fns[f] for f in dict.fromkeys(services)],
            })
        if path == "/api/menus":
            assert request.url.params.get("applId") == "FMCG"
            return httpx.Response(200, json={"data": self.menus, "total": len(self.menus)})
        if path == "/api/user-role-permissions/lov/applications":
            return httpx.Response(200, json=self.apps)
        if path == "/api/user-role-permissions/lov/roles":
            appl = request.url.params.get("applId")
            return httpx.Response(200, json=[r for r in self.roles if r["APPL_ID"] == appl])
        if path.startswith("/api/associations/user-app-permissions/"):
            rec = int(path.rsplit("/", 1)[1])
            ids = {a["RECORD_NO"]: a for a in self.apps}
            return httpx.Response(200, json=[{"RECORD_NO": x["RECORD_NO"], "APPL_ID": ids[x["app"]]["APPL_ID"]}
                                             for x in self.user_apps if x["user"] == rec])
        if path == "/api/associations/user-app-permission":
            if any(x["user"] == body["ASS_OBJ_RECORD_NO"] and x["app"] == body["REF_OBJ_RECORD_NO"] for x in self.user_apps):
                return httpx.Response(409, json={"message": "exists"})
            self.user_apps.append({"RECORD_NO": self._no(), "user": body["ASS_OBJ_RECORD_NO"], "app": body["REF_OBJ_RECORD_NO"]})
            return httpx.Response(201, json={"RECORD_NO": self.next_no})
        if path.startswith("/api/associations/detail/") and method == "DELETE":
            no = int(path.rsplit("/", 1)[1])
            self.user_apps = [x for x in self.user_apps if x["RECORD_NO"] != no]
            return httpx.Response(200, json={"message": "deleted"})
        if path == "/api/user-role-permissions/bulk":
            for role in body["roleRecordNos"]:
                if not any(x["user"] == body["userRecordNo"] and x["role"] == role for x in self.user_roles):
                    self.user_roles.append({"RECORD_NO": self._no(), "user": body["userRecordNo"], "role": role,
                                            "STATUS": body.get("status", "ACTIVE")})
            return httpx.Response(201, json={"message": "Roles added"})
        if path.startswith("/api/user-role-permissions/"):
            key = path.rsplit("/", 1)[1]
            if method == "GET":
                rec = int(key)
                roles = {r["RECORD_NO"]: r for r in self.roles}
                return httpx.Response(200, json=[{"RECORD_NO": x["RECORD_NO"], "STATUS": x["STATUS"],
                                                  "APPL_ROLE_NAME": roles[x["role"]]["APPL_ROLE_NAME"],
                                                  "APPL_ID": roles[x["role"]]["APPL_ID"]}
                                                 for x in self.user_roles if x["user"] == rec])
            if method == "PUT":
                for x in self.user_roles:
                    if x["RECORD_NO"] == int(key):
                        x["STATUS"] = body["status"]
                return httpx.Response(200, json={"message": "updated"})
            if method == "DELETE":
                self.user_roles = [x for x in self.user_roles if x["RECORD_NO"] != int(key)]
                return httpx.Response(200, json={"message": "removed"})
        return httpx.Response(404, json={"message": f"no fake for {method} {path}"})


@pytest.fixture()
def iac(monkeypatch, db):
    fake = FakeIac()
    monkeypatch.setattr(config, "IAC_SYNC_ENABLED", True)
    monkeypatch.setattr(config, "IAC_SERVICE_USER", "SVC_SHELFVOICE")
    db.query(IacUserSync).delete()
    db.commit()
    fake.client = IacClient("http://iac.test", "SVC_SHELFVOICE", "svc-pass", "FMCG",
                            transport=httpx.MockTransport(fake.handler))
    yield fake
    db.query(IacUserSync).delete()
    db.commit()


def _run(fake):
    return sync.run_due(limit=500, c=fake.client)


def _link(db, user_id):
    db.expire_all()
    return db.query(IacUserSync).filter(IacUserSync.user_id == user_id).first()


def _add_member(client, admin, mobile, role="executive", email=None):
    r = client.post("/admin/users", headers=auth(admin), json={
        "name": "Sync Person", "mobile": mobile, "email": email, "password": "Field2026pass", "role": role})
    assert r.status_code == 201, r.text
    return r.json()["user"]["id"]


def test_a_new_team_member_is_created_in_iappscontrol_with_the_fmcg_role(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000001")
    link = _link(db, uid)
    assert link.status == "pending"  # queued in the same transaction, not sent yet
    _run(iac)
    link = _link(db, uid)
    assert link.status == "synced" and link.synced_role == "FMCG_SURVEYOR"
    created = iac.by_user_id("9700000001")
    assert created and link.iac_record_no == created["RECORD_NO"]
    assert iac.apps_of(created["RECORD_NO"]) == {"FMCG"}
    assert iac.roles_of(created["RECORD_NO"]) == {("FMCG_SURVEYOR", "ACTIVE")}
    # The Team page shows it
    row = next(u for u in client.get("/admin/users", headers=auth(admin)).json()["users"] if u["id"] == uid)
    assert row["iac_sync"]["status"] == "synced"


def test_an_existing_hrms_employee_is_reused_and_keeps_their_hrms_role(client, db, admin, iac):
    rec = iac.hrms_employee(user_id="EMP042", email="riya@company.in")
    uid = _add_member(client, admin, "9700000002", role="admin", email="riya@company.in")
    _run(iac)
    assert iac.created == 0  # no second user
    assert _link(db, uid).iac_record_no == rec
    assert iac.apps_of(rec) == {"HRMS", "FMCG"}
    assert iac.roles_of(rec) == {("EMPLOYEE", "ACTIVE"), ("FMCG_ADMIN", "ACTIVE")}


def test_role_change_swaps_only_the_fmcg_role(client, db, admin, iac):
    rec = iac.hrms_employee(user_id="9700000003")
    uid = _add_member(client, admin, "9700000003")
    _run(iac)
    assert client.put(f"/admin/users/{uid}", headers=auth(admin), json={"role": "admin"}).status_code == 200
    assert _link(db, uid).status == "pending"
    _run(iac)
    assert iac.roles_of(rec) == {("EMPLOYEE", "ACTIVE"), ("FMCG_ADMIN", "ACTIVE")}
    assert _link(db, uid).synced_role == "FMCG_ADMIN"


def test_roles_set_for_one_employee_in_iappscontrol_are_kept(client, db, admin, iac):
    """iAppsControl decides each employee's access: the sync gives the standard role only when the
    account is first copied or its ShelfVoice role changes, and never undoes what was set there."""
    iac.roles.append({"RECORD_NO": 24, "APPL_ID": "FMCG", "APPL_ROLE_NAME": "FMCG_VIEWER"})
    uid = _add_member(client, admin, "9700000061")
    _run(iac)
    rec = _link(db, uid).iac_record_no
    assert iac.roles_of(rec) == {("FMCG_SURVEYOR", "ACTIVE")}
    # In iAppsControl: this employee gets only FMCG_VIEWER (the standard role taken away)
    iac.user_roles = [x for x in iac.user_roles if x["user"] != rec]
    iac.user_roles.append({"RECORD_NO": iac._no(), "user": rec, "role": 24, "STATUS": "ACTIVE"})
    # A later change in ShelfVoice (mobile) is copied, but the roles stay as they were set
    assert client.put(f"/admin/users/{uid}", headers=auth(admin), json={"mobile": "9700000062"}).status_code == 200
    _run(iac)
    assert _link(db, uid).status == "synced"
    assert iac.roles_of(rec) == {("FMCG_VIEWER", "ACTIVE")}
    # The ShelfVoice role changes: the new standard role is given, FMCG_VIEWER is kept
    assert client.put(f"/admin/users/{uid}", headers=auth(admin), json={"role": "admin"}).status_code == 200
    _run(iac)
    assert iac.roles_of(rec) == {("FMCG_VIEWER", "ACTIVE"), ("FMCG_ADMIN", "ACTIVE")}


def test_a_role_change_takes_away_only_the_earlier_standard_role(client, db, admin, iac):
    iac.roles.append({"RECORD_NO": 24, "APPL_ID": "FMCG", "APPL_ROLE_NAME": "FMCG_VIEWER"})
    uid = _add_member(client, admin, "9700000063")
    _run(iac)
    rec = _link(db, uid).iac_record_no
    iac.user_roles.append({"RECORD_NO": iac._no(), "user": rec, "role": 24, "STATUS": "ACTIVE"})
    assert client.put(f"/admin/users/{uid}", headers=auth(admin), json={"role": "admin"}).status_code == 200
    _run(iac)
    assert iac.roles_of(rec) == {("FMCG_VIEWER", "ACTIVE"), ("FMCG_ADMIN", "ACTIVE")}


def test_disable_and_reenable_change_the_role_status(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000004")
    _run(iac)
    rec = _link(db, uid).iac_record_no
    client.put(f"/admin/users/{uid}", headers=auth(admin), json={"is_active": False})
    _run(iac)
    assert iac.roles_of(rec) == {("FMCG_SURVEYOR", "INACTIVE")}
    client.put(f"/admin/users/{uid}", headers=auth(admin), json={"is_active": True})
    _run(iac)
    assert iac.roles_of(rec) == {("FMCG_SURVEYOR", "ACTIVE")}


def test_deleting_removes_only_the_fmcg_access_and_keeps_the_user(client, db, admin, iac):
    rec = iac.hrms_employee(user_id="EMP077", mobile="+91 97000 00005")
    uid = _add_member(client, admin, "9700000005")
    _run(iac)
    assert _link(db, uid).iac_record_no == rec  # matched by mobile
    assert client.delete(f"/admin/users/{uid}", headers=auth(admin)).status_code == 200
    _run(iac)
    assert _link(db, uid).status == "removed"
    assert iac.user(rec) is not None  # never deleted in iAppsControl
    assert iac.user(rec)["USER_STATUS"] == "ACTIVE"  # still uses HRMS: left switched on
    assert iac.apps_of(rec) == {"HRMS"}
    assert iac.roles_of(rec) == {("EMPLOYEE", "ACTIVE")}


def test_deleting_someone_only_shelfvoice_used_sets_the_account_inactive_and_readding_reactivates(
        client, db, admin, iac):
    uid = _add_member(client, admin, "9700000011")
    _run(iac)
    rec = _link(db, uid).iac_record_no
    iac.user(rec)["PHONE"] = "0120 555 0101"  # a field set in iAppsControl must survive the status change
    assert client.delete(f"/admin/users/{uid}", headers=auth(admin)).status_code == 200
    _run(iac)
    account = iac.user(rec)
    assert account is not None and account["USER_STATUS"] == "INACTIVE"
    assert account["USER_NAME"] == "Sync Person" and account["PHONE"] == "0120 555 0101"
    assert account["MOBILE_NO"] == "9700000011" and account["role"] == "REQUESTER"
    assert iac.apps_of(rec) == set() and iac.roles_of(rec) == set()

    uid2 = _add_member(client, admin, "9700000011")  # added to ShelfVoice again later
    _run(iac)
    assert _link(db, uid2).iac_record_no == rec  # same account reused, not a second one
    assert iac.user(rec)["USER_STATUS"] == "ACTIVE"
    assert iac.roles_of(rec) == {("FMCG_SURVEYOR", "ACTIVE")}


def test_an_account_with_validity_dates_is_never_switched_off(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000012")
    _run(iac)
    rec = _link(db, uid).iac_record_no
    iac.user(rec)["USER_VALID_TO_DT"] = "2027-03-31T18:30:00.000Z"
    assert client.delete(f"/admin/users/{uid}", headers=auth(admin)).status_code == 200
    _run(iac)
    assert iac.user(rec)["USER_STATUS"] == "ACTIVE"  # access removed, account left untouched
    assert iac.user(rec)["USER_VALID_TO_DT"] == "2027-03-31T18:30:00.000Z"
    assert iac.apps_of(rec) == set()


def test_a_name_change_does_not_send_anything(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000006")
    _run(iac)
    client.put(f"/admin/users/{uid}", headers=auth(admin), json={"name": "Another Name"})
    assert _link(db, uid).status == "synced"


def test_iappscontrol_down_is_retried_and_the_retry_button_requeues(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000007")
    iac.down = True
    _run(iac)
    link = _link(db, uid)
    assert link.status == "failed" and link.attempts == 1 and "can't be reached" in link.last_error
    assert link.next_attempt_at > datetime.utcnow()  # tried again after a minute, not at once
    row = next(u for u in client.get("/admin/users", headers=auth(admin)).json()["users"] if u["id"] == uid)
    assert row["iac_sync"]["status"] == "failed"
    iac.down = False
    r = client.post(f"/admin/users/{uid}/iac-sync", headers=auth(admin))
    assert r.status_code == 200 and r.json()["iac_sync"]["status"] == "pending"
    _run(iac)
    assert _link(db, uid).status == "synced"


def test_a_user_matching_several_iappscontrol_users_is_not_guessed(client, db, admin, iac):
    iac.hrms_employee(user_id="EMP1", email="twin@company.in")
    iac.hrms_employee(user_id="EMP2", mobile="9700000008")
    uid = _add_member(client, admin, "9700000008", email="twin@company.in")
    _run(iac)
    link = _link(db, uid)
    assert link.status == "failed" and "several iAppsControl users" in link.last_error
    assert iac.created == 0


def test_an_expired_token_signs_in_again(client, db, admin, iac):
    uid = _add_member(client, admin, "9700000009")
    _run(iac)
    iac.expire_next_token = True
    client.put(f"/admin/users/{uid}", headers=auth(admin), json={"role": "admin"})
    _run(iac)
    assert _link(db, uid).status == "synced" and iac.logins == 2


def test_accounts_created_outside_the_team_page_are_covered(db, iac):
    """Super Admins (command-line tool / portal), setup and sign-up all save a users row: the hook sees it."""
    user = User(name="Org Head", email="head@brand.in", password_hash="x", role="client", is_active=1)
    db.add(user)
    db.commit()
    _run(iac)
    link = _link(db, user.id)
    assert link.status == "synced" and link.synced_role == "FMCG_SUPER_ADMIN"
    assert iac.roles_of(link.iac_record_no) == {("FMCG_SUPER_ADMIN", "ACTIVE")}


def test_nothing_is_queued_or_shown_while_the_sync_is_off(client, db, admin):
    assert config.IAC_SYNC_ENABLED is False
    person = make_user(db)
    assert db.query(IacUserSync).filter(IacUserSync.user_id == person.id).first() is None
    body = client.get("/admin/users", headers=auth(admin)).json()
    assert body["iac_sync_enabled"] is False
    assert all(u["iac_sync"] is None for u in body["users"])
    assert client.post(f"/admin/users/{person.id}/iac-sync", headers=auth(admin)).status_code == 409


def test_the_service_account_is_never_matched(db, iac):
    from types import SimpleNamespace

    me = SimpleNamespace(mobile=None, email=None)
    assert sync.find_existing([{"RECORD_NO": 1, "USER_ID": "SVC_SHELFVOICE"}], me) == []


def test_a_user_queued_this_second_is_due_straight_away(db, iac, monkeypatch):
    """MySQL rounds DATETIME fractions up (…:42.9 is stored as …:43). Queue times are whole
    seconds, so the backfill's run right after queueing still finds the account due."""
    class Frozen(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 12, 10, 6, 24, 42, 900000)
    monkeypatch.setattr(sync, "datetime", Frozen)
    user = User(name="Same Second", mobile="9000000042", password_hash="x", role="executive", is_active=1)
    db.add(user)
    db.commit()
    assert _link(db, user.id).next_attempt_at.microsecond == 0
    counts = _run(iac)
    assert counts.get("synced") == 1, counts
    assert _link(db, user.id).status == "synced"
