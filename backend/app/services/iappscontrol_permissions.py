"""
iAppsControl decides which pages (menus) and actions (services) each person may use, the way HRMS
works: through their FMCG role(s) and anything granted to them directly (User -> Menu / Route
Permission).

Staff accounts (admins and survey persons), IAC_PERMISSIONS=enforce: iAppsControl decides alone.
  - An action defined in iAppsControl (Menu Grid Entry) is allowed only if the person holds it. When
    it belongs to an admin page (FMCG_ADMIN_...) and the person isn't an admin, that one request runs
    with admin rights (services/acting_role.py), so the page shows what it shows an admin.
  - A request that isn't one of those actions (a page's helper lists, opening one survey) keeps
    ShelfVoice's own rule, except when it comes from an admin page the person holds: the apps send
    the page's menu (PAGE_HEADER), and then it runs as admin too. The header can't give more than
    iAppsControl does: only a page the person holds counts.
  - Products, categories, recipes and survey questions stay changeable only by the Super Admin, and
    the Super Admin portal stays for the organization's login (api/access.py).

Report mode: ShelfVoice's own rules decide; what iAppsControl would refuse (or newly allow) is only
recorded. The Super Admin login: ShelfVoice's rules first, iAppsControl can only narrow them (check()).

When iAppsControl can't be asked (down, or the person isn't linked to it yet), the last answer that
was received is reused; with none at all, ShelfVoice's own rules decide alone (recorded as "unknown").
So iAppsControl being down never locks people out.

Answers are kept for IAC_PERMISSIONS_CACHE_SECONDS (default 30 seconds): a change made in iAppsControl
applies within that time. When the web or mobile app is shown again it asks for a fresh answer
(GET /auth/me?fresh=1, refresh()), so a change shows at once there. A role change made in ShelfVoice applies at once (the sync forgets that
person's answer when it copies the change).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from app import config

log = logging.getLogger("fmcg.iac_permissions")

# One request rule: method, compiled endpoint, permission code, menu.
Rule = tuple[str, "re.Pattern[str]", str, str]

_lock = threading.Lock()
_catalogue: Optional[tuple[float, list[Rule]]] = None   # (fetched at, rules)
_menu_list: Optional[tuple[float, list[dict]]] = None   # (fetched at, Menu Management rows)
_people: dict[int, tuple[float, "Access"]] = {}           # ShelfVoice user id -> (fetched at, access)
_report: deque = deque(maxlen=500)                        # recent refusals (and would-be refusals)
_fresh_at: dict[int, float] = {}                          # user id -> last fresh answer asked for (refresh())
FRESH_EVERY_SECONDS = 10                                  # at most one fresh answer per person this often
PAUSE_AFTER_FAILURE_SECONDS = 30                          # iAppsControl didn't answer: don't ask again this soon
_down_until = 0.0                                         # monotonic time until which iAppsControl isn't asked
_client = None  # tests: a client talking to a fake iAppsControl


def mode() -> str:
    return config.IAC_PERMISSIONS


def set_client(value) -> None:
    """Tests: use a client that talks to a fake iAppsControl."""
    global _client
    _client = value


def _c():
    if _client is not None:
        return _client
    from app.services.iappscontrol_client import client

    return client()


def _ask(call):
    """One permission lookup, without ever keeping a person waiting: a short timeout, and after a
    failure iAppsControl is left alone for PAUSE_AFTER_FAILURE_SECONDS (the last known answers are
    used meanwhile), so a slow or stopped iAppsControl can't make every sign-in and page wait."""
    global _down_until
    from app.services.iappscontrol_client import FAST_TIMEOUT, IacError

    if time.monotonic() < _down_until:
        raise IacError("iAppsControl didn't answer a moment ago: using the last known permissions.")
    try:
        return call(FAST_TIMEOUT)
    except Exception:
        _down_until = time.monotonic() + PAUSE_AFTER_FAILURE_SECONDS
        raise


def forget(user_id: Optional[int] = None) -> None:
    """Drops cached answers: one person's (their role changed) or everything."""
    global _catalogue, _menu_list, _down_until
    with _lock:
        if user_id is None:
            _down_until = 0.0
            _people.clear()
            _fresh_at.clear()
            _catalogue = None
            _menu_list = None
        else:
            _people.pop(int(user_id), None)


