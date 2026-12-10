"""
Copies the accounts that existed before the iAppsControl sync was switched on.

Run from the backend folder (with the virtual environment active):
    python -m app.tools.iac_backfill                dry run: shows what would happen, changes nothing
    python -m app.tools.iac_backfill --apply        copies every account now and shows the result
    python -m app.tools.iac_backfill --retry-failed copies only the accounts whose last copy failed

The dry run only reads iAppsControl. For each account it shows the FMCG role it gets and
whether it is linked to an existing iAppsControl user (e.g. an HRMS employee with the same
email or mobile), created there, or needs fixing by hand (it matches several users).

Needs IAC_BASE_URL, IAC_SERVICE_USER and IAC_SERVICE_PASSWORD in backend/.env; --apply and
--retry-failed also need IAC_SYNC_ENABLED=true. Never prints passwords or tokens.
"""

from __future__ import annotations

import argparse

from app import config
from app.database.database import SessionLocal
from app.database.migrations import run_migrations
from app.database.models import IacUserSync, User
from app.services import iappscontrol_sync as sync
from app.services.iappscontrol_client import IacClient, IacError


def _client() -> IacClient:
    missing = [n for n, v in (("IAC_BASE_URL", config.IAC_BASE_URL), ("IAC_SERVICE_USER", config.IAC_SERVICE_USER),
                              ("IAC_SERVICE_PASSWORD", config.IAC_SERVICE_PASSWORD)) if not v]
    if missing:
        raise SystemExit(f"Set {', '.join(missing)} in backend/.env first.")
    return IacClient(config.IAC_BASE_URL, config.IAC_SERVICE_USER, config.IAC_SERVICE_PASSWORD, config.IAC_APP_ID)


def dry_run() -> int:
    c = _client()
    try:
        users = c.list_users()
        roles = c.app_roles()
        c.app_record_no()
    except IacError as e:
        raise SystemExit(f"Can't read iAppsControl: {e}")
    db = SessionLocal()
    problems = 0
    try:
        links = {r.user_id: r for r in db.query(IacUserSync).all()}
        accounts = db.query(User).order_by(User.role, User.name).all()
        print(f"{len(accounts)} ShelfVoice account(s), {len(users)} iAppsControl user(s). Dry run: nothing is changed.\n")
        claimed: dict[int, int] = {r.iac_record_no: r.user_id for r in links.values()
                                   if r.iac_record_no and r.status != "removed"}
        for u in accounts:
            role = sync.ROLE_MAP.get(u.role)
            who = f"#{u.id:<5} {u.name[:28]:<28} {u.role:<9} -> {role or '?':<17}"
            link = links.get(u.id)
            if role is None:
                problems += 1
                print(f"{who} PROBLEM: no FMCG role for ShelfVoice role {u.role!r}")
                continue
            if role not in roles:
                problems += 1
                print(f"{who} PROBLEM: role {role} does not exist (or is inactive) in iAppsControl")
                continue
            if link and link.status == "synced" and link.iac_record_no:
                print(f"{who} already synced (iAppsControl #{link.iac_record_no} {link.iac_user_id})")
                continue
            matches = sync.find_existing(users, u)
            if len(matches) > 1:
                problems += 1
                names = ", ".join(f"#{m['RECORD_NO']} {m.get('USER_ID')}" for m in matches)
                print(f"{who} PROBLEM: matches several iAppsControl users ({names})")
            elif matches:
                m = matches[0]
                other = claimed.get(int(m["RECORD_NO"]))
                if other and other != u.id:
                    problems += 1
                    print(f"{who} PROBLEM: iAppsControl user {m.get('USER_ID')} is already linked to account #{other}")
                else:
                    claimed[int(m["RECORD_NO"])] = u.id
                    print(f"{who} link to existing iAppsControl #{m['RECORD_NO']} {m.get('USER_ID')}")
            elif sync.login_id(u):
                print(f"{who} create in iAppsControl as {sync.login_id(u)}")
            else:
                problems += 1
                print(f"{who} PROBLEM: no mobile or email to use as the iAppsControl user ID")
            if not u.is_active:
                print(f"{'':<64} (disabled: its role is given INACTIVE)")
    finally:
        db.close()
    print(f"\n{problems} problem(s).", "Fix them in iAppsControl first, then run with --apply." if problems
          else "Run again with --apply to copy them.")
    return 1 if problems else 0


def apply(only_failed: bool) -> int:
    if not config.IAC_SYNC_ENABLED:
        raise SystemExit("Set IAC_SYNC_ENABLED=true in backend/.env first (then restart the API).")
    c = _client()
    db = SessionLocal()
    try:
        if only_failed:
            rows = db.query(IacUserSync).filter(IacUserSync.status == "failed").all()
            for r in rows:
                sync.request_sync(db, r.user_id)
            print(f"{len(rows)} failed account(s) queued again.")
        else:
            print(f"{sync.queue_everyone(db)} account(s) queued.")
    finally:
        db.close()
    totals: dict[str, int] = {}
    while True:
        counts = sync.run_due(limit=50, c=c)
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        if not counts:
            break
    db = SessionLocal()
    try:
        failed = db.query(IacUserSync).filter(IacUserSync.status == "failed").all()
        print("Done:", ", ".join(f"{v} {k}" for k, v in sorted(totals.items())) or "nothing was due")
        for r in failed:
            print(f"  account #{r.user_id} failed: {r.last_error}")
        if failed:
            print("These are retried automatically by the API, or run: python -m app.tools.iac_backfill --retry-failed")
        return 1 if failed else 0
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy existing ShelfVoice accounts to iAppsControl")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="copy every account now (default: dry run)")
    group.add_argument("--retry-failed", action="store_true", help="copy only the accounts whose last copy failed")
    args = parser.parse_args()
    run_migrations()  # makes sure the iac_user_sync table exists
    if args.apply or args.retry_failed:
        raise SystemExit(apply(only_failed=args.retry_failed))
    raise SystemExit(dry_run())


if __name__ == "__main__":
    main()
