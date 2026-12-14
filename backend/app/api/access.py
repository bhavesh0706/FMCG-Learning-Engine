"""
Access control for the whole API, in one place.

Every request passes through this middleware, including routers that don't
check permissions themselves (feedback.py, surveys.py, video.py, catalog.py).

  public  anyone: sign-in, first-time setup, health check, API docs
  user    any signed-in, active account (admin or survey person)
  admin   admins only: team, survey history, reports, catalog changes, deleting
  client  the organization's login: ONLY the routes in CLIENT_ALLOWED (its portal)
  org     recipes and survey questions are written ONLY by the organization
          (ORG_CONTENT); admins and survey persons may read them, not change them

An account that must choose a new password (the organization's first sign-in,
or after its password was reset on the server) may only read /auth/me, change
its password and sign out, until it has done so.

Anything not listed is "user", so a new endpoint is never accidentally public.

Recordings are played by the browser's <video> / the phone's player, which can't
send a header, so for media only the token may also come as ?token=...

Register in app/main.py BEFORE the CORS middleware (so error responses still
carry CORS headers):
    from app.api.access import install_access_control
    install_access_control(app)
"""

import json
import re
from typing import Optional

from fastapi.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.auth import user_for_token
from app.services import iappscontrol_permissions as iac_permissions
from app.database.database import SessionLocal

WRITE = {"POST", "PUT", "PATCH", "DELETE"}

PUBLIC = [
    ({"GET"}, r"^/$"),
    ({"GET"}, r"^/health$"),
    ({"GET"}, r"^/health/ready$"),
    (None, r"^/(docs|redoc|openapi\.json)"),
    ({"POST"}, r"^/auth/login$"),
    ({"POST"}, r"^/auth/signup$"),  # the endpoint itself refuses unless sign-up is enabled
    ({"GET"}, r"^/auth/setup-status$"),
    # A recording stream authenticates with its own short-lived playback token (?pt=), issued only
    # after playback is authorised (api/recordings.py); media players can't send headers.
    ({"GET"}, r"^/recordings/\d+/stream$"),
    ({"POST"}, r"^/auth/setup$"),  # only works while no admin exists
    ({"POST"}, r"^/auth/logout$"),  # ends the sent token if it is still valid; harmless otherwise
    ({"POST"}, r"^/auth/refresh$"),  # the phone renews its session with its refresh token (no password)
    ({"POST"}, r"^/auth/password-reset/(request|confirm|simple)$"),  # forgot password (Admin, Super Admin)
]

ADMIN = [
    (None, r"^/admin(/|$)"),
    # Organization portal: admins (preview) and the organization (CLIENT_ALLOWED), never survey persons
    (None, r"^/org(/|$)"),
    # Survey rounds of a product (admin view; the organization uses /org/...)
    ({"GET"}, r"^/products/\d+/rounds$"),
    # Survey history and reports: everything except an executive's own survey list
    (None, r"^/product-feedback(?!/surveys/?$)(/|$)"),
    # Catalog changes (reading the catalog is needed to take surveys)
    (WRITE, r"^/(categories|products|questions)(/|$)"),
    ({"GET"}, r"^/products/\d+/recipe(/versions)?$"),
    # Question templates (starting questions for new products): Catalog admins only
    (None, r"^/question-templates(/|$)"),
    # The full list of recordings, and changing or deleting them
    ({"GET"}, r"^/feedback/?$"),
    ({"PUT", "PATCH", "DELETE"}, r"^/feedback(/|$)"),
    # The whole analysis queue (one job's own status is "user")
    ({"GET"}, r"^/analysis/jobs/?$"),
    # Re-running an analysis (and replacing its results) is for admins
    ({"POST"}, r"^/feedback/\d+/reanalyze$"),
    ({"POST"}, r"^/analysis/reanalyze/\d+$"),
]