def refresh(user_id: int) -> bool:
    """Ask iAppsControl again now for this person (the apps call it when they're shown again, so a
    change made there shows at once). At most once per FRESH_EVERY_SECONDS per person, so it can't
    flood iAppsControl. Also re-reads the actions and menus, so new pages and actions show too.
    Returns True when the cached answers were dropped."""
    global _catalogue, _menu_list
    now = time.monotonic()
    with _lock:
        last = _fresh_at.get(int(user_id))
        if last is not None and now - last < FRESH_EVERY_SECONDS:
            return False
        _fresh_at[int(user_id)] = now
        _people.pop(int(user_id), None)
        _catalogue = None
        _menu_list = None
    return True


# ============================================================
# Endpoints: "/admin/users/:id" -> ^/admin/users/[^/]+$
# ============================================================

def _endpoint_rx(endpoint: str) -> Optional["re.Pattern[str]"]:
    e = (endpoint or "").strip().split("?", 1)[0]
    if not e:
        return None
    if not e.startswith("/"):
        e = "/" + e
    if e == "/api" or e.startswith("/api/"):  # typed with the proxy prefix in iAppsControl
        e = e[4:] or "/"
    e = e.rstrip("/") or "/"
    parts = []
    for piece in e.split("/"):
        if piece.startswith(":") or (piece.startswith("{") and piece.endswith("}")):
            parts.append("[^/]+")
        else:
            parts.append(re.escape(piece))
    return re.compile("^" + "/".join(parts) + "$")


def _rules(rows: list[dict]) -> list[Rule]:
    out = []
    for r in rows:
        rx = _endpoint_rx(str(r.get("API_ENDPOINT") or ""))
        method = str(r.get("HTTP_METHOD") or "").strip().upper()
        if rx is None or not method:
            continue
        status = str(r.get("STATUS") or "ACTIVE").upper()
        if status != "ACTIVE":
            continue
        out.append((method, rx, str(r.get("PERMISSION_CODE") or ""), str(r.get("MENU_NAME") or "")))
    return out


def _match(rules: list[Rule], method: str, path: str) -> list[Rule]:
    method = method.upper()
    path = path.rstrip("/") or "/"
    return [r for r in rules if r[0] == method and r[1].search(path)]


# ============================================================
# What iAppsControl controls, and what one person holds
# ============================================================

@dataclass
class Access:
    known: bool                       # False: iAppsControl couldn't be asked and nothing was cached
    roles: list[str] = field(default_factory=list)
    menus: set[str] = field(default_factory=set)
    codes: set[str] = field(default_factory=set)
    rules: list[Rule] = field(default_factory=list)
    why_unknown: str = ""


def catalogue() -> Optional[list[Rule]]:
    """Every FMCG action defined in iAppsControl; the last good copy if it can't be asked now."""
    global _catalogue
    now = time.monotonic()
    with _lock:
        cached = _catalogue
    if cached and now - cached[0] < config.IAC_PERMISSIONS_CACHE_SECONDS:
        return cached[1]
    try:
        rules = _rules(_ask(lambda t: _c().app_functions(timeout=t)))
    except Exception as e:  # noqa: BLE001 - iAppsControl down: keep the last copy
        log.warning("iAppsControl actions could not be read: %s", e)
        return cached[1] if cached else None
    with _lock:
        _catalogue = (now, rules)
    return rules


def menus() -> Optional[list[dict]]:
    """Every active FMCG menu (labels, order, icons, parents); the last good copy if it can't be asked."""
    global _menu_list
    now = time.monotonic()
    with _lock:
        cached = _menu_list
    if cached and now - cached[0] < config.IAC_PERMISSIONS_CACHE_SECONDS:
        return cached[1]
    try:
        rows = list(_ask(lambda t: _c().app_menus(timeout=t)))
    except Exception as e:  # noqa: BLE001
        log.warning("iAppsControl menus could not be read: %s", e)
        return cached[1] if cached else None
    with _lock:
        _menu_list = (now, rows)
    return rows


def _record_no(user_id: int) -> Optional[int]:
    from app.database.database import SessionLocal
    from app.database.models import IacUserSync

    db = SessionLocal()
    try:
        row = db.query(IacUserSync.iac_record_no).filter(IacUserSync.user_id == user_id,
                                                         IacUserSync.status != "removed").first()
        return int(row[0]) if row and row[0] else None
    finally:
        db.close()


