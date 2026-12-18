"""
Test setup: the real FastAPI app on a throw-away SQLite database.

Run from the backend folder:
    pip install -r requirements-dev.txt
    pytest

No MySQL, Ollama or AI service is needed: the AI service URL points at a closed
port, and the analysis workers are not started.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

_TMP = Path(tempfile.mkdtemp(prefix="fmcg-tests-"))

# Must be set before the app (and its database module) is imported.
os.environ.update(
    {
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{_TMP / 'test.db'}",
        # config.py insists on this even though tests use SQLite; CI has no backend/.env.
        "MYSQL_PASSWORD": "test-password-unused-with-sqlite",
        "FMCG_WORKER_MODE": "off",
        # The real backend/.env may switch the iAppsControl sync on and point it at a real server.
        # Off here means app.main never starts the background thread (it checks once, at import);
        # tests switch the sync on themselves and call run_due() with a fake iAppsControl.
        "IAC_SYNC_ENABLED": "false",
        "IAC_BASE_URL": "http://127.0.0.1:9",  # nothing listens here
        "IAC_SERVICE_USER": "SVC_TEST",
        "IAC_SERVICE_PASSWORD": "not-a-real-password",
        "IAC_PERMISSIONS": "off",
        "FMCG_SECRET_KEY": "test-secret-key-not-for-production",
        "FMCG_PBKDF2_ROUNDS": "1000",  # fast hashing in tests; production default is 600,000
        "AI_SERVICE_URL": "http://127.0.0.1:9",  # nothing listens here
        "AI_CONNECT_RETRIES": "0",
        "FMCG_STORAGE_ROOT": str(_TMP / "storage"),  # tests never write into the project folder
        "FMCG_RECORDINGS_DIR": str(_TMP / "recordings"),
        "FMCG_QUEUE_DIR": str(_TMP / "queue"),
        "FMCG_ATTACHMENTS_DIR": str(_TMP / "recipe_files"),
        "CORS_ORIGINS": "http://localhost:5173",
        "LOG_LEVEL": "WARNING",
        # Recording encryption: a test master key (never the developer's ~/.fmcg/master.key)
        "FMCG_MASTER_KEY": "Ts0JpWCUgrhmz9P7I3G1y3D8n6QyVnZdEGo5bOuq3Xk=",
    }
)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.api.auth import hash_password, make_token  # noqa: E402
from app.database.database import SessionLocal  # noqa: E402
from app.database.models import Category, Product, ProductAssignment, SurveyQuestion, SurveyRound, User  # noqa: E402


# Only feedback an Admin approved goes into the reports (POST /product-feedback/surveys/{id}/approve),
# and the Super Admin sees a survey's report only once an Admin approved it (Report approvals).
# Most tests are about the reports themselves, so here a survey that reaches "analyzed" is approved
# at once, and so is each survey report as it is built; tests marked @pytest.mark.manual_approval
# keep the real rules (an Admin approves both).
# The switch is an environment variable: test_offline_sync.py imports this file a second time (as
# tests.conftest), which registers a second listener; both must follow the same switch.
_AUTO_APPROVE_ENV = "FMCG_TEST_AUTO_APPROVE"


def _auto_approve(session, flush_context, instances):
    if os.environ.get(_AUTO_APPROVE_ENV, "1") != "1":
        return
    from datetime import datetime

    from app.database.models import ConsolidatedReport, SurveyResponse, SurveyRound

    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, SurveyResponse) and obj.status == "analyzed" and obj.approved_at is None:
            obj.approved_at = datetime.utcnow()
            obj.approved_by_name = "Test admin"
        elif isinstance(obj, ConsolidatedReport) and obj.round_id and obj.response_ids is not None:
            survey_round = session.get(SurveyRound, obj.round_id)
            if survey_round is not None:
                survey_round.report_approved_at = datetime.utcnow()
                survey_round.report_approved_by_name = "Test admin"
                survey_round.report_approved_ids = sorted(int(i) for i in obj.response_ids)


from sqlalchemy import event  # noqa: E402
from sqlalchemy.orm import Session as _Session  # noqa: E402

event.listen(_Session, "before_flush", _auto_approve)


def pytest_configure(config):
    config.addinivalue_line("markers", "manual_approval: an Admin approves each feedback (no automatic approval)")


@pytest.fixture(autouse=True)
def _approval_mode(request):
    os.environ[_AUTO_APPROVE_ENV] = "0" if request.node.get_closest_marker("manual_approval") else "1"
    yield
    os.environ[_AUTO_APPROVE_ENV] = "1"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


_counter = {"n": 0}


def _unique(prefix: str) -> str:
    _counter["n"] += 1
    return f"{prefix}{_counter['n']}"


def day(offset: int) -> str:
    """A date `offset` days from today, as YYYY-MM-DD. Plan dates can't be in the past, so tests
    use dates relative to today instead of fixed ones that expire as the calendar moves on."""
    from datetime import date, timedelta

    return (date.today() + timedelta(days=offset)).isoformat()


# Survey plans need a start and an end date (the last plan's end is the project's survey end date).
PLAN_DATES = {"start_date": day(0), "end_date": day(6)}


def day_text(offset: int) -> str:
    """The same date as the app writes it in messages: "7 Dec 2026"."""
    from datetime import date, timedelta

    d = date.today() + timedelta(days=offset)
    return f"{d.day} {d:%b %Y}"


def make_user(db, *, role="executive", name=None, password="Passw0rd!", can_view_history=1) -> User:
    _counter["n"] += 1
    # Test modules can import this file under two names (two counters): skip numbers already used.
    while db.query(User.id).filter(User.mobile == f"9{_counter['n']:09d}").first() is not None:
        _counter["n"] += 1
    n = _counter["n"]
    user = User(
        name=name or f"Person {n}",
        mobile=f"9{n:09d}",
        password_hash=hash_password(password),
        role=role,
        is_active=1,
        can_view_history=can_view_history,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {make_token(user)}"}


@pytest.fixture()
def admin(db):
    return make_user(db, role="admin", name=_unique("Admin "))


@pytest.fixture()
def alice(db):
    return make_user(db, name=_unique("Alice "))


@pytest.fixture()
def bob(db):
    return make_user(db, name=_unique("Bob "))


def open_round(db, product: Product, number: int = 1, recipe_version=None, target: int = 30, status: str = "live") -> SurveyRound:
    """The Super Admin starts a round (round workflow: services/product_access.py)."""
    r = SurveyRound(product_id=product.id, number=number, recipe_version=recipe_version, target=target, status=status,
                    started_by_name="Super Admin", started_by_role="client")
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def assign(db, product: Product, *users: User) -> None:
    """An Admin assigns the product's live round to these survey persons."""
    r = (db.query(SurveyRound).filter(SurveyRound.product_id == product.id, SurveyRound.status == "live")
         .order_by(SurveyRound.number.desc()).first())
    assert r is not None, "start a round first (open_round)"
    for u in users:
        if not db.query(ProductAssignment).filter_by(round_id=r.id, user_id=u.id).first():
            db.add(ProductAssignment(user_id=u.id, product_id=product.id, round_id=r.id))
    db.commit()


