"""
Copies ShelfVoice accounts to iAppsControl (the central user / role / menu manager
HRMS also uses), so nobody has to create them there by hand.

How it works
  1. Any change to an account (added, role, active, mobile, email, deleted) marks its row in
     iac_user_sync "pending", in the same database transaction as the change. This is a
     database hook, so every way of creating or changing an account is covered: the Team page,
     Super Admins, first-time setup, sign-up and the command-line tools.
  2. A background thread in the API copies pending rows a few seconds later. The person who
     made the change never waits for iAppsControl.
  3. A failed copy is tried again after 1, 5 and 30 minutes, then only by the Retry button
     (Team page / Super Admins) or python -m app.tools.iac_backfill.

What is copied
  - The user: found in iAppsControl (same login ID, email or mobile: e.g. an HRMS employee is
    reused), or created with a random password (D2: the ShelfVoice password is never sent).
  - Access to the FMCG application, and exactly one FMCG role:
        executive -> FMCG_SURVEYOR,  admin -> FMCG_ADMIN,  client (Super Admin) -> FMCG_SUPER_ADMIN
  - A disabled account keeps its role in iAppsControl, marked INACTIVE.
  - A deleted account loses its FMCG role and FMCG access in iAppsControl.

The user in iAppsControl is never changed or deleted (it may be an HRMS employee): only
its FMCG application access and FMCG role are. Other applications' roles are never touched.

Off unless IAC_SYNC_ENABLED=true (config.py). Off, nothing is queued or sent.
"""

from __future__ import annotations

import secrets
import threading
import traceback
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import event, inspect as sa_inspect, select, update
from sqlalchemy.orm import Session

from app import config

ROLE_MAP = {"executive": "FMCG_SURVEYOR", "admin": "FMCG_ADMIN", "client": "FMCG_SUPER_ADMIN"}

# A change to one of these copies the account again (name and age don't matter there).
WATCHED = ("role", "is_active", "mobile", "email")

RETRY_MINUTES = (1, 5, 30)        # after the 1st, 2nd and 3rd failure; then Retry by hand
POLL_SECONDS = 5                  # an idle thread checks the queue this often
STALE_WORKING = timedelta(minutes=5)  # a copy "working" this long was interrupted: try again
BATCH = 20

_wake = threading.Event()
_started = False


def _now() -> datetime:
    """UTC now in whole seconds. MySQL DATETIME rounds fractions (…:42.6 is stored as …:43),
    so a row queued "now" would only become due a second later and be skipped."""
    return datetime.utcnow().replace(microsecond=0)


def enabled() -> bool:
    return bool(config.IAC_SYNC_ENABLED)


def login_id(user) -> Optional[str]:
    """The person's ShelfVoice sign-in (mobile, else email): their USER_ID in iAppsControl."""
    return (user.mobile or user.email or None) if user is not None else None


# ============================================================
# 1. Queue: the database hook
# ============================================================

def _queue(connection, user_id: int, action: str, snapshot_login: Optional[str] = None) -> None:
    """Marks the account pending (insert or update), inside the caller's transaction."""
    from app.database.models import IacUserSync

    t = IacUserSync.__table__
    now = _now()
    row = connection.execute(select(t.c.id, t.c.iac_user_id).where(t.c.user_id == user_id)).first()
    if row is None:
        connection.execute(t.insert().values(
            user_id=user_id, action=action, status="pending", attempts=0, next_attempt_at=now,
            iac_user_id=snapshot_login if action == "remove" else None, created_at=now, mod_at=now,
        ))
        return
    values = dict(action=action, status="pending", attempts=0, next_attempt_at=now, claimed_at=None,
                  last_error=None, mod_at=now)
    if action == "remove" and not row.iac_user_id and snapshot_login:
        values["iac_user_id"] = snapshot_login
    connection.execute(t.update().where(t.c.id == row.id).values(**values))


def _changed(user) -> bool:
    state = sa_inspect(user)
    return any(state.attrs[name].history.has_changes() for name in WATCHED)