# Product content the ORGANIZATION manages (its portal: Recipe and Survey questions
# tabs). Admins and survey persons can read recipes and questions but not change
# them: these answer 403 for every role except "client".
ORG_CONTENT = [
    ({"PUT"}, r"^/products/\d+/recipe$"),
    ({"DELETE"}, r"^/products/\d+/recipe/versions/\d+$"),
    ({"PUT"}, r"^/products/\d+/approved-ingredients$"),  # only the Super Admin sets them
    # Recipe standards and the recipe process attachments (Recipe Master)
    ({"POST"}, r"^/recipe-standards$"),
    ({"PUT", "DELETE"}, r"^/recipe-standards/\d+$"),
    ({"POST"}, r"^/products/\d+/recipe/attachments$"),
    ({"DELETE"}, r"^/recipe-attachments/\d+$"),
    ({"POST"}, r"^/products/\d+/questions$"),
    ({"PUT"}, r"^/products/\d+/questions/order$"),
    ({"PUT", "PATCH", "DELETE"}, r"^/questions/\d+$"),
    # Recipe plans and action plans (the Super Admin plans; admins allocate teams under /admin)
    ({"PUT"}, r"^/products/\d+/recipe-plan$"),
    ({"PUT"}, r"^/categories/\d+/default-plan$"),
    ({"POST"}, r"^/products/\d+/action-plans$"),
    ({"PUT", "DELETE"}, r"^/action-plans/\d+$"),
]

# Products and categories are managed by the ORGANIZATION (its portal's Catalog):
# adding, changing, deactivating and deleting them. Admins and survey persons can read
# the catalog but not change it; each organization change notifies the admins.
ORG_CATALOG = [
    ({"POST"}, r"^/categories$"),
    ({"PUT", "PATCH", "DELETE"}, r"^/categories/\d+$"),
    ({"DELETE"}, r"^/categories/\d+/permanent$"),
    ({"POST"}, r"^/products$"),
    ({"PUT", "PATCH", "DELETE"}, r"^/products/\d+$"),
    ({"DELETE"}, r"^/products/\d+/permanent$"),
]

# The organization's login may use ONLY these routes; every other route answers
# 403 for it. It sees every active product (ownership.check_product_access), but
# only aggregated results: no customer details, survey persons or recordings.
CLIENT_ALLOWED = [
    ({"GET"}, r"^/auth/me$"),
    # Recipe plan and action plans of a product
    ({"GET", "PUT"}, r"^/products/\d+/recipe-plan$"),
    ({"PUT"}, r"^/categories/\d+/default-plan$"),
    ({"GET", "POST"}, r"^/products/\d+/action-plans$"),
    ({"PUT", "DELETE"}, r"^/action-plans/\d+$"),
    # Custom reports from a prompt (Excel / PowerPoint, one or many products)
    ({"GET"}, r"^/reports/(options|file/\d+)$"),
    ({"POST"}, r"^/reports/plan$"),
    # Every survey's full analysis page (read-only; re-analysis stays with admins). Its recording
    # plays through /recordings/... (no passkey).
    ({"GET"}, r"^/feedback/\d+$"),
    ({"GET"}, r"^/recordings/public-key$"),
    ({"POST"}, r"^/recordings/\d+/authorise$"),
    ({"GET"}, r"^/recordings/\d+/history$"),
    ({"POST"}, r"^/auth/(logout-all|change-password|me/password-code)$"),
    (None, r"^/org(/|$)"),
    # Excel bulk setup (template, check, error file, import): only the Super Admin (api/setup_import.py)
    ({"GET"}, r"^/org/setup-import/template$"),
    ({"POST"}, r"^/org/setup-import(/(check|errors))?$"),
    ({"GET", "PUT"}, r"^/products/\d+/recipe$"),
    ({"GET"}, r"^/products/\d+/recipe/versions$"),
    ({"GET", "PUT"}, r"^/products/\d+/approved-ingredients$"),
    ({"GET"}, r"^/products/\d+/recipe/sources$"),
    ({"DELETE"}, r"^/products/\d+/recipe/versions/\d+$"),
    # Recipe Master: list, standards, attachments
    ({"GET"}, r"^/recipes$"),
    ({"GET", "POST"}, r"^/recipe-standards$"),
    ({"PUT", "DELETE"}, r"^/recipe-standards/\d+$"),
    ({"GET", "POST"}, r"^/products/\d+/recipe/attachments$"),
    ({"GET"}, r"^/recipe-attachments/\d+/file$"),
    ({"DELETE"}, r"^/recipe-attachments/\d+$"),
    # Report downloads (Excel, PowerPoint), master lists, a survey report's review history
    ({"GET"}, r"^/product-feedback/\d+/export\.(xlsx|pptx)$"),
    ({"GET"}, r"^/masters$"),
    ({"GET"}, r"^/lov(/version)?$"),
    # Master (master tables and their values): moved from the Admin to the Super Admin's portal
    (None, r"^/admin/other-masters(/|$)"),
    # The notification bell (report sent, survey completed or ended, team allocated)
    (None, r"^/notifications(/|$)"),
    ({"GET"}, r"^/surveys/responses/\d+/report/history$"),
    # Survey questions of a product: read, add, edit, reorder, remove
    ({"GET", "POST"}, r"^/products/\d+/questions$"),
    ({"PUT"}, r"^/products/\d+/questions/order$"),
    ({"PUT", "PATCH", "DELETE"}, r"^/questions/\d+$"),
    # Catalog: read it (the Catalog page) and manage products and categories (ORG_CATALOG)
    ({"GET"}, r"^/categories(/\d+)?$"),
    ({"GET"}, r"^/categories/next-code$"),  # the code a new category gets (Add category)
    # Question templates: the Super Admin sets the survey questions (Add project), so it uses
    # templates, applies them to a product and saves its question sets as templates
    (None, r"^/question-templates(/|$)"),
    # Recipe economics: the product's commercial targets, a new version's cost comparison, the
    # report's recipe recommendations (applied to the new version)
    ({"PUT"}, r"^/products/\d+/commercials$"),
    ({"POST"}, r"^/products/\d+/recipe/compare$"),
    ({"POST"}, r"^/products/\d+/recipe/check$"),  # standards check of the recipe being edited (nothing saved)
    ({"GET"}, r"^/products/\d+/recipe/recommendations$"),
    ({"GET"}, r"^/products(/\d+)?$"),
] + ORG_CATALOG

