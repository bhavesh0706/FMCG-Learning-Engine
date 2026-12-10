"""
Checks the whole ShelfVoice <-> iAppsControl integration in one go. Reads only: nothing is
changed in ShelfVoice or in iAppsControl.

    cd backend && source .venv/bin/activate
    python -m app.tools.iac_check

What it checks:
  1. Settings          the sync and permission settings in backend/.env
  2. Connection        the service account signs in to iAppsControl
  3. Setup             the FMCG application and its three roles exist
  4. Users             every ShelfVoice account is copied, linked and has ShelfVoice access, which
                       FMCG roles it holds (the standard one, or others set for that employee in
                       iAppsControl), and nothing is waiting or failed in the queue
  5. Actions           every action defined in iAppsControl points to a real ShelfVoice endpoint
                       (a typo there would silently control nothing)
  6. Permissions       each role's pages and actions, as iAppsControl answers them
  7. Everyday screens  the lists every role's screens load are allowed for that role

Ends with "ALL CHECKS PASSED" or the list of problems (exit code 1).
"""

from __future__ import annotations

import re
import sys

from app import config
from app.database.database import SessionLocal
from app.database.migrations import run_migrations
from app.database.models import IacUserSync, User
from app.services import iappscontrol_permissions as perms
from app.services import iappscontrol_sync as sync
from app.services.iappscontrol_client import IacClient, IacError

# What each role's normal screens load (method, path with a sample id). If iAppsControl controls one
# of these, the role must hold it, or the screen breaks once IAC_PERMISSIONS=enforce.
EVERYDAY = {
    "executive": [("GET", "/products"), ("GET", "/categories"), ("GET", "/auth/me/surveys"),
                  ("POST", "/surveys/respondents"), ("POST", "/surveys/responses"), ("POST", "/video/upload")],
    "admin": [("GET", "/admin/projects/team-todo"), ("GET", "/product-feedback"), ("GET", "/admin/projects"),
              ("GET", "/categories"), ("GET", "/products"), ("GET", "/products/1/recipe"), ("GET", "/admin/users"),
              ("GET", "/admin/other-masters")],
    "client": [("GET", "/org/overview"), ("GET", "/categories"), ("GET", "/products"), ("GET", "/org/products"),
               ("GET", "/org/projects"), ("GET", "/recipes"), ("GET", "/org/surveys"), ("GET", "/reports/options"),
               ("GET", "/org/updates"), ("GET", "/org/account"), ("GET", "/products/1/recipe"),
               ("GET", "/recipe-standards")],
}
EXPECTED_ROLE = sync.ROLE_MAP  # executive -> FMCG_SURVEYOR, admin -> FMCG_ADMIN, client -> FMCG_SUPER_ADMIN

problems: list[str] = []
warnings: list[str] = []


def ok(text: str) -> None:
    print(f"  OK    {text}")


def bad(text: str) -> None:
    problems.append(text)
    print(f"  FAIL  {text}")


def warn(text: str) -> None:
    warnings.append(text)
    print(f"  WARN  {text}")


def head(text: str) -> None:
    print(f"\n{text}")


def _shelfvoice_routes() -> list[tuple[str, "re.Pattern[str]"]]:
    # Loading app.main starts the analysis workers and the sync thread; this check must not run (and then
    # kill) a second copy of them next to the real backend, so both are switched off first.
    from app.services import analysis_worker

    analysis_worker.start = lambda *a, **k: None
    sync.start = lambda *a, **k: None
    from app.main import app

    out = []
    for path, ops in app.openapi().get("paths", {}).items():
        rx = re.compile("^" + re.sub(r"\\{[^}]+\\}", "[^/]+", re.escape(path)) + "$")
        for method in ops:
            out.append((method.upper(), rx))
    return out