@event.listens_for(Session, "after_flush")
def _queue_user_changes(session, flush_context):  # noqa: ARG001 (SQLAlchemy event signature)
    if not enabled():
        return
    from app.database.models import User

    work = []
    for obj in session.new:
        if isinstance(obj, User) and obj.id is not None:
            work.append((obj.id, "upsert", None))
    for obj in session.dirty:
        if isinstance(obj, User) and obj.id is not None and _changed(obj):
            work.append((obj.id, "upsert", None))
    for obj in session.deleted:
        if isinstance(obj, User) and obj.id is not None:
            work.append((obj.id, "remove", login_id(obj)))
    if not work:
        return
    connection = session.connection()
    for user_id, action, snapshot in work:
        _queue(connection, user_id, action, snapshot)
    session.info["iac_queued"] = True


@event.listens_for(Session, "after_commit")
def _wake_after_commit(session):
    if session.info.pop("iac_queued", False):
        _wake.set()


@event.listens_for(Session, "after_rollback")
def _forget_after_rollback(session):
    session.info.pop("iac_queued", None)


def request_sync(db: Session, user_id: int) -> None:
    """The Retry button: copy this account again now (also after it was given up on)."""
    from app.database.models import User

    user = db.get(User, user_id)
    _queue(db.connection(), user_id, "upsert" if user is not None else "remove", login_id(user))
    db.commit()
    _wake.set()


def queue_everyone(db: Session) -> int:
    """Backfill: mark every account pending. Returns how many."""
    from app.database.models import User

    ids = [uid for (uid,) in db.query(User.id).all()]
    connection = db.connection()
    for uid in ids:
        _queue(connection, uid, "upsert")
    db.commit()
    _wake.set()
    return len(ids)


# ============================================================
# 2. Status for the Team page and Super Admins
# ============================================================

def status_out(row) -> Optional[dict]:
    if row is None:
        return None
    return {
        "status": row.status,
        "role": row.synced_role,
        "error": row.last_error,
        "attempts": row.attempts,
        "synced_at": row.synced_at.isoformat() + "Z" if row.synced_at else None,
        "next_attempt_at": row.next_attempt_at.isoformat() + "Z" if row.next_attempt_at else None,
    }


def statuses(db: Session, user_ids) -> dict[int, Optional[dict]]:
    """{user id: sync status} for these accounts; empty when the sync is off."""
    from app.database.models import IacUserSync

    ids = list(user_ids)
    if not enabled() or not ids:
        return {}
    rows = db.query(IacUserSync).filter(IacUserSync.user_id.in_(ids)).all()
    found = {r.user_id: status_out(r) for r in rows}
    # An account that changed before the sync was switched on has no row yet.
    return {uid: found.get(uid) or {"status": "not_synced", "role": None, "error": None, "attempts": 0,
                                     "synced_at": None, "next_attempt_at": None} for uid in ids}


# ============================================================
# 3. The copy itself
# ============================================================

def _digits(value) -> str:
    d = "".join(ch for ch in str(value or "") if ch.isdigit())
    return d[-10:]


def find_existing(users: list[dict], user) -> list[dict]:
    """iAppsControl users that are this person: same login ID, email or mobile."""
    ids = {v.lower() for v in (user.mobile, user.email) if v}
    email = (user.email or "").lower()
    mobile = _digits(user.mobile) if user.mobile else ""
    service = (config.IAC_SERVICE_USER or "").lower()
    out = {}
    for u in users:
        uid = str(u.get("USER_ID") or "").lower()
        if uid and uid == service:
            continue  # never the service account itself
        if (uid and uid in ids) or (email and str(u.get("EMAIL") or "").lower() == email) or (
                mobile and mobile in (_digits(u.get("MOBILE_NO")), _digits(u.get("PHONE")))):
            out[int(u["RECORD_NO"])] = u
    return list(out.values())


def _random_password() -> str:
    # The person never uses it: they sign in to ShelfVoice, not to iAppsControl (D2).
    return secrets.token_urlsafe(24) + "aA1!"


