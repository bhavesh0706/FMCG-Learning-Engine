"""
Team management for admins (web "Team" page).

GET  /admin/users                     every account with its survey numbers
POST /admin/users                     add a team member (admin sets the password)
PUT  /admin/users/{user_id}           change can_view_history, is_active, role, name, age, gender
PUT  /admin/users/{user_id}/password  set a new password (e.g. forgotten)
GET  /admin/users/{user_id}/products  products assigned to this executive
PUT  /admin/users/{user_id}/products  {product_ids: [...]} replace them
GET  /admin/products/{product_id}/executives  executives assigned to this product
PUT  /admin/products/{product_id}/executives  {user_ids: [...]} replace them ([] = every executive)
POST /admin/users/{user_id}/sign-out  sign this person out of every device (lost phone)
GET  /admin/audit                     the activity log (who changed what, when), newest first

A password reset, disabling an account or changing its role also signs that
person out of every device.

The Team is only the research team's own people (admins and survey persons).
The organization's login is NOT managed here: it is created and its password
reset on the server (python -m app.tools.organization), and it never appears
in these lists.

Note: the web app has no login yet, so these are open to anyone who can reach
the backend, like the rest of the web API. Admin login for the web is the next step.

Register in app/main.py:
    from app.api.admin import router as admin_router
    app.include_router(admin_router)
"""

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.services.text_limits import OptionalPersonName, PersonName
from sqlalchemy.orm import Session

from app.api.ownership import account
from app.api.auth import (
    _parse_identifier,
    _user_out,
    check_password,
    hash_password,
    link_earlier_surveys,
    sign_out_everywhere,
    survey_counts,
    surveys_of,
)
from app.database.database import get_db
from app.database.models import AuditLog, Product, User
from app.services import audit, iappscontrol_sync
from app.services.notifications import notify_product_assigned
from app.services.product_access import (
    AssignmentError,
    assignees_for_product,
    assignments_for_user,
    current_round_of,
    set_product_users,
    set_user_products,
    started_product_ids,
    visible_product_ids,
)

router = APIRouter(prefix="/admin", tags=["Admin"])


def _member_or_404(db: Session, user_id: int) -> User:
    """A team member (admin or survey person). The organization's login answers 404 here."""
    user = db.get(User, user_id)
    if not user or user.role == "client":
        raise HTTPException(status_code=404, detail="User not found.")
    return user


def _admin_name(request: Request) -> str:
    """Name of the signed-in admin (set by the access-control middleware)."""
    account = getattr(request.state, "account", None) or {}
    return account.get("name") or "Your admin"


@router.get("/users")
def list_users(
    q: Optional[str] = Query(default=None, max_length=150),
    tz_offset: int = Query(default=330, ge=-720, le=840),
    db: Session = Depends(get_db),
):
    query = db.query(User).filter(User.role != "client")  # the organization is not a team member
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter((User.name.ilike(like)) | (User.mobile.ilike(like)) | (User.email.ilike(like)))
    users = query.order_by(User.created_at.desc()).all()
    # What each survey person can survey now: assigned current rounds, plus existing
    # products open to everyone (services/product_access.py).
    assigned = {u.id: sorted(visible_product_ids(db, u) or []) for u in users if u.role == "executive"}
    sync = iappscontrol_sync.statuses(db, [u.id for u in users])  # {} while the sync is off
    return {
        "users": [
            {
                **_user_out(u),
                "stats": survey_counts(db, surveys_of(u), tz_offset),
                "assigned_products": sorted(assigned.get(u.id, [])),
                "iac_sync": sync.get(u.id),
            }
            for u in users
        ],
        "iac_sync_enabled": iappscontrol_sync.enabled(),
    }


@router.get("/iac/permission-report")
def iac_permission_report(limit: int = Query(default=200, ge=1, le=500)):
    """Phase 2: recent requests iAppsControl refused (enforce), would have refused (report) or
    couldn't answer (unknown). Use it in report mode to find actions missing from a role."""
    from app.services import iappscontrol_permissions

    return iappscontrol_permissions.report(limit)