# While an account must choose a new password, only these work.
PASSWORD_CHANGE_ALLOWED = [
    ({"GET"}, r"^/auth/me$"),
    ({"POST"}, r"^/auth/change-password$"),
]

# Links that may carry the sign-in token in the address (?token=): media players, and
# the downloads the mobile app opens in the phone's browser (report exports, recipe files).
MEDIA = re.compile(r"^/feedback/\d+/(video|audio|media)|^/product-feedback/\d+/export\.(xlsx|pptx)$|^/recipe-attachments/\d+/file$|^/reports/file/\d+$")

_PUBLIC = [(m, re.compile(p)) for m, p in PUBLIC]
_ADMIN = [(m, re.compile(p)) for m, p in ADMIN]
_CLIENT = [(m, re.compile(p)) for m, p in CLIENT_ALLOWED]
_ORG_CONTENT = [(m, re.compile(p)) for m, p in ORG_CONTENT]
_ORG_CATALOG = [(m, re.compile(p)) for m, p in ORG_CATALOG]
_PASSWORD_CHANGE = [(m, re.compile(p)) for m, p in PASSWORD_CHANGE_ALLOWED]


def _matches(rules, method: str, path: str) -> bool:
    method = method.upper()
    path = path.rstrip("/") or "/"
    return any((methods is None or method in methods) and rx.search(path) for methods, rx in rules)


def client_may(method: str, path: str) -> bool:
    return _matches(_CLIENT, method, path)


def organization_only(method: str, path: str) -> bool:
    """Recipe and survey-question changes: only the organization may make them."""
    return _matches(_ORG_CONTENT, method, path)


def organization_catalog(method: str, path: str) -> bool:
    """Adding / changing / deactivating / deleting products and categories: only the organization."""
    return _matches(_ORG_CATALOG, method, path)


def required_role(method: str, path: str) -> str:
    """'public', 'admin' or 'user' for one request."""
    method = method.upper()
    path = path.rstrip("/") or "/"
    for methods, rx in _PUBLIC:
        if (methods is None or method in methods) and rx.search(path):
            return "public"
    for methods, rx in _ADMIN:
        if (methods is None or method in methods) and rx.search(path):
            return "admin"
    return "user"


def _account(token: Optional[str]) -> Optional[dict]:
    """The signed-in account, or None (invalid, expired or signed-out token, disabled account)."""
    if not token:
        return None
    db = SessionLocal()
    try:
        user = user_for_token(db, token)
        if user is None:
            return None
        return {"id": user.id, "role": user.role, "name": user.name,
                "must_change_password": bool(getattr(user, "must_change_password", 0))}
    finally:
        db.close()


SURVEY_CREATE = re.compile(r"^/surveys/responses$")


def _refusal(product_id: int) -> str:
    from app.database.database import SessionLocal
    from app.services.product_access import refusal_reason

    db = SessionLocal()
    try:
        return refusal_reason(db, product_id)
    finally:
        db.close()