def _linked_elsewhere(db: Session, record_no: int, user_id: int) -> Optional[int]:
    from app.database.models import IacUserSync

    other = db.query(IacUserSync.user_id).filter(IacUserSync.iac_record_no == record_no,
                                                 IacUserSync.user_id != user_id,
                                                 IacUserSync.status != "removed").first()
    return other[0] if other else None


def resolve_user(c, db: Session, user, row) -> tuple[int, str, bool]:
    """(iAppsControl RECORD_NO, its USER_ID, created now?) for this ShelfVoice account."""
    from app.services.iappscontrol_client import IacError

    if row is not None and row.iac_record_no:
        found = c.get_user(row.iac_record_no)
        if found:
            return int(found["RECORD_NO"]), str(found.get("USER_ID") or row.iac_user_id or ""), False
        # Deleted in iAppsControl since: find or create it again.

    users = c.list_users()
    matches = find_existing(users, user)
    if len(matches) > 1:
        names = ", ".join(f"#{m['RECORD_NO']} {m.get('USER_ID')}" for m in matches)
        raise IacError(f"Matches several iAppsControl users ({names}). Merge or fix them in iAppsControl, then Retry.")
    if matches:
        m = matches[0]
        other = _linked_elsewhere(db, int(m["RECORD_NO"]), user.id)
        if other:
            raise IacError(f"iAppsControl user {m.get('USER_ID')} is already linked to ShelfVoice account #{other}.")
        return int(m["RECORD_NO"]), str(m.get("USER_ID") or ""), False

    new_id = login_id(user)
    if not new_id:
        raise IacError("The account has no mobile or email to use as its iAppsControl user ID.")
    record_no = c.create_user(user_id=new_id, name=user.name, password=_random_password(),
                              email=user.email, mobile=user.mobile)
    if not record_no:  # older iAppsControl versions don't return it
        for u in c.list_users():
            if str(u.get("USER_ID") or "").lower() == new_id.lower():
                record_no = int(u["RECORD_NO"])
                break
    if not record_no:
        raise IacError(f"Created {new_id} in iAppsControl but could not find it afterwards.")
    return int(record_no), new_id, True


def _fmcg(rows: list[dict], app_id: str) -> list[dict]:
    return [r for r in rows if str(r.get("APPL_ID") or "").upper() == app_id.upper()]


def apply_access(c, record_no: int, role_name: str, active: bool, previous_role: Optional[str] = None,
                 role_changed: bool = True) -> None:
    """The FMCG application, and the standard FMCG role of the person's ShelfVoice role.

    The standard role is given (and an earlier standard role taken away) only when the account is
    first copied or its ShelfVoice role changed (role_changed). Otherwise roles are left exactly as
    they are in iAppsControl: someone may have given this employee other FMCG roles, or taken the
    standard one away on purpose, and the sync must not undo that. Other FMCG roles are never touched.
    Disabling / enabling the account sets the standard role INACTIVE / ACTIVE, if it is still there.
    """
    from app.services.iappscontrol_client import IacError

    if not _fmcg(c.user_apps(record_no), c.app_id):
        c.add_user_app(record_no, c.app_record_no())
    status = "ACTIVE" if active else "INACTIVE"
    held = _fmcg(c.user_roles(record_no), c.app_id)
    mine = [r for r in held if r.get("APPL_ROLE_NAME") == role_name]
    if role_changed:
        roles = c.app_roles()
        if role_name not in roles:
            raise IacError(f"iAppsControl has no active role {role_name} in the {c.app_id} application.")
        for r in held:
            if previous_role and previous_role != role_name and r.get("APPL_ROLE_NAME") == previous_role:
                c.remove_user_role(r["RECORD_NO"])  # the standard role of the person's earlier ShelfVoice role
        for extra in mine[1:]:
            c.remove_user_role(extra["RECORD_NO"])  # a duplicate of the standard role
        if not mine:
            c.add_user_role(record_no, roles[role_name], status)
            return
    if mine and str(mine[0].get("STATUS") or "").upper() != status:
        c.set_user_role_status(mine[0]["RECORD_NO"], status)


