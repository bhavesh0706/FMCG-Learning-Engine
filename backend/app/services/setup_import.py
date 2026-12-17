"""
Excel bulk setup for the Super Admin: one .xlsx file holding categories, products, recipe standards,
recipes, survey questions, projects and their survey plans, created exactly as the manual screens
create them.

How it works
------------
The file is read (openpyxl, values only: no macros, no formulas run) and checked for its shape:
required cells, numbers, dates, links between sheets, duplicates in the file and against the
database. Then every record is created by calling the SAME endpoint functions the screens call
(api/catalog.py, api/recipes.py, api/recipe_master.py, api/projects.py), in the screens' order,
in ONE database session whose commits only flush. Codes (CAT-/PRJ-/PLAN-/RCP-), audit columns,
notifications and every business rule therefore behave exactly as in manual entry.

    check  -> everything runs, then the session is rolled back: nothing is saved.
    import -> everything runs; with no error the session is committed once (all or nothing).

Rules for existing data: a category with the same name (any case) is reused; a product code that
already exists is an error (nothing is overwritten); the import only ever adds records.
Projects end "ready to kick off" (Add project finished): the Super Admin kicks each one off by hand.

Template layout: row 1 holds the column names (* = required, a note on each explains it); data
starts on row 2. A row whose first cell starts with "Example" is an example and is ignored.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import ValidationError
from sqlalchemy.orm import Session

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_ROWS = 2000              # data rows per sheet
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

AUDIENCE = {"internalandexternal": None, "internalonly": "internal", "externalonly": "external",
            "": None, "internal": "internal", "external": "external", "both": None}
AUDIENCE_LABELS = ["Internal and External", "Internal Only", "External Only"]
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}


class ImportError_(Exception):
    """The file can't be read at all (not an .xlsx, too big, wrong template)."""


# ------------------------------------------------------------------ the template's sheets
# (key, header, required, help). The header is what the Excel shows; "*" marks required columns.
SHEETS: list[tuple[str, str, list[tuple[str, str, bool, str]]]] = [
    ("categories", "Categories", [
        ("name", "Category Name", True, "2-150 characters. A category that already exists (same name) is reused, not added again."),
        ("description", "Description", False, "Optional."),
    ]),
    ("products", "Products", [
        ("sku", "Product Code", True, "Unique code, e.g. SNK-001. Used to link the other sheets to this product. "
                                      "A code that already exists in ShelfVoice is an error."),
        ("name", "Product Name", True, "2-200 characters."),
        ("category", "Category Name", True, "A category from the Categories sheet, or one that already exists."),
        ("description", "Description", False, "Optional."),
    ]),
    ("approved", "Approved Ingredients", [
        ("product", "Product Code", True, "A product from the Products sheet."),
        ("ingredient", "Ingredient", True, "One ingredient per row. Choose from the ingredient master, or type a new one "
                                           "(it is added to Master > Ingredient, as on the screen)."),
    ]),
    ("standards", "Recipe Standards", [
        ("product", "Product Code", True, "A product from the Products sheet."),
        ("name", "Rule Name", True, "3-160 characters, unique for the product."),
        ("kind", "Rule Type", True, "From Master > Recipe standard type. An ingredient can have each rule type only once."),
        ("ingredient", "Ingredient", False, "Needed for ingredient rules (must contain, usage %, cost limit, custom)."),
        ("pct", "Usage %", False, "Usage % rules only: the ingredient's exact % of the batch, e.g. 55 (one number, not a range)."),
        ("min", "Minimum", False, "Number. Custom rules: the lowest quantity."),
        ("max", "Maximum", False, "Number. Cost rules: the highest Cost per KG. Custom rules: the highest quantity."),
        ("unit", "Unit", False, "From Master > Measurement unit (quantity and cost rules). Empty = kg."),
    ]),
    ("recipe", "Recipe", [
        ("product", "Product Code", True, "A product from the Products sheet. One row per product: its first recipe (v1)."),
        ("batch_qty", "Batch Size", True, "Whole number, e.g. 100."),
        ("batch_unit", "Batch Unit", True, "From Master > Measurement unit, e.g. kg."),
        ("batch_size", "Batch Description", True, "e.g. 100 kg batch = 200 packets of 500 g."),
        ("notes", "Notes", False, "Optional."),
    ]),
    ("ingredients", "Recipe Ingredients", [
        ("product", "Product Code", True, "A product with a row on the Recipe sheet."),
        ("ingredient", "Ingredient", True, "Once per recipe. When the product has Approved Ingredients, only those."),
        ("quantity", "Quantity", True, "Number above 0. The quantities must add up to the batch size."),
        ("unit", "Unit", True, "From Master > Measurement unit, e.g. kg."),
        ("cost", "Cost per KG", False, "Optional number."),
    ]),
    ("process", "Production Process", [
        ("product", "Product Code", True, "A product with a row on the Recipe sheet."),
        ("step", "Step No", True, "1, 2, 3 ... the order of the steps."),
        ("text", "Step", True, "What is done in this step."),
    ]),
    ("questions", "Survey Questions", [
        ("product", "Product Code", True, "A product from the Products sheet. A product with a project needs 5-10 questions."),
        ("no", "Question No", False, "Order of the questions (empty = the order of the rows)."),
        ("text", "Question", True, "5-500 characters."),
        ("type", "Answer Type", True, "From Master > Question type."),
        ("options", "Options", False, "Choice questions: 2 or more options separated by | e.g. Yes | No | Maybe."),
        ("required", "Required", False, "Yes or No (empty = Yes)."),
        ("allow_other", "Allow Other", False, "Choice questions: also offer “Other (please specify)”. Yes or No."),
        ("type_label", "Other Answer Type", False, "Answer type “Other” only: the answer type written for this question."),
        ("role", "Use In Report As", False, "Optional, from Master > Question report role."),
    ]),
    ("projects", "Projects", [
        ("ref", "Project Ref", True, "Your own short key for this project in the file, e.g. P1. Survey Plans use it."),
        ("name", "Project Name", True, "2-200 characters."),
        ("product", "Product Code", True, "A product from the Products sheet. Its recipe v1 is studied."),
        ("total", "Total Consumer Responses", True, "Whole number from 1."),
        ("description", "Description", False, "Optional."),
    ]),
    ("plans", "Survey Plans", [
        ("ref", "Project Ref", True, "A project from the Projects sheet. Each project needs at least one plan."),
        ("target", "Consumer Responses", True, "Whole number from 1. The plans of a project can't add up to more "
                                               "than its Total Consumer Responses."),
        ("start", "Start Date", True, "YYYY-MM-DD, today or later."),
        ("end", "End Date", True, "YYYY-MM-DD, on or after the start date. The last plan's end is the survey's end date."),
        ("audience", "Audience", False, "Internal and External (empty), Internal Only or External Only."),
        ("notes", "Other Requirements", False, "Optional."),
    ]),
]
SHEET_BY_KEY = {k: (title, cols) for k, title, cols in SHEETS}


