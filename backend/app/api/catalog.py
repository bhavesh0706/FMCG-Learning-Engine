"""
Product catalog API: Category -> Product -> Survey questions.

Nothing is hard-deleted: "delete" deactivates, so feedback already collected
for a product or question keeps its meaning. Pass include_inactive=true to see
deactivated items, and PUT is_active=true to restore them.
"""

import re
from datetime import date
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.services.text_limits import Description
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import optional_user
from app.api.ownership import account, check_product_access, is_client
from app.database.database import get_db
from app.services.product_access import hidden_product_ids
from app.database.models import Category, Product, SurveyQuestion, SurveyResponse
from app.services import audit
from app.services.recipe_versions import latest_changes

router = APIRouter(tags=["Catalog"])

MIN_QUESTIONS = 5   # a product is "survey ready" with at least this many questions
MAX_QUESTIONS = 10  # the executive asks at most this many

# multiple_choice: tick any number of options. preference: Sample A vs Sample B.
QuestionType = Literal["rating", "yes_no", "single_choice", "multiple_choice", "preference", "text"]


# ============================================================
# SCHEMAS
# ============================================================

def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value or None


# Project ID of a category: letters, numbers, - _ / . (no spaces), e.g. PRJ-0001
PROJECT_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_\-/.]*$"


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: Description = None
    # Empty: the next PRJ-#### is generated (models.next_project_id).
    project_id: Optional[str] = Field(default=None, max_length=50, pattern=PROJECT_ID_PATTERN)

    # Default recipe plan of the project's products (services/action_plans.clean_plan)
    default_plan: Optional[dict] = None

    _clean_name = field_validator("name", "description", "project_id", mode="before")(_clean)


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    description: Description = None
    project_id: Optional[str] = Field(default=None, min_length=1, max_length=50, pattern=PROJECT_ID_PATTERN)
    is_active: Optional[bool] = None

    _clean_name = field_validator("name", "description", "project_id", mode="before")(_clean)


class ProductIn(BaseModel):
    category_id: int
    name: str = Field(min_length=2, max_length=200)
    sku: Optional[str] = Field(default=None, max_length=80)
    description: Description = None
    launch_date: Optional[date] = None
    min_responses: int = Field(default=10, ge=1, le=1000)
    # The first recipe version number (default 1; higher when versions existed before the app)
    # Recipe plan: targets, survey persons, dates, cities ... (services/action_plans.clean_plan);
    # empty = the project's default plan
    recipe_plan: Optional[dict] = None
    start_version: int = Field(default=1, ge=1, le=999)
    # Optional starting survey questions (copied; the product owns them afterwards):
    question_template_id: Optional[int] = None          # from a question template
    copy_questions_from_product_id: Optional[int] = None  # from another product
    # No longer used (recordings have no passkey): accepted and ignored for older app versions.
    recording_passkey: Optional[str] = Field(default=None, max_length=64)

    _clean_text = field_validator("name", "sku", "description", mode="before")(_clean)

    @model_validator(mode="after")
    def one_question_source(self):
        if self.question_template_id and self.copy_questions_from_product_id:
            raise ValueError("Choose either a question template or a product to copy questions from, not both.")
        return self


# Fields of ProductIn that are not Product columns.
STARTING_QUESTION_FIELDS = {"question_template_id", "copy_questions_from_product_id", "recipe_plan", "recording_passkey"}


class ProductUpdate(BaseModel):
    category_id: Optional[int] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    sku: Optional[str] = Field(default=None, max_length=80)
    description: Description = None
    launch_date: Optional[date] = None
    min_responses: Optional[int] = Field(default=None, ge=1, le=1000)
    is_active: Optional[bool] = None

    _clean_text = field_validator("name", "sku", "description", mode="before")(_clean)


# What a question means for the client summary, and which answer types fit each.
REPORT_ROLES = {
    "preference": ("single_choice", "yes_no", "preference"),  # this product vs the alternative; first option = this product
    "price": ("single_choice",),                     # price points, e.g. 3 ghc / 4 ghc / 5 ghc
    "score": ("rating", "single_choice"),            # 1-5 stars, or options like "7 marks"..."10 marks"
    "improvement": ("single_choice", "text"),        # what to change
    "purchase_intent": ("yes_no", "single_choice"),  # would buy / buy again
    "ease": ("rating", "yes_no", "single_choice"),   # ease of use / preparation
}
ReportRole = Literal["preference", "price", "score", "improvement", "purchase_intent", "ease"]