@router.post("/users/{user_id}/iac-sync")
def retry_iac_sync(user_id: int, request: Request, db: Session = Depends(get_db)):
    """The Team page's Retry button: copy this account to iAppsControl again now."""
    user = _member_or_404(db, user_id)
    if not iappscontrol_sync.enabled():
        raise HTTPException(status_code=409, detail="The iAppsControl sync is switched off (IAC_SYNC_ENABLED).")
    iappscontrol_sync.request_sync(db, user.id)
    audit.note(request, target_id=user.id, summary=f"Asked to copy {user.name} (#{user.id}) to iAppsControl again")
    return {"user_id": user.id, "iac_sync": iappscontrol_sync.statuses(db, [user.id]).get(user.id)}


class ProductIds(BaseModel):
    product_ids: list[int] = Field(default_factory=list, max_length=5000)


class UserIds(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=5000)


def _product_names(db: Session, ids) -> list:
    """Names for the activity log (ids are meaningless to a reader)."""
    if not ids:
        return []
    return sorted(name for (name,) in db.query(Product.name).filter(Product.id.in_(list(ids))).all())


def _user_names(db: Session, ids) -> list:
    if not ids:
        return []
    return sorted(name for (name,) in db.query(User.name).filter(User.id.in_(list(ids))).all())


@router.get("/users/{user_id}/products")
def user_products(user_id: int, db: Session = Depends(get_db)):
    _member_or_404(db, user_id)
    return {"user_id": user_id, "product_ids": assignments_for_user(db, user_id)}


@router.put("/users/{user_id}/products")
def save_user_products(user_id: int, body: ProductIds, request: Request, db: Session = Depends(get_db)):
    _member_or_404(db, user_id)
    known = {pid for (pid,) in db.query(Product.id).filter(Product.id.in_(body.product_ids)).all()} if body.product_ids else set()
    unknown = set(body.product_ids) - known
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown product id(s): {sorted(unknown)}")
    before = set(assignments_for_user(db, user_id))
    _not_planned(db, set(body.product_ids) ^ before)
    try:
        saved = set_user_products(db, user_id, body.product_ids)  # live rounds only
    except AssignmentError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    audit.note(request, details={"added_products": _product_names(db, set(saved) - before),
                                 "removed_products": _product_names(db, before - set(saved))})
    # Tell the survey person about products they didn't have before.
    added = set(saved) - before
    if added:
        notify_product_assigned(db, {user_id: added}, _admin_name(request))
    return {"user_id": user_id, "product_ids": saved}


PROJECT_TEAM = ("The team of a survey with survey plans is allocated in its project: Projects → the project → "
                "Survey plan → Team. (It can't also be changed here.)")


def _not_planned(db: Session, product_ids) -> None:
    """A survey that has survey plans is staffed only through its project's plans (one place)."""
    from app.database.models import ActionPlan

    for pid in product_ids or []:
        r = current_round_of(db, pid)
        if r is not None and db.query(ActionPlan.id).filter(ActionPlan.round_id == r.id).first():
            raise HTTPException(status_code=409, detail={"code": "allocate_in_project", "message": PROJECT_TEAM})


def _started_product_or_404(db: Session, product_id: int) -> Product:
    """Admins see a product once the Super Admin has started its first round."""
    product = db.get(Product, product_id)
    if not product or product_id not in started_product_ids(db):
        raise HTTPException(status_code=404, detail="Product not found.")
    return product


@router.get("/products/{product_id}/executives")
def product_executives(product_id: int, db: Session = Depends(get_db)):
    """Who surveys the product's live round. round = null: no round is live (nothing to assign)."""
    product = _started_product_or_404(db, product_id)
    r = current_round_of(db, product_id)
    ids = assignees_for_product(db, product_id)
    return {"product_id": product_id,
            "round": {"id": r.id, "number": r.number, "recipe_version": r.recipe_version, "target": r.target,
                      "status": r.status} if r else None,
            # Existing product surveyed before rounds were required: open to every
            # survey person while nobody is assigned by name.
            "needs_round": bool(product.needs_round),
            "open_to_all": bool(r) and not product.needs_round and not ids,
            "user_ids": ids}