@pytest.fixture()
def product(db):
    category = Category(name=_unique("Category "), is_active=1)
    db.add(category)
    db.commit()
    item = Product(category_id=category.id, name=_unique("Product "), is_active=1, min_responses=1)
    db.add(item)
    db.commit()
    for position in range(1, 6):
        db.add(SurveyQuestion(product_id=item.id, position=position, text=f"Question {position}?",
                              question_type="text", required=1, is_active=1))
    db.commit()
    db.refresh(item)
    return item  # no round yet: start_survey opens one, round tests start their own


def start_survey(client, user: User, product: Product) -> dict:
    """Respondent + survey created through the API, as the apps do (the survey
    person is assigned to the live round first, as an Admin would)."""
    if user.role == "executive":
        from app.database.database import SessionLocal

        s = SessionLocal()
        try:
            if not s.query(SurveyRound).filter(SurveyRound.product_id == product.id, SurveyRound.status == "live").first():
                numbers = [n for (n,) in s.query(SurveyRound.number).filter(SurveyRound.product_id == product.id).all()]
                open_round(s, product, number=max(numbers, default=0) + 1)  # the Super Admin starts a round
            assign(s, product, user)
        finally:
            s.close()
    r = client.post(
        "/surveys/respondents",
        headers=auth(user),
        json={"name": "Customer Test", "mobile": "024 123 4567", "location": "Andheri, Mumbai", "consent_given": True},
    )
    assert r.status_code == 201, r.text
    respondent_id = r.json()["id"]
    r = client.post(
        "/surveys/responses",
        headers=auth(user),
        json={"product_id": product.id, "respondent_id": respondent_id, "location": "D-Mart"},
    )
    assert r.status_code == 201, r.text
    return {"respondent_id": respondent_id, "response_id": r.json()["id"]}