class QuestionIn(BaseModel):
    text: str = Field(min_length=5, max_length=500)
    # A built-in type, or a type added in Master > Question type (resolved below to the built-in
    # type it behaves like; the chosen code is kept in type_code).
    question_type: str = Field(default="text", max_length=80)
    type_code: Optional[str] = None
    # Answer type "Other": the answer type written for this question (required then).
    type_label: Optional[str] = Field(default=None, max_length=80)
    # Choice / Multiple choice: also offer "Other (please specify)" to the respondent.
    allow_other: bool = False
    options: Optional[List[str]] = None
    required: bool = True
    report_role: Optional[ReportRole] = None

    _clean_text = field_validator("text", mode="before")(_clean)
    _clean_label = field_validator("type_label", mode="before")(_clean)

    @model_validator(mode="before")
    @classmethod
    def resolve_type(cls, data):
        if isinstance(data, dict) and data.get("question_type"):
            from app.services.lov import resolve_question_type

            base, code = resolve_question_type(data["question_type"])
            data = {**data, "question_type": base, "type_code": code}
        return data

    @model_validator(mode="after")
    def check_options(self):
        opts = [o.strip() for o in (self.options or []) if o and o.strip()]
        if self.type_code == "other":
            if not self.type_label or len(self.type_label) < 2:
                raise ValueError("Write the answer type for an \u201cOther\u201d question, e.g. Age in years.")
        else:
            self.type_label = None
        if self.question_type not in ("single_choice", "multiple_choice"):
            self.allow_other = False
        elif self.allow_other and any(o.lower() in ("other", "others") or o.lower().startswith("other:") for o in opts):
            raise ValueError("Remove \u201cOther\u201d from the options: it is added for you when \u201cOther\u201d is ticked.")
        if self.question_type in ("single_choice", "multiple_choice"):
            most = 8 if self.question_type == "single_choice" else 10
            if len(opts) < 2 or len(opts) > most:
                kind = "single-choice" if self.question_type == "single_choice" else "multiple-choice"
                raise ValueError(f"A {kind} question needs 2 to {most} options.")
            if len({o.lower() for o in opts}) != len(opts):
                raise ValueError("Options must be different from each other.")
            self.options = opts
        elif self.question_type == "preference":
            # Sample A vs Sample B: exactly two samples (their labels can be renamed).
            opts = opts or ["Sample A", "Sample B"]
            if len(opts) != 2 or opts[0].lower() == opts[1].lower():
                raise ValueError("A preference question compares exactly two different samples.")
            self.options = opts
        else:
            self.options = None  # rating is always 1-5; yes/no and text have no options
        if self.report_role and self.question_type not in REPORT_ROLES[self.report_role]:
            kinds = " or ".join(t.replace("single_choice", "choice").replace("yes_no", "yes/no") for t in REPORT_ROLES[self.report_role])
            raise ValueError(f"'{self.report_role.replace('_', ' ')}' needs a {kinds} question.")
        return self


class QuestionUpdate(QuestionIn):
    text: Optional[str] = Field(default=None, min_length=5, max_length=500)
    question_type: Optional[str] = Field(default=None, max_length=80)
    required: Optional[bool] = None
    allow_other: Optional[bool] = None
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def check_options(self):
        # Options are validated against the final type in the endpoint.
        return self



class QuestionOrder(BaseModel):
    question_ids: List[int] = Field(min_length=1)


# ============================================================
# HELPERS
# ============================================================

