"""
The currency every price in the app is shown in (Master > Currency, m_othermasterdata).

The applicable currency is the ACTIVE value of the CURRENCY list (the first one by order when
several are active). It starts as GHS (Ghanaian cedi); INR stays in the list, inactive, so a
Super Admin can switch by activating it and deactivating GHS. Stored prices are plain numbers:
switching the currency changes how they are labelled, it does not convert them.
"""

import time

from app.database.database import SessionLocal
from app.database.models import OtherMasterData, OtherMasterName

DEFAULT = {"code": "GHS", "symbol": "GH₵", "name": "Ghanaian Cedi"}
# Symbols of the starting currencies; a currency added in Master without one shows its code.
SYMBOLS = {"GHS": "GH₵", "INR": "₹"}

_cache = {"at": 0.0, "value": None}
_TTL = 30.0  # seconds: an admin's change shows within half a minute


def _read(db) -> dict:
    master = db.query(OtherMasterName).filter(OtherMasterName.master_code == "CURRENCY",
                                              OtherMasterName.is_active == 1).first()
    if master is None:
        return dict(DEFAULT)
    row = (db.query(OtherMasterData)
           .filter(OtherMasterData.master_id == master.id, OtherMasterData.is_active == 1)
           .order_by(OtherMasterData.sort_order, OtherMasterData.id).first())
    if row is None:
        return dict(DEFAULT)
    code = (row.data_code or "").strip().upper() or DEFAULT["code"]
    symbol = (row.extra or {}).get("symbol") or SYMBOLS.get(code) or code
    return {"code": code, "symbol": symbol, "name": row.data_value}


def current(db=None) -> dict:
    """{code, symbol, name} of the applicable currency (cached briefly)."""
    now = time.monotonic()
    if _cache["value"] is not None and now - _cache["at"] < _TTL:
        return _cache["value"]
    try:
        if db is not None:
            value = _read(db)
        else:
            s = SessionLocal()
            try:
                value = _read(s)
            finally:
                s.close()
    except Exception:  # noqa: BLE001 - a label must never break a page
        value = dict(DEFAULT)
    _cache.update(at=now, value=value)
    return value


def forget() -> None:
    """Drop the cached currency (after an admin changes the list, and in tests)."""
    _cache.update(at=0.0, value=None)


def money(v) -> str:
    """A price for screens: GH₵1,234.50"""
    return f"{current()['symbol']}{v:,.2f}"


def money_text(v) -> str:
    """A price for documents (PowerPoint / PDF fonts may lack ₵): GHS 1,234.50 (INR keeps lakh grouping)."""
    code = current()["code"]
    if code == "INR":
        whole, cents = f"{abs(v):.2f}".split(".")
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        text = ",".join(([head] if head else []) + groups + [tail]) + "." + cents
    else:
        text = f"{abs(v):,.2f}"
    return f"{'-' if v < 0 else ''}{code} {text}"