def answers_payload(db, product: Product) -> dict:
    questions = db.query(SurveyQuestion).filter_by(product_id=product.id).order_by(SurveyQuestion.position).all()
    return {"answers": [{"question_id": q.id, "value": "Good"} for q in questions]}


@pytest.fixture(autouse=True)
def _no_leftover_recipe_standards():
    """Recipe standards apply across products (and block rounds): none may leak into the next test."""
    yield
    from app.database.database import SessionLocal
    from app.database.models import RecipeStandard

    db = SessionLocal()
    try:
        db.query(RecipeStandard).delete()
        db.commit()
    finally:
        db.close()



def playback_token(db, user, feedback_id: int) -> str:
    """A playback token as POST /recordings/{id}/authorise issues it (for tests about streaming
    itself; who may play is in test_recording_security.py)."""
    import hashlib
    import secrets
    from datetime import datetime, timedelta

    from app.database.models import PlaybackToken

    token = secrets.token_urlsafe(32)
    db.add(PlaybackToken(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id, feedback_id=feedback_id,
                         expires_at=datetime.utcnow() + timedelta(minutes=10)))
    db.commit()
    return token


def end_live_surveys(db):
    """Ends every collecting survey left by earlier tests (the test database is shared): a standard
    for ALL products can't change while any product is being surveyed."""
    from app.database.models import SurveyRound

    db.query(SurveyRound).filter(SurveyRound.status == "live").update({"status": "closed"}, synchronize_session=False)
    db.commit()


def staff_project(client, db, project_id):
    """What the Admin does once the project is kicked off: every survey plan gets a team whose response
    allocations add up to the plan's target (existing members are kept). Before kick-off the Admin
    can't allocate (409)."""
    admin = make_user(db, role="admin")
    plans = client.get(f"/admin/projects/{project_id}/plans", headers=auth(admin)).json().get("plans", [])
    for p in plans:
        members = [m["user_id"] for m in p["members"]] or [make_user(db).id]
        share, extra = divmod(p["target"], len(members))
        body = [{"user_id": uid, "target": share + (1 if i < extra else 0)} for i, uid in enumerate(members)]
        body = [b for b in body if b["target"] > 0]
        r = client.put(f"/admin/action-plans/{p['id']}/members", headers=auth(admin), json={"members": body})
        assert r.status_code == 200, r.text


def start_project(client, db, project_id, headers, json=None):
    """What the screens require before Start survey: a response target (set to the planned total when
    missing); then the Super Admin kicks off and the Admin allocates the plans' teams (staff_project)."""
    state = client.get(f"/org/projects/{project_id}/plans", headers=headers).json()
    if state.get("total_target") is None and state.get("planned"):
        client.put(f"/org/projects/{project_id}/target", headers=headers,
                   json={"total_target": (state.get("used") or 0) + state["planned"]})
    body = dict(json) if json is not None else {}
    r = client.post(f"/org/projects/{project_id}/start", headers=headers, json=body)
    if r.status_code == 200:
        staff_project(client, db, project_id)
    return r


