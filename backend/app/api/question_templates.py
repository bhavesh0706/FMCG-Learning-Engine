"""
Question templates: reusable starting survey questions for new products.

Stored in MySQL (question_templates) and managed from the Catalog, so adding a
product never requires editing Python files. Creating a product can copy a
template's questions (POST /products with question_template_id); the product
then owns its own questions, so later template edits don't change it.

GET    /question-templates                  active templates (?category_id= puts that category's first,
                                            then the general ones, then other categories' templates)
GET    /question-templates/products         earlier products' question sets (?category_id= same category first);
                                            each with its recipe versions' sets when they asked different questions
GET    /question-templates/categories       one question set per category (its template, else its latest product's)
POST   /question-templates/apply            {product_id, template_id | from_product_id (+ from_version)}
GET    /question-templates/{id}
POST   /question-templates                  {name, description?, category_id?, questions[] | from_product_id}
PUT    /question-templates/{id}             {name?, description?, category_id?, questions?}
DELETE /question-templates/{id}             deactivate (kept for history, hidden from lists)

All of these are admin-only (see access.py), like other catalog writes.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from app.services.text_limits import Description
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.catalog import QuestionIn, _active_questions, _clean, question_dicts
from app.database.database import get_db
from app.database.models import Category, Product, QuestionTemplate
from app.services import audit

router = APIRouter(prefix="/question-templates", tags=["Question templates"])


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: Description = None
    category_id: Optional[int] = None
    questions: Optional[List[QuestionIn]] = None
    from_product_id: Optional[int] = None  # use this product's current questions

    _clean_text = field_validator("name", "description", mode="before")(_clean)

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.questions) == bool(self.from_product_id):
            raise ValueError("Give either the questions or a product to take them from.")
        return self


class TemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    description: Description = None
    category_id: Optional[int] = None
    questions: Optional[List[QuestionIn]] = None

    _clean_text = field_validator("name", "description", mode="before")(_clean)


def _out(t: QuestionTemplate, category_names: dict) -> dict:
    questions = t.questions or []
    return {
        "id": t.id,
        "name": t.name,
        "description": t.description,
        "category_id": t.category_id,
        "category_name": category_names.get(t.category_id),
        "question_count": len(questions),
        "questions": questions,
        "is_active": bool(t.is_active),
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


def _names(db: Session) -> dict:
    return dict(db.query(Category.id, Category.name).all())


def _check_name_free(db: Session, name: str, exclude_id: Optional[int] = None):
    q = db.query(QuestionTemplate).filter(func.lower(QuestionTemplate.name) == name.lower())
    if exclude_id:
        q = q.filter(QuestionTemplate.id != exclude_id)
    existing = q.first()
    if existing:
        hint = "" if existing.is_active else " (a removed template still uses it; choose another name)"
        raise HTTPException(status_code=409, detail=f'A question template named "{name}" already exists{hint}.')


def _check_category(db: Session, category_id: Optional[int]):
    if category_id is not None and not db.get(Category, category_id):
        raise HTTPException(status_code=404, detail="Category not found.")


def _commit(db: Session, conflict: str):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=conflict)


@router.get("")
def list_templates(category_id: Optional[int] = None, db: Session = Depends(get_db)):
    names = _names(db)
    rows = db.query(QuestionTemplate).filter(QuestionTemplate.is_active == 1).order_by(QuestionTemplate.name).all()
    items = [_out(t, names) for t in rows]
    if category_id is not None:
        # This category's templates first (the frontend suggests them), then the general ones
        # (for every category), then other categories' templates.
        for t in items:
            t["relevance"] = "category" if t["category_id"] == category_id else "general" if t["category_id"] is None else "other"
        rank = {"category": 0, "general": 1, "other": 2}
        items.sort(key=lambda t: (rank[t["relevance"]], (t["category_name"] or "").lower(), t["name"].lower()))
    return {"templates": items}


PLACEHOLDER = "{product}"


def _to_placeholder(text: str, product_name: str) -> str:
    import re
    name = (product_name or "").strip()
    return re.sub(re.escape(name), PLACEHOLDER, text, flags=re.I) if len(name) >= 2 else text


def _for_product(questions: list, product_name: str, source_name: Optional[str] = None) -> list:
    """Independent copies for a product: {product} (and the source product's name) become its name."""
    out = []
    for q in questions:
        text = q["text"].replace(PLACEHOLDER, product_name)
        if source_name and len(source_name.strip()) >= 2:
            import re
            text = re.sub(re.escape(source_name.strip()), product_name, text, flags=re.I)
        out.append({**q, "text": text})
    return out


def _signature(questions: list) -> tuple:
    return tuple((str(q.get("text", "")).strip().lower(), q.get("question_type")) for q in questions)


def _recipe_version_sets(db: Session, product: Product) -> list:
    """The product's question sets by recipe version, newest first: the current questions (for the
    current recipe version), then each earlier version whose surveys asked DIFFERENT questions
    (rebuilt from the answers, which keep each question as asked). A version that asked the same
    questions as the current ones is left out."""
    from app.database.models import RecipeVersion, SurveyAnswer, SurveyQuestion, SurveyResponse, SurveyRound

    current_version = (db.query(func.max(RecipeVersion.version)).filter(RecipeVersion.product_id == product.id).scalar()
                       or (product.recipe or {}).get("version"))
    current = question_dicts(_active_questions(db, product.id))
    sets = [{"version": current_version, "current": True, "questions": current}]
    seen = {_signature(current)}
    rows = {q.id: q for q in db.query(SurveyQuestion).filter(SurveyQuestion.product_id == product.id)}
    rounds = (db.query(SurveyRound).filter(SurveyRound.product_id == product.id, SurveyRound.recipe_version.isnot(None))
              .order_by(SurveyRound.recipe_version.desc(), SurveyRound.number.desc()).all())
    done_versions = set()
    for r in rounds:
        if r.recipe_version in done_versions or r.recipe_version == current_version:
            continue
        asked = {}
        for qid, text_, kind in (db.query(SurveyAnswer.question_id, SurveyAnswer.question_text, SurveyAnswer.question_type)
                                 .join(SurveyResponse, SurveyResponse.id == SurveyAnswer.response_id)
                                 .filter(SurveyResponse.round_id == r.id).order_by(SurveyAnswer.id).all()):
            asked.setdefault(qid, (text_, kind))
        if not asked:
            continue  # nothing answered in this survey: try an earlier survey of the version
        raw = []
        for qid, (text_, kind) in sorted(asked.items(), key=lambda kv: (getattr(rows.get(kv[0]), "position", 999), kv[0])):
            row = rows.get(qid)
            raw.append({"text": text_, "question_type": (row.type_code or row.question_type) if row is not None else kind,
                        "options": (row.options if row is not None else None) or None,
                        "required": bool(row.required) if row is not None else True,
                        "report_role": row.report_role if row is not None else None,
                        "type_label": row.type_label if row is not None else None,
                        "allow_other": bool(row.allow_other) if row is not None else False})
        try:
            questions = question_dicts(raw)
        except HTTPException:
            continue  # an older question that no longer validates: the version isn't offered
        done_versions.add(r.recipe_version)
        if _signature(questions) in seen:
            continue
        seen.add(_signature(questions))
        sets.append({"version": r.recipe_version, "current": False, "survey": r.number, "questions": questions})
    return sets


@router.get("/products")
def question_sources(exclude_product_id: Optional[int] = None, category_id: Optional[int] = None,
                     db: Session = Depends(get_db)):
    """Earlier products with survey questions: each can be used as a starting set (copied, never linked)."""
    from app.database.models import SurveyQuestion
    names = _names(db)
    counts = dict(db.query(SurveyQuestion.product_id, func.count(SurveyQuestion.id))
                  .filter(SurveyQuestion.is_active == 1).group_by(SurveyQuestion.product_id).all())
    rows = (db.query(Product).filter(Product.id.in_(list(counts) or [0]), Product.is_active == 1)
            .order_by(Product.name).all())
    out = []
    for p in rows:
        if p.id == exclude_product_id:
            continue
        try:  # a product whose older questions no longer validate is skipped, not the whole list
            questions = question_dicts(_active_questions(db, p.id))
        except HTTPException:
            continue
        try:
            versions = _recipe_version_sets(db, p)
        except Exception:  # noqa: BLE001 - older data must never hide the product
            versions = []
        out.append({"id": p.id, "name": p.name, "category_id": p.category_id, "category_name": names.get(p.category_id),
                    "question_count": len(questions), "questions": questions,
                    # more than one entry = its recipe versions asked different questions (a choice is offered)
                    "versions": versions if len(versions) > 1 else []})
    if category_id is not None:  # products of the same category first
        out.sort(key=lambda p: (p["category_id"] != category_id, p["name"].lower()))
    return {"products": out}


@router.get("/categories")
def category_sets(product_id: Optional[int] = None, db: Session = Depends(get_db)):
    """One starting question set per category: the category's own template (latest), else the
    questions of its latest product that has some. The product being set up is never its own source;
    its category comes first."""
    from app.database.models import SurveyQuestion
    target = db.get(Product, product_id) if product_id else None
    cats = db.query(Category).filter(Category.is_active == 1).all()
    templates = (db.query(QuestionTemplate).filter(QuestionTemplate.is_active == 1, QuestionTemplate.category_id.isnot(None))
                 .order_by(QuestionTemplate.mod_at.desc(), QuestionTemplate.id.desc()).all())
    with_questions = {pid for (pid,) in db.query(SurveyQuestion.product_id).filter(SurveyQuestion.is_active == 1).distinct()}
    out = []
    for c in cats:
        products = (db.query(Product).filter(Product.category_id == c.id, Product.is_active == 1)
                    .order_by(Product.id.desc()).all())
        tpl = next((t for t in templates if t.category_id == c.id), None)
        source = None
        if tpl is not None:
            try:
                source = {"kind": "template", "id": tpl.id, "name": tpl.name, "questions": question_dicts(tpl.questions)}
            except HTTPException:
                source = None
        if source is None:
            for p in products:
                if p.id == product_id or p.id not in with_questions:
                    continue
                try:
                    qs = question_dicts(_active_questions(db, p.id))
                except HTTPException:
                    continue
                if qs:  # the product's name becomes {product}, so the preview reads the new product's name
                    source = {"kind": "product", "id": p.id, "name": p.name,
                              "questions": [{**q, "text": _to_placeholder(q["text"], p.name)} for q in qs]}
                    break
        if source is None:
            continue
        out.append({"id": c.id, "name": c.name, "product_count": len(products), "source_kind": source["kind"],
                    "source_id": source["id"], "source_name": source["name"],
                    "question_count": len(source["questions"]), "questions": source["questions"]})
    mine = target.category_id if target is not None else None
    out.sort(key=lambda c: (c["id"] != mine, c["name"].lower()))
    return {"categories": out}


class ApplyIn(BaseModel):
    product_id: int
    template_id: Optional[int] = None
    from_product_id: Optional[int] = None
    from_version: Optional[int] = None  # with from_product_id: the questions that recipe version's surveys asked
    replace: bool = True  # replace the product's current questions (answers already collected are kept)

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.template_id) == bool(self.from_product_id):
            raise ValueError("Choose a question template or a product to take the questions from.")
        return self