def _category_out(c: Category, product_count: int = 0) -> dict:
    return {
        "id": c.id,
        "project_id": c.project_id,
        "default_plan": c.default_plan,  # recipe plan new products of this project start from
        "name": c.name,
        "description": c.description,
        "is_active": bool(c.is_active),
        "product_count": product_count,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


def _question_out(q: SurveyQuestion) -> dict:
    return {
        "id": q.id,
        "product_id": q.product_id,
        "position": q.position,
        "text": q.text,
        "question_type": q.question_type,
        "type_code": getattr(q, "type_code", None),  # a Master question type (behaving like question_type)
        "type_label": getattr(q, "type_label", None),  # answer type "Other": the written answer type
        "allow_other": bool(getattr(q, "allow_other", 0)),
        "options": q.options,
        "required": bool(q.required),
        "is_active": bool(q.is_active),
        "report_role": getattr(q, "report_role", None),
    }


def _active_questions(db: Session, product_id: int) -> List[SurveyQuestion]:
    return (
        db.query(SurveyQuestion)
        .filter(SurveyQuestion.product_id == product_id, SurveyQuestion.is_active == 1)
        .order_by(SurveyQuestion.position, SurveyQuestion.id)
        .all()
    )


def _responses_collected(db: Session, product_id: int) -> int:
    # Only fully analyzed surveys count toward consolidation.
    return (
        db.query(func.count(SurveyResponse.id))
        .filter(SurveyResponse.product_id == product_id, SurveyResponse.status == "analyzed")
        .scalar()
        or 0
    )


def _batch_counts(db: Session, product_ids: List[int]) -> tuple:
    """
    Question and response counts for many products in two grouped queries,
    instead of two queries per product (1,000 products = 2 queries, not 2,000).
    """
    if not product_ids:
        return {}, {}
    question_counts = dict(
        db.query(SurveyQuestion.product_id, func.count(SurveyQuestion.id))
        .filter(SurveyQuestion.product_id.in_(product_ids), SurveyQuestion.is_active == 1)
        .group_by(SurveyQuestion.product_id)
        .all()
    )
    response_counts = dict(
        db.query(SurveyResponse.product_id, func.count(SurveyResponse.id))
        .filter(SurveyResponse.product_id.in_(product_ids), SurveyResponse.status == "analyzed")
        .group_by(SurveyResponse.product_id)
        .all()
    )
    return question_counts, response_counts


def live_rounds(db: Session, product_ids) -> dict:
    """{product_id: the live survey round, with its progress} (badges, field app)."""
    from app.database.models import SurveyRound
    from app.services.rounds import done_counts

    ids = list(product_ids)
    if not ids:
        return {}
    rows = db.query(SurveyRound).filter(SurveyRound.product_id.in_(ids), SurveyRound.status == "live").all()
    done = done_counts(db, [r.id for r in rows])
    return {
        r.product_id: {
            "number": r.number, "done": done.get(r.id, 0), "target": r.target, "recipe_version": r.recipe_version,
            "started_by_role": r.started_by_role, "started_by_name": r.started_by_name,
            "started_at": r.started_at.isoformat(timespec="seconds") + "Z" if r.started_at else None,
            # Shown to survey persons: a new recipe version is being tested, and the organization's short note.
            "new_version": bool(r.number > 1 and r.recipe_version and r.recipe_version > 1),
            "note": r.note or "",
        }
        for r in rows
    }


def _product_out(
    db: Session,
    p: Product,
    category: Optional[Category] = None,
    with_questions: bool = False,
    counts: Optional[tuple] = None,
    recipe_changes: Optional[dict] = None,
    rounds: Optional[dict] = None,
    versions: Optional[dict] = None,
) -> dict:
    from app.services.rounds import versions_by_product

    category = category or db.get(Category, p.category_id)
    if counts is not None and not with_questions:
        question_counts, response_counts = counts
        questions = None
        question_count = question_counts.get(p.id, 0)
        collected = response_counts.get(p.id, 0)
    else:
        questions = _active_questions(db, p.id)
        question_count = len(questions)
        collected = _responses_collected(db, p.id)
    out = {
        "id": p.id,
        "category_id": p.category_id,
        "category_name": category.name if category else None,
        "name": p.name,
        "sku": p.sku,
        "description": p.description,
        "launch_date": p.launch_date,
        "min_responses": p.min_responses,
        "is_active": bool(p.is_active),
        # a product of an inactive category counts as inactive too (it comes back with its category)
        "category_active": bool(category.is_active) if category else True,
        "question_count": question_count,
        # Ready to use in the field once it has 5-10 questions.
        "survey_ready": MIN_QUESTIONS <= question_count <= MAX_QUESTIONS,
        # Recipe status for the Catalog page (the recipe itself: GET /products/{id}/recipe).
        "has_recipe": bool(getattr(p, "recipe", None)),
        "recipe_steps": len((getattr(p, "recipe", None) or {}).get("steps") or []),
        "recipe_ingredients": len((getattr(p, "recipe", None) or {}).get("ingredients") or []),
        # Newest recipe version: who changed it and when (Catalog badge "Updated by client").
        "recipe_change": (recipe_changes if recipe_changes is not None else latest_changes(db, [p.id])).get(p.id),
        # The survey round collecting surveys now (organization portal starts rounds), or None.
        "live_round": (rounds if rounds is not None else live_rounds(db, [p.id])).get(p.id),
        # False: an existing product that stays open without the Super Admin starting a round.
        "needs_round": bool(getattr(p, "needs_round", 1)),
        # Always "approved": the Super Admin's survey questions are final (no approval step)
        "questions_status": getattr(p, "questions_status", None) or "approved",
        "questions_note": getattr(p, "questions_note", None),
        "questions_reviewed_by": getattr(p, "questions_reviewed_by", None),
        "questions_reviewed_at": p.questions_reviewed_at.isoformat() + "Z" if getattr(p, "questions_reviewed_at", None) else None,
        # Product versions (= recipe versions). recipe_versions: every saved version
        # (Catalog); survey_versions: the ones in fieldwork, which a survey person can
        # choose when taking a survey ([{version, rounds, live}]).
        **((versions if versions is not None else versions_by_product(db, [p.id])).get(
            p.id, {"recipe_versions": [], "survey_versions": []})),
        "responses_collected": collected,
        "survey_count": _all_surveys(db, p.id) if not p.is_active else None,  # only needed for inactive products
        # Drives the "Generate Consolidated Feedback" button.
        "can_consolidate": collected >= p.min_responses,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }
    if with_questions:
        out["questions"] = [_question_out(q) for q in questions]
    return out


def _get_or_404(db: Session, model, obj_id: int, label: str):
    obj = db.get(model, obj_id)
    if not obj:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    return obj
def canonical_category_code(code: Optional[str]) -> Optional[str]:
    """CAT-5, cat-005 and CAT-0005 are the same code: written CAT-0005. Other codes stay as typed."""
    m = re.fullmatch(r"(?i)CAT-0*(\d+)", (code or "").strip())
    return f"CAT-{int(m.group(1)):04d}" if m and int(m.group(1)) > 0 else code


def _project_id_free(db: Session, project_id: Optional[str], category_id: Optional[int] = None) -> None:
    """409 when another category already has this code: compared without case and by number for
    CAT- codes (CAT-005 and CAT-0005 are the same code)."""
    if not project_id:
        return
    wanted = (canonical_category_code(project_id) or "").lower()
    q = db.query(Category).filter(Category.project_id.isnot(None))
    if category_id is not None:
        q = q.filter(Category.id != category_id)
    other = next((c for c in q if (canonical_category_code(c.project_id) or "").lower() == wanted), None)
    if other is not None:
        raise HTTPException(status_code=409, detail=f'Category code "{project_id}" is already used by the category "{other.name}".')




def _commit(db: Session, conflict_message: str):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=conflict_message)


def _renumber(db: Session, product_id: int):
    for i, q in enumerate(_active_questions(db, product_id), start=1):
        q.position = i


# ============================================================
# CATEGORIES
# ============================================================

@router.get("/categories")
def list_categories(include_inactive: bool = False, user=Depends(optional_user), db: Session = Depends(get_db)):
    query = db.query(Category)
    if not include_inactive:
        query = query.filter(Category.is_active == 1)
    hidden = hidden_product_ids(db, user)  # products assigned to other executives
    counted = db.query(Product.category_id, func.count(Product.id)).filter(Product.is_active == 1)
    if hidden:
        counted = counted.filter(Product.id.notin_(hidden))
    counts = dict(counted.group_by(Product.category_id).all())
    categories = query.order_by(Category.name).all()
    if hidden and not include_inactive:
        # An executive only sees categories that still have products for them.
        categories = [c for c in categories if counts.get(c.id, 0) > 0]
    return {"categories": [_category_out(c, counts.get(c.id, 0)) for c in categories]}


# ------------------------------------------------------------
# Organization catalog changes -> admin bell (access.py ORG_CATALOG)
# ------------------------------------------------------------

def _shown(value) -> str:
    return "—" if value in (None, "") else str(value)


def _diff(label: str, old, new) -> str:
    return f"{label}: {_shown(old)} → {_shown(new)}" if _shown(old) != _shown(new) else ""