def _only_shelfvoice_used_it(c, account: Optional[dict]) -> bool:
    """True when the iAppsControl account has no access to any app and no role at all, isn't an
    HRMS employee (EMP_ID) and has no validity dates. Only such accounts are switched on or off
    by the sync; anyone with other access is left exactly as they are."""
    if not account or account.get("EMP_ID"):
        return False
    if account.get("USER_VALID_FROM_DT") or account.get("USER_VALID_TO_DT"):
        return False
    record_no = int(account["RECORD_NO"])
    return not c.user_apps(record_no) and not c.user_roles(record_no)


def _status(account: Optional[dict]) -> str:
    return str((account or {}).get("USER_STATUS") or "").upper()


def remove_access(c, record_no: int) -> bool:
    """Removes the FMCG role(s) and the FMCG application. The account itself is never deleted;
    it is set INACTIVE only if nothing else uses it. Returns True when it was set INACTIVE."""
    for r in _fmcg(c.user_roles(record_no), c.app_id):
        c.remove_user_role(r["RECORD_NO"])
    for a in _fmcg(c.user_apps(record_no), c.app_id):
        c.remove_association(a["RECORD_NO"])
    account = c.get_user(record_no)
    if _status(account) != "INACTIVE" and _only_shelfvoice_used_it(c, account):
        c.set_user_status(account, "INACTIVE")
        return True
    return False


def _reactivate_if_parked(c, record_no: int) -> None:
    """An account the sync set INACTIVE when the person was deleted, now added to ShelfVoice again."""
    account = c.get_user(record_no)
    if _status(account) == "INACTIVE" and _only_shelfvoice_used_it(c, account):
        c.set_user_status(account, "ACTIVE")


def sync_user(db: Session, user_id: int, c=None) -> dict:
    """Copies one account now. Returns the link; raises IacError when it can't."""
    from app.database.models import IacUserSync, User
    from app.services.iappscontrol_client import client

    c = c or client()
    row = db.query(IacUserSync).filter(IacUserSync.user_id == user_id).first()
    user = db.get(User, user_id)
    if user is None:
        record_no = row.iac_record_no if row is not None else None
        if not record_no and row is not None and row.iac_user_id:
            for u in c.list_users():  # never synced: find it by its exact login ID only
                if str(u.get("USER_ID") or "").lower() == row.iac_user_id.lower():
                    record_no = int(u["RECORD_NO"])
                    break
        deactivated = remove_access(c, record_no) if record_no else False
        return {"action": "remove", "iac_record_no": record_no, "iac_user_id": row.iac_user_id if row else None,
                "role": None, "deactivated": deactivated}
    role_name = ROLE_MAP.get(user.role)
    if not role_name:
        from app.services.iappscontrol_client import IacError

        raise IacError(f"ShelfVoice role {user.role!r} has no FMCG role in iAppsControl.")
    record_no, iac_user_id, created = resolve_user(c, db, user, row)
    # Save the link at once, so a failure further on doesn't create the user twice.
    _save_link(db, user_id, record_no, iac_user_id)
    if not created and user.is_active:
        _reactivate_if_parked(c, record_no)  # before FMCG access is added back: it checks for none
    previous = row.synced_role if row is not None else None
    # First copy, or the ShelfVoice role changed: give the standard role. Otherwise keep whatever
    # roles iAppsControl has for this employee (see apply_access).
    role_changed = previous is None or previous != role_name or created
    apply_access(c, record_no, role_name, bool(user.is_active), previous, role_changed)
    return {"action": "upsert", "iac_record_no": record_no, "iac_user_id": iac_user_id, "role": role_name,
            "created": created}


def _save_link(db: Session, user_id: int, record_no: int, iac_user_id: str) -> None:
    from app.database.models import IacUserSync

    t = IacUserSync.__table__
    db.execute(update(t).where(t.c.user_id == user_id).values(iac_record_no=record_no, iac_user_id=iac_user_id))
    db.commit()


