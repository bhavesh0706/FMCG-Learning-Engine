"""
Recipe Master (requirements points 1-3).

GET    /recipes                                every product's current recipe: version, cost per kg,
                                               standards result, attachments (admins and the Super Admin)
GET    /recipe-standards                       the standard rules
POST   /recipe-standards                       add a rule            (Super Admin)
PUT    /recipe-standards/{id}                  change a rule         (Super Admin)
DELETE /recipe-standards/{id}                  remove a rule         (Super Admin)
GET    /products/{id}/recipe/attachments       supporting files of the recipe process
POST   /products/{id}/recipe/attachments       upload one file       (Super Admin)
GET    /recipe-attachments/{id}/file           download
DELETE /recipe-attachments/{id}                remove                (Super Admin)
"""

import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.api.ownership import account, check_product_access
from app.database.database import get_db
from app.database.models import Category, Product, RecipeAttachment, RecipeStandard, RecipeVersion
from app.services import audit
from app.services.recipe_tools import costing, recipe_presets, validate

router = APIRouter(tags=["Recipe Master"])

from app.services.storage import get_storage  # noqa: E402

ATTACH_DIR = get_storage().area_dir("recipe_files")  # FMCG_STORAGE_ROOT / FMCG_ATTACHMENTS_DIR
# Process attachments: PDF, Word and JPG files, up to 10 MB each.
ALLOWED = {".pdf", ".doc", ".docx", ".jpg", ".jpeg"}
MAX_BYTES = 10 * 1024 * 1024


def _role(request: Request) -> str:
    return account(request).get("role") or ""


def _admin_or_super(request: Request) -> dict:
    me = account(request)
    if me.get("role") not in ("admin", "client"):
        raise HTTPException(status_code=403, detail="Only admins and the Super Admin can open recipes.")
    return me


def _attachment_out(a: RecipeAttachment) -> dict:
    return {"id": a.id, "filename": a.filename, "content_type": a.content_type, "size_bytes": a.size_bytes,
            "recipe_version": a.recipe_version, "uploaded_by": a.uploaded_by,
            "created_at": a.created_at.isoformat() + "Z" if a.created_at else None}


def _latest_version(db: Session, product_id: int) -> Optional[int]:
    v = db.query(RecipeVersion.version).filter(RecipeVersion.product_id == product_id).order_by(RecipeVersion.version.desc()).first()
    return v[0] if v else None


def _latest_comparison(db: Session, product_id: int):
    from app.services.recipe_versions import latest_version_row
    latest = latest_version_row(db, product_id)
    return latest.cost_comparison if latest is not None else None


def _latest_locked(db: Session, product_id: int) -> bool:
    from app.services.recipe_versions import latest_version_row, version_locked
    latest = latest_version_row(db, product_id)
    return bool(latest is not None and version_locked(db, product_id, latest.version))


def _latest_code(db: Session, product_id: int):
    """The recipe code (RCP-####) of the product's latest saved version, or None."""
    row = (db.query(RecipeVersion.recipe_code).filter(RecipeVersion.product_id == product_id)
           .order_by(RecipeVersion.version.desc()).first())
    return row[0] if row else None


def recipe_extras(db: Session, product: Product) -> dict:
    """Costing, standards, attachments and earlier steps (read-only) for one product."""
    recipe = product.recipe or None
    rules = db.query(RecipeStandard).filter(RecipeStandard.is_active == 1).all()
    legacy = None
    if recipe and recipe.get("steps"):
        legacy = {"version": _latest_version(db, product.id), "steps": recipe["steps"]}
    else:
        for v in db.query(RecipeVersion).filter(RecipeVersion.product_id == product.id).order_by(RecipeVersion.version.desc()).limit(50):
            if v.recipe and v.recipe.get("steps"):
                legacy = {"version": v.version, "steps": v.recipe["steps"]}
                break
    files = db.query(RecipeAttachment).filter(RecipeAttachment.product_id == product.id).order_by(RecipeAttachment.created_at.desc()).all()
    return {
        "costing": costing(recipe),
        "standards": validate(recipe, rules, product.category_id, product.id) if recipe else {"passed": None, "failed_count": 0, "checked": 0, "results": []},
        "attachments": [_attachment_out(a) for a in files],
        # Usage % and Cost per KG the standards set per ingredient (fills a recipe row in)
        "presets": recipe_presets(rules, product.category_id, product.id),
        "legacy_steps": legacy,  # steps of an earlier version, shown read-only
        "latest_version": _latest_version(db, product.id),  # (not "version": a save returns its own)
        "approved_ingredients": product.approved_ingredients or [],  # the recipe's ingredient choices
        "recipe_code": _latest_code(db, product.id),  # RCP-#### of the latest version
        # Locked once a consumer response used the latest version: then only "Add new recipe version"
        "version_locked": _latest_locked(db, product.id),
        # the latest version's stored cost comparison with the version it came from (history)
        "latest_cost_comparison": _latest_comparison(db, product.id),
        "commercials": {"selling_price_per_kg": product.selling_price_per_kg, "target_cost_per_kg": product.target_cost_per_kg,
                        "min_margin_pct": product.min_margin_pct},
        # Active standards that apply to this product (its own, its category's, all products'):
        # the recipe must meet every one to be saved. Known before the first recipe too.
        "standards_count": sum(1 for r in rules if r.applies_to_all or r.product_id == product.id
                               or (r.category_id is not None and r.category_id == product.category_id)),
    }


@router.get("/recipes")
def recipe_master(request: Request, db: Session = Depends(get_db)):
    me = _admin_or_super(request)
    q = db.query(Product).filter(Product.is_active == 1)
    if me.get("role") == "admin":
        from app.database.models import User
        from app.services.product_access import visible_product_ids

        visible = visible_product_ids(db, db.get(User, me.get("id")))
        if visible is not None:
            q = q.filter(Product.id.in_(visible or {-1}))
    cats = {c.id: c.name for c in db.query(Category).all()}
    rules = db.query(RecipeStandard).filter(RecipeStandard.is_active == 1).all()
    counts = {}
    for (pid,) in db.query(RecipeAttachment.product_id).all():
        counts[pid] = counts.get(pid, 0) + 1
    out = []
    for p in q.order_by(Product.name).all():
        recipe = p.recipe or None
        c = costing(recipe)
        v = validate(recipe, rules, p.category_id, p.id) if recipe else None
        out.append({
            "product_id": p.id, "product_name": p.name, "sku": p.sku, "category_name": cats.get(p.category_id),
            "has_recipe": bool(recipe), "version": _latest_version(db, p.id),
            "ingredients": len((recipe or {}).get("ingredients") or []),
            "cost_per_kg": c["cost_per_kg"], "costing_complete": c["complete"], "missing_costs": len(c["missing_costs"]),
            "standards": {"passed": v["passed"], "failed_count": v["failed_count"], "checked": v["checked"]} if v else None,
            "attachments": counts.get(p.id, 0),
            "updated_at": (recipe or {}).get("updated_at"),
        })
    return {"recipes": out, "standards": len(rules)}


# ---------- standards ----------

class StandardIn(BaseModel):
    name: str = Field(min_length=3, max_length=160)
    # "custom": a rule written in words (its name), checked by people, never automatically
    # A built-in rule type, or one added in Master > Recipe standard type (resolved below to the
    # built-in rule it is checked like; the chosen code is kept in type_code).
    kind: str = Field(min_length=1, max_length=80)
    type_code: Optional[str] = None
    ingredient: Optional[str] = Field(default=None, max_length=120)
    min_value: Optional[float] = Field(default=None, ge=0)
    max_value: Optional[float] = Field(default=None, ge=0)
    # UOM of the limits (quantity rules, cost rules): a Measurement unit code, e.g. "g", "MT", "mL"
    unit: Optional[str] = Field(default=None, max_length=16)
    # Scope, exactly one: a product, a category, or every product (explicit)
    product_id: Optional[int] = None
    category_id: Optional[int] = None
    applies_to_all: bool = False
    is_active: bool = True

    @model_validator(mode="before")
    @classmethod
    def resolve_kind(cls, data):
        if isinstance(data, dict) and data.get("kind"):
            from app.services.lov import resolve_added_type

            base, code = resolve_added_type("RECIPE_STANDARD_TYPE", data["kind"])
            data = {**data, "kind": base, "type_code": code}
        return data


def _names(db: Session) -> tuple:
    return ({c.id: c.name for c in db.query(Category).all()}, {p.id: p.name for p in db.query(Product).all()})


def _standard_out(r: RecipeStandard, cats: dict, products: Optional[dict] = None) -> dict:
    scope = "product" if r.product_id else "category" if r.category_id else "all" if r.applies_to_all else "none"
    label = {"product": f"Only {(products or {}).get(r.product_id, 'this product')}",
             "category": f"Only {cats.get(r.category_id, 'this category')}", "all": "All products", "none": "Applies to nothing"}[scope]
    return {"id": r.id, "name": r.name, "kind": r.kind, "ingredient": r.ingredient, "min_value": r.min_value,
            "max_value": r.max_value, "unit": r.unit or "kg", "type_code": getattr(r, "type_code", None), "product_id": r.product_id, "product_name": (products or {}).get(r.product_id),
            "category_id": r.category_id, "category_name": cats.get(r.category_id), "applies_to_all": bool(r.applies_to_all),
            "scope": scope, "scope_label": label, "is_active": bool(r.is_active), "created_by": r.created_by_name}


def _check_standard(body: StandardIn, db: Session) -> None:
    scopes = sum([bool(body.product_id), bool(body.category_id), bool(body.applies_to_all)])
    if scopes != 1:
        raise HTTPException(status_code=400, detail="Choose what the rule applies to: one product, one category, or all products.")
    if body.product_id and db.get(Product, body.product_id) is None:
        raise HTTPException(status_code=400, detail="That product doesn't exist.")
    if body.category_id and db.get(Category, body.category_id) is None:
        raise HTTPException(status_code=400, detail="That category doesn't exist.")
    if body.kind == "custom" and (not (body.ingredient or "").strip() or (body.min_value is None and body.max_value is None)):
        raise HTTPException(status_code=400, detail="A custom rule needs the ingredient and a minimum and/or maximum quantity in kg.")
    if body.kind in ("required_ingredient", "ingredient_share", "ingredient_cost_per_kg") and not (body.ingredient or "").strip():
        raise HTTPException(status_code=400, detail="Name the ingredient this rule checks.")
    if body.kind == "ingredient_cost_per_kg" and body.max_value is None:
        raise HTTPException(status_code=400, detail="Give the maximum Cost per KG for this ingredient.")
    if body.kind == "ingredient_share":
        # Usage % is one exact share of the batch (R&D), never a range: saved as min = max.
        if body.min_value is None and body.max_value is None:
            raise HTTPException(status_code=400, detail="Give the ingredient's Usage % of the batch.")
        if body.min_value is not None and body.max_value is not None and body.min_value != body.max_value:
            raise HTTPException(status_code=400, detail="Usage % is one exact share of the batch, not a range: give one number.")
        pct = body.max_value if body.max_value is not None else body.min_value
        if not (0 < pct <= 100):
            raise HTTPException(status_code=400, detail="Usage % must be more than 0 and at most 100.")
        body.min_value = body.max_value = pct
    if body.kind == "max_cost_per_kg" and body.max_value is None:
        raise HTTPException(status_code=400, detail="Give the maximum cost per kg.")
    if body.unit and body.unit.strip():
        from app.services.recipe_tools import TO_KG

        if body.unit.strip().lower() not in TO_KG:
            raise HTTPException(status_code=400, detail=f"“{body.unit}” isn't a known unit: choose one from Measurement unit.")
    if body.kind == "custom" and body.min_value is not None and body.max_value is not None and body.min_value > body.max_value:
        raise HTTPException(status_code=400, detail="The minimum is above the maximum.")


_KIND_TEXT = {
    "required_ingredient": "must contain", "ingredient_share": "usage %", "ingredient_cost_per_kg": "cost limit",
    "custom": "quantity", "max_cost_per_kg": "recipe cost limit", "costs_complete": "every ingredient costed",
}
_INGREDIENT_KINDS = ("required_ingredient", "ingredient_share", "ingredient_cost_per_kg", "custom")


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _duplicate_problem(body: StandardIn, db: Session, exclude_id: Optional[int] = None) -> Optional[str]:
    """The same rule twice (same check on the same product), or two rules with one name, is refused:
    edit the existing rule instead. Rules of the product's category / all products count too."""
    if not body.product_id:
        return None
    from sqlalchemy import or_

    product = db.get(Product, body.product_id)
    q = db.query(RecipeStandard).filter(RecipeStandard.is_active == 1, or_(
        RecipeStandard.product_id == body.product_id,
        RecipeStandard.category_id == (product.category_id if product else -1),
        RecipeStandard.applies_to_all == 1))
    if exclude_id:
        q = q.filter(RecipeStandard.id != exclude_id)
    name = _norm(body.name)
    for r in q.all():
        if _norm(r.name) == name:
            return f"A rule named “{r.name}” already exists for this product: give this one another name, or edit that rule."
        if r.kind != body.kind:
            continue
        if body.kind in _INGREDIENT_KINDS:
            same = _norm(r.ingredient) == _norm(body.ingredient)
            what = f"{_KIND_TEXT.get(body.kind, body.kind)} · {r.ingredient}"
        elif body.kind == "manual":
            same = (r.type_code or None) == (body.type_code or None) and _norm(r.name) == name
            what = r.name
        else:
            same = True  # one recipe cost limit / one "every ingredient costed" rule per product
            what = _KIND_TEXT.get(body.kind, body.kind)
        if same:
            where = "" if r.product_id else (" (a rule for its whole category)" if r.category_id else " (a rule for all products)")
            return (f"This product already has the same rule: “{r.name}” ({what}){where}. "
                    "Edit that rule instead of adding it twice.")
    return None


def _share_total_problem(body: StandardIn, db: Session, exclude_id: Optional[int] = None) -> Optional[str]:
    """The Usage % rules of one product together can't go above 100% of the batch (rules of its
    category and of all products count too). Checked for every product the new rule applies to."""
    if body.kind != "ingredient_share" or not body.is_active or body.max_value is None:
        return None
    rules = [r for r in db.query(RecipeStandard).filter(
        RecipeStandard.is_active == 1, RecipeStandard.kind == "ingredient_share").all() if r.id != exclude_id]

    def total_for(product_id, category_id) -> float:
        return sum((r.max_value if r.max_value is not None else (r.min_value or 0)) for r in rules
                   if r.applies_to_all or (category_id and r.category_id == category_id)
                   or (product_id and r.product_id == product_id))

    if body.product_id:
        p = db.get(Product, body.product_id)
        targets = [(p.id, p.category_id, p.name)] if p else []
    else:
        q = db.query(Product)
        if body.category_id:
            q = q.filter(Product.category_id == body.category_id)
        targets = [(p.id, p.category_id, p.name) for p in q.all()]
        if not targets:  # no products yet: the rules of the same scope still count
            targets = [(None, body.category_id, None)]
    worst = max(((total_for(pid, cid), name) for pid, cid, name in targets), default=(0.0, None), key=lambda t: t[0])
    used, name = worst
    if used + body.max_value > 100 + 1e-9:
        left = max(0.0, 100 - used)
        who = f"“{name}”" if name else "this product"
        return (f"Usage % of {who}'s ingredients would total {used + body.max_value:g}%: it can't go above 100%. "
                f"{used:g}% is already used by its other rules, so at most {left:g}% is left for this ingredient.")
    return None


@router.get("/recipe-standards")
def list_standards(request: Request, product_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Every rule, or with ?product_id= the rules made for that one product."""
    _admin_or_super(request)
    cats, products = _names(db)
    q = db.query(RecipeStandard)
    if product_id:
        q = q.filter(RecipeStandard.product_id == product_id)
    return {"standards": [_standard_out(r, cats, products) for r in q.order_by(RecipeStandard.id).all()]}


def _fields(body: StandardIn) -> dict:
    d = body.model_dump(exclude={"is_active", "applies_to_all"})
    d["applies_to_all"] = 1 if body.applies_to_all else 0
    d["ingredient"] = (body.ingredient or "").strip() or None
    # A unit only matters for quantity and cost rules; kg is stored as NULL (the default).
    u = (body.unit or "").strip()
    d["unit"] = u if u and u.lower() != "kg" and body.kind in ("custom", "ingredient_cost_per_kg", "max_cost_per_kg") else None
    return d


def _standards_lock(db: Session, *scopes) -> None:
    """A standard can't be added, changed or removed while a product it applies to is being surveyed."""
    from app.services.rounds import live_survey_lock

    for s in scopes:
        if s is None:
            continue
        locked = live_survey_lock(db, [getattr(s, "product_id", None)], getattr(s, "category_id", None),
                                  everything=bool(getattr(s, "applies_to_all", False)))
        if locked:
            raise HTTPException(status_code=409, detail={"code": "survey_ongoing", "message": locked})


@router.post("/recipe-standards", status_code=201)
def add_standard(body: StandardIn, request: Request, db: Session = Depends(get_db)):
    _check_standard(body, db)
    duplicate = _duplicate_problem(body, db) or _share_total_problem(body, db)
    if duplicate:
        raise HTTPException(status_code=409, detail=duplicate)
    _standards_lock(db, body)
    r = RecipeStandard(**_fields(body), is_active=1 if body.is_active else 0, created_by_name=account(request).get("name"))
    db.add(r)
    db.commit()
    audit.note(request, summary=f"Added recipe standard “{r.name}”")
    return _standard_out(r, *_names(db))


@router.put("/recipe-standards/{standard_id}")
def change_standard(standard_id: int, body: StandardIn, request: Request, db: Session = Depends(get_db)):
    r = db.get(RecipeStandard, standard_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rule not found.")
    _check_standard(body, db)
    duplicate = _duplicate_problem(body, db, exclude_id=r.id) or _share_total_problem(body, db, exclude_id=r.id)
    if duplicate:
        raise HTTPException(status_code=409, detail=duplicate)
    _standards_lock(db, r, body)  # neither the rule's current products nor its new ones may be collecting
    for k, v in _fields(body).items():
        setattr(r, k, v)
    r.is_active = 1 if body.is_active else 0
    db.commit()
    audit.note(request, summary=f"Changed recipe standard “{r.name}”")
    return _standard_out(r, *_names(db))


@router.delete("/recipe-standards/{standard_id}")
def remove_standard(standard_id: int, request: Request, db: Session = Depends(get_db)):
    r = db.get(RecipeStandard, standard_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rule not found.")
    _standards_lock(db, r)
    db.delete(r)
    db.commit()
    audit.note(request, summary=f"Removed recipe standard “{r.name}”")
    return {"id": standard_id, "deleted": True}


# ---------- attachments ----------

@router.get("/products/{product_id}/recipe/attachments")
def list_attachments(product_id: int, request: Request, db: Session = Depends(get_db)):
    _admin_or_super(request)
    check_product_access(db, request, product_id)
    rows = db.query(RecipeAttachment).filter(RecipeAttachment.product_id == product_id).order_by(RecipeAttachment.created_at.desc()).all()
    return {"attachments": [_attachment_out(a) for a in rows]}


@router.post("/products/{product_id}/recipe/attachments", status_code=201)
async def upload_attachment(product_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    check_product_access(db, request, product_id)
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    from app.services.rounds import live_survey_lock

    locked = live_survey_lock(db, [product.id])
    if locked:
        raise HTTPException(status_code=409, detail={"code": "survey_ongoing", "message": locked})
    name = Path(file.filename or "file").name[:200]
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(status_code=400, detail="Attach a PDF, Word (DOC / DOCX) or JPG file.")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="The file is larger than 10 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty.")
    folder = get_storage().area_dir("recipe_files")
    stored = folder / f"p{product_id}_{uuid.uuid4().hex}{ext}"
    stored.write_bytes(data)
    a = RecipeAttachment(product_id=product_id, recipe_version=_latest_version(db, product_id), filename=re.sub(r"[\r\n]", " ", name),
                         stored_path=get_storage().to_stored(stored), content_type=file.content_type, size_bytes=len(data),
                         uploaded_by=account(request).get("name"))
    db.add(a)
    db.commit()
    audit.note(request, summary=f"Attached {a.filename} to the recipe of {product.name}")
    return _attachment_out(a)


def _attachment_or_404(db: Session, request: Request, attachment_id: int) -> RecipeAttachment:
    a = db.get(RecipeAttachment, attachment_id)
    if a is None:
        raise HTTPException(status_code=404, detail="File not found.")
    check_product_access(db, request, a.product_id)
    return a


@router.get("/recipe-attachments/{attachment_id}/file")
def download_attachment(attachment_id: int, request: Request, db: Session = Depends(get_db)):
    _admin_or_super(request)
    a = _attachment_or_404(db, request, attachment_id)
    found = get_storage().resolve(a.stored_path)
    if found is None:
        raise HTTPException(status_code=404, detail="The file is missing on the server.")
    return FileResponse(found, media_type=a.content_type or "application/octet-stream", filename=a.filename)


@router.delete("/recipe-attachments/{attachment_id}")
def delete_attachment(attachment_id: int, request: Request, db: Session = Depends(get_db)):
    a = _attachment_or_404(db, request, attachment_id)
    from app.services.rounds import live_survey_lock

    locked = live_survey_lock(db, [a.product_id])
    if locked:
        raise HTTPException(status_code=409, detail={"code": "survey_ongoing", "message": locked})
    path = get_storage().resolve(a.stored_path)  # only ever inside the storage folders
    db.delete(a)
    db.commit()
    try:
        if path is not None:
            path.unlink(missing_ok=True)
    except OSError:
        pass
    audit.note(request, summary=f"Removed attachment {a.filename}")
    return {"id": attachment_id, "deleted": True}