def _tell_admins(db: Session, request: Request, entity: str, action: str, name: str, started: Optional[bool] = None,
                 **extra) -> None:
    """The organization changed the catalog: notify every active admin (never blocks the change).
    started: whether the product had started a round, when already known (a permanent delete
    removes the product's rounds before this runs)."""
    if not is_client(request):
        return
    from app.services.notifications import notify_admins_of_catalog_change
    from app.services.product_access import started_product_ids

    if started is None and extra.get("product_id"):
        started = extra["product_id"] in started_product_ids(db)
    if extra.get("product_id") and not started:
        return  # admins don't see the product before its first round (they're told when it starts)

    who = (account(request) or {}).get("name") or "The Super Admin"
    try:
        notify_admins_of_catalog_change(db, who, entity, action, name, **extra)
    except Exception:  # the change itself is saved; a failed notification must not undo it
        db.rollback()


def _squash(text) -> str:
    """A name compared without spaces or letter case: "Sauces & Condiments" = "sauces &condiments"."""
    return "".join(str(text or "").lower().split())


def _category_name_free(db: Session, name, exclude_id: Optional[int] = None) -> None:
    key = _squash(name)
    for c in db.query(Category).filter(Category.id != (exclude_id or 0)).all():
        if _squash(c.name) == key:
            raise HTTPException(status_code=409, detail=f'A category named "{c.name}" already exists: choose it instead of adding it again.')


def _product_name_free(db: Session, category, name, sku=None, exclude_id: Optional[int] = None) -> None:
    """One product name per category, and one product code overall, ignoring spaces and letter case."""
    key, code = _squash(name), _squash(sku)
    if key and category is not None and _squash(category.name) == key:
        raise HTTPException(status_code=409, detail=f'A product can\'t have the same name as its category "{category.name}": give the product its own name.')
    for p in db.query(Product).filter(Product.id != (exclude_id or 0)).all():
        if key and p.category_id == category.id and _squash(p.name) == key:
            raise HTTPException(status_code=409, detail=f'A product named "{p.name}" already exists in {category.name}.')
        if code and _squash(p.sku) == code:
            raise HTTPException(status_code=409, detail=f'The product code "{p.sku}" is already used by {p.name}.')


@router.post("/categories", status_code=201)
def create_category(body: CategoryIn, request: Request, db: Session = Depends(get_db)):
    _category_name_free(db, body.name)
    code = canonical_category_code(body.project_id)
    _project_id_free(db, code)
    category = Category(name=body.name, description=body.description, project_id=code)
    if body.default_plan:  # the default recipe plan of this project's products
        from app.services.action_plans import PlanError, clean_plan

        try:
            category.default_plan = clean_plan(body.default_plan)
        except PlanError as e:
            raise HTTPException(status_code=400, detail=str(e))
    db.add(category)
    _commit(db, f'A category named "{body.name}" already exists.')
    db.refresh(category)
    audit.note(request, target_id=category.id, summary=f"Added category #{category.id} ({category.name})")
    _tell_admins(db, request, "category", "added", category.name, category_id=category.id)
    return _category_out(category)


@router.get("/categories/next-code")
def next_category_code(db: Session = Depends(get_db)):
    """The code the next new category gets (shown in the Add category dialog; the server assigns
    it when the category is saved)."""
    from app.database.models import next_project_id

    return {"code": next_project_id(db.connection())}


@router.get("/categories/{category_id}")
def get_category(category_id: int, db: Session = Depends(get_db)):
    category = _get_or_404(db, Category, category_id, "Category")
    products = (
        db.query(Product)
        .filter(Product.category_id == category_id, Product.is_active == 1)
        .order_by(Product.name)
        .all()
    )
    out = _category_out(category, len(products))
    counts = _batch_counts(db, [p.id for p in products])
    out["products"] = [_product_out(db, p, category, counts=counts) for p in products]
    return out


@router.put("/categories/{category_id}")
def update_category(category_id: int, body: CategoryUpdate, request: Request, db: Session = Depends(get_db)):
    category = _get_or_404(db, Category, category_id, "Category")
    data = body.model_dump(exclude_unset=True)
    before = {"name": category.name, "description": category.description, "project_id": category.project_id,
              "is_active": bool(category.is_active)}
    if data.get("project_id"):
        data["project_id"] = canonical_category_code(data["project_id"])
        _project_id_free(db, data["project_id"], category.id)
        category.project_id = data["project_id"]
    if "name" in data and data["name"]:
        _category_name_free(db, data["name"], category.id)
        same = next((p for p in db.query(Product).filter(Product.category_id == category.id).all()
                     if _squash(p.name) == _squash(data["name"])), None)
        if same is not None:
            raise HTTPException(status_code=409, detail=f'A category can\'t have the same name as its product "{same.name}": give the category its own name.')
        category.name = data["name"]
    if "description" in data:
        category.description = data["description"]
    if "is_active" in data and data["is_active"] is not None:
        category.is_active = 1 if data["is_active"] else 0
    _commit(db, f'A category named "{data.get("name")}" already exists.')
    db.refresh(category)
    changes = [_diff("Name", before["name"], category.name), _diff("Description", before["description"], category.description),
               _diff("Category code", before["project_id"], category.project_id)]
    changes = [c for c in changes if c]
    if before["is_active"] != bool(category.is_active):
        action = "updated" if changes else ("reactivated" if category.is_active else "deactivated")
        if changes:
            changes.append("Active: " + ("no → yes" if category.is_active else "yes → no"))
    else:
        action = "updated"
    if changes or action != "updated":
        _tell_admins(db, request, "category", action, category.name, category_id=category.id, changes=changes)
    return _category_out(category)


@router.delete("/categories/{category_id}")
def deactivate_category(category_id: int, request: Request, db: Session = Depends(get_db)):
    category = _get_or_404(db, Category, category_id, "Category")
    category.is_active = 0
    db.commit()
    _tell_admins(db, request, "category", "deactivated", category.name, category_id=category.id)
    return {"id": category_id, "is_active": False, "message": "Category deactivated. Collected feedback is kept."}