def _example_rows() -> dict:
    start, end = date.today() + timedelta(days=7), date.today() + timedelta(days=21)
    return {
        "categories": ["Example Snacks", "Savoury snacks (example row: ignored)"],
        "products": ["EXAMPLE-SNK-01", "Example Masala Peanuts", "Example Snacks", "Roasted spiced peanuts"],
        "approved": ["EXAMPLE-SNK-01", "Peanuts"],
        "standards": ["EXAMPLE-SNK-01", "Peanuts 75% of the batch", "Ingredient usage % of the batch", "Peanuts", 75, None, None, None],
        "recipe": ["EXAMPLE-SNK-01", 100, "kg", "100 kg batch = 200 packets of 500 g", "Roast before mixing"],
        "ingredients": ["EXAMPLE-SNK-01", "Peanuts", 75, "kg", 120],
        "process": ["EXAMPLE-SNK-01", 1, "Roast the peanuts at 160 °C for 12 minutes"],
        "questions": ["EXAMPLE-SNK-01", 1, "How do you rate the taste?", "Rating 1–5", None, "Yes", "No", None, "Overall score"],
        "projects": ["EXAMPLE-P1", "Example Masala Peanuts launch", "EXAMPLE-SNK-01", 50, None],
        "plans": ["EXAMPLE-P1", 25, start, end, "Internal and External", None],
    }


# ------------------------------------------------------------------ master lists (LOV only from Master)
def _master(db: Session, code: str) -> list:
    from app.database.models import OtherMasterData, OtherMasterName

    m = db.query(OtherMasterName).filter(OtherMasterName.master_code == code).first()
    if m is None or not m.is_active:
        return []
    return (db.query(OtherMasterData).filter(OtherMasterData.master_id == m.id, OtherMasterData.is_active == 1)
            .order_by(OtherMasterData.sort_order, OtherMasterData.id).all())


def masters(db: Session) -> dict:
    """The master values the template offers and the import accepts: {list: [(code, label)]}."""
    return {
        "units": [(r.data_code, r.data_code) for r in _master(db, "MEASUREMENT_UNIT")],
        "question_types": [(r.data_code, r.data_value) for r in _master(db, "QUESTION_TYPE")],
        "standard_types": [(r.data_code, r.data_value) for r in _master(db, "RECIPE_STANDARD_TYPE")],
        "report_roles": [(r.data_code, r.data_value) for r in _master(db, "REPORT_ROLE")],
        "ingredients": [(r.data_value, r.data_value) for r in _master(db, "INGREDIENT")],
    }


def _behaves_like_share(kind: str) -> bool:
    """A Recipe standard type checked as "Ingredient usage % of the batch" (built in, or added in Master like it)."""
    from app.services.lov import resolve_added_type

    try:
        return resolve_added_type("RECIPE_STANDARD_TYPE", kind)[0] == "ingredient_share"
    except ValueError:
        return False


def _key(v) -> str:
    # Spaces and letter case don't make a different name: "biscuits &cookies" = "Biscuits & Cookies"
    return "".join(str(v or "").split()).lower()


def _lookup(pairs: list, value) -> Optional[str]:
    """A master code from its code or its label (any case)."""
    k = _key(value)
    for code, label in pairs:
        if k in (_key(code), _key(label)):
            return code
    return None


# ------------------------------------------------------------------ the template
HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
EXAMPLE_FILL = PatternFill("solid", fgColor="FFF4D6")
ERROR_FILL = PatternFill("solid", fgColor="F8D7DA")