def access_of(user_id: int) -> Access:
    """This person's FMCG roles, menus and actions (cached)."""
    now = time.monotonic()
    with _lock:
        cached = _people.get(int(user_id))
    if cached and now - cached[0] < config.IAC_PERMISSIONS_CACHE_SECONDS:
        return cached[1]
    record_no = _record_no(user_id)
    if not record_no:
        return cached[1] if cached else Access(known=False, why_unknown="not linked to iAppsControl yet")
    try:
        data = _ask(lambda t: _c().user_access(record_no, timeout=t))
    except Exception as e:  # noqa: BLE001
        log.warning("iAppsControl permissions of user %s could not be read: %s", user_id, e)
        return cached[1] if cached else Access(known=False, why_unknown="iAppsControl could not be reached")
    services = data.get("services") or []
    access = Access(
        known=True,
        roles=[str(r.get("APPL_ROLE_NAME") or "") for r in data.get("roles") or []],
        menus={str(m.get("MENU_NAME") or "") for m in data.get("menus") or []} - {""},
        codes={str(s.get("PERMISSION_CODE") or "") for s in services} - {""},
        rules=_rules(services),
    )
    with _lock:
        _people[int(user_id)] = (now, access)
    return access


# ============================================================
# The decision for one request
# ============================================================

def check(account: dict, method: str, path: str) -> tuple[bool, Optional[str]]:
    """(allowed?, the permission code that was missing). Never raises."""
    if mode() == "off":
        return True, None
    try:
        rules = catalogue()
        if rules is None:
            _note(account, method, path, None, "unknown", "iAppsControl actions could not be read")
            return True, None
        controlled = _match(rules, method, path)
        if not controlled:
            return True, None  # not one of the actions iAppsControl controls
        access = access_of(int(account["id"]))
        if not access.known:
            _note(account, method, path, controlled[0][2], "unknown", access.why_unknown)
            return True, None
        if _match(access.rules, method, path):
            return True, None
        code = controlled[0][2]
        _note(account, method, path, code, "refused" if mode() == "enforce" else "would_refuse",
              f"no action {method} {path} for roles {', '.join(access.roles) or 'none'}")
        return mode() != "enforce", code
    except Exception:  # noqa: BLE001 - a bug here must not take the API down
        log.exception("iAppsControl permission check failed for %s %s", method, path)
        return True, None


# ============================================================
# Staff accounts: iAppsControl decides (enforce)
# ============================================================

ADMIN_PAGE_PREFIX = "FMCG_ADMIN_"
SUPER_ADMIN_PREFIX = "FMCG_SA_"
# The page a request comes from: the web and mobile apps send its menu in this header (or, for media
# links that can't carry headers, the ?sv_page= parameter).
PAGE_HEADER = "x-shelfvoice-page"


@dataclass
class Decision:
    allowed: bool
    as_admin: bool = False       # this request runs with admin rights (an admin page given in iAppsControl)
    code: Optional[str] = None   # the permission code that was missing
    by_iac: bool = False         # refused by iAppsControl (not by ShelfVoice's own rule)


def decide_staff(account: dict, method: str, path: str, admin_only: bool, page: Optional[str] = None) -> Decision:
    """An admin's or survey person's request. admin_only: ShelfVoice's own rule reserves it for admins.
    page: the menu of the page the request comes from (PAGE_HEADER), if the app sent one.
    Never raises: on any problem ShelfVoice's own rule decides."""
    is_admin = account.get("role") == "admin"
    own_rule = is_admin or not admin_only
    m = mode()
    if m == "off":
        return Decision(own_rule)
    try:
        rules = catalogue()
        if rules is None:
            _note(account, method, path, None, "unknown", "iAppsControl actions could not be read")
            return Decision(own_rule)
        controlled = _match(rules, method, path)
        access = access_of(int(account["id"]))
        if not access.known:
            if controlled:
                _note(account, method, path, controlled[0][2], "unknown", access.why_unknown)
            return Decision(own_rule)
        # An admin page this person holds, that the request comes from: it runs with that page's rights.
        admin_page = bool(page and page.startswith(ADMIN_PAGE_PREFIX) and page in access.menus)
        if controlled:
            held = _match(access.rules, method, path)
            super_admin = all(r[3].startswith(SUPER_ADMIN_PREFIX) for r in controlled)
            if held:
                if m == "enforce" and not super_admin:
                    as_admin = not is_admin and (admin_page or any(r[3].startswith(ADMIN_PAGE_PREFIX) for r in held))
                    return Decision(True, as_admin=as_admin)
                if not own_rule and m == "report" and not super_admin:
                    _note(account, method, path, held[0][2], "would_allow",
                          "given in iAppsControl; allowed once IAC_PERMISSIONS=enforce")
                return Decision(own_rule)
            code = controlled[0][2]
            if own_rule:
                _note(account, method, path, code, "refused" if m == "enforce" else "would_refuse",
                      f"no action {method.upper()} {path} for roles {', '.join(access.roles) or 'none'}")
            if m == "enforce":
                return Decision(False, code=code, by_iac=own_rule)
            return Decision(own_rule)
        # Not an action iAppsControl defines: one of a page's helper requests.
        if m == "enforce" and not is_admin and admin_page:
            return Decision(True, as_admin=True)
        return Decision(own_rule)
    except Exception:  # noqa: BLE001 - a bug here must not take the API down
        log.exception("iAppsControl permission check failed for %s %s", method, path)
        return Decision(own_rule)