@router.delete("/categories/{category_id}/permanent")
def delete_category_permanently(category_id: int, request: Request, db: Session = Depends(get_db)):
    """
    Permanently delete a category created by mistake. It must be deactivated and have
    no products left (move them, or permanently delete products created by mistake).
    Question templates suggested for it are kept and become "any category".
    """
    from app.database.models import QuestionTemplate

    category = _get_or_404(db, Category, category_id, "Category")
    if category.is_active:
        raise HTTPException(status_code=400, detail="Deactivate the category first, then delete it permanently.")
    products = db.query(func.count(Product.id)).filter(Product.category_id == category.id).scalar() or 0
    if products:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{category.name} still has {products} {'product' if products == 1 else 'products'} (including inactive ones). "
                "Move them to another category, or delete products created by mistake, first."
            ),
        )
    name = category.name
    try:
        db.query(QuestionTemplate).filter(QuestionTemplate.category_id == category.id).update(
            {QuestionTemplate.category_id: None}, synchronize_session=False
        )
        db.delete(category)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"{name} is still referenced by other records, so it was not deleted.")
    _tell_admins(db, request, "category", "deleted", name, category_id=category_id)
    return {"id": category_id, "deleted": True, "message": f"{name} was permanently deleted."}


# ============================================================
# PRODUCTS
# ============================================================

@router.get("/products")
def list_products(
    category_id: Optional[int] = None,
    q: Optional[str] = Query(default=None, max_length=100),
    include_inactive: bool = False,
    user=Depends(optional_user),
    db: Session = Depends(get_db),
):
    query = db.query(Product, Category).join(Category, Category.id == Product.category_id)
    hidden = hidden_product_ids(db, user)  # products assigned to other executives
    if hidden:
        query = query.filter(Product.id.notin_(hidden))
    if category_id:
        query = query.filter(Product.category_id == category_id)
    if not include_inactive:
        query = query.filter(Product.is_active == 1, Category.is_active == 1)
    if q:
        query = query.filter(Product.name.ilike(f"%{q.strip()}%"))
    rows = query.order_by(Category.name, Product.name).all()
    counts = _batch_counts(db, [p.id for p, _ in rows])
    changes = latest_changes(db, [p.id for p, _ in rows])
    current = live_rounds(db, [p.id for p, _ in rows])
    from app.services.rounds import versions_by_product

    versions = versions_by_product(db, [p.id for p, _ in rows])
    out = [_product_out(db, p, c, counts=counts, recipe_changes=changes, rounds=current, versions=versions) for p, c in rows]
    if getattr(user, "role", None) == "executive":
        # A survey person surveys the live round's version, or an existing open
        # product's latest version (services/product_access.py), or the version of a
        # feedback an Admin asked them to take again.
        from app.services.product_access import retake_rounds

        retakes = retake_rounds(db, user.id)
        for item in out:
            versions = item.get("survey_versions") or []
            live = [v for v in versions if v.get("live")]
            if not live and not item.get("needs_round") and versions:
                live = [max(versions, key=lambda v: v.get("version") or 0)]
            again = retakes.get(item.get("id"))
            if not live and again is not None:
                live = [v for v in versions if v.get("version") == again.recipe_version] or \
                       [{"version": again.recipe_version, "rounds": [], "live": True}]
                item["retake"] = True
            item["survey_versions"] = live
    return {"products": out}


def _question_key(text, type_code, report_role, required) -> tuple:
    """What makes two survey questions the same: the question (spaces and letter case ignored), its
    answer type, how the client report uses it and whether it is required."""
    return (_squash(text), str(type_code or ""), str(report_role or ""), bool(required))


_SAME_QUESTION = "with the same answer type, report use and Required setting"


def _no_same_question(db: Session, product_id: int, final, exclude_id: Optional[int] = None) -> None:
    """Refuses a question that is already in the product's list (409)."""
    key = _question_key(final.text, final.type_code or final.question_type, final.report_role, final.required)
    for n, q in enumerate(_active_questions(db, product_id), start=1):
        if q.id == exclude_id:
            continue
        if _question_key(q.text, getattr(q, "type_code", None) or q.question_type, getattr(q, "report_role", None), q.required) == key:
            raise HTTPException(status_code=409, detail=f"This question is already question {n} (“{q.text}”) {_SAME_QUESTION}. "
                                                        "Change it, or keep only one of them.")


def question_dicts(questions) -> List[dict]:
    """
    Validate a list of questions (from a template, a product or a request) with the
    same rules as adding a question one by one, and return them as plain dicts.
    """
    out = []
    for i, q in enumerate(questions or [], start=1):
        # A saved question dict keeps its Master type in type_code (question_type is the type it behaves like)
        data = ({**q, "question_type": q.get("type_code") or q.get("question_type")} if isinstance(q, dict) else {
            "text": q.text, "question_type": getattr(q, "type_code", None) or q.question_type, "options": q.options,
            "required": bool(q.required), "report_role": getattr(q, "report_role", None),
            "type_label": getattr(q, "type_label", None), "allow_other": bool(getattr(q, "allow_other", 0)),
        })
        try:
            checked = QuestionIn(**{k: data.get(k) for k in ("text", "question_type", "options", "required", "report_role",
                                                             "type_label", "allow_other") if data.get(k) is not None})
        except ValueError as e:
            raise HTTPException(status_code=422, detail=f"Question {i}: {e}")
        d = checked.model_dump()
        key = _question_key(d.get("text"), d.get("type_code") or d.get("question_type"), d.get("report_role"), d.get("required"))
        for j, prev in enumerate(out, start=1):
            if _question_key(prev.get("text"), prev.get("type_code") or prev.get("question_type"), prev.get("report_role"),
                             prev.get("required")) == key:
                raise HTTPException(status_code=422, detail=f"Question {i} is the same as question {j} (“{prev.get('text')}”) "
                                                            f"{_SAME_QUESTION}: keep only one of them.")
        out.append(d)
    if len(out) > MAX_QUESTIONS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_QUESTIONS} questions are allowed; this has {len(out)}.")
    return out


