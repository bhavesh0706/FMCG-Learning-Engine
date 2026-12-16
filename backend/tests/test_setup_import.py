"""Excel bulk setup (api/setup_import.py): the template, the check, the import (all or nothing)."""
import io

from conftest import _unique, auth, day, make_user
from openpyxl import load_workbook

from app.database.models import (ActionPlan, AuditLog, Category, Product, Project, RecipeStandard, RecipeVersion,
                                 SurveyQuestion, SurveyRound)

URL = "/org/setup-import"

QUESTIONS = [
    ("How do you rate the taste?", "Rating 1–5", None),
    ("Would you buy it again?", "Yes / No", None),
    ("What did you like most?", "Text answer", None),
    ("Which pack size do you prefer?", "Single choice (one answer)", "Small | Medium | Large"),
    ("How do you rate the crunch?", "Rating 1–5", None),
]


def _template(client, org) -> bytes:
    r = client.get(f"{URL}/template", headers=auth(org))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    return r.content


def _fill(template: bytes, sheets: dict) -> bytes:
    """The template with rows added under the example row of each sheet."""
    wb = load_workbook(io.BytesIO(template))
    for title, rows in sheets.items():
        ws = wb[title]
        for i, values in enumerate(rows, start=3):
            for j, v in enumerate(values, start=1):
                ws.cell(row=i, column=j, value=v)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _setup(tag: str, *, category: str = None, plans=None, questions=QUESTIONS) -> dict:
    """A complete setup: one category, one product (code tag), its recipe, questions and a project."""
    cat = category or f"Imp Cat {tag}"
    sku = f"IMP-{tag}"
    plans = plans or [[f"P-{tag}", 30, day(1), day(10), "Internal Only", "Malls first"],
                      [f"P-{tag}", 20, day(5), day(20), None, None]]
    return {
        "Categories": [[cat, "Imported category"]],
        "Products": [[sku, f"Imp Product {tag}", cat, "Imported product"]],
        "Approved Ingredients": [[sku, "Peanuts"], [sku, "Salt"], [sku, "Chilli Powder"]],
        "Recipe Standards": [[sku, f"Peanuts share {tag}", "Ingredient usage % of the batch", "Peanuts", 90, None, None, None],
                             [sku, f"Must have salt {tag}", "Must contain an ingredient", "Salt", None, None, None, None]],
        "Recipe": [[sku, 100, "kg", "100 kg batch = 200 packets of 500 g", "Roast first"]],
        "Recipe Ingredients": [[sku, "Peanuts", 90, "kg", 120], [sku, "salt", 6, "kg", 20], [sku, "Chilli Powder", 4, "kg", None]],
        "Production Process": [[sku, 2, "Mix with the spices"], [sku, 1, "Roast the peanuts"]],
        "Survey Questions": [[sku, i, text, kind, opts, "Yes", None, None, None] for i, (text, kind, opts) in enumerate(questions, start=1)],
        "Projects": [[f"P-{tag}", f"Imp Project {tag}", sku, 50, "Imported project"]],
        "Survey Plans": plans,
    }


def test_template_lists_master_values_and_examples(client, db):
    org = make_user(db, role="client")
    wb = load_workbook(io.BytesIO(_template(client, org)))
    assert wb.sheetnames[0] == "Instructions"
    for title in ("Categories", "Products", "Approved Ingredients", "Recipe Standards", "Recipe", "Recipe Ingredients",
                  "Production Process", "Survey Questions", "Projects", "Survey Plans"):
        assert title in wb.sheetnames
    products = wb["Products"]
    assert [c.value for c in products[1]] == ["Product Code *", "Product Name *", "Category Name *", "Description"]
    assert products["A1"].comment is not None and "Required" in products["A1"].comment.text
    assert str(products["A2"].value).startswith("EXAMPLE")
    lists = wb["Lists"]
    assert lists.sheet_state == "hidden"
    values = [c.value for c in lists["B"]]  # question types, from Master
    assert "Rating 1–5" in values and "Yes / No" in values
    assert any(dv.formula1.startswith("=Lists!") for dv in wb["Survey Questions"].data_validations.dataValidation)


