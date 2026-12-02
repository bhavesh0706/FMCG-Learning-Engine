"""
Master lists used by the respondent form (requirements points 4 and 5):
  occupation       Occupation master
  sec_class        Class master (socio-economic classification: SEC A, B, C ...)
  respondent_type  End consumer / Retailer / ...
Admins manage them (api/masters.py); survey persons pick from them.
"""

from app.database.database import SessionLocal
from app.database.models import MasterValue

KINDS = {"occupation": "Occupation", "sec_class": "Class (SEC)", "respondent_type": "Respondent type"}

DEFAULTS = {
    "occupation": ["Student", "Homemaker", "Salaried", "Self-employed", "Business owner", "Farmer", "Retired", "Other"],
    "sec_class": ["SEC A", "SEC B", "SEC C", "SEC D", "SEC E"],
    "respondent_type": ["End consumer", "Retailer", "Distributor", "Wholesaler", "Other"],
}


# Which respondent types each starting occupation applies to (Admins can change it on the
# Master lists screen). A retailer, distributor or wholesaler runs a business: not a student.
TRADE = ["Retailer", "Distributor", "Wholesaler"]
OCCUPATION_TYPES = {
    "Student": ["End consumer", "Other"], "Homemaker": ["End consumer", "Other"], "Salaried": ["End consumer", "Other"],
    "Farmer": ["End consumer", "Other"], "Retired": ["End consumer", "Other"],
    "Self-employed": ["End consumer", *TRADE, "Other"], "Business owner": ["End consumer", *TRADE, "Other"],
}


def seed_defaults() -> None:
    """Fill an empty list with its defaults (once; admins can change them afterwards)."""
    db = SessionLocal()
    try:
        for kind, names in DEFAULTS.items():
            if db.query(MasterValue).filter(MasterValue.kind == kind).count():
                continue
            for i, name in enumerate(names):
                db.add(MasterValue(kind=kind, name=name, position=i))
        db.commit()
        # Starting occupations without a mapping yet get the default one (once; never overwritten)
        for v in db.query(MasterValue).filter(MasterValue.kind == "occupation", MasterValue.respondent_types.is_(None)):
            if v.name in OCCUPATION_TYPES:
                v.respondent_types = OCCUPATION_TYPES[v.name]
        db.commit()
    finally:
        db.close()


def active_names(db, kind: str) -> set:
    return {n.lower() for (n,) in db.query(MasterValue.name).filter(MasterValue.kind == kind, MasterValue.is_active == 1).all()}