def _starting_questions(db: Session, body: ProductIn) -> List[dict]:
    if body.question_template_id:
        from app.database.models import QuestionTemplate

        template = db.get(QuestionTemplate, body.question_template_id)
        if not template or not template.is_active:
            raise HTTPException(status_code=404, detail="That question template no longer exists.")
        return question_dicts(template.questions)
    if body.copy_questions_from_product_id:
        source = _get_or_404(db, Product, body.copy_questions_from_product_id, "Product to copy questions from")
        return question_dicts(_active_questions(db, source.id))
    return []


@router.post("/products", status_code=201)
def create_product(body: ProductIn, request: Request, db: Session = Depends(get_db)):
    category = _get_or_404(db, Category, body.category_id, "Category")
    if not category.is_active:
        raise HTTPException(status_code=400, detail="This category is deactivated. Restore it first.")
    if body.question_template_id or body.copy_questions_from_product_id:
        # Survey questions are managed by the organization (its portal), not on the
        # admin dashboard: a new product starts without questions.
        raise HTTPException(status_code=403, detail="Survey questions are added by the Super Admin in their portal. "
                            "Create the product without starting questions.")
    _product_name_free(db, category, body.name, body.sku)
    starting = _starting_questions(db, body)  # validated before anything is written

    # One transaction: the product and its starting questions are saved together, or not at all.
    product = Product(**body.model_dump(exclude=STARTING_QUESTION_FIELDS))
    # The recipe plan (targets, team size, dates, cities ...): given, else the project's default
    from app.services.action_plans import PlanError, clean_plan

    try:
        product.recipe_plan = clean_plan(body.recipe_plan) if body.recipe_plan else (category.default_plan or None)
    except PlanError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.add(product)
    conflict = f'"{body.name}" already exists in {category.name}, or the SKU is already used.'
    try:
        db.flush()  # assigns product.id; duplicates are detected here
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=conflict)
    for position, q in enumerate(starting, start=1):
        db.add(SurveyQuestion(product_id=product.id, position=position, **q))
    _commit(db, conflict)
    db.refresh(product)
    audit.note(request, target_id=product.id, summary=f"Added product #{product.id} ({product.name}) in {category.name}")
    _tell_admins(db, request, "product", "added", product.name, product_id=product.id, category_id=category.id,
                 changes=[f"Category: {category.name}"] + ([f"SKU: {product.sku}"] if product.sku else []))
    return _product_out(db, product, category, with_questions=True)


def _check_assigned(db: Session, user, product_id: int):
    if product_id in hidden_product_ids(db, user):
        from app.services.product_access import refusal_reason

        raise HTTPException(status_code=403, detail=refusal_reason(db, product_id))


@router.get("/products/{product_id}")
def get_product(product_id: int, user=Depends(optional_user), db: Session = Depends(get_db)):
    _check_assigned(db, user, product_id)
    product = _get_or_404(db, Product, product_id, "Product")
    return _product_out(db, product, with_questions=True)


@router.put("/products/{product_id}")
def update_product(product_id: int, body: ProductUpdate, request: Request, db: Session = Depends(get_db)):
    product = _get_or_404(db, Product, product_id, "Product")
    data = body.model_dump(exclude_unset=True)
    labels = {"name": "Name", "sku": "SKU", "description": "Description", "launch_date": "Launch date",
              "min_responses": "Surveys needed per report"}
    before = {f: getattr(product, f) for f in labels}
    before_category = db.get(Category, product.category_id)
    was_active = bool(product.is_active)
    # A product stays in the category it was created in (its codes, recipes, projects and reports
    # belong there); sending its own category again is fine.
    if data.get("category_id") and data["category_id"] != product.category_id:
        raise HTTPException(status_code=409, detail="A product's category can't be changed. To have it in another category, "
                                                    "add it there as a new product.")
    # While a survey is collecting responses the product's name, code and description are locked
    # (like its recipe and questions): consumers are answering about this exact product.
    if any(f in data and (data[f] or None) != (getattr(product, f) or None) for f in ("name", "sku", "description")):
        from app.database.models import SurveyRound

        if db.query(SurveyRound).filter(SurveyRound.product_id == product.id, SurveyRound.status == "live").first():
            raise HTTPException(status_code=409, detail="A survey is collecting responses for this product, so its name, "
                                                        "code and description are locked. They unlock when the survey ends.")
    if data.get("name") or data.get("sku") or data.get("category_id"):
        target = db.get(Category, data.get("category_id") or product.category_id)
        _product_name_free(db, target, data.get("name") or product.name, data.get("sku"), product.id)
    for field in ("category_id", "name", "sku", "description", "launch_date", "min_responses"):
        if field in data and (data[field] is not None or field in ("sku", "description", "launch_date")):
            setattr(product, field, data[field])
    if data.get("is_active") is not None:
        if not data["is_active"] and product.is_active:
            _no_live_survey(db, product)
        product.is_active = 1 if data["is_active"] else 0
    # Its project (one per product) follows the product into its new category
    from app.database.models import Project

    db.query(Project).filter(Project.product_id == product.id, Project.category_id != product.category_id).update(
        {Project.category_id: product.category_id}, synchronize_session=False)
    _commit(db, "Another product in this category has that name, or the SKU is already used.")
    db.refresh(product)
    changes = [_diff(label, before[f], getattr(product, f)) for f, label in labels.items()]
    if before_category and before_category.id != product.category_id:
        new_category = db.get(Category, product.category_id)
        changes.append(_diff("Category", before_category.name, new_category.name if new_category else None))
    changes = [c for c in changes if c]
    action = "updated"
    if was_active != bool(product.is_active):
        if changes:
            changes.append("Active: " + ("no → yes" if product.is_active else "yes → no"))
        else:
            action = "reactivated" if product.is_active else "deactivated"
    if changes or action != "updated":
        _tell_admins(db, request, "product", action, product.name, product_id=product.id,
                     category_id=product.category_id, changes=changes)
    return _product_out(db, product, with_questions=True)