def test_a_valid_file_creates_everything_as_the_screens_do(client, db):
    org, tag = make_user(db, role="client"), _unique("A")
    data = _fill(_template(client, org), _setup(tag))
    files = {"file": ("setup.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}

    check = client.post(f"{URL}/check", headers=auth(org), files=files)
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["ok"] is True and body["errors"] == []
    c = body["summary"]["counts"]
    assert (c["categories"], c["products"], c["recipes"], c["standards"], c["questions"], c["projects"], c["plans"]) == (1, 1, 1, 2, 5, 1, 2)
    db.expire_all()
    assert db.query(Product).filter(Product.sku == f"IMP-{tag}").first() is None  # the check saved nothing

    done = client.post(URL, headers=auth(org), files=files)
    assert done.status_code == 201, done.text
    summary = done.json()["summary"]
    assert summary["projects"][0]["ready_to_kick_off"] is True

    db.expire_all()
    cat = db.query(Category).filter(Category.name == f"Imp Cat {tag}").one()
    assert cat.project_id and cat.description == "Imported category"
    product = db.query(Product).filter(Product.sku == f"IMP-{tag}").one()
    assert product.category_id == cat.id and product.approved_ingredients == ["Peanuts", "Salt", "Chilli Powder"]
    recipe = product.recipe
    assert recipe["batch_kg"] == 100 and recipe["batch_size"].startswith("100 kg batch")
    assert [i["name"] for i in recipe["ingredients"]] == ["Peanuts", "salt", "Chilli Powder"]
    assert recipe["process"] == "1. Roast the peanuts\n2. Mix with the spices" and recipe["notes"] == "Roast first"
    version = db.query(RecipeVersion).filter(RecipeVersion.product_id == product.id).one()
    assert version.version == 1 and version.recipe_code.startswith("RCP-")
    rules = db.query(RecipeStandard).filter(RecipeStandard.product_id == product.id).all()
    assert sorted(r.kind for r in rules) == ["ingredient_share", "required_ingredient"]
    questions = (db.query(SurveyQuestion).filter(SurveyQuestion.product_id == product.id, SurveyQuestion.is_active == 1)
                 .order_by(SurveyQuestion.position).all())
    assert [q.text for q in questions] == [q[0] for q in QUESTIONS]
    assert questions[3].question_type == "single_choice" and questions[3].options == ["Small", "Medium", "Large"]
    project = db.query(Project).filter(Project.product_id == product.id).one()
    assert project.project_code.startswith("PRJ-") and project.setup_step is None and project.total_target == 50
    assert project.product_version == 1
    plans = db.query(ActionPlan).filter(ActionPlan.project_id == project.id).order_by(ActionPlan.id).all()
    assert [p.target for p in plans] == [30, 20] and plans[0].audience == "internal" and plans[1].audience is None
    assert all(p.name.startswith("PLAN-") for p in plans) and plans[0].notes == "Malls first"
    assert all(p.round_id is None for p in plans)
    # Not kicked off: no survey round, until the Super Admin presses Kick Off (which works)
    assert db.query(SurveyRound).filter(SurveyRound.product_id == product.id).count() == 0
    # The audit log: the import, and one entry per record as the screens write them
    actions = {a for (a,) in db.query(AuditLog.action).filter(AuditLog.user_id == org.id).all()}
    assert {"setup.import", "category.create", "product.create", "question.create", "recipe.update"} <= actions
    kick = client.post(f"/org/projects/{project.id}/start", headers=auth(org), json={})
    assert kick.status_code == 200, kick.text


def test_existing_categories_are_reused_and_existing_codes_refused(client, db):
    org, tag = make_user(db, role="client"), _unique("B")
    cat = Category(name=f"Existing Cat {tag}", is_active=1)
    db.add(cat)
    db.commit()
    taken = Product(category_id=cat.id, name=f"Taken {tag}", sku=f"TAKEN-{tag}", is_active=1)
    db.add(taken)
    db.commit()
    sheets = _setup(tag, category=f"existing cat {tag}")  # another case: the same category
    files = {"file": ("s.xlsx", _fill(_template(client, org), sheets), "application/octet-stream")}
    r = client.post(URL, headers=auth(org), files=files)
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["counts"]["categories"] == 0 and r.json()["summary"]["counts"]["categories_reused"] == 1
    db.expire_all()
    assert db.query(Category).filter(Category.name.ilike(f"existing cat {tag}")).count() == 1
    assert db.query(Product).filter(Product.sku == f"IMP-{tag}").one().category_id == cat.id

    again = _setup(_unique("C"))
    again["Products"][0][0] = f"TAKEN-{tag}"
    files = {"file": ("s.xlsx", _fill(_template(client, org), again), "application/octet-stream")}
    body = client.post(f"{URL}/check", headers=auth(org), files=files).json()
    assert body["ok"] is False
    same = {"sheet": "Products", "row": 3, "column": "Product Code",
            "message": f"The product “Taken {tag}” (TAKEN-{tag}) already exists in the Existing Cat {tag} category."}
    assert same in body["errors"]

    # The whole setup of a product that already exists: that one problem, not one per row of every sheet.
    code = again["Products"][0][0]
    whole = _setup(_unique("E"))
    old = whole["Products"][0][0]
    for rows in whole.values():
        for r in rows:
            for i, v in enumerate(r):
                if v == old:
                    r[i] = code
    files = {"file": ("s.xlsx", _fill(_template(client, org), whole), "application/octet-stream")}
    body = client.post(f"{URL}/check", headers=auth(org), files=files).json()
    assert body["errors"] == [same], body["errors"]


def test_errors_name_the_sheet_row_and_column_and_nothing_is_saved(client, db):
    org, tag = make_user(db, role="client"), _unique("D")
    sheets = _setup(tag)
    sheets["Recipe Ingredients"].append([f"IMP-{tag}", "Peanuts", 1, "kg", None])             # twice in the recipe
    sheets["Recipe Standards"].append([f"IMP-{tag}", "Other", "No such type", None, None, None, None])
    sheets["Survey Questions"].append([f"IMP-{tag}", 6, "Pick one", "Single choice (one answer)", "Only one", None, None, None, None])
    sheets["Survey Plans"].append([f"P-{tag}", 5, "next week", day(3), None, None])            # not a date
    sheets["Products"].append([f"NEW-{tag}", "", f"Imp Cat {tag}", None])                     # no name
    files = {"file": ("s.xlsx", _fill(_template(client, org), sheets), "application/octet-stream")}
    r = client.post(URL, headers=auth(org), files=files)
    assert r.status_code == 400
    errors = r.json()["detail"]["errors"]
    where = {(e["sheet"], e["row"], e["column"]) for e in errors}
    assert ("Recipe Ingredients", 6, "Ingredient") in where
    assert ("Recipe Standards", 5, "Rule Type") in where
    assert ("Products", 4, "Product Name") in where
    assert ("Survey Plans", 5, "Start Date") in where
    assert any(e["sheet"] == "Survey Questions" and e["row"] == 8 and "2 to 8 options" in e["message"] for e in errors)
    db.expire_all()
    assert db.query(Category).filter(Category.name == f"Imp Cat {tag}").count() == 0
    assert db.query(Product).filter(Product.sku == f"IMP-{tag}").count() == 0

    marked = client.post(f"{URL}/errors", headers=auth(org), files=files)
    assert marked.status_code == 200
    wb = load_workbook(io.BytesIO(marked.content))
    assert wb.sheetnames[0] == "Import Errors" and wb["Import Errors"].max_row == len(errors) + 1
    assert wb["Recipe Standards"]["C5"].fill.fgColor.rgb.endswith("F8D7DA")
    assert wb["Recipe Standards"]["C5"].comment is not None


def test_a_business_rule_failure_undoes_the_whole_file(client, db):
    """Questions: a project needs 5-10. The check reports it on the project; nothing at all is saved."""
    org, tag = make_user(db, role="client"), _unique("E")
    sheets = _setup(tag, questions=QUESTIONS[:3])
    files = {"file": ("s.xlsx", _fill(_template(client, org), sheets), "application/octet-stream")}
    r = client.post(URL, headers=auth(org), files=files)
    assert r.status_code == 400
    errors = r.json()["detail"]["errors"]
    assert any(e["sheet"] == "Projects" and e["row"] == 3 and "survey questions" in e["message"] for e in errors)
    db.expire_all()
    assert db.query(Category).filter(Category.name == f"Imp Cat {tag}").count() == 0


def test_plan_rules_are_the_screens_rules(client, db):
    """A plan in the past, and plans above the project's total: the same messages as on the screen."""
    org, tag = make_user(db, role="client"), _unique("F")
    sheets = _setup(tag, plans=[[f"P-{tag}", 10, day(-3), day(3), None, None], [f"P-{tag}", 30, day(1), day(4), None, None],
                                [f"P-{tag}", 40, day(1), day(4), None, None]])
    files = {"file": ("s.xlsx", _fill(_template(client, org), sheets), "application/octet-stream")}
    errors = client.post(f"{URL}/check", headers=auth(org), files=files).json()["errors"]
    assert {"sheet": "Survey Plans", "row": 3, "column": "Start Date", "message": "The start date can't be in the past."} in errors
    assert any(e["sheet"] == "Survey Plans" and e["row"] == 5 and "50" in e["message"] for e in errors)
    db.expire_all()
    assert db.query(Product).filter(Product.sku == f"IMP-{tag}").count() == 0


def test_only_the_super_admin_and_only_xlsx(client, db):
    org, admin, person = make_user(db, role="client"), make_user(db, role="admin"), make_user(db, role="executive")
    template = _template(client, org)
    files = {"file": ("s.xlsx", template, "application/octet-stream")}
    assert client.get(f"{URL}/template", headers=auth(admin)).status_code == 403
    assert client.post(f"{URL}/check", headers=auth(admin), files=files).status_code == 403
    assert client.post(URL, headers=auth(person), files=files).status_code == 403
    bad = client.post(f"{URL}/check", headers=auth(org), files={"file": ("s.csv", b"a,b", "text/csv")})
    assert bad.status_code == 400 and ".xlsx" in bad.json()["detail"]
    fake = client.post(f"{URL}/check", headers=auth(org), files={"file": ("s.xlsx", b"not a zip", "application/octet-stream")})
    assert fake.status_code == 400
    empty = client.post(f"{URL}/check", headers=auth(org), files=files).json()  # only the example rows
    assert empty["ok"] is False and "no rows" in empty["errors"][0]["message"]