@router.put("/products/{product_id}/executives")
def save_product_executives(product_id: int, body: UserIds, request: Request, db: Session = Depends(get_db)):
    _started_product_or_404(db, product_id)
    known = {uid for (uid,) in db.query(User.id).filter(User.id.in_(body.user_ids), User.role != "client").all()} if body.user_ids else set()
    unknown = set(body.user_ids) - known
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown user id(s): {sorted(unknown)}")
    before = set(assignees_for_product(db, product_id))
    _not_planned(db, [product_id])
    try:
        saved = set_product_users(db, product_id, body.user_ids)  # the live round's people
    except AssignmentError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    audit.note(request, details={"added_people": _user_names(db, set(saved) - before),
                                 "removed_people": _user_names(db, before - set(saved))})
    # Tell each newly added survey person about this product.
    added = set(saved) - before
    if added:
        notify_product_assigned(db, {uid: {product_id} for uid in added}, _admin_name(request))
    return {"product_id": product_id, "user_ids": saved}


GENDERS = {"Male", "Female", "Other", "Prefer not to say"}


class NewMember(BaseModel):
    name: PersonName
    mobile: str = Field(min_length=10, max_length=20)
    email: Optional[str] = Field(default=None, max_length=190)
    password: str = Field(min_length=8, max_length=128)
    age: Optional[int] = Field(default=None, ge=16, le=100)
    gender: Optional[str] = None
    can_view_history: bool = False
    role: str = "executive"


