"""
Organization portal: the company whose products are surveyed (users.role = "client").

GET  /org/overview                              numbers, products, latest updates
GET  /org/products                              every active product with its current round
GET  /org/products/{id}                         product, rounds, recipe versions
GET  /org/products/{id}/report?round=N          the report of one round (default: the latest)
GET  /org/products/{id}/compare?a=1&b=2         two rounds side by side, with the recipe changes
POST /org/products/{id}/rounds                  start a new round {recipe_version, target, due_date, note}
POST /org/products/{id}/rounds/{number}/end     end the live round early
GET  /org/updates                               everything that happened, newest first
GET  /org/updates/unread                        {unread} for the menu badge
POST /org/updates/seen                          the Updates page was opened
GET  /org/account                               name, sign-in, number of products

Recipes are read and saved with GET/PUT /products/{id}/recipe and
GET /products/{id}/recipe/versions (recipes.py).

The organization's login is created on the server (python -m app.tools.organization),
never on the admin dashboard. It sees every active product, but only aggregated
results: no customer names, phone numbers or addresses, no survey person names, no
recordings and no individual surveys. The research team's admins appear as
"Research team". Admins may call these routes too (to preview the portal).
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.ownership import account, check_product_access
from app.api.product_feedback import _iso, round_report_is_stale
from app.api.product_feedback import round_report as _any_round_report
from app.api.product_feedback import round_reports as _any_round_reports
from app.database.database import get_db
from app.database.models import Category, Product, RecipeVersion, SurveyResponse, SurveyRound, User
from app.services import rounds as R
from app.services.recipe_versions import first_version
from app.services.recipe_versions import changes_between, version_out

router = APIRouter(prefix="/org", tags=["Super Admin portal"])

UPDATES_LIMIT = 200
NEW_ACCOUNT_UNREAD_DAYS = 14


# ============================================================
# Helpers
# ============================================================

# The portal shows a survey's consolidated report only once an Admin approved it and sent it to the
# Super Admin (Survey history > Report approvals; services/report_approval.py). Until then the
# survey's rating, report, comparison and downloads stay hidden here.

def round_reports(db: Session, round_ids) -> dict:
    from app.services.report_approval import approved_round_ids

    reports = _any_round_reports(db, round_ids)
    ok = approved_round_ids(db, list(reports))
    return {rid: rep for rid, rep in reports.items() if rid in ok}


def round_report(db: Session, round_id: int):
    from app.services.report_approval import approved_round_ids

    rep = _any_round_report(db, round_id)
    return rep if rep is not None and round_id in approved_round_ids(db, [round_id]) else None

def _role(request: Request) -> str:
    return account(request).get("role") or "client"


def _product_or_404(db: Session, request: Request, product_id: int) -> Product:
    check_product_access(db, request, product_id)
    return db.get(Product, product_id)


def _active_products(db: Session) -> list[Product]:
    """Active products of active categories (switching a category off takes its products with it)."""
    off = [c.id for c in db.query(Category.id).filter(Category.is_active == 0)]
    q = db.query(Product).filter(Product.is_active == 1)
    if off:
        q = q.filter(Product.category_id.notin_(off))
    return q.order_by(Product.name).all()


def _categories(db: Session) -> dict:
    return {c.id: c.name for c in db.query(Category).all()}


def _with_costs(report):
    from app.services.recipe_economics import with_cost_comparison
    return with_cost_comparison(report, report.narrative)


def _safe_report(report) -> Optional[dict]:
    """The consolidated report without internal survey ids."""
    if report is None:
        return None
    return {
        "id": report.id,
        "product_id": report.product_id,
        "version": report.version,
        "response_count": report.response_count,
        "overall_rating": report.overall_rating,
        "stats": report.stats,
        "narrative": _with_costs(report),
        "generated_at": _iso(report.generated_at),
    }


def _latest_versions(db: Session, product_ids) -> dict:
    from app.services.recipe_versions import latest_changes

    return latest_changes(db, list(product_ids))


def _recipe_info(change: Optional[dict], viewer: str) -> Optional[dict]:
    if not change:
        return None
    by = change.get("by_name")
    if change.get("by_role") != "client":
        by = R.RESEARCH_TEAM if viewer == "client" or not by else by
    return {"version": change["version"], "code": change.get("code"), "by_role": change.get("by_role"), "by_name": by,
            "at": change.get("at")}


def _product_rows(db: Session, products: list[Product], viewer: str) -> list[dict]:
    ids = [p.id for p in products]
    by_product = R.rounds_by_product(db, ids)
    all_rounds = [r for rs in by_product.values() for r in rs]
    done = R.done_counts(db, [r.id for r in all_rounds])
    reports = round_reports(db, [r.id for r in all_rounds])
    versions = _latest_versions(db, ids)
    cats = _categories(db)
    inactive_cats = {c.id for c in db.query(Category).filter(Category.is_active == 0)}
    rows = []
    for p in products:
        rs = by_product.get(p.id, [])
        current = rs[-1] if rs else None
        # The rating before the current one: the newest EARLIER survey that has a rating (with 3 versions,
        # v2's survey -> v3's survey, never the first one).
        previous = next((r for r in reversed(rs[:-1]) if r.id in reports and reports[r.id].overall_rating is not None), None)
        rows.append({
            "id": p.id,
            "name": p.name,
            "sku": p.sku,
            "category_name": cats.get(p.category_id),
            "category_active": p.category_id not in inactive_cats,
            "has_recipe": bool(p.recipe),
            "recipe": _recipe_info(versions.get(p.id), viewer),
            "rounds": len(rs),
            "responses": sum(done.get(r.id, 0) for r in rs),
            "current_round": R.round_out(current, done.get(current.id, 0), viewer, reports.get(current.id)) if current else None,
            "previous_rating": reports[previous.id].overall_rating if previous else None,
            "previous_round": {"number": previous.number, "recipe_version": previous.recipe_version} if previous else None,
            "created_at": _iso(p.created_at),
        })
    return rows


# ============================================================
# Updates: built from what happened (recipe versions, rounds, reports)
# ============================================================

def _updates(db: Session, viewer_user: Optional[User], viewer: str, limit: int = UPDATES_LIMIT) -> list[dict]:
    names = {p.id: p.name for p in db.query(Product).filter(Product.is_active == 1).all()}
    events = []
    for v in (
        db.query(RecipeVersion)
        .filter(RecipeVersion.product_id.in_(list(names) or [0]))
        .order_by(RecipeVersion.created_at.desc())
        .limit(limit)
        .all()
    ):
        if v.changed_by_role is None:  # the snapshot of a recipe from before version history
            continue
        own = v.changed_by_role == "client"
        name = names[v.product_id]
        changes = v.changes or []
        events.append({
            "kind": "recipe",
            "own": own,
            "at": v.created_at,
            "title": f"You saved recipe v{v.version} of {name}" if own
            else f"{R.RESEARCH_TEAM} updated the recipe of {name} (v{v.version})",
            "text": ", ".join(changes[:2]) + (f" and {len(changes) - 2} more" if len(changes) > 2 else ""),
            "product_id": v.product_id,
            "product_name": name,
            "tab": "recipe",
            "round": None,
        })
    rounds = (
        db.query(SurveyRound)
        .filter(SurveyRound.product_id.in_(list(names) or [0]))
        .order_by(SurveyRound.started_at.desc())
        .limit(limit)
        .all()
    )
    done = R.done_counts(db, [r.id for r in rounds])
    reports = round_reports(db, [r.id for r in rounds])
    for r in rounds:
        name = names[r.product_id]
        if r.started_by_role != "system":
            own = r.started_by_role == "client"
            events.append({
                "kind": "round_started",
                "own": own,
                "at": r.started_at,
                "title": f"You started Survey {r.number} of {name}" if own else f"{R.RESEARCH_TEAM} started Survey {r.number} of {name}",
                "text": f"Recipe v{r.recipe_version} · {r.target} consumers"
                + (f" · wanted by {r.due_date.strftime('%d %b %Y')}" if r.due_date else ""),
                "product_id": r.product_id,
                "product_name": name,
                "tab": "rounds",
                "round": r.number,
            })
        if r.status == R.CLOSED and r.closed_at:
            report = reports.get(r.id)
            n = done.get(r.id, 0)
            if r.closed_reason == "ended":
                title, text = f"{name}: Survey {r.number} was ended", f"{n} of {r.target} consumers surveyed"
            else:
                title = f"{name}: Survey {r.number} report is ready" if report else f"{name}: Survey {r.number} is complete"
                text = f"{n} consumers"
            if report and report.overall_rating:
                text += f" · rating {report.overall_rating:.1f}★"
            events.append({
                "kind": "round_completed",
                "own": False,
                "at": r.closed_at,
                "title": title,
                "text": text,
                "product_id": r.product_id,
                "product_name": name,
                "tab": "report",
                "round": r.number,
            })
    events.sort(key=lambda e: e["at"] or datetime.min, reverse=True)
    seen = getattr(viewer_user, "updates_seen_at", None) if viewer_user else None
    since = seen or (datetime.utcnow() - timedelta(days=NEW_ACCOUNT_UNREAD_DAYS))
    out = []
    for e in events[:limit]:
        out.append({**e, "at": _iso(e["at"]), "unread": bool(not e["own"] and e["at"] and e["at"] > since)})
    return out


def _unread(db: Session, request: Request) -> int:
    user = db.get(User, account(request).get("id")) if account(request).get("id") else None
    return sum(1 for e in _updates(db, user, _role(request)) if e["unread"])


@router.get("/updates")
def updates(request: Request, limit: int = Query(default=50, ge=1, le=UPDATES_LIMIT), db: Session = Depends(get_db)):
    user = db.get(User, account(request).get("id")) if account(request).get("id") else None
    items = _updates(db, user, _role(request))
    return {"updates": items[:limit], "unread": sum(1 for e in items if e["unread"])}


@router.get("/updates/unread")
def updates_unread(request: Request, db: Session = Depends(get_db)):
    return {"unread": _unread(db, request)}


@router.post("/updates/seen")
def updates_seen(request: Request, db: Session = Depends(get_db)):
    user = db.get(User, account(request).get("id")) if account(request).get("id") else None
    if user is not None and user.role == "client":
        user.updates_seen_at = datetime.utcnow()
        db.commit()
    return {"unread": 0}


# ============================================================
# Overview and products
# ============================================================

@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db)):
    viewer = _role(request)
    rows = _product_rows(db, _active_products(db), viewer)
    ratings = [r["current_round"]["rating"] for r in rows if r["current_round"] and r["current_round"]["rating"]]
    user = db.get(User, account(request).get("id")) if account(request).get("id") else None
    items = _updates(db, user, viewer)
    return {
        "numbers": {
            "categories": db.query(Category).filter(Category.is_active == 1).count(),
            "products": len(rows),
            "surveyed": sum(1 for r in rows if r["responses"]),
            "responses": sum(r["responses"] for r in rows),
            "avg_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
            "open_rounds": sum(1 for r in rows if r["current_round"] and r["current_round"]["status"] == R.LIVE),
        },
        # The front page lists the 10 most recently added products (numbers above count all).
        "products": sorted(rows, key=lambda r: (r["created_at"] or "", r["id"]), reverse=True)[:10],
        # Enough to fill the Latest updates card beside the products table (it scrolls past that).
        "updates": items[:8],
        "unread": sum(1 for e in items if e["unread"]),
    }


@router.get("/products")
def products(request: Request, db: Session = Depends(get_db)):
    return {"products": _product_rows(db, _active_products(db), _role(request))}


def _versions_out(db: Session, product_id: int, viewer: str, rounds: list) -> list[dict]:
    rows = db.query(RecipeVersion).filter(RecipeVersion.product_id == product_id).order_by(RecipeVersion.version.desc()).all()
    used = {}
    for r in rounds:
        used.setdefault(r["recipe_version"], []).append({"number": r["number"], "status": r["status"]})
    return [{**version_out(v, viewer), "rounds": used.get(v.version, [])} for v in rows]


def _rounds_out(db: Session, product_id: int, viewer: str) -> list[dict]:
    rs = R.rounds_of(db, product_id)
    done = R.done_counts(db, [r.id for r in rs])
    reports = round_reports(db, [r.id for r in rs])
    # Each survey's project (the project of its recipe version): surveys of different versions stay apart.
    from app.database.models import Project, product_first_version

    product = db.get(Product, product_id)
    first = product_first_version(product) if product else 1
    projects = {p.product_version: p for p in db.query(Project).filter(Project.product_id == product_id)}
    out = []
    for r in rs:
        row = R.round_out(r, done.get(r.id, 0), viewer, reports.get(r.id))
        proj = projects.get(r.recipe_version or first)
        row["project"] = {"id": proj.id, "code": proj.project_code, "name": proj.project_name} if proj else None
        out.append(row)
    return out


@router.get("/products/{product_id}")
def product_detail(product_id: int, request: Request, db: Session = Depends(get_db)):
    viewer = _role(request)
    product = _product_or_404(db, request, product_id)
    rounds = _rounds_out(db, product_id, viewer)
    versions = _versions_out(db, product_id, viewer, rounds)
    live = next((r for r in rounds if r["status"] == R.LIVE), None)
    latest = versions[0]["version"] if versions else None
    blocked = R.standards_failures(db, product, latest) if (product.recipe and latest) else []
    return {
        "product": {
            "id": product.id,
            "name": product.name,
            "sku": product.sku,
            "description": product.description,
            "category_name": _categories(db).get(product.category_id),
            # An inactive category holds its products' setup (no project can be created)
            "category_active": bool(getattr(db.get(Category, product.category_id), "is_active", 1)) if product.category_id else True,
        },
        "recipe": product.recipe,
        "latest_version": versions[0]["version"] if versions else (first_version(product) if product.recipe else None),
        "versions": versions,
        "rounds": rounds,
        "live_round": live,
        # Starting a round needs a recipe, no round collecting surveys, and every applicable
        # Recipe Standard met (shown here; the server checks again when the round is started).
        "standards_failed": blocked,
        "can_start_round": bool(product.recipe) and live is None and not blocked,
        "default_target": R.DEFAULT_TARGET,
    }


@router.get("/products/{product_id}/report")
def product_report(
    product_id: int,
    request: Request,
    round_number: Optional[int] = Query(default=None, ge=1, alias="round"),
    by: Optional[str] = Query(default=None),
    value: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    viewer = _role(request)
    product = _product_or_404(db, request, product_id)
    rounds = _rounds_out(db, product_id, viewer)
    if not rounds:
        return {"product_id": product.id, "rounds": [], "round": None, "report": None, "updating": False, "pending": 0}
    selected = rounds[-1] if round_number is None else next((r for r in rounds if r["number"] == round_number), None)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"Survey {round_number} not found.")
    report = round_report(db, selected["id"])
    # A report exists but the Admin hasn't approved (sent) it yet.
    awaiting = report is None and _any_round_report(db, selected["id"]) is not None
    pending = (
        db.query(SurveyResponse.id)
        .filter(SurveyResponse.round_id == selected["id"], SurveyResponse.status == "submitted")
        .count()
    )
    if by and value and report is not None:
        # One breakdown group of the (approved) report, e.g. only the Female consumers
        from app.api.product_feedback import breakdown_report
        return {"product_id": product.id, "rounds": rounds, "round": selected,
                "report": breakdown_report(db, product, report, by, value), "awaiting_approval": False,
                "updating": False, "pending": 0}
    return {
        "product_id": product.id,
        "rounds": rounds,
        "round": selected,
        "report": _safe_report(report),
        "awaiting_approval": awaiting,
        "updating": False if awaiting or report is None else round_report_is_stale(db, selected["id"], report),
        "pending": pending,  # submitted surveys still being analyzed
    }


def _survey_attachments(db: Session, product_id: int, version, survey: dict) -> list:
    from app.api.recipe_master import _attachment_out
    from app.database.models import RecipeAttachment

    ended = None
    if survey.get("closed_at"):
        try:
            ended = datetime.fromisoformat(str(survey["closed_at"]).rstrip("Z"))
        except ValueError:
            ended = None
    out = []
    for a in (db.query(RecipeAttachment).filter(RecipeAttachment.product_id == product_id)
              .order_by(RecipeAttachment.created_at).all()):
        if a.recipe_version == version or (a.recipe_version is None and (ended is None or a.created_at <= ended)):
            out.append(_attachment_out(a))
    return out


@router.get("/products/{product_id}/rounds/{number}/snapshot")
def round_snapshot(product_id: int, number: int, request: Request, db: Session = Depends(get_db)):
    """What one survey used: its recipe version (as saved then), the recipe standards checked
    against that recipe, and the questions its consumers were asked (as asked, from the answers).
    Lets the Recipe, Recipe standards and Survey questions tabs show an earlier survey after the
    recipe or questions changed."""
    from collections import OrderedDict

    from app.database.models import RecipeStandard, SurveyAnswer, SurveyQuestion
    from app.services.recipe_tools import costing, validate

    viewer = _role(request)
    product = _product_or_404(db, request, product_id)
    rounds = _rounds_out(db, product_id, viewer)
    survey = next((r for r in rounds if r["number"] == number), None)
    if survey is None:
        raise HTTPException(status_code=404, detail=f"Survey {number} not found.")
    version = survey.get("recipe_version")
    saved = (db.query(RecipeVersion).filter(RecipeVersion.product_id == product.id, RecipeVersion.version == version).first()
             if version else None)
    recipe = (saved.recipe if saved is not None else None) or (product.recipe if not version else None) or {}
    rules = db.query(RecipeStandard).filter(RecipeStandard.is_active == 1).all()
    standards = (validate(recipe, rules, product.category_id, product.id) if recipe
                 else {"passed": None, "failed_count": 0, "checked": 0, "results": []})

    # The questions as this survey asked them (answers keep a copy of each question).
    asked: "OrderedDict[int, dict]" = OrderedDict()
    rows = (db.query(SurveyAnswer.question_id, SurveyAnswer.question_text, SurveyAnswer.question_type)
            .join(SurveyResponse, SurveyResponse.id == SurveyAnswer.response_id)
            .filter(SurveyResponse.round_id == survey["id"]).order_by(SurveyAnswer.id).all())
    for qid, text_, kind in rows:
        asked.setdefault(qid, {"id": qid, "text": text_, "question_type": kind})
    current = {q.id: q for q in db.query(SurveyQuestion).filter(SurveyQuestion.product_id == product.id)}
    if asked:
        questions = sorted(asked.values(), key=lambda q: (getattr(current.get(q["id"]), "position", 999), q["id"]))
        for q in questions:
            cur = current.get(q["id"])
            q["options"] = (cur.options if cur is not None else None) or []
            q["required"] = bool(cur.required) if cur is not None else True
            q["still_asked"] = bool(cur is not None and cur.is_active)
            q["report_role"] = cur.report_role if cur is not None else None
            q["type_code"] = cur.type_code if cur is not None else None
            q["type_label"] = cur.type_label if cur is not None else None
            q["allow_other"] = bool(cur.allow_other) if cur is not None else False
        source = "answers"
    else:  # nothing answered yet: the questions it asks now
        questions = [{"id": q.id, "text": q.text, "question_type": q.question_type, "options": q.options or [],
                      "required": bool(q.required), "still_asked": True, "report_role": q.report_role,
                      "type_code": q.type_code, "type_label": q.type_label, "allow_other": bool(q.allow_other)}
                     for q in sorted(current.values(), key=lambda q: q.position) if q.is_active]
        source = "current"
    return {
        "round": survey,
        "recipe": {"version": version, "saved_at": _iso(saved.created_at) if saved is not None else None,
                   "saved_by": saved.changed_by_name if saved is not None else None,
                   # The batch exactly as saved (size + unit), not re-read from the description text
                   "batch_size": recipe.get("batch_size"), "batch_qty": recipe.get("batch_qty"),
                   "batch_unit": recipe.get("batch_unit"), "batch_kg": recipe.get("batch_kg"),
                   "ingredients": recipe.get("ingredients") or [],
                   "steps": recipe.get("steps") or [], "process": recipe.get("process"), "notes": recipe.get("notes"),
                   "has_recipe": bool(recipe)},
        "standards": standards,
        # Cost per KG and Cost in Use of that version's ingredients (as on the current recipe).
        "costing": costing(recipe) if recipe else None,
        # The process files of the recipe version this survey tested (files saved before versions were
        # recorded on them count when uploaded before the survey ended).
        "attachments": _survey_attachments(db, product.id, version, survey),
        "questions": questions,
        "questions_source": source,
    }


# ============================================================
# Comparing two rounds
# ============================================================

def _pct(part, whole) -> Optional[int]:
    return round(100 * part / whole) if whole else None


def _numbers(report) -> dict:
    stats = (report.stats or {}) if report is not None else {}
    n = stats.get("response_count") or (report.response_count if report is not None else 0) or 0
    sentiment = stats.get("sentiment_distribution") or {}
    summary = stats.get("client_summary") or {}
    return {
        "consumers": n,
        "rating": stats.get("overall_rating"),
        "positive_pct": _pct(sentiment.get("positive", 0), n),
        "negative_pct": _pct(sentiment.get("negative", 0), n),
        "would_buy_pct": (summary.get("purchase_intent") or {}).get("positive_pct"),
        "preferred_pct": (summary.get("preference") or {}).get("preferred_pct"),
        "top_score_pct": (summary.get("score") or {}).get("top_two_pct"),
        "ideal_price": (summary.get("price") or {}).get("ideal"),
    }


def _aspects(report) -> dict:
    stats = (report.stats or {}) if report is not None else {}
    n = stats.get("response_count") or 0
    out = {}
    for a in stats.get("aspects") or []:
        out[a.get("key") or a.get("name")] = {
            "name": a.get("name"),
            "concern_pct": _pct(a.get("negative", 0), n),
            "praise_pct": _pct(a.get("positive", 0), n),
        }
    return out


def _fmt(x) -> str:
    return f"{x:.1f}" if isinstance(x, (int, float)) else "—"


@router.get("/products/{product_id}/compare")
def compare_rounds(
    product_id: int,
    request: Request,
    a: Optional[int] = Query(default=None, ge=1),
    b: Optional[int] = Query(default=None, ge=1),
    surveys: Optional[str] = Query(default=None, max_length=200),  # "1,2,3": several surveys side by side
    db: Session = Depends(get_db),
):
    """Compares separate surveys (survey instances), including surveys of the same recipe version.
    A survey is never compared with itself."""
    viewer = _role(request)
    _product_or_404(db, request, product_id)
    rounds = _rounds_out(db, product_id, viewer)
    if len(rounds) < 2:
        return {"enough_rounds": False, "rounds": rounds}
    numbers = [r["number"] for r in rounds]
    side_by_side = None
    if surveys:
        try:
            picked = [int(x) for x in surveys.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(status_code=400, detail="Choose surveys by number, e.g. 1,2,3.")
        if len(set(picked)) != len(picked):
            raise HTTPException(status_code=400, detail="A survey can't be compared with itself: choose different surveys.")
        if len(picked) < 2:
            raise HTTPException(status_code=400, detail="Choose at least two different surveys to compare.")
        unknown = [n for n in picked if n not in numbers]
        if unknown:
            raise HTTPException(status_code=404, detail=f"Survey {unknown[0]} not found.")
        side_by_side = []
        for n in picked:
            r = next(x for x in rounds if x["number"] == n)
            rep = round_report(db, r["id"])
            side_by_side.append({**r, "numbers": _numbers(rep), "has_report": rep is not None,
                                 "aspects": sorted(_aspects(rep).values(), key=lambda x: -max(x.get("concern_pct") or 0, x.get("praise_pct") or 0))[:8]})
        a, b = picked[0], picked[1]
    a = a or numbers[-2]
    b = b or numbers[-1]
    if a == b:
        raise HTTPException(status_code=400, detail="A survey can't be compared with itself: choose two different surveys.")
    ra = next((r for r in rounds if r["number"] == a), None)
    rb = next((r for r in rounds if r["number"] == b), None)
    if ra is None or rb is None:
        raise HTTPException(status_code=404, detail="Survey not found.")
    rep_a, rep_b = round_report(db, ra["id"]), round_report(db, rb["id"])
    na, nb = _numbers(rep_a), _numbers(rep_b)
    aa, ab = _aspects(rep_a), _aspects(rep_b)
    keys = set(aa) | set(ab)
    aspects = []
    for k in keys:
        x, y = aa.get(k, {}), ab.get(k, {})
        aspects.append({
            "name": (y or x).get("name"),
            "a": {"concern_pct": x.get("concern_pct"), "praise_pct": x.get("praise_pct")},
            "b": {"concern_pct": y.get("concern_pct"), "praise_pct": y.get("praise_pct")},
        })
    aspects.sort(key=lambda r: -max(r["a"]["concern_pct"] or 0, r["b"]["concern_pct"] or 0, r["a"]["praise_pct"] or 0, r["b"]["praise_pct"] or 0))

    va = db.query(RecipeVersion).filter(RecipeVersion.product_id == product_id, RecipeVersion.version == ra["recipe_version"]).first()
    vb = db.query(RecipeVersion).filter(RecipeVersion.product_id == product_id, RecipeVersion.version == rb["recipe_version"]).first()
    recipe_changes = changes_between(va.recipe, vb.recipe) if va and vb and va.version != vb.version else []

    headline = None
    if rep_a is not None and rep_b is not None and na["rating"] is not None and nb["rating"] is not None:
        direction = "up" if nb["rating"] > na["rating"] else "down" if nb["rating"] < na["rating"] else "unchanged"
        headline = (f"Rating {direction} from {_fmt(na['rating'])} to {_fmt(nb['rating'])}."
                    if direction != "unchanged" else f"Rating unchanged at {_fmt(nb['rating'])}.")
        moved = [r for r in aspects if r["a"]["concern_pct"] is not None and r["b"]["concern_pct"] is not None]
        if moved:
            biggest = max(moved, key=lambda r: abs(r["b"]["concern_pct"] - r["a"]["concern_pct"]))
            if abs(biggest["b"]["concern_pct"] - biggest["a"]["concern_pct"]) >= 5:
                headline += (f" Concern about {biggest['name'].lower()} went from {biggest['a']['concern_pct']}% "
                             f"to {biggest['b']['concern_pct']}% of consumers.")
    return {
        "enough_rounds": True,
        "rounds": rounds,
        "a": {**ra, "numbers": na, "has_report": rep_a is not None},
        "b": {**rb, "numbers": nb, "has_report": rep_b is not None},
        "aspects": aspects[:10],
        "recipe_changes": recipe_changes,
        "same_recipe": ra["recipe_version"] == rb["recipe_version"],
        "headline": headline,
        "surveys": side_by_side,  # with ?surveys=1,2,3: each survey's own results
    }


# ============================================================
# Starting and ending rounds
# ============================================================

class NewRound(BaseModel):
    recipe_version: Optional[int] = Field(default=None, ge=1)
    target: Optional[int] = Field(default=None, ge=R.MIN_TARGET, le=R.MAX_TARGET)
    due_date: Optional[str] = Field(default=None, max_length=10)  # YYYY-MM-DD
    note: Optional[str] = Field(default=None, max_length=1000)
    # Copy the previous round's action plans (teams, cities, targets); else start from the recipe plan
    copy_plans: bool = True


def start_round_for(db: Session, request: Request, product_id: int, body: NewRound) -> dict:
    from app.services import audit

    product = _product_or_404(db, request, product_id)
    # A recipe version with a project starts its survey only from the project, where its readiness
    # (plans, team allocation ...) is checked: this route can't bypass it.
    from app.services.action_plans import project_of
    version = body.recipe_version or R.latest_version_number(db, product.id)
    owner = project_of(db, product.id, version) if version else None
    if owner is not None:
        raise HTTPException(status_code=409, detail={
            "code": "use_project", "project_id": owner.id,
            "message": f"Recipe v{version} of {product.name} has project {owner.project_code}: start its survey from the "
                       "project (Projects), where its readiness is checked."})
    from app.services.action_plans import PlanError, check_survey_end, planned_ends

    previous = R.latest_round(db, product.id)
    # The end date comes strictly after the last day of the plans this round will get (checked before
    # anything is written, so a refused date leaves no round behind).
    try:
        check_survey_end(body.due_date, planned_ends(product, previous, db, copy=body.copy_plans))
    except PlanError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    try:
        r = R.start_round(db, product, account(request), body.recipe_version, body.target, body.due_date, body.note)
        from app.services.action_plans import start_plans

        if start_plans(db, product, r, previous, copy=body.copy_plans):
            db.commit()
            db.refresh(r)
    except R.StandardsNotMet as e:
        # Written directly: the audit middleware skips refused requests
        audit.record_from_request(request, action="round.blocked", status=409, target_type="product", target_id=product.id,
                                  summary=f"Survey not started for product #{product.id} ({product.name}): "
                                          f"{len(e.failures)} recipe standard(s) not met",
                                  details={"recipe_version": e.version, "failed_standards": [f["name"] for f in e.failures]})
        raise HTTPException(status_code=409, detail={
            "code": "recipe_standards_not_met", "message": str(e), "recipe_version": e.version, "failed_standards": e.failures})
    except R.RoundError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    audit.note(request, summary=f"Started Survey {r.number} of product #{product.id} ({product.name}) with recipe v{r.recipe_version}",
               details={"round": r.number, "recipe_version": r.recipe_version, "target": r.target,
                        "due_date": _iso(r.due_date), "note": r.note})
    return {"round": R.round_out(r, 0, _role(request))}


def end_round_for(db: Session, request: Request, product_id: int, number: int) -> dict:
    from app.services import audit

    product = _product_or_404(db, request, product_id)
    r = R.round_by_number(db, product_id, number)
    if r is None:
        raise HTTPException(status_code=404, detail=f"Survey {number} not found.")
    try:
        R.end_round(db, r)
    except R.RoundError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    R.notify_round_ended(db, product, r, account(request))
    audit.note(request, summary=f"Ended Survey {r.number} of product #{product.id} ({product.name})")
    return {"round": R.round_out(r, R.done_counts(db, [r.id]).get(r.id, 0), _role(request))}


def delete_round_for(db: Session, request: Request, product_id: int, number: int) -> dict:
    from app.services import audit

    product = _product_or_404(db, request, product_id)
    r = R.round_by_number(db, product_id, number)
    if r is None:
        raise HTTPException(status_code=404, detail=f"Survey {number} not found.")
    try:
        R.delete_round(db, r)
    except R.RoundError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    audit.note(request, summary=f"Deleted Survey {number} of product #{product.id} ({product.name}); it had no responses")
    return {"deleted": number}


@router.post("/products/{product_id}/rounds", status_code=201)
def start_round(product_id: int, body: NewRound, request: Request, db: Session = Depends(get_db)):
    return start_round_for(db, request, product_id, body)


@router.post("/products/{product_id}/rounds/{number}/end")
def end_round(product_id: int, number: int, request: Request, db: Session = Depends(get_db)):
    return end_round_for(db, request, product_id, number)


@router.delete("/products/{product_id}/rounds/{number}")
def delete_round(product_id: int, number: int, request: Request, db: Session = Depends(get_db)):
    """A survey (round) started by mistake: the latest one, while it has no responses."""
    return delete_round_for(db, request, product_id, number)


# ============================================================
# Account
# ============================================================

@router.get("/account")
def org_account(request: Request, db: Session = Depends(get_db)):
    user = db.get(User, account(request).get("id")) if account(request).get("id") else None
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return {
        "name": user.name,
        "email": user.email,
        "mobile": user.mobile,
        "products": db.query(Product.id).filter(Product.is_active == 1).count(),
        # Shown on the Account page: who to ask to change the name or sign-in email.
        "contact": (os.environ.get("FMCG_ORG_CONTACT") or "").strip() or "your ione account manager",
        "last_login_at": _iso(user.last_login_at),
    }