@router.delete("/products/{product_id}")
def deactivate_product(product_id: int, request: Request, db: Session = Depends(get_db)):
    product = _get_or_404(db, Product, product_id, "Product")
    _no_live_survey(db, product)
    product.is_active = 0
    db.commit()
    _tell_admins(db, request, "product", "deactivated", product.name, product_id=product.id, category_id=product.category_id)
    return {"id": product_id, "is_active": False, "message": "Product deactivated. Collected feedback is kept."}


def _no_live_survey(db: Session, product: Product) -> None:
    """A product can't be deactivated while one of its surveys is collecting responses."""
    from app.database.models import SurveyRound

    live = db.query(SurveyRound).filter(SurveyRound.product_id == product.id, SurveyRound.status == "live").first()
    if live:
        raise HTTPException(status_code=409, detail=f"Survey {live.number} of {product.name} is collecting responses, so the "
                                                    "product can't be deactivated. End the survey first.")


def _all_surveys(db: Session, product_id: int) -> int:
    """Every survey of a product, in any status (drafts and unanalyzed ones too)."""
    return db.query(func.count(SurveyResponse.id)).filter(SurveyResponse.product_id == product_id).scalar() or 0


@router.delete("/products/{product_id}/permanent")
def delete_product_permanently(product_id: int, request: Request, db: Session = Depends(get_db)):
    """
    Permanently delete a product created by mistake, in one transaction, with everything
    that belongs only to it: survey questions, executive assignments, (empty) reports,
    survey rounds, recipe versions, its own recipe standards, recipe attachments, and
    action plans with their members. Nothing of it is left pointing to a deleted product.

    Safety rules:
      - it must be deactivated first (two deliberate steps);
      - it must have NO surveys: collected answers, recordings and reports are never
        destroyed. A product with surveys stays deactivated instead.
    Standards that apply to a whole category or to all products are kept (they are not
    this product's own).
    """
    from app.database.models import (
        ActionPlan,
        ActionPlanMember,
        ConsolidatedReport,
        Project,
        ProductAssignment,
        ProductCheck,
        RecipeAttachment,
        RecipeStandard,
        RecipeVersion,
        SurveyRound,
    )

    product = _get_or_404(db, Product, product_id, "Product")
    if product.is_active:
        raise HTTPException(status_code=400, detail="Deactivate the product first, then delete it permanently.")
    surveys = _all_surveys(db, product.id)
    if surveys:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{product.name} has {surveys} {'survey' if surveys == 1 else 'surveys'}, so it can't be deleted: "
                "that would remove customers' feedback. It stays deactivated (hidden from new surveys) instead."
            ),
        )
    name = product.name
    # Admins are told about the delete if they could see the product (it had started a round);
    # checked now, because its rounds are deleted below.
    from app.services.product_access import started_product_ids

    was_started = product.id in started_product_ids(db)
    # Attachment files are removed from disk only after the database delete succeeds.
    attachment_files = [a.stored_path for a in db.query(RecipeAttachment).filter(RecipeAttachment.product_id == product.id)]

    def _gone(model, *conditions) -> int:
        return db.query(model).filter(*conditions).delete(synchronize_session=False)

    try:
        plan_ids = [pid for (pid,) in db.query(ActionPlan.id).filter(ActionPlan.product_id == product.id)]
        removed = {
            "questions": _gone(SurveyQuestion, SurveyQuestion.product_id == product.id),
            "action_plan_members": _gone(ActionPlanMember, ActionPlanMember.action_plan_id.in_(plan_ids)) if plan_ids else 0,
            "action_plans": _gone(ActionPlan, ActionPlan.product_id == product.id),
            "assignments": _gone(ProductAssignment, ProductAssignment.product_id == product.id),
            "reports": _gone(ConsolidatedReport, ConsolidatedReport.product_id == product.id),
            "rounds": _gone(SurveyRound, SurveyRound.product_id == product.id),
            "recipe_versions": _gone(RecipeVersion, RecipeVersion.product_id == product.id),
            "recipe_standards": _gone(RecipeStandard, RecipeStandard.product_id == product.id),
            "recipe_attachments": _gone(RecipeAttachment, RecipeAttachment.product_id == product.id),
            "projects": _gone(Project, Project.product_id == product.id),
            # Product verification of this product's (already deleted) surveys
            "product_checks": _gone(ProductCheck, ProductCheck.selected_product_id == product.id),
        }
        # Checks of other surveys that named this product: they no longer point to it.
        db.query(ProductCheck).filter(ProductCheck.detected_product_id == product.id).update(
            {ProductCheck.detected_product_id: None}, synchronize_session=False)
        db.query(ProductCheck).filter(ProductCheck.corrected_product_id == product.id).update(
            {ProductCheck.corrected_product_id: None}, synchronize_session=False)
        db.delete(product)  # the recipe itself is stored on the product row
        db.commit()
    except IntegrityError as e:
        db.rollback()
        # Something outside the app still points to this product (e.g. a foreign key made in MySQL Workbench)
        import logging

        logging.getLogger(__name__).warning("Product %s not deleted, still referenced: %s", product_id, e.orig)
        raise HTTPException(status_code=409, detail=f"{name} is still referenced by other records, so it was not deleted.")
    for key in attachment_files:  # best effort: the database rows are already gone
        try:
            from app.services.storage import get_storage

            path = get_storage().resolve(key)
            if path is not None and path.exists():
                path.unlink()
        except Exception:  # noqa: BLE001 (a leftover file never undoes the delete)
            pass
    _tell_admins(db, request, "product", "deleted", name, started=was_started, product_id=product_id)
    return {"id": product_id, "deleted": True, "questions_deleted": removed["questions"], "removed": removed,
            "message": f"{name} was permanently deleted."}