def _may_survey(token: str, product_id: int) -> bool:
    from app.services.product_access import can_survey

    db = SessionLocal()
    try:
        user = user_for_token(db, token) if token else None
        return user is None or can_survey(db, user, product_id)  # no user: the sign-in check answers
    finally:
        db.close()


class ProductAssignmentGuard:
    """
    Survey creation (POST /surveys/responses, in surveys.py) for a product that an
    admin assigned to other executives is refused. The request body is read here
    and handed on unchanged, so surveys.py needs no changes.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or not SURVEY_CREATE.search(scope["path"].rstrip("/")):
            return await self.app(scope, receive, send)

        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)

        try:
            product_id = int(json.loads(body or b"{}").get("product_id"))
        except (ValueError, TypeError, AttributeError):
            product_id = None
        if product_id is not None:
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            token = headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not await run_in_threadpool(_may_survey, token, product_id):
                response = JSONResponse(status_code=403, content={"detail": await run_in_threadpool(_refusal, product_id)})
                return await response(scope, receive, send)

        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def install_access_control(app):
    app.add_middleware(ProductAssignmentGuard)

    @app.middleware("http")
    async def access_control(request: Request, call_next):
        if request.method == "OPTIONS":  # CORS preflight
            return await call_next(request)
        need = required_role(request.method, request.url.path)
        if need == "public":
            return await call_next(request)

        token = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
        if not token and MEDIA.search(request.url.path):
            token = request.query_params.get("token", "")
        account = await run_in_threadpool(_account, token)
        if account is None:
            return JSONResponse(status_code=401, content={"detail": "Please sign in again."})
        if account.get("must_change_password") and not _matches(_PASSWORD_CHANGE, request.method, request.url.path):
            return JSONResponse(status_code=403, content={"detail": "Please choose your own password first.",
                                                          "code": "password_change_required"})
        acting_admin = False
        if account["role"] == "client":
            if not client_may(request.method, request.url.path):
                return JSONResponse(status_code=403, content={"detail": "The Super Admin portal can't open this page."})
            # iAppsControl can narrow the Super Admin portal further (never widen it). Off by default.
            if iac_permissions.mode() != "off" and not account.get("must_change_password"):
                allowed, code = await run_in_threadpool(iac_permissions.check, account, request.method, request.url.path)
                if not allowed:
                    return _iac_refusal(code)
        elif organization_catalog(request.method, request.url.path):
            return JSONResponse(status_code=403, content={
                "detail": "Products and categories are managed by the Super Admin in their portal.",
                "code": "organization_only"})
        elif organization_only(request.method, request.url.path):
            return JSONResponse(status_code=403, content={
                "detail": "Recipes and survey questions are managed by the Super Admin in their portal.",
                "code": "organization_only"})
        elif iac_permissions.mode() != "off" and not account.get("must_change_password"):
            # Staff: iAppsControl decides their pages and actions (enforce), see iappscontrol_permissions.py
            page = request.headers.get(iac_permissions.PAGE_HEADER) or request.query_params.get("sv_page")
            decision = await run_in_threadpool(iac_permissions.decide_staff, account, request.method,
                                               request.url.path, need == "admin", page)
            if not decision.allowed:
                if decision.by_iac or decision.code:
                    return _iac_refusal(decision.code)
                return JSONResponse(status_code=403, content={"detail": "This is only available to admins."})
            if decision.as_admin:
                # An admin page given to this person in iAppsControl: this request runs as admin.
                acting_admin = True
                account = {**account, "role": "admin", "acting_as_admin": True, "own_role": account["role"]}
        elif need == "admin" and account["role"] != "admin":
            return JSONResponse(status_code=403, content={"detail": "This is only available to admins."})
        request.state.account = account
        # Who is making changes: fills created_by / mod_by (app/database/audit_columns.py).
        from app.database.audit_columns import current_user_id

        from app.services.acting_role import acting_admin as acting_admin_var

        reset = current_user_id.set(account.get("id"))
        reset_acting = acting_admin_var.set(account.get("id") if acting_admin else None)
        try:
            return await call_next(request)
        finally:
            acting_admin_var.reset(reset_acting)
            current_user_id.reset(reset)


def _iac_refusal(code: Optional[str]) -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "detail": "You don't have access to this. Ask the person who manages roles in iAppsControl to "
                  "give it to you.",
        "code": "iac_permission", "permission": code})