def survey_end(client, headers, project_id) -> str:
    """The project's survey end date: the end date of its last survey plan (set by Kick off)."""
    return client.get(f"/org/projects/{project_id}/plans", headers=headers).json()["survey_end_date"]


def recipe_change(client, headers, product_id, body):
    """A recipe change after consumers tested the current version (the new rule): one submitted
    response locks the current version, then "Add new recipe version" saves the next one. Before
    any version exists it is a plain first save."""
    from datetime import datetime

    from app.database.models import RecipeVersion, Respondent, SurveyResponse
    from app.services.recipe_versions import version_locked
    db = SessionLocal()
    try:
        return _recipe_change(client, db, headers, product_id, body, RecipeVersion, Respondent, SurveyResponse, version_locked, datetime)
    finally:
        db.close()


def _recipe_change(client, db, headers, product_id, body, RecipeVersion, Respondent, SurveyResponse, version_locked, datetime):
    latest = (db.query(RecipeVersion).filter(RecipeVersion.product_id == product_id)
              .order_by(RecipeVersion.version.desc()).first())
    if latest is None:
        return client.put(f"/products/{product_id}/recipe", headers=headers, json=body)
    stand_in = None
    if not version_locked(db, product_id, latest.version):
        # a stand-in consumer response locks the version (removed again afterwards, so the
        # test's own counts of surveys and responses are not changed)
        who = Respondent(name="Tested consumer", consent_given=1, created_at=datetime.utcnow())
        db.add(who)
        db.flush()
        stand_in = SurveyResponse(product_id=product_id, respondent_id=who.id, recipe_version=latest.version,
                                  status="submitted", created_at=datetime.utcnow())
        db.add(stand_in)
        db.commit()
    try:
        return client.put(f"/products/{product_id}/recipe", headers=headers, json={**body, "new_version": True})
    finally:
        if stand_in is not None:
            db.delete(stand_in)
            db.delete(who)
            db.commit()

@pytest.fixture()
def legacy_recipe_versions(monkeypatch):
    """For tests written when every recipe change made a new version.

    Today a version is corrected in place until a consumer has responded to it, and only
    "Add new recipe version" (new_version: true) makes the next one (tests/test_recipe_version_lock.py).
    With this fixture, changing a recipe that already has a version does what a person does once
    consumers have tested it: it saves with new_version: true while that version counts as tested
    (no survey data is invented). A test that sends new_version itself is left alone.
    """
    import re as _re

    from app.services import recipe_versions as rv

    real_put = TestClient.put

    def put(self, url, *args, **kwargs):
        body = kwargs.get("json")
        m = _re.fullmatch(r"/products/(\d+)/recipe", str(url))
        if not m or not isinstance(body, dict) or "new_version" in body:
            return real_put(self, url, *args, **kwargs)
        s = SessionLocal()
        try:
            has_version = rv.latest_version_row(s, int(m.group(1))) is not None
        finally:
            s.close()
        if not has_version:
            return real_put(self, url, *args, **kwargs)
        real_locked = rv.version_locked
        rv.version_locked = lambda *a, **k: True
        try:
            return real_put(self, url, *args, **{**kwargs, "json": {**body, "new_version": True, "approve_financials": True}})
        finally:
            rv.version_locked = real_locked

    monkeypatch.setattr(TestClient, "put", put)


def attach_process_file(client, headers, product_id):
    """A recipe is complete (survey can start) only with at least one process attachment."""
    r = client.post(f"/products/{product_id}/recipe/attachments", headers=headers,
                    files={"file": ("process.pdf", b"%PDF-1.4 process sheet", "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()