# ============================================================
# SURVEY QUESTIONS
# ============================================================

@router.get("/products/{product_id}/questions")
def list_questions(product_id: int, request: Request, user=Depends(optional_user), db: Session = Depends(get_db)):
    if is_client(request):
        check_product_access(db, request, product_id)  # the organization: its active products
    _check_assigned(db, user, product_id)
    _get_or_404(db, Product, product_id, "Product")
    return {"questions": [_question_out(q) for q in _active_questions(db, product_id)]}


def questions_lock(db: Session, product_id: int) -> None:
    """Survey questions can't be added, changed, reordered or removed while a survey of the product is
    collecting: every consumer of that survey answers the same questions (like the recipe and standards)."""
    from app.services.rounds import live_survey_lock

    locked = live_survey_lock(db, [product_id])
    if locked:
        raise HTTPException(status_code=409, detail={"code": "survey_ongoing", "message": locked.replace(
            "its recipe and recipe standards", "its recipe, recipe standards and survey questions")})


@router.post("/products/{product_id}/questions", status_code=201)
def add_question(product_id: int, body: QuestionIn, request: Request, db: Session = Depends(get_db)):
    # Only the organization reaches this (access.py ORG_CONTENT), for its active products.
    check_product_access(db, request, product_id)
    _get_or_404(db, Product, product_id, "Product")
    questions_lock(db, product_id)
    existing = _active_questions(db, product_id)
    if len(existing) >= MAX_QUESTIONS:
        raise HTTPException(status_code=400, detail=f"A product can have at most {MAX_QUESTIONS} questions.")
    _no_same_question(db, product_id, body)
    question = SurveyQuestion(
        product_id=product_id,
        position=len(existing) + 1,
        text=body.text,
        question_type=body.question_type,
        type_code=body.type_code,
        type_label=body.type_label,
        allow_other=1 if body.allow_other else 0,
        options=body.options,
        required=1 if body.required else 0,
        report_role=body.report_role,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    audit.note(request, target_id=product_id,
               summary=f"Added survey question #{question.id} to product #{product_id}: {question.text[:80]}")
    return _question_out(question)


@router.put("/questions/{question_id}")
def update_question(question_id: int, body: QuestionUpdate, request: Request, db: Session = Depends(get_db)):
    question = _get_or_404(db, SurveyQuestion, question_id, "Question")
    check_product_access(db, request, question.product_id)
    questions_lock(db, question.product_id)
    data = body.model_dump(exclude_unset=True)

    if data.get("is_active") is True and not question.is_active:
        if len(_active_questions(db, question.product_id)) >= MAX_QUESTIONS:
            raise HTTPException(status_code=400, detail=f"A product can have at most {MAX_QUESTIONS} questions.")

    # Validate type + options together, using the final values.
    try:
        final = QuestionIn(
            text=data.get("text") or question.text,
            question_type=data.get("question_type") or getattr(question, "type_code", None) or question.question_type,
            options=data["options"] if "options" in data else question.options,
            required=data["required"] if data.get("required") is not None else bool(question.required),
            report_role=data["report_role"] if "report_role" in data else getattr(question, "report_role", None),
            type_label=data["type_label"] if "type_label" in data else getattr(question, "type_label", None),
            allow_other=data["allow_other"] if data.get("allow_other") is not None else bool(getattr(question, "allow_other", 0)),
        )
    except ValidationError as e:
        message = e.errors()[0].get("msg", "Invalid question.").replace("Value error, ", "")
        raise HTTPException(status_code=422, detail=message)
    if question.is_active or data.get("is_active"):
        _no_same_question(db, question.product_id, final, exclude_id=question.id)
    question.text = final.text
    question.question_type = final.question_type
    question.type_code = final.type_code
    question.type_label = final.type_label
    question.allow_other = 1 if final.allow_other else 0
    question.options = final.options
    question.required = 1 if final.required else 0
    question.report_role = final.report_role
    if data.get("is_active") is not None:
        question.is_active = 1 if data["is_active"] else 0
    db.flush()
    _renumber(db, question.product_id)
    db.commit()
    db.refresh(question)
    audit.note(request, target_id=question.product_id,
               summary=f"Changed survey question #{question.id} of product #{question.product_id}")
    return _question_out(question)


@router.delete("/questions/{question_id}")
def deactivate_question(question_id: int, request: Request, db: Session = Depends(get_db)):
    question = _get_or_404(db, SurveyQuestion, question_id, "Question")
    check_product_access(db, request, question.product_id)
    questions_lock(db, question.product_id)
    question.is_active = 0
    db.flush()
    _renumber(db, question.product_id)
    db.commit()
    audit.note(request, target_id=question.product_id,
               summary=f"Removed survey question #{question_id} from product #{question.product_id}")
    return {"id": question_id, "is_active": False, "message": "Question removed. Answers already collected are kept."}


@router.put("/products/{product_id}/questions/order")
def reorder_questions(product_id: int, body: QuestionOrder, request: Request, db: Session = Depends(get_db)):
    check_product_access(db, request, product_id)
    _get_or_404(db, Product, product_id, "Product")
    questions_lock(db, product_id)
    questions = {q.id: q for q in _active_questions(db, product_id)}
    if sorted(body.question_ids) != sorted(questions):
        raise HTTPException(status_code=400, detail="Send every active question of this product exactly once.")
    for position, qid in enumerate(body.question_ids, start=1):
        questions[qid].position = position
    db.commit()
    return {"questions": [_question_out(q) for q in _active_questions(db, product_id)]}