def main() -> int:
    run_migrations()

    head("1. Settings (backend/.env)")
    if not config.IAC_SYNC_ENABLED:
        bad("IAC_SYNC_ENABLED is off: nothing is copied to iAppsControl.")
        return _end()
    ok(f"sync on: {config.IAC_BASE_URL}, service account {config.IAC_SERVICE_USER}, app {config.IAC_APP_ID}")
    mode = config.IAC_PERMISSIONS
    if mode == "off":
        warn("IAC_PERMISSIONS=off: iAppsControl doesn't decide pages and actions yet (set report, then enforce).")
    else:
        ok(f"IAC_PERMISSIONS={mode}" + (" (nothing is blocked, only recorded)" if mode == "report" else " (applied)"))

    head("2. Connection")
    c = IacClient(config.IAC_BASE_URL, config.IAC_SERVICE_USER, config.IAC_SERVICE_PASSWORD, config.IAC_APP_ID)
    perms.set_client(c)
    try:
        iac_users = c.list_users()
    except IacError as e:
        bad(f"can't use iAppsControl: {e}")
        return _end()
    ok(f"signed in as {config.IAC_SERVICE_USER}; iAppsControl has {len(iac_users)} users")

    head("3. Setup in iAppsControl")
    try:
        c.app_record_no()
        ok(f"application {config.IAC_APP_ID} exists")
        roles = c.app_roles()
    except IacError as e:
        bad(str(e))
        return _end()
    for name in EXPECTED_ROLE.values():
        (ok if name in roles else bad)(f"role {name} " + ("exists" if name in roles else "is MISSING (active roles: "
                                                              + ", ".join(sorted(roles)) + ")"))

    head("4. Users")
    db = SessionLocal()
    try:
        by_no = {int(u["RECORD_NO"]): u for u in iac_users}
        users = db.query(User).order_by(User.id).all()
        links = {r.user_id: r for r in db.query(IacUserSync).all()}
        for u in users:
            label = f"#{u.id} {u.name} ({u.role}{'' if u.is_active else ', disabled'})"
            link = links.get(u.id)
            want = EXPECTED_ROLE.get(u.role)
            if link is None:
                bad(f"{label}: never queued for copying (run: python -m app.tools.iac_backfill --apply)")
                continue
            if link.status != "synced":
                (bad if link.status == "failed" else warn)(
                    f"{label}: {link.status}" + (f" - {link.last_error}" if link.last_error else ""))
                continue
            account = by_no.get(link.iac_record_no or 0)
            if account is None:
                bad(f"{label}: linked to iAppsControl user #{link.iac_record_no}, which no longer exists (press Retry)")
                continue
            fmcg = [r for r in c.user_roles(link.iac_record_no)
                    if str(r.get("APPL_ID") or "").upper() == config.IAC_APP_ID.upper()]
            apps = [a for a in c.user_apps(link.iac_record_no)
                    if str(a.get("APPL_ID") or "").upper() == config.IAC_APP_ID.upper()]
            status = "ACTIVE" if u.is_active else "INACTIVE"
            names = [(r.get("APPL_ROLE_NAME"), str(r.get("STATUS") or "").upper()) for r in fmcg]
            if not apps:
                bad(f"{label}: no access to {config.IAC_APP_ID} in iAppsControl (press Retry)")
            elif not names:
                # Allowed (iAppsControl decides each employee's access), but worth knowing about.
                warn(f"{label}: no FMCG role in iAppsControl - only pages given to them directly")
            elif names != [(want, status)]:
                # Roles set for this employee in iAppsControl: the sync keeps them on purpose.
                ok(f"{label} -> {account.get('USER_ID')}: " + ", ".join(f"{n} {st}" for n, st in names)
                   + f" (set in iAppsControl; standard role {want})")
            else:
                ok(f"{label} -> {account.get('USER_ID')}: {want} {status}")
        removed = [r for r in links.values() if r.status not in ("synced", "removed") and r.user_id not in
                   {u.id for u in users}]
        for r in removed:
            bad(f"deleted account #{r.user_id}: removal is {r.status} - {r.last_error or ''}")

        head("5. Actions defined in iAppsControl (Menu Grid Entry)")
        perms.forget()
        rows = c.app_functions()
        rules = perms._rules(rows)
        if not rules:
            bad("no FMCG actions defined: iAppsControl controls nothing")
        routes = _shelfvoice_routes()
        sample = lambda rx: rx.pattern.strip("^$").replace("[^/]+", "1").replace("\\", "")  # noqa: E731
        unknown = 0
        for method, rx, code, menu in rules:
            path = sample(rx)
            if not any(m == method and r.match(path) for m, r in routes):
                unknown += 1
                bad(f"{code} ({menu}): {method} {path} is not a ShelfVoice endpoint - fix it in Menu Grid Entry")
        if not unknown:
            ok(f"all {len(rules)} actions point to real ShelfVoice endpoints")
        codes = [r[2] for r in rules]
        for dup in sorted({x for x in codes if codes.count(x) > 1}):
            warn(f"permission code {dup} is used by more than one action")

        head("6. Permissions per role (as iAppsControl answers them)")
        sample_user = {}
        for u in users:
            link = links.get(u.id)
            if u.is_active and link is not None and link.status == "synced" and u.role not in sample_user:
                sample_user[u.role] = u
        for role, want in EXPECTED_ROLE.items():
            u = sample_user.get(role)
            if u is None:
                warn(f"no active, copied {role} account to check {want} with")
                continue
            a = perms.access_of(u.id)
            if not a.known:
                bad(f"{want}: iAppsControl gave no answer for {u.name} ({a.why_unknown})")
                continue
            ok(f"{want} (checked with {u.name}): {len(a.menus)} pages, {len(a.codes)} actions")

        head("7. Everyday screens each role loads")
        for role, calls in EVERYDAY.items():
            u = sample_user.get(role)
            if u is None:
                continue
            missing = []
            for method, path in calls:
                controlled = perms._match(rules, method, path)
                if controlled and not perms._match(perms.access_of(u.id).rules, method, path):
                    missing.append(f"{method} {path} ({controlled[0][2]})")
            if missing:
                bad(f"{EXPECTED_ROLE[role]} would be refused: " + "; ".join(missing))
            else:
                ok(f"{EXPECTED_ROLE[role]}: all {len(calls)} everyday lists allowed")
    finally:
        db.close()
        perms.set_client(None)
    return _end()


def _end() -> int:
    print()
    if problems:
        print(f"{len(problems)} PROBLEM(S) found" + (f", {len(warnings)} warning(s)" if warnings else "") + ".")
        return 1
    print("ALL CHECKS PASSED" + (f" ({len(warnings)} warning(s))" if warnings else "") + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