# ============================================================
# 4. The background thread
# ============================================================

def _claim(db: Session, row_id: int, now: datetime) -> bool:
    from app.database.models import IacUserSync

    t = IacUserSync.__table__
    result = db.execute(update(t).where(
        t.c.id == row_id, t.c.status.in_(("pending", "failed")), t.c.next_attempt_at <= now,
    ).values(status="working", claimed_at=now))
    db.commit()
    return result.rowcount == 1


def _finish(db: Session, row_id: int, claimed_at: datetime, **values) -> None:
    """Only if nothing changed the account meanwhile (then it is pending again and runs once more)."""
    from app.database.models import IacUserSync

    t = IacUserSync.__table__
    db.execute(update(t).where(t.c.id == row_id, t.c.status == "working", t.c.claimed_at == claimed_at)
               .values(mod_at=_now(), **values))
    db.commit()


def process(db: Session, row_id: int, c=None) -> str:
    """Copies one claimed row. Returns its new status."""
    from app.database.models import IacUserSync
    from app.services.iappscontrol_client import IacError

    row = db.get(IacUserSync, row_id)
    claimed_at = row.claimed_at
    user_id, attempts = row.user_id, row.attempts
    try:
        result = sync_user(db, user_id, c)
    except Exception as e:  # noqa: BLE001 (any failure is recorded and retried)
        db.rollback()
        attempts += 1
        message = str(e) if isinstance(e, IacError) else f"{type(e).__name__}: {e}"
        if not isinstance(e, IacError):
            traceback.print_exc()
        delay = RETRY_MINUTES[attempts - 1] if attempts <= len(RETRY_MINUTES) else None
        _finish(db, row_id, claimed_at, status="failed", attempts=attempts, last_error=message[:1000],
                next_attempt_at=_now() + timedelta(minutes=delay) if delay else None)
        print(f"iAppsControl sync of account #{user_id} failed (try {attempts}): {message}", flush=True)
        return "failed"
    status = "removed" if result["action"] == "remove" else "synced"
    _finish(db, row_id, claimed_at, status=status, attempts=0, last_error=None, next_attempt_at=None,
            synced_at=_now(), synced_role=result["role"])
    from app.services import iappscontrol_permissions

    iappscontrol_permissions.forget(user_id)  # their new role's pages apply at once, not after the cache time
    return status


def run_due(limit: int = BATCH, c=None) -> dict:
    """Copies every row that is due now. Returns {status: count}."""
    from app.database.database import SessionLocal
    from app.database.models import IacUserSync

    counts: dict[str, int] = {}
    db = SessionLocal()
    try:
        now = _now()
        t = IacUserSync.__table__
        # A copy interrupted half-way (the API stopped): try it again.
        db.execute(update(t).where(t.c.status == "working", t.c.claimed_at < now - STALE_WORKING)
                   .values(status="pending", next_attempt_at=now))
        db.commit()
        due = [rid for (rid,) in db.query(IacUserSync.id).filter(
            IacUserSync.status.in_(("pending", "failed")), IacUserSync.next_attempt_at <= now,
        ).order_by(IacUserSync.next_attempt_at).limit(limit).all()]
        for rid in due:
            if _claim(db, rid, now):
                status = process(db, rid, c)
                counts[status] = counts.get(status, 0) + 1
    finally:
        db.close()
    return counts


def _loop() -> None:
    while True:
        _wake.wait(POLL_SECONDS)
        _wake.clear()
        try:
            counts = run_due()
            while sum(counts.values()) >= BATCH:  # a long queue (backfill): keep going
                counts = run_due()
        except Exception:  # noqa: BLE001 (the thread must keep running)
            traceback.print_exc()


def start() -> None:
    """Called once by the API at startup (main.py)."""
    global _started
    if _started or not enabled():
        return
    _started = True
    threading.Thread(target=_loop, name="iac-sync", daemon=True).start()
    print(f"iAppsControl sync: on ({config.IAC_BASE_URL}, app {config.IAC_APP_ID}).", flush=True)