@router.post("/users", status_code=201)
def add_member(body: NewMember, request: Request, db: Session = Depends(get_db)):
    """The admin creates the account and gives the executive their login details."""
    from app.database.models import User as U

    kind, mobile = _parse_identifier(body.mobile)
    if kind != "mobile":
        raise HTTPException(status_code=400, detail="Enter a 10-digit mobile number.")
    email = None
    if body.email and body.email.strip():
        k, email = _parse_identifier(body.email)
        if k != "email":
            raise HTTPException(status_code=400, detail="Enter a valid email address, or leave it empty.")
    check_password(body.password)
    if body.gender and body.gender not in GENDERS:
        raise HTTPException(status_code=400, detail="Choose a gender from the list.")
    if body.role not in ("executive", "admin"):
        # The organization's login is created on the server: python -m app.tools.organization create
        raise HTTPException(status_code=400, detail="Role must be 'executive' or 'admin'.")
    if db.query(U).filter(U.mobile == mobile).first():
        raise HTTPException(status_code=409, detail="Someone in the team already uses this mobile number.")
    if email and db.query(U).filter(U.email == email).first():
        raise HTTPException(status_code=409, detail="Someone in the team already uses this email.")

    user = U(
        name=" ".join(body.name.split()),
        mobile=mobile,
        email=email,
        password_hash=hash_password(body.password),
        role=body.role,
        age=body.age,
        gender=body.gender,
        can_view_history=1 if body.can_view_history else 0,
        is_active=1,
        created_at=datetime.utcnow(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    linked = link_earlier_surveys(db, user)
    audit.note(request, target_id=user.id, summary=f"Added team member #{user.id} ({user.name}, {user.role})")
    return {"user": _user_out(user), "linked_surveys": linked}


class NewPassword(BaseModel):
    password: str = Field(min_length=8, max_length=128)


@router.put("/users/{user_id}/password")
def reset_password(user_id: int, body: NewPassword, request: Request, db: Session = Depends(get_db)):
    user = _member_or_404(db, user_id)
    check_password(body.password)
    user.password_hash = hash_password(body.password)
    sign_out_everywhere(user)  # the old password's sign-ins end too
    db.commit()
    audit.note(request, summary=f"Reset the password of {user.name} (#{user.id}) and signed them out everywhere")
    return {"ok": True}


@router.post("/users/{user_id}/sign-out")
def sign_out_member(user_id: int, request: Request, db: Session = Depends(get_db)):
    """Sign a team member out of every device, e.g. when a phone is lost. Their password stays the same."""
    user = _member_or_404(db, user_id)
    sign_out_everywhere(user)
    db.commit()
    audit.note(request, summary=f"Signed {user.name} (#{user.id}) out of every device")
    return {"ok": True}


class UserUpdate(BaseModel):
    can_view_history: Optional[bool] = None
    is_active: Optional[bool] = None
    role: Optional[str] = None
    name: OptionalPersonName = None
    age: Optional[int] = Field(default=None, ge=16, le=100)
    gender: Optional[str] = None
    # Edit member (Team page): sign-in mobile and email ("" clears the email)
    mobile: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=190)


@router.put("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, db: Session = Depends(get_db)):
    user = _member_or_404(db, user_id)
    # Never lock the team out: an admin can't disable or demote themselves, and the last
    # active admin can't be disabled or demoted by anyone.
    disabling = body.is_active is False and user.is_active
    demoting = body.role is not None and body.role != user.role and user.role == "admin"
    if user.role == "admin" and (disabling or demoting):
        if user.id == account(request).get("id"):
            raise HTTPException(status_code=400, detail="You can't disable or change the role of your own account. Ask another admin.")
        others = db.query(User).filter(User.role == "admin", User.is_active == 1, User.id != user.id).count()
        if others == 0:
            raise HTTPException(status_code=400, detail="This is the last active admin: add or reactivate another admin first.")
    tracked = ("name", "role", "is_active", "can_view_history", "age", "gender", "mobile", "email")
    before = {k: getattr(user, k) for k in tracked}
    if body.role is not None and body.role != user.role:
        if body.role not in ("executive", "admin"):
            raise HTTPException(status_code=400, detail="Role must be 'executive' or 'admin'.")
        user.role = body.role
    if body.can_view_history is not None:
        user.can_view_history = 1 if body.can_view_history else 0
    if body.is_active is not None:
        user.is_active = 1 if body.is_active else 0
    if body.name is not None and len(body.name.strip()) >= 2:
        user.name = " ".join(body.name.split())
    if body.age is not None:
        user.age = body.age
    if body.gender is not None:
        if body.gender not in GENDERS:
            raise HTTPException(status_code=400, detail="Choose a gender from the list.")
        user.gender = body.gender
    if body.mobile is not None:
        kind, mobile = _parse_identifier(body.mobile)
        if kind != "mobile":
            raise HTTPException(status_code=400, detail="Enter a 10-digit mobile number.")
        if db.query(User).filter(User.mobile == mobile, User.id != user.id).first():
            raise HTTPException(status_code=409, detail="Someone in the team already uses this mobile number.")
        user.mobile = mobile
    if body.email is not None:
        email = None
        if body.email.strip():
            kind, email = _parse_identifier(body.email)
            if kind != "email":
                raise HTTPException(status_code=400, detail="Enter a valid email address, or leave it empty.")
            if db.query(User).filter(User.email == email, User.id != user.id).first():
                raise HTTPException(status_code=409, detail="Someone in the team already uses this email.")
        user.email = email
    after = {k: getattr(user, k) for k in tracked}
    changed = audit.changes(before, after)
    # Disabling an account or changing its role ends its current sign-ins at once.
    if "is_active" in changed or "role" in changed:
        sign_out_everywhere(user)
    db.commit()
    db.refresh(user)
    if changed:
        labels = {"is_active": "active", "can_view_history": "history access"}
        audit.note(request, details=changed,
                   summary=f"Changed {user.name} (#{user.id}): " + ", ".join(labels.get(k, k) for k in changed))
    return {"user": _user_out(user)}


# ============================================================
# Activity log (audit trail)
# ============================================================

def _audit_out(e: AuditLog) -> dict:
    return {
        "id": e.id,
        "at": e.created_at.isoformat() + "Z" if e.created_at else None,
        "user_id": e.user_id,
        "user_name": e.user_name,
        "user_role": e.user_role,
        "action": e.action,
        "target_type": e.target_type,
        "target_id": e.target_id,
        "summary": e.summary,
        "details": e.details,
        "status": e.status,
        "ip": e.ip,
        "request_id": e.request_id,
    }


@router.get("/audit")
def audit_log(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user_id: Optional[int] = Query(default=None),
    action: Optional[str] = Query(default=None, max_length=60, description="exact action, or a prefix like 'user.'"),
    target_type: Optional[str] = Query(default=None, max_length=40),
    target_id: Optional[int] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=100, description="text in the summary or the person's name"),
    days: Optional[int] = Query(default=None, ge=1, le=3650, description="only the last N days"),
    db: Session = Depends(get_db),
):
    """Newest first, filtered and paged on the server (the log grows without limit)."""
    query = db.query(AuditLog)
    if user_id is not None:
        query = query.filter(AuditLog.user_id == user_id)
    if action:
        query = query.filter(AuditLog.action.like(f"{action}%") if action.endswith(".") else AuditLog.action == action)
    if target_type:
        query = query.filter(AuditLog.target_type == target_type)
    if target_id is not None:
        query = query.filter(AuditLog.target_id == target_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(AuditLog.summary.like(like) | AuditLog.user_name.like(like))
    if days:
        query = query.filter(AuditLog.created_at >= datetime.utcnow() - timedelta(days=days))
    total = query.count()
    rows = query.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()
    return {"total": total, "limit": limit, "offset": offset, "entries": [_audit_out(e) for e in rows]}


@router.delete("/users/{user_id}")
def delete_member(user_id: int, request: Request, db: Session = Depends(get_db)):
    """Deletes a team member's account. Their surveys, reports and recordings stay: each survey keeps
    a copy of the person's name (survey_responses.executive_name). Survey teams they were in lose
    their place (their share is freed; responses they submitted stay counted in the plan)."""
    from app.database.models import (
        ActionPlan, ActionPlanMember, Notification, PasskeyShare, PasswordResetCode, PlaybackToken, ProductAssignment,
        RecordingAccessGrant, RefreshToken, SurveyResponse,
    )

    user = _member_or_404(db, user_id)
    if user.id == account(request).get("id"):
        raise HTTPException(status_code=400, detail="You can't delete your own account. Ask another admin.")
    if user.role == "admin" and user.is_active and not db.query(User).filter(
            User.role == "admin", User.is_active == 1, User.id != user.id).count():
        raise HTTPException(status_code=400, detail="This is the last active admin: add or reactivate another admin first.")
    surveys = db.query(SurveyResponse).filter(SurveyResponse.user_id == user.id).count()
    # Every survey keeps the person's name, also when it was saved before names were copied.
    db.query(SurveyResponse).filter(SurveyResponse.user_id == user.id, SurveyResponse.executive_name.is_(None)).update(
        {SurveyResponse.executive_name: user.name}, synchronize_session=False)
    name = user.name
    plan_ids = [p for (p,) in db.query(ActionPlanMember.action_plan_id).filter(ActionPlanMember.user_id == user.id)]
    plans = [p.name for p in db.query(ActionPlan).filter(ActionPlan.id.in_(plan_ids))] if plan_ids else []
    for model in (ActionPlanMember, ProductAssignment, Notification, RefreshToken, PasswordResetCode, PasskeyShare,
                  PlaybackToken, RecordingAccessGrant):
        db.query(model).filter(model.user_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    audit.note(request, target_id=user_id, summary=f"Deleted the team member {name}"
               + (f" ({surveys} survey(s) kept under their name)" if surveys else "")
               + (f" (removed from {', '.join(plans)})" if plans else ""))
    return {"deleted": user_id, "removed_from_plans": plans, "surveys_kept": surveys}