def build_template(db: Session) -> bytes:
    lists = masters(db)
    wb = Workbook()
    info = wb.active
    info.title = "Instructions"
    lines = [
        ("ShelfVoice: setup from Excel", True),
        ("", False),
        ("Fill in the sheets, then upload this file in Categories > Import From Excel. Nothing is saved until you "
         "check the file and confirm.", False),
        ("Row 1 of each sheet holds the column names; columns with * are required. Point at a column name to read its note.", False),
        ("Rows whose first cell starts with “Example” are examples: they are ignored. Overwrite them or add your rows below.", False),
        ("Sheets link by Product Code (and Survey Plans by Project Ref). One file can set up many categories, products and projects.", False),
        ("Dropdowns list the values in Master. A category that already exists (same name) is reused; an existing "
         "Product Code is an error. The import only adds records.", False),
        ("Projects are created ready to kick off: press Kick Off on each project yourself.", False),
        ("Limits: .xlsx only, up to 5 MB and 2,000 rows per sheet.", False),
        ("", False),
    ]
    for key, title, cols in SHEETS:
        lines.append((title, True))
        for _, header, required, help_text in cols:
            lines.append((f"  {header}{' (required)' if required else ''}: {help_text}", False))
        lines.append(("", False))
    for i, (text, bold) in enumerate(lines, start=1):
        cell = info.cell(row=i, column=1, value=text)
        cell.font = Font(bold=bold, size=14 if i == 1 else 11)
    info.column_dimensions["A"].width = 130

    # The master lists, for the dropdowns (hidden)
    lst = wb.create_sheet("Lists")
    columns = {"units": [c for c, _ in lists["units"]], "question_types": [lbl for _, lbl in lists["question_types"]],
               "standard_types": [lbl for _, lbl in lists["standard_types"]], "report_roles": [lbl for _, lbl in lists["report_roles"]],
               "ingredients": [lbl for _, lbl in lists["ingredients"]], "yes_no": ["Yes", "No"], "audience": AUDIENCE_LABELS}
    ranges = {}
    for ci, (name, values) in enumerate(columns.items(), start=1):
        lst.cell(row=1, column=ci, value=name)
        for ri, v in enumerate(values, start=2):
            lst.cell(row=ri, column=ci, value=v)
        letter = get_column_letter(ci)
        ranges[name] = f"Lists!${letter}$2:${letter}${max(2, len(values) + 1)}"
    lst.sheet_state = "hidden"

    # Which column gets which dropdown: (list, strict). Not strict: a new value may be typed too.
    drops = {("products", "category"): None, ("approved", "ingredient"): ("ingredients", False),
             ("standards", "kind"): ("standard_types", True), ("standards", "ingredient"): ("ingredients", False),
             ("standards", "unit"): ("units", True), ("recipe", "batch_unit"): ("units", True),
             ("ingredients", "ingredient"): ("ingredients", False), ("ingredients", "unit"): ("units", True),
             ("questions", "type"): ("question_types", True), ("questions", "required"): ("yes_no", True),
             ("questions", "allow_other"): ("yes_no", True), ("questions", "role"): ("report_roles", True),
             ("plans", "audience"): ("audience", True)}
    examples = _example_rows()
    for key, title, cols in SHEETS:
        ws = wb.create_sheet(title)
        for ci, (ckey, header, required, help_text) in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=ci, value=f"{header}{' *' if required else ''}")
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = HEAD_FILL
            cell.alignment = Alignment(vertical="center")
            cell.comment = Comment(f"{'Required' if required else 'Optional'}. {help_text}", "ShelfVoice", width=320, height=110)
            ws.column_dimensions[get_column_letter(ci)].width = max(16, min(48, len(header) + 10))
            drop = drops.get((key, ckey))
            if drop:
                name, strict = drop
                dv = DataValidation(type="list", formula1=f"={ranges[name]}", allow_blank=True)
                dv.showErrorMessage = strict
                if strict:
                    dv.errorTitle, dv.error = "Choose from the list", f"Choose a value from the list ({header})."
                ws.add_data_validation(dv)
                dv.add(f"{get_column_letter(ci)}2:{get_column_letter(ci)}{MAX_ROWS + 1}")
            if (key, ckey) in (("plans", "start"), ("plans", "end")):
                for r in range(2, 202):
                    ws.cell(row=r, column=ci).number_format = "yyyy-mm-dd"
        for ci, value in enumerate(examples[key], start=1):
            cell = ws.cell(row=2, column=ci, value=value)
            cell.fill = EXAMPLE_FILL
            cell.font = Font(italic=True, color="7A5A1F")
        ws.freeze_panes = "A2"
    wb.move_sheet("Lists", offset=len(wb.sheetnames))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ reading the file
class Problems:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, sheet: str, row: Optional[int], column: Optional[str], message: str) -> None:
        item = {"sheet": sheet, "row": row, "column": column, "message": message}
        if item not in self.items:
            self.items.append(item)

    def __bool__(self):
        return bool(self.items)


def _norm_header(text) -> str:
    return _key(str(text or "").replace("*", ""))


def read_workbook(data: bytes) -> dict:
    """{sheet key: [(excel row, {column key: value})]}; raises ImportError_ when it isn't the template."""
    if not data:
        raise ImportError_("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ImportError_("The file is larger than 5 MB.")
    if not data.startswith(b"PK"):
        raise ImportError_("Upload an Excel workbook (.xlsx): this file isn't one.")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_vba=False)
    except Exception:  # noqa: BLE001 - any unreadable file
        raise ImportError_("This .xlsx file couldn't be read. Save it again in Excel and upload it once more.")
    titles = {_key(n): n for n in wb.sheetnames}
    if not any(_key(title) in titles for _, title, _ in SHEETS):
        raise ImportError_("This isn't the ShelfVoice setup template: download the template and fill it in.")
    out, problems = {}, Problems()
    for key, title, cols in SHEETS:
        rows = []
        out[key] = rows
        if _key(title) not in titles:
            continue
        ws = wb[titles[_key(title)]]
        it = ws.iter_rows(values_only=True)
        header = next(it, None) or ()
        found = {_norm_header(h): i for i, h in enumerate(header) if h not in (None, "")}
        index = {}
        for ckey, head, required, _ in cols:
            if _key(head) in found:
                index[ckey] = found[_key(head)]
            elif required:
                problems.add(title, 1, head, f"The column “{head}” is missing. Use the template's columns.")
        count = 0
        for r, values in enumerate(it, start=2):
            values = list(values or ())
            row = {ckey: (values[i] if i < len(values) else None) for ckey, i in index.items()}
            row = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
            if all(v in (None, "") for v in row.values()):
                continue
            first = values[0] if values else None
            if isinstance(first, str) and first.strip().lower().startswith("example"):
                continue
            count += 1
            if count > MAX_ROWS:
                problems.add(title, r, None, f"More than {MAX_ROWS:,} rows: split the file.")
                break
            rows.append((r, row))
    wb.close()
    if problems:
        raise _Invalid(problems)
    return out


class _Invalid(Exception):
    def __init__(self, problems: Problems):
        self.problems = problems