def _note(account: dict, method: str, path: str, code: Optional[str], outcome: str, why: str) -> None:
    entry = {"at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z", "user_id": account.get("id"),
             "name": account.get("name"), "role": account.get("role"), "method": method.upper(),
             "path": path, "permission_code": code, "outcome": outcome, "why": why}
    with _lock:
        _report.append(entry)
    log.warning("iAppsControl permission %s: %s %s user=%s role=%s code=%s (%s)", outcome, method.upper(),
                path, account.get("id"), account.get("role"), code, why)


def report(limit: int = 200) -> dict:
    """Recent refusals, would-be refusals and unknown answers, newest first, plus totals."""
    with _lock:
        entries = list(_report)
    totals: dict[str, int] = {}
    for e in entries:
        totals[e["outcome"]] = totals.get(e["outcome"], 0) + 1
    return {"mode": mode(), "totals": totals, "entries": list(reversed(entries))[:limit]}


def _nav(held: set[str], rows: list[dict]) -> list[dict]:
    """The person's menus and the groups above them, as Menu Management describes them."""
    by_no = {str(r.get("RECORD_NO")): r for r in rows}
    keep: dict[str, dict] = {}
    for r in rows:
        name = str(r.get("MENU_NAME") or "")
        if name not in held:
            continue
        seen = set()
        while r is not None and str(r.get("RECORD_NO")) not in seen:
            seen.add(str(r.get("RECORD_NO")))
            keep[str(r.get("RECORD_NO"))] = r
            parent = r.get("PARENT_MENU_ID")
            r = by_no.get(str(parent)) if parent not in (None, "") else None
    out = []
    for r in keep.values():
        parent = by_no.get(str(r.get("PARENT_MENU_ID"))) if r.get("PARENT_MENU_ID") not in (None, "") else None
        try:
            order = int(r.get("MENU_ORDER_SEQ") or 0)
        except (TypeError, ValueError):
            order = 0
        out.append({"menu": str(r.get("MENU_NAME") or ""),
                    "label": str(r.get("MENU_DISP_TEXT") or r.get("MENU_NAME") or ""),
                    "order": order, "icon": str(r.get("MENU_UI_ICON") or "") or None,
                    "type": str(r.get("MENU_UI_TYPE") or "link").lower(),
                    "parent": str(parent.get("MENU_NAME") or "") if parent else None})
    return sorted(out, key=lambda x: (x["order"], x["label"].lower()))


def for_account(user) -> Optional[dict]:
    """What the web and mobile apps need to show only the allowed pages and buttons, and to draw the
    sidebar from Menu Management (labels, order, groups, icons). None when IAC_PERMISSIONS is off."""
    if mode() == "off":
        return None
    rules = catalogue()
    access = access_of(int(user.id)) if rules is not None else Access(known=False)
    rows = menus() if access.known else None
    known = bool(access.known and rules is not None)
    controlled = {r[3] for r in rules or [] if r[3]} | {str(r.get("MENU_NAME") or "") for r in rows or []}
    return {
        "mode": mode(),
        "known": known,
        # True: the person's pages are exactly the menus iAppsControl gives them (staff, enforce).
        "full": known and mode() == "enforce" and getattr(user, "role", None) != "client",
        "roles": access.roles,
        "menus": sorted(access.menus),
        "actions": sorted(access.codes),
        # Codes and menus iAppsControl controls: anything else is not restricted by it.
        "controlled_actions": sorted({r[2] for r in rules or [] if r[2]}),
        "controlled_menus": sorted(controlled - {""}),
        "nav": _nav(access.menus, rows) if rows else [],
    }