@router.post("/apply")
def apply_template(body: ApplyIn, request: Request, db: Session = Depends(get_db)):
    """Copies a template's (or another product's) questions into a product as its own, independent
    questions: the template and earlier surveys never change. Replacing deactivates the current
    questions (answers already collected are kept); adding keeps them. A product has 5 to 10."""
    from app.api.ownership import check_product_access
    from app.api.surveys import MAX_QUESTIONS
    from app.database.models import SurveyQuestion
    from app.services.rounds import live_survey_lock
    check_product_access(db, request, body.product_id)
    from app.api.catalog import questions_lock

    questions_lock(db, body.product_id)  # no new questions while a survey of the product collects
    product = db.get(Product, body.product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    locked = live_survey_lock(db, [product.id])
    if locked:  # consumers are answering the current questions right now
        raise HTTPException(status_code=409, detail={"code": "survey_ongoing", "message": locked})
    source_name = None
    if body.template_id:
        t = db.get(QuestionTemplate, body.template_id)
        if not t or not t.is_active:
            raise HTTPException(status_code=404, detail="That question template no longer exists.")
        incoming = question_dicts(t.questions)
    else:
        src = db.get(Product, body.from_product_id)
        if not src:
            raise HTTPException(status_code=404, detail="Product not found.")
        incoming, source_name = question_dicts(_active_questions(db, src.id)), src.name
        if body.from_version is not None:
            chosen = next((s for s in _recipe_version_sets(db, src) if s["version"] == body.from_version), None)
            if chosen is None:
                raise HTTPException(status_code=404, detail=f"Recipe v{body.from_version} of {src.name} has no questions of its own.")
            incoming = chosen["questions"]
    incoming = _for_product(incoming, product.name, source_name)
    current = _active_questions(db, product.id)
    keep = [] if body.replace else current
    if len(keep) + len(incoming) > MAX_QUESTIONS:
        raise HTTPException(status_code=400, detail=f"That makes {len(keep) + len(incoming)} questions: a product can have at most "
                                                     f"{MAX_QUESTIONS}. Replace the current questions, or remove some first.")
    if body.replace:
        for q in current:
            q.is_active = 0
    for i, q in enumerate(incoming, start=len(keep) + 1):
        db.add(SurveyQuestion(product_id=product.id, position=i, text=q["text"], question_type=q["question_type"],
                              type_code=q.get("type_code"), type_label=q.get("type_label"), allow_other=1 if q.get("allow_other") else 0,
                              options=q.get("options"), required=1 if q.get("required", True) else 0,
                              report_role=q.get("report_role")))
    db.commit()
    audit.note(request, target_id=product.id, summary=(
        f"Survey questions of product #{product.id} {'replaced by' if body.replace else 'extended with'} "
        + (f"template #{body.template_id}" if body.template_id else f"the questions of product #{body.from_product_id}")))
    return {"product_id": product.id, "question_count": len(_active_questions(db, product.id)), "added": len(incoming)}


@router.get("/{template_id}")
def get_template(template_id: int, db: Session = Depends(get_db)):
    t = db.get(QuestionTemplate, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Question template not found.")
    return _out(t, _names(db))


@router.post("", status_code=201)
def create_template(body: TemplateIn, request: Request, db: Session = Depends(get_db)):
    _check_name_free(db, body.name)
    _check_category(db, body.category_id)
    if body.from_product_id:
        product = db.get(Product, body.from_product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found.")
        questions = question_dicts(_active_questions(db, product.id))
        if not questions:
            raise HTTPException(status_code=400, detail=f"{product.name} has no survey questions to save as a template.")
        # the product's name becomes {product}: applied to another product, it reads that product's name
        questions = [{**q, "text": _to_placeholder(q["text"], product.name)} for q in questions]
    else:
        questions = question_dicts([q.model_dump() for q in body.questions])
    t = QuestionTemplate(name=body.name, description=body.description, category_id=body.category_id, questions=questions)
    db.add(t)
    _commit(db, f'A question template named "{body.name}" already exists.')
    db.refresh(t)
    audit.note(request, target_id=t.id, summary=f"Added question template #{t.id} ({t.name})")
    return _out(t, _names(db))


@router.put("/{template_id}")
def update_template(template_id: int, body: TemplateUpdate, db: Session = Depends(get_db)):
    t = db.get(QuestionTemplate, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Question template not found.")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        _check_name_free(db, data["name"], exclude_id=t.id)
        t.name = data["name"]
    if "description" in data:
        t.description = data["description"]
    if "category_id" in data:
        _check_category(db, data["category_id"])
        t.category_id = data["category_id"]
    if data.get("questions") is not None:
        questions = question_dicts(data["questions"])
        if not questions:
            raise HTTPException(status_code=400, detail="A template needs at least one question.")
        t.questions = questions
    _commit(db, "A question template with that name already exists.")
    db.refresh(t)
    return _out(t, _names(db))


@router.delete("/{template_id}")
def remove_template(template_id: int, db: Session = Depends(get_db)):
    t = db.get(QuestionTemplate, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Question template not found.")
    t.is_active = 0  # products created from it keep their questions
    db.commit()
    return {"id": template_id, "is_active": False, "message": "Template removed. Products created from it keep their questions."}