# ------------------------------------------------------------------ cell values
def _text(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        v = v.date().isoformat() if isinstance(v, datetime) else v.isoformat()
    t = " ".join(str(v).split())
    return t or None


def _number(v) -> Optional[float]:
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        raise ValueError("a number")
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(",", "")
    try:
        return float(t)
    except ValueError:
        raise ValueError("a number")


def _whole(v) -> Optional[int]:
    n = _number(v)
    if n is None:
        return None
    if not float(n).is_integer() or n < 1:
        raise ValueError("a whole number from 1")
    return int(n)


def _num_text(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:.6f}".rstrip("0").rstrip(".")


def _date(v) -> Optional[str]:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # an Excel day number
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    t = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("a date (YYYY-MM-DD)")


def _yes_no(v, default: bool) -> bool:
    k = _key(v)
    if not k:
        return default
    if k in YES:
        return True
    if k in NO:
        return False
    raise ValueError("Yes or No")


# ------------------------------------------------------------------ messages from the endpoints
def _message(detail: Any) -> str:
    if isinstance(detail, dict):
        text = detail.get("message") or detail.get("detail") or ""
        failed = detail.get("failed_standards") or []
        if failed:
            names = ", ".join(str(f.get("name") or "") for f in failed[:5] if isinstance(f, dict))
            text = f"{text} Not met: {names}." if names else text
        return str(text).strip() or "Not accepted."
    if isinstance(detail, list):
        return "; ".join(_message(d) for d in detail)
    return str(detail)


def _validation_errors(e: ValidationError) -> list[tuple[Optional[str], str]]:
    """[(field, message)] of a pydantic error, written plainly."""
    out = []
    for err in e.errors():
        loc = [x for x in err.get("loc", ()) if isinstance(x, str)]
        msg = str(err.get("msg") or "Not valid.")
        msg = re.sub(r"^(Value error|Assertion failed),\s*", "", msg)
        out.append((loc[0] if loc else None, msg[:1].upper() + msg[1:]))
    return out


# ------------------------------------------------------------------ the import itself
class Run:
    """One check or import of a parsed file. See the module docstring."""

    def __init__(self, request, rows: dict, db: Session):
        self.request, self.rows, self.db = request, rows, db
        self.problems = Problems()
        self.broken = False  # the session was rolled back by an endpoint: nothing more can run
        self.audits: list[tuple[str, str, dict]] = []  # (method, path, note) of each change, for the audit log
        self.lists = masters(db)
        self.cats: dict = {}       # name key -> {"id", "name", "code", "new", "row"}
        self.products: dict = {}   # code key -> {"id", "name", "sku", "category", "row"}
        # Product codes already in ShelfVoice: reported once on the Products sheet, and every other
        # sheet's rows of that product are left out without repeating the problem.
        self.existing: set = set()
        self.projects: dict = {}   # ref key -> {"id", "code", "name", "row"}
        self.counts = {"standards": 0, "approved": 0, "recipes": 0, "questions": 0, "plans": 0, "new_ingredients": 0}
        self.recipes: list = []

    # --- calling an endpoint as the screens do
    def _call(self, sheet: str, row: Optional[int], fields: dict, method: str, path: Callable[[Any], str],
              fn: Callable, **kwargs):
        """Runs one endpoint function. Its errors become problems at (sheet, row, column)."""
        if self.broken:
            return None
        self.request.state.audit = {}
        try:
            result = fn(request=self.request, db=self.db, **kwargs)
        except HTTPException as e:
            text = _message(e.detail)
            # The column the message names, when it names one ("The start date can't be in the past.")
            named = next((h for _, h, _, _ in SHEET_BY_KEY[sheet][1] if len(h) > 4 and _key(h) in _key(text)), None)
            self.problems.add(SHEET_BY_KEY[sheet][0], row, named, text)
            self._drop_pending()
            return None
        except ValidationError as e:
            for field, msg in _validation_errors(e):
                self.problems.add(SHEET_BY_KEY[sheet][0], row, fields.get(field), msg)
            self._drop_pending()
            return None
        except Exception as e:  # noqa: BLE001 - reported, and everything is undone
            self.problems.add(SHEET_BY_KEY[sheet][0], row, None, f"Not saved: {type(e).__name__}: {str(e)[:200]}")
            self._broken()
            return None
        if self.broken:  # the endpoint rolled the session back and still answered: everything is undone
            self.problems.add(SHEET_BY_KEY[sheet][0], row, None, "Not saved: the database undid this change. Check this row and try again.")
            return None
        self.audits.append((method, path(result), dict(getattr(self.request.state, "audit", None) or {})))
        return result

    def _drop_pending(self):
        for obj in list(self.db.new):
            self.db.expunge(obj)

    def _broken(self):
        self.broken = True
        try:
            Session.rollback(self.db)
        except Exception:  # noqa: BLE001
            pass

    def _model(self, sheet: str, row: int, fields: dict, model, **data):
        """A request body built as the screen builds it; its validation errors become problems."""
        try:
            return model(**data)
        except ValidationError as e:
            for field, msg in _validation_errors(e):
                self.problems.add(SHEET_BY_KEY[sheet][0], row, fields.get(field), msg)
            return None
        except ValueError as e:
            self.problems.add(SHEET_BY_KEY[sheet][0], row, None, str(e))
            return None

    def _cell(self, sheet: str, row: int, column: str, value, parse: Callable, required: bool = False):
        title, cols = SHEET_BY_KEY[sheet]
        header = next(h for k, h, _, _ in cols if k == column)
        if value in (None, ""):
            if required:
                self.problems.add(title, row, header, f"{header} is required.")
            return None
        try:
            return parse(value)
        except ValueError as e:
            self.problems.add(title, row, header, f"{header} must be {e}.")
            return None

    def _header(self, sheet: str, column: str) -> str:
        return next(h for k, h, _, _ in SHEET_BY_KEY[sheet][1] if k == column)

    def _err(self, sheet: str, row: Optional[int], column: Optional[str], message: str):
        self.problems.add(SHEET_BY_KEY[sheet][0], row, self._header(sheet, column) if column else None, message)

    def _product_of(self, sheet: str, row: int, value) -> Optional[dict]:
        code = _text(value)
        if not code:
            self._err(sheet, row, "product", "Product Code is required.")
            return None
        p = self.products.get(_key(code))
        if p is None and _key(code) not in self.existing:
            self._err(sheet, row, "product", f"“{code}” isn't a product on the Products sheet.")
        return p

    # --- the steps, in the screens' order
    def run(self) -> None:
        self._categories()
        self._products()
        self._approved()
        self._standards()
        self._recipes()
        self._questions()
        self._projects()

    def _categories(self):
        from app.api.catalog import CategoryIn, create_category
        from app.database.models import Category

        fields = {"name": "Category Name", "description": "Description"}
        existing = {_key(c.name): c for c in self.db.query(Category).all()}
        for row, r in self.rows["categories"]:
            name = _text(r.get("name"))
            if not name:
                self._err("categories", row, "name", "Category Name is required.")
                continue
            k = _key(name)
            if k in self.cats:
                self._err("categories", row, "name", f"“{name}” is on the Categories sheet twice (row {self.cats[k]['row']}).")
                continue
            have = existing.get(k)
            if have is not None:
                if not have.is_active:
                    self._err("categories", row, "name", f"The category “{have.name}” exists but is inactive: "
                                                          "reactivate it first, or use another name.")
                    continue
                self.cats[k] = {"id": have.id, "name": have.name, "code": have.project_id, "new": False, "row": row}
                continue
            body = self._model("categories", row, fields, CategoryIn, name=name, description=_text(r.get("description")))
            if body is None:
                continue
            out = self._call("categories", row, fields, "POST", lambda o: "/categories", create_category, body=body)
            if out:
                self.cats[k] = {"id": out["id"], "name": out["name"], "code": out.get("project_id"), "new": True, "row": row}

    def _products(self):
        from app.api.catalog import ProductIn, create_product
        from app.database.models import Category, Product

        fields = {"name": "Product Name", "sku": "Product Code", "description": "Description", "category_id": "Category Name"}
        taken = {_key(p.sku): p for p in self.db.query(Product).filter(Product.sku.isnot(None)).all()}
        others = {_key(c.name): c for c in self.db.query(Category).all()}
        for row, r in self.rows["products"]:
            sku, name, cat_name = _text(r.get("sku")), _text(r.get("name")), _text(r.get("category"))
            missing = False
            # Checked in the order the Super Admin fills them: category, then product name, then product code.
            for col, v in (("category", cat_name), ("name", name), ("sku", sku)):
                if not v:
                    self._err("products", row, col, f"{self._header('products', col)} is required.")
                    missing = True
            if missing:
                continue
            cat = self.cats.get(_key(cat_name))
            if cat is None:
                have = others.get(_key(cat_name))
                if have is None:
                    self._err("products", row, "category", f"“{cat_name}” isn't a category: add it on the Categories sheet.")
                    continue
                if not have.is_active:
                    self._err("products", row, "category", f"The category “{have.name}” is inactive.")
                    continue
                cat = self.cats[_key(cat_name)] = {"id": have.id, "name": have.name, "code": have.project_id, "new": False, "row": None}
            # The same product name already in this category (spaces and letter case don't count): one
            # clear error, and the product's rows on the other sheets are skipped quietly.
            same = next((p for p in self.db.query(Product).filter(Product.category_id == cat["id"]).all()
                         if _key(p.name) == _key(name)), None) if not cat.get("new") else None
            if same is not None:
                self.existing.add(_key(sku))
                self._err("products", row, "name", f"A product named “{same.name}” already exists in the {cat['name']} category.")
                continue
            if _key(sku) in self.products:
                self._err("products", row, "sku", f"{sku} is on the Products sheet twice (row {self.products[_key(sku)]['row']}).")
                continue
            if _key(sku) in taken:
                have = taken[_key(sku)]
                where = self.db.get(Category, have.category_id) if have.category_id else None
                self.existing.add(_key(sku))
                self._err("products", row, "sku",
                          f"The product “{have.name}” ({have.sku}) already exists"
                          + (f" in the {where.name} category" if where else "") + ".")
                continue
            body = self._model("products", row, fields, ProductIn, category_id=cat["id"], name=name, sku=sku,
                               description=_text(r.get("description")))
            if body is None:
                continue
            out = self._call("products", row, fields, "POST", lambda o: "/products", create_product, body=body)
            if out:
                self.products[_key(sku)] = {"id": out["id"], "name": out["name"], "sku": out.get("sku") or sku,
                                            "category": cat, "row": row, "approved": [], "ingredients": [], "steps": []}

    def _approved(self):
        from app.api.recipes import ApprovedIn, set_approved

        master = {_key(n) for _, n in self.lists["ingredients"]}
        spelled = {_key(n): n for _, n in self.lists["ingredients"]}
        by_product: dict = {}
        for row, r in self.rows["approved"]:
            p = self._product_of("approved", row, r.get("product"))
            name = _text(r.get("ingredient"))
            if not name:
                self._err("approved", row, "ingredient", "Ingredient is required.")
            if p is None or not name:
                continue
            got = by_product.setdefault(_key(p["sku"]), {"product": p, "names": [], "keys": {}, "row": row})
            if _key(name) in got["keys"]:
                self._err("approved", row, "ingredient", f"“{name}” is approved twice for {p['sku']} (row {got['keys'][_key(name)]}).")
                continue
            got["keys"][_key(name)] = row
            got["names"].append(spelled.get(_key(name), name))  # the master's spelling when it is there
        new = set()
        for got in by_product.values():
            p = got["product"]
            out = self._call("approved", got["row"], {}, "PUT", lambda o, i=p["id"]: f"/products/{i}/approved-ingredients",
                             set_approved, product_id=p["id"], body=ApprovedIn(ingredients=got["names"]))
            if out is not None:
                p["approved"] = out["ingredients"]
                self.counts["approved"] += len(out["ingredients"])
                new |= {_key(n) for n in out["ingredients"] if _key(n) not in master}
        self.counts["new_ingredients"] += len(new)

    def _standards(self):
        from app.api.recipe_master import StandardIn, add_standard

        fields = {"name": "Rule Name", "kind": "Rule Type", "ingredient": "Ingredient", "min_value": "Minimum",
                  "max_value": "Maximum", "unit": "Unit"}
        pct_fields = {**fields, "min_value": "Usage %", "max_value": "Usage %"}
        for row, r in self.rows["standards"]:
            p = self._product_of("standards", row, r.get("product"))
            name, kind_text = _text(r.get("name")), _text(r.get("kind"))
            if not name:
                self._err("standards", row, "name", "Rule Name is required.")
            kind = None
            if not kind_text:
                self._err("standards", row, "kind", "Rule Type is required.")
            else:
                kind = _lookup(self.lists["standard_types"], kind_text)
                if kind is None:
                    self._err("standards", row, "kind", f"“{kind_text}” isn't a Recipe standard type in Master.")
            low = self._cell("standards", row, "min", r.get("min"), _number)
            high = self._cell("standards", row, "max", r.get("max"), _number)
            pct = self._cell("standards", row, "pct", r.get("pct"), _number)
            share = kind is not None and _behaves_like_share(kind)
            if share:
                # Usage %: one exact share of the batch, in its own column (never a Minimum / Maximum range)
                if low is not None or high is not None:
                    self._err("standards", row, "pct" if pct is None else "min",
                              "Usage % is one exact share of the batch: fill Usage % and leave Minimum and Maximum empty.")
                    continue
                if pct is None:
                    self._err("standards", row, "pct", "Usage % is required for a usage % rule, e.g. 55.")
                    continue
                low = high = pct
            elif pct is not None:
                self._err("standards", row, "pct", "Usage % is only for usage % rules: leave it empty for this rule type.")
                continue
            unit_text = _text(r.get("unit"))
            unit = None
            if unit_text:
                unit = _lookup(self.lists["units"], unit_text)
                if unit is None:
                    self._err("standards", row, "unit", f"“{unit_text}” isn't a Measurement unit in Master.")
                    continue
            if p is None or not name or kind is None:
                continue
            cols = pct_fields if share else fields
            body = self._model("standards", row, cols, StandardIn, name=name, kind=kind, ingredient=_text(r.get("ingredient")),
                               min_value=low, max_value=high, unit=unit, product_id=p["id"])
            if body is None:
                continue
            if self._call("standards", row, cols, "POST", lambda o: "/recipe-standards", add_standard, body=body) is not None:
                self.counts["standards"] += 1

    def _recipes(self):
        from app.api.recipes import RecipeIn, save_recipe

        batches = {}
        for row, r in self.rows["recipe"]:
            p = self._product_of("recipe", row, r.get("product"))
            qty = self._cell("recipe", row, "batch_qty", r.get("batch_qty"), _whole, required=True)
            unit_text = _text(r.get("batch_unit"))
            unit = None
            if not unit_text:
                self._err("recipe", row, "batch_unit", "Batch Unit is required.")
            else:
                unit = _lookup(self.lists["units"], unit_text)
                if unit is None:
                    self._err("recipe", row, "batch_unit", f"“{unit_text}” isn't a Measurement unit in Master.")
            text = _text(r.get("batch_size"))
            if not text:
                self._err("recipe", row, "batch_size", "Batch Description is required.")
            if p is None:
                continue
            if _key(p["sku"]) in batches:
                self._err("recipe", row, "product", f"{p['sku']} has two rows on the Recipe sheet (row {batches[_key(p['sku'])]['row']}).")
                continue
            batches[_key(p["sku"])] = {"row": row, "qty": qty, "unit": unit, "text": text, "notes": _text(r.get("notes")), "ok": bool(qty and unit and text)}
        ingredients: dict = {}
        for row, r in self.rows["ingredients"]:
            p = self._product_of("ingredients", row, r.get("product"))
            name = _text(r.get("ingredient"))
            if not name:
                self._err("ingredients", row, "ingredient", "Ingredient is required.")
            qty = self._cell("ingredients", row, "quantity", r.get("quantity"), _number, required=True)
            if qty is not None and qty <= 0:
                self._err("ingredients", row, "quantity", "Quantity must be above 0.")
                qty = None
            unit_text, unit = _text(r.get("unit")), None
            if not unit_text:
                self._err("ingredients", row, "unit", "Unit is required.")
            else:
                unit = _lookup(self.lists["units"], unit_text)
                if unit is None:
                    self._err("ingredients", row, "unit", f"“{unit_text}” isn't a Measurement unit in Master.")
            cost = self._cell("ingredients", row, "cost", r.get("cost"), _number)
            if cost is not None and cost < 0:
                self._err("ingredients", row, "cost", "Cost per KG can't be negative.")
                cost = None
            if p is None:
                continue
            if _key(p["sku"]) not in batches:
                self._err("ingredients", row, "product", f"{p['sku']} has no row on the Recipe sheet (its batch size).")
                continue
            if not (name and qty and unit):
                batches[_key(p["sku"])]["ok"] = False
                continue
            mine = ingredients.setdefault(_key(p["sku"]), [])
            twice = next((x for x in mine if _key(x[1]["name"]) == _key(name)), None)
            if twice:
                self._err("ingredients", row, "ingredient", f"“{name}” is in the recipe of {p['sku']} twice (row {twice[0]}).")
                batches[_key(p["sku"])]["ok"] = False
                continue
            mine.append((row, {"name": name, "quantity": _num_text(qty), "unit": unit, "cost_per_kg": cost}))
        steps: dict = {}
        for row, r in self.rows["process"]:
            p = self._product_of("process", row, r.get("product"))
            no = self._cell("process", row, "step", r.get("step"), _whole, required=True)
            text = _text(r.get("text"))
            if not text:
                self._err("process", row, "text", "Step is required.")
            if p is None or no is None or not text:
                continue
            if _key(p["sku"]) not in batches:
                self._err("process", row, "product", f"{p['sku']} has no row on the Recipe sheet.")
                continue
            steps.setdefault(_key(p["sku"]), []).append((no, row, text))
        for k, b in batches.items():
            p = self.products[k]
            if not b["ok"]:
                continue
            mine = ingredients.get(k, [])
            if not mine:
                self._err("recipe", b["row"], "product", f"{p['sku']} has no ingredients on the Recipe Ingredients sheet.")
                continue
            process = "\n".join(f"{n}. {t}" for n, _, t in sorted(steps.get(k, []), key=lambda s: (s[0], s[1]))) or None
            fields = {"batch_qty": "Batch Size", "batch_unit": "Batch Unit", "batch_size": "Batch Description",
                      "notes": "Notes", "process": "Step", "ingredients": "Ingredient"}
            body = self._model("recipe", b["row"], fields, RecipeIn, batch_qty=b["qty"], batch_unit=b["unit"],
                               batch_size=b["text"], ingredients=[i for _, i in mine], notes=b["notes"], process=process)
            if body is None:
                continue
            out = self._call("recipe", b["row"], fields, "PUT", lambda o, i=p["id"]: f"/products/{i}/recipe",
                             save_recipe, product_id=p["id"], body=body)
            if out is not None:
                p["recipe"] = {"version": out.get("version"), "code": out.get("recipe_code")}
                self.counts["recipes"] += 1

    def _questions(self):
        from app.api.catalog import QuestionIn, add_question

        fields = {"text": "Question", "question_type": "Answer Type", "options": "Options", "required": "Required",
                  "allow_other": "Allow Other", "type_label": "Other Answer Type", "report_role": "Use In Report As"}
        by_product: dict = {}
        for index, (row, r) in enumerate(self.rows["questions"]):
            p = self._product_of("questions", row, r.get("product"))
            no = self._cell("questions", row, "no", r.get("no"), _whole)
            text, type_text = _text(r.get("text")), _text(r.get("type"))
            if not text:
                self._err("questions", row, "text", "Question is required.")
            qtype = None
            if not type_text:
                self._err("questions", row, "type", "Answer Type is required.")
            else:
                qtype = _lookup(self.lists["question_types"], type_text)
                if qtype is None:
                    self._err("questions", row, "type", f"“{type_text}” isn't a Question type in Master.")
            required = self._cell("questions", row, "required", r.get("required"), lambda v: _yes_no(v, True))
            other = self._cell("questions", row, "allow_other", r.get("allow_other"), lambda v: _yes_no(v, False))
            role_text, role = _text(r.get("role")), None
            if role_text:
                role = _lookup(self.lists["report_roles"], role_text)
                if role is None:
                    self._err("questions", row, "role", f"“{role_text}” isn't a Question report role in Master.")
                    continue
            if p is None or not text or qtype is None:
                continue
            options = [o.strip() for o in str(r.get("options") or "").split("|") if o.strip()] or None
            body = self._model("questions", row, fields, QuestionIn, text=text, question_type=qtype, options=options,
                               required=True if required is None else required, allow_other=bool(other),
                               type_label=_text(r.get("type_label")), report_role=role)
            if body is not None:
                by_product.setdefault(p["id"], []).append((no if no is not None else 10_000 + index, row, body, p))
        for pid, items in by_product.items():
            for _, row, body, p in sorted(items, key=lambda x: (x[0], x[1])):
                if self._call("questions", row, fields, "POST", lambda o, i=pid: f"/products/{i}/questions",
                              add_question, product_id=pid, body=body) is not None:
                    self.counts["questions"] += 1
                    p["questions"] = p.get("questions", 0) + 1

    def _projects(self):
        from app.api.action_plans import ActionPlanBody
        from app.api.projects import ProjectIn, SetupStepIn, add_project_plan, create_project, project_setup_step

        plans: dict = {}
        for row, r in self.rows["plans"]:
            ref = _text(r.get("ref"))
            if not ref:
                self._err("plans", row, "ref", "Project Ref is required.")
            target = self._cell("plans", row, "target", r.get("target"), _whole, required=True)
            start = self._cell("plans", row, "start", r.get("start"), _date, required=True)
            end = self._cell("plans", row, "end", r.get("end"), _date, required=True)
            audience_text = _key(r.get("audience"))
            if audience_text not in AUDIENCE:
                self._err("plans", row, "audience", "Audience is Internal and External, Internal Only or External Only.")
            if ref:
                plans.setdefault(_key(ref), []).append({"row": row, "ok": bool(target and start and end and audience_text in AUDIENCE),
                                                        "body": {"target": target, "start_date": start, "end_date": end,
                                                                 "audience": AUDIENCE.get(audience_text), "notes": _text(r.get("notes"))}})
        fields = {"project_name": "Project Name", "description": "Description", "total_target": "Total Consumer Responses"}
        plan_fields = {"target": "Consumer Responses", "start_date": "Start Date", "end_date": "End Date",
                       "audience": "Audience", "notes": "Other Requirements"}
        for row, r in self.rows["projects"]:
            ref, name = _text(r.get("ref")), _text(r.get("name"))
            if not ref:
                self._err("projects", row, "ref", "Project Ref is required.")
            if not name:
                self._err("projects", row, "name", "Project Name is required.")
            total = self._cell("projects", row, "total", r.get("total"), _whole, required=True)
            p = self._product_of("projects", row, r.get("product"))
            if not ref:
                continue
            if _key(ref) in self.projects:
                self._err("projects", row, "ref", f"{ref} is on the Projects sheet twice (row {self.projects[_key(ref)]['row']}).")
                continue
            self.projects[_key(ref)] = {"row": row, "id": None}
            mine = plans.get(_key(ref), [])
            if not mine:
                self._err("projects", row, "ref", f"{ref} has no survey plan: add at least one on the Survey Plans sheet.")
            if p is None or not name or total is None or not mine:
                continue
            body = self._model("projects", row, fields, ProjectIn, project_name=name, description=_text(r.get("description")),
                               category_id=p["category"]["id"], product_id=p["id"], total_target=total, wizard=True)
            if body is None:
                continue
            # Add project: step 1 (details) -> 2 (survey plans) -> 3 (survey questions) -> Create project
            out = self._call("projects", row, fields, "POST", lambda o: "/org/projects", create_project, body=body)
            if out is None:
                continue
            pid = out["id"]
            self.projects[_key(ref)].update({"id": pid, "code": out.get("project_code"), "name": out.get("project_name"),
                                             "product": p["name"], "plans": 0})
            setup = lambda o, i=pid: f"/org/projects/{i}/setup"  # noqa: E731
            self._call("projects", row, {}, "PUT", setup, project_setup_step, project_id=pid, body=SetupStepIn(step=2))
            for plan in mine:
                if not plan["ok"]:
                    continue
                pbody = self._model("plans", plan["row"], plan_fields, ActionPlanBody, **plan["body"])
                if pbody is None:
                    continue
                if self._call("plans", plan["row"], plan_fields, "POST", lambda o, i=pid: f"/org/projects/{i}/plans",
                              add_project_plan, project_id=pid, body=pbody) is not None:
                    self.counts["plans"] += 1
                    self.projects[_key(ref)]["plans"] += 1
            self._call("projects", row, {}, "PUT", setup, project_setup_step, project_id=pid, body=SetupStepIn(step=3))
            done = self._call("projects", row, {}, "PUT", setup, project_setup_step, project_id=pid, body=SetupStepIn(step=None))
            self.projects[_key(ref)]["ready"] = bool(done and done.get("setup_step") is None)
        for ref, items in plans.items():
            if ref not in self.projects:
                for plan in items:
                    self._err("plans", plan["row"], "ref", "This Project Ref isn't on the Projects sheet.")

    # --- what was (or would be) created
    def summary(self) -> dict:
        cats = sorted(self.cats.values(), key=lambda c: (c["row"] is None, c["row"] or 0))
        products = sorted(self.products.values(), key=lambda p: p["row"])
        projects = [p for p in self.projects.values() if p.get("id")]
        return {
            "counts": {"categories": sum(1 for c in cats if c["new"]), "categories_reused": sum(1 for c in cats if not c["new"]),
                       "products": len(products), **self.counts, "projects": len(projects)},
            "categories": [{"id": c["id"], "name": c["name"], "code": c["code"], "new": c["new"]} for c in cats],
            "products": [{"id": p["id"], "name": p["name"], "sku": p["sku"], "category": p["category"]["name"],
                          "recipe": p.get("recipe"), "questions": p.get("questions", 0)} for p in products],
            "projects": [{"id": p["id"], "code": p.get("code"), "name": p.get("name"), "product": p.get("product"),
                          "plans": p.get("plans", 0), "ready_to_kick_off": bool(p.get("ready"))} for p in projects],
        }


def _session(factory) -> Session:
    """A session whose commits only flush (so all the endpoint calls form one transaction), and whose
    rollback (an endpoint answering a duplicate) marks the run as broken."""
    db = factory()
    db.commit = db.flush  # type: ignore[method-assign]
    return db


def execute(request, data: bytes, *, save: bool, session_factory=None) -> dict:
    """Checks (save=False) or imports (save=True) one file. Returns {"ok", "errors", "summary"}."""
    from app.database.database import SessionLocal

    try:
        rows = read_workbook(data)
    except _Invalid as e:
        return {"ok": False, "errors": e.problems.items, "summary": None}
    db = _session(session_factory or SessionLocal)
    run = Run(request, rows, db)

    def rollback():
        run.broken = True
        Session.rollback(db)

    db.rollback = rollback  # type: ignore[method-assign]
    try:
        run.run()
        if not any(rows.values()):
            run.problems.add("Instructions", None, None, "The file has no rows to import: fill in the sheets first.")
        ok = not run.problems and not run.broken
        summary = run.summary()
        if ok and save:
            Session.commit(db)
            _write_audit(request, run)
        else:
            Session.rollback(db)
        return {"ok": ok, "errors": run.problems.items, "summary": summary}
    except Exception:
        Session.rollback(db)
        raise
    finally:
        db.close()
        request.state.audit = {}  # the endpoints' notes: the import writes its own entries


def _write_audit(request, run: Run) -> None:
    """One audit entry per record, as the screens would have written (after the commit)."""
    from app.api.auth import client_address
    from app.services import audit

    account = getattr(request.state, "account", None)
    for method, path, note in run.audits:
        action, target_type, target_id, summary = audit.describe(method, path)
        audit.record(action=action, account=account, target_type=note.get("target_type") or target_type,
                     target_id=note.get("target_id") or target_id,
                     summary=f"{note.get('summary') or summary} (Excel setup)", details=note.get("details"),
                     method=method, path=path, status=200, ip=client_address(request),
                     request_id=getattr(request.state, "request_id", None))


def error_workbook(data: bytes, errors: list) -> bytes:
    """The uploaded file with each problem's cell (or row) highlighted and noted, and an Errors sheet."""
    wb = load_workbook(io.BytesIO(data), data_only=False, keep_vba=False)
    titles = {_key(n): n for n in wb.sheetnames}
    for e in errors:
        title = titles.get(_key(e.get("sheet")))
        if not title or not e.get("row"):
            continue
        ws = wb[title]
        headers = {_norm_header(c.value): c.column for c in ws[1] if c.value}
        col = headers.get(_key(e.get("column"))) if e.get("column") else None
        cells = [ws.cell(row=e["row"], column=col)] if col else [ws.cell(row=e["row"], column=c) for c in range(1, max(ws.max_column, 1) + 1)]
        for cell in cells:
            cell.fill = ERROR_FILL
        target = cells[0]
        old = target.comment.text + "\n" if target.comment else ""
        target.comment = Comment(old + e["message"], "ShelfVoice", width=320, height=110)
    if "Import Errors" in wb.sheetnames:
        del wb["Import Errors"]
    ws = wb.create_sheet("Import Errors", 0)
    for ci, head in enumerate(("Sheet", "Row", "Column", "Problem"), start=1):
        c = ws.cell(row=1, column=ci, value=head)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD_FILL
    for ri, e in enumerate(errors, start=2):
        for ci, v in enumerate((e.get("sheet"), e.get("row"), e.get("column"), e.get("message")), start=1):
            ws.cell(row=ri, column=ci, value=v)
    for letter, width in (("A", 22), ("B", 8), ("C", 26), ("D", 110)):
        ws.column_dimensions[letter].width = width
    wb.active = 0
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
