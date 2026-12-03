"""
The Ingredient master (Master > Ingredient, m_othermastername INGREDIENT): every ingredient the
organization uses. Approved ingredients are chosen from it, and an ingredient added anywhere
(approved ingredients, recipes) is saved in it automatically, once (case and spaces ignored).
"""

from sqlalchemy.orm import Session

from app.database.models import OtherMasterData, OtherMasterName, Product

MASTER = "INGREDIENT"


def _key(name) -> str:
    return " ".join(str(name or "").split()).lower()


def _clean(name) -> str:
    return " ".join(str(name or "").split())[:80]


def remember(db: Session, names) -> int:
    """Adds the ingredients not yet in the master (active). Returns how many were added. The caller commits."""
    master = db.query(OtherMasterName).filter(OtherMasterName.master_code == MASTER).first()
    if master is None:
        return 0
    rows = db.query(OtherMasterData).filter(OtherMasterData.master_id == master.id).all()
    have = {_key(r.data_code) for r in rows} | {_key(r.data_value) for r in rows}
    removed = {_key(c) for c in master.removed_codes or []}
    last = max((r.sort_order for r in rows), default=-1)
    added = 0
    for name in names or []:
        clean = _clean(name)
        if not clean or _key(clean) in have:
            continue
        if _key(clean) in removed:  # deleted from the master before, added again on purpose
            master.removed_codes = [c for c in master.removed_codes if _key(c) != _key(clean)]
        last += 1
        db.add(OtherMasterData(master_id=master.id, data_code=clean, data_value=clean, sort_order=last, is_active=1))
        have.add(_key(clean))
        added += 1
    if added:
        db.flush()
    return added


def seed_from_products(db: Session) -> int:
    """Start-up: every product's approved and recipe ingredients are in the master."""
    names = []
    for approved, recipe in db.query(Product.approved_ingredients, Product.recipe).all():
        names += list(approved or [])
        names += [i.get("name") for i in ((recipe or {}).get("ingredients") or []) if isinstance(i, dict)]
    return remember(db, names)
