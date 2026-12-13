"""
Next update requirements (PDF): recipe costing, standards, attachments, Recipe Master,
new question types, respondent details and masters, survey form approval, report
breakdowns, Excel / PowerPoint downloads, and the report review chain.
Everything goes through the real API.
"""

import io

import pytest

from conftest import _unique, auth, make_user, open_round, start_survey

from app.api.product_feedback import build_round_report
from app.api.video import save_feedback_record
from app.database.models import Product, SurveyQuestion, SurveyResponse

RECIPE = {"batch_size": "10 kg", "ingredients": [
    {"name": "Cocoa mass", "quantity": "6", "unit": "kg", "cost_per_kg": 500},
    {"name": "Sugar", "quantity": "3", "unit": "kg", "cost_per_kg": 45},
    {"name": "Cocoa butter", "quantity": "1000", "unit": "g", "cost_per_kg": 800},
]}


# ---------- 1. Recipe costing ----------

def test_cost_in_use_is_cost_per_kg_times_usage(client, db, admin, product):
    org = make_user(db, role="client")
    assert client.put(f"/products/{product.id}/recipe", headers=auth(org), json=RECIPE).status_code == 200
    c = client.get(f"/products/{product.id}/recipe", headers=auth(admin)).json()["costing"]
    rows = {r["name"]: r for r in c["ingredients"]}
    assert rows["Cocoa mass"]["usage_pct"] == 60.0 and rows["Cocoa mass"]["cost_in_use"] == 300.0  # 500 x 60%
    assert rows["Sugar"]["cost_in_use"] == 13.5 and rows["Cocoa butter"]["cost_in_use"] == 80.0
    assert c["cost_per_kg"] == 393.5 and c["batch_kg"] == 10.0 and c["batch_cost"] == 3935.0 and c["complete"] is True


# ---------- 2. Attachments and Steps ----------

def test_recipe_attachments(client, db, admin, product):
    org = make_user(db, role="client")
    files = {"file": ("process.pdf", b"%PDF-1.4 test", "application/pdf")}
    up = client.post(f"/products/{product.id}/recipe/attachments", headers=auth(org), files=files)
    assert up.status_code == 201, up.text
    aid = up.json()["id"]
    assert client.post(f"/products/{product.id}/recipe/attachments", headers=auth(admin), files=files).status_code == 403
    bad = client.post(f"/products/{product.id}/recipe/attachments", headers=auth(org), files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400
    listed = client.get(f"/products/{product.id}/recipe", headers=auth(admin)).json()["attachments"]
    assert [a["filename"] for a in listed] == ["process.pdf"]
    got = client.get(f"/recipe-attachments/{aid}/file", headers=auth(admin))
    assert got.status_code == 200 and got.content == b"%PDF-1.4 test"
    assert client.delete(f"/recipe-attachments/{aid}", headers=auth(org)).status_code == 200


# ---------- 3. Standards and the Recipe Master ----------

def test_standards_validate_recipes_and_show_in_the_recipe_master(client, db, admin, product):
    from conftest import end_live_surveys

    end_live_surveys(db)
    org = make_user(db, role="client")
    client.put(f"/products/{product.id}/recipe", headers=auth(org), json=RECIPE)
    rules = [
        # a scope is required: these check every recipe
        {"name": "Contains cocoa", "kind": "required_ingredient", "ingredient": "cocoa", "applies_to_all": True},
        {"name": "Sugar at most 25%", "kind": "ingredient_share", "ingredient": "sugar", "max_value": 25, "applies_to_all": True},
        {"name": "Cost per kg at most 500", "kind": "max_cost_per_kg", "max_value": 500, "applies_to_all": True},
        {"name": "Every ingredient costed", "kind": "costs_complete", "applies_to_all": True},
    ]
    ids = [client.post("/recipe-standards", headers=auth(org), json=r).json()["id"] for r in rules]
    assert client.post("/recipe-standards", headers=auth(admin), json=rules[0]).status_code == 403  # Super Admin only
    assert client.post("/recipe-standards", headers=auth(org), json={"name": "Bad rule", "kind": "ingredient_share", "ingredient": "x", "applies_to_all": True}).status_code == 400
    v = client.get(f"/products/{product.id}/recipe", headers=auth(admin)).json()["standards"]
    by_name = {r["name"]: r for r in v["results"]}
    assert by_name["Contains cocoa"]["passed"] and by_name["Every ingredient costed"]["passed"]
    assert not by_name["Sugar at most 25%"]["passed"] and "30.0%" in by_name["Sugar at most 25%"]["detail"]
    assert by_name["Cost per kg at most 500"]["passed"] and v["passed"] is False and v["failed_count"] == 1
    master = client.get("/recipes", headers=auth(org)).json()["recipes"]
    row = next(r for r in master if r["product_id"] == product.id)
    assert row["cost_per_kg"] == 393.5 and row["standards"]["failed_count"] == 1
    person = make_user(db)
    assert client.get("/recipes", headers=auth(person)).status_code == 403
    for i in ids:
        client.delete(f"/recipe-standards/{i}", headers=auth(org))


# ---------- 4 and 5. Survey types, respondent details, masters ----------

def test_masters_have_defaults_and_admins_manage_them(client, db, admin):
    person = make_user(db)
    m = client.get("/masters", headers=auth(person)).json()
    assert "SEC A" in [v["name"] for v in m["sec_class"]] and "Retailer" in [v["name"] for v in m["respondent_type"]]
    assert "Homemaker" in [v["name"] for v in m["occupation"]]
    name = _unique("Chef ")
    assert client.post("/admin/masters/occupation", headers=auth(admin), json={"name": name}).status_code == 201
    assert client.post("/admin/masters/occupation", headers=auth(person), json={"name": "Nope"}).status_code == 403
    assert name in [v["name"] for v in client.get("/masters", headers=auth(person)).json()["occupation"]]


def _with_new_questions(db, product):
    multi = SurveyQuestion(product_id=product.id, position=6, text="What do you like?", question_type="multiple_choice",
                           options=["Taste", "Price", "Pack"], required=0, is_active=1)
    pref = SurveyQuestion(product_id=product.id, position=7, text="Which sample do you prefer?", question_type="preference",
                          options=["Sample A", "Sample B"], required=0, is_active=1)
    db.add_all([multi, pref])
    db.commit()
    return multi, pref


def test_new_question_types_respondent_details_and_breakdowns(client, db, admin, product):
    org = make_user(db, role="client")
    made = client.post(f"/products/{product.id}/questions", headers=auth(org),
                       json={"text": "Pick everything you liked", "question_type": "multiple_choice", "options": ["A", "B", "C"]})
    assert made.status_code == 201
    pref = client.post(f"/products/{product.id}/questions", headers=auth(org), json={"text": "Which sample is better?", "question_type": "preference"})
    assert pref.status_code == 201 and pref.json()["options"] == ["Sample A", "Sample B"]
    for q in (made.json()["id"], pref.json()["id"]):
        client.delete(f"/questions/{q}", headers=auth(org))
    db.expire_all()  # the API changed the product in another session
    db.get(Product, product.id).questions_status = "approved"
    db.commit()
    multi, pref_q = _with_new_questions(db, product)
    person = make_user(db)
    rid = client.post("/surveys/respondents", headers=auth(person), json={
        "name": "Riya", "location": "Pune", "country": "India", "occupation": "Homemaker", "sec_class": "SEC B",
        "respondent_type": "Retailer", "consent_given": True}).json()
    assert rid["country"] == "India" and rid["sec_class"] == "SEC B" and rid["respondent_type"] == "Retailer"
    rnd = open_round(db, product)
    from conftest import assign

    assign(db, product, person)
    r = client.post("/surveys/responses", headers=auth(person), json={"product_id": product.id, "respondent_id": rid["id"], "audience": "internal"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    bad = client.put(f"/surveys/responses/{sid}/answers", headers=auth(person), json={"answers": [{"question_id": multi.id, "value": "Taste | Colour"}]})
    assert bad.status_code == 400
    ok = client.put(f"/surveys/responses/{sid}/answers", headers=auth(person), json={"answers": [
        {"question_id": multi.id, "value": "price|Taste"}, {"question_id": pref_q.id, "value": "Sample B"}]})
    assert ok.status_code == 200, ok.text
    stored = {a["question_id"]: a["value"] for a in ok.json()["answers"]}
    assert stored[multi.id] == "Price | Taste" and stored[pref_q.id] == "Sample B"
    save_feedback_record("a.m4a", __file__, 30, 1, 4.0, f"The customer liked the {product.name}.", f"{product.name} is nice", [], response_id=sid)
    db.expire_all()
    build_round_report(db, rnd.id)  # the analysis worker does this after every analysis
    from app.database.models import ConsolidatedReport

    rep = db.query(ConsolidatedReport).filter(ConsolidatedReport.round_id == rnd.id).order_by(ConsolidatedReport.id.desc()).first()
    b = rep.stats["breakdowns"]
    assert {"group": "Retailer"}.items() <= b["respondent_type"][0].items() and b["audience"][0]["group"] == "Internal"
    assert b["country"][0]["group"] == "India" and b["sec_class"][0]["group"] == "SEC B"
    qs = {q["question"]: q for q in rep.stats["questions"]}
    assert qs["What do you like?"]["distribution"] == {"Price": 1, "Taste": 1}
    assert qs["Which sample do you prefer?"]["distribution"] == {"Sample B": 1}
    # 6 and 7. Excel and PowerPoint downloads of the same report
    x = client.get(f"/product-feedback/{product.id}/export.xlsx", headers=auth(admin))
    assert x.status_code == 200, x.text
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Surveys", "Questions", "Breakdowns", "Findings"]
    survey_row = [c.value for c in wb["Surveys"][2]]
    assert survey_row[0] == sid and "Retailer" in survey_row and "Internal" in survey_row and "Price | Taste" in survey_row
    assert any(row[0].value == "Respondent type" and row[1].value == "Retailer" for row in wb["Breakdowns"].iter_rows(min_row=2))
    p = client.get(f"/product-feedback/{product.id}/export.pptx", headers=auth(org))
    assert p.status_code == 200
    from pptx import Presentation

    deck = Presentation(io.BytesIO(p.content))
    titles = [s.shapes[0].text_frame.text for s in deck.slides]
    assert product.name in titles[0] and "Key results" in titles and "By respondent type" in titles
    assert client.get(f"/product-feedback/{product.id}/export.xlsx", headers=auth(person)).status_code == 403


# ---------- 4. Survey form approval ----------

def test_the_super_admins_survey_questions_are_final(client, db, admin):
    """No Admin approval step: a new or changed survey form is usable at once by the
    survey persons assigned to the live round, and the approval endpoints are gone."""
    org = make_user(db, role="client")
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Chips "), "min_responses": 1}).json()["id"]
    for i in range(5):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": f"Question {i}?", "question_type": "text"})
    assert client.put(f"/products/{pid}/recipe", headers=auth(org), json=RECIPE).status_code == 200
    assert client.get(f"/products/{pid}", headers=auth(org)).json()["questions_status"] == "approved"
    assert client.post(f"/org/products/{pid}/rounds", headers=auth(org), json={"target": 5}).status_code == 201
    person = make_user(db)
    assert client.put(f"/admin/products/{pid}/executives", headers=auth(admin), json={"user_ids": [person.id]}).status_code == 200
    ids = lambda: {p["id"] for p in client.get("/products", headers=auth(person)).json()["products"]}  # noqa: E731
    assert pid in ids(), "usable as soon as the round is assigned"
    # While the survey collects, the questions are locked (like the recipe and its standards)
    more = client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": "One more question?", "question_type": "text"})
    assert more.status_code == 409 and more.json()["detail"]["code"] == "survey_ongoing"
    assert pid in ids()
    assert len(client.get(f"/products/{pid}/questions", headers=auth(person)).json()["questions"]) == 5
    for path in (f"/admin/products/{pid}/survey-form/approve", f"/admin/products/{pid}/survey-form/return"):
        assert client.post(path, headers=auth(admin), json={"note": "x"}).status_code == 404
    assert client.get("/admin/survey-forms", headers=auth(admin)).status_code == 404


# ---------- 9. Approvals: each feedback, then each survey's report (Admin -> Super Admin) ----------

def _feedback_id(db, sid):
    from app.database.models import FeedbackRecord

    return db.query(FeedbackRecord.id).filter(FeedbackRecord.response_id == sid).scalar()


@pytest.mark.manual_approval
def test_only_approved_feedback_and_approved_reports_reach_the_super_admin(client, db, admin, product):
    from app.database.models import SurveyRound

    person, org = make_user(db), make_user(db, role="client")
    s1 = start_survey(client, person, product)["response_id"]
    s2 = start_survey(client, person, product)["response_id"]
    save_feedback_record("a.m4a", __file__, 30, 1, 4.0, "Good.", "It was good.", [], response_id=s1)
    save_feedback_record("b.m4a", __file__, 30, 1, 2.0, "Too salty.", "Too salty.", [], response_id=s2)
    db.expire_all()
    survey = db.query(SurveyRound).filter(SurveyRound.product_id == product.id).one()

    # 1. Analyzed but not approved: in no report
    assert build_round_report(db, survey.id) is None
    mine = {s["response_id"]: s for s in client.get("/auth/me/surveys", headers=auth(person)).json()["surveys"]}
    assert mine[s1]["approval"] is None, "the survey person sees it is waiting for approval"
    assert client.post(f"/product-feedback/surveys/{s1}/approve", headers=auth(person)).status_code == 403
    ok = client.post(f"/product-feedback/surveys/{s1}/approve", headers=auth(admin))
    assert ok.status_code == 200 and ok.json()["approval"]["by"]
    assert client.post(f"/product-feedback/surveys/{s1}/approve", headers=auth(admin)).status_code == 409
    assert client.post(f"/product-feedback/surveys/{s2}/approve", headers=auth(admin)).status_code == 200
    report = build_round_report(db, survey.id)
    assert sorted(report.response_ids) == sorted([s1, s2])

    # 2. The report exists, but the Super Admin sees nothing until an Admin approves it
    seen = client.get(f"/org/products/{product.id}/report", headers=auth(org)).json()
    assert seen["report"] is None and seen["awaiting_approval"] is True
    assert all(s["response_id"] not in (s1, s2) for s in client.get("/org/surveys", headers=auth(org)).json()["surveys"])
    assert client.get(f"/feedback/{_feedback_id(db, s1)}", headers=auth(org)).status_code == 404
    assert client.get(f"/product-feedback/{product.id}/export.xlsx?round=1", headers=auth(org)).status_code == 404
    # ... and an Admin approves it only once the survey has ended
    queue = client.get("/admin/report-reviews", headers=auth(admin)).json()
    assert all(r["round_id"] != survey.id for r in queue["reports"])
    assert client.post(f"/admin/report-reviews/{survey.id}/approve", headers=auth(admin)).status_code == 409
    survey.status = "closed"
    db.commit()
    queue = client.get("/admin/report-reviews", headers=auth(admin)).json()
    row = next(r for r in queue["reports"] if r["round_id"] == survey.id)
    assert row["state"] == "waiting" and row["report_count"] == 2 and queue["counts"]["pending_admin"] >= 1
    assert client.post(f"/admin/report-reviews/{survey.id}/approve", headers=auth(org)).status_code == 403
    sent = client.post(f"/admin/report-reviews/{survey.id}/approve", headers=auth(admin))
    assert sent.status_code == 200 and sent.json()["state"] == "sent"
    assert client.post(f"/admin/report-reviews/{survey.id}/approve", headers=auth(admin)).status_code == 409

    # 3. Now the Super Admin sees the report and the feedback in it
    seen = client.get(f"/org/products/{product.id}/report", headers=auth(org)).json()
    assert seen["report"]["response_count"] == 2 and seen["awaiting_approval"] is False
    listed = {s["response_id"] for s in client.get("/org/surveys", headers=auth(org)).json()["surveys"]}
    assert {s1, s2} <= listed
    assert client.get(f"/org/surveys/{s1}", headers=auth(org)).json()["analysis"]["summary"] == "Good."
    assert client.get(f"/feedback/{_feedback_id(db, s1)}", headers=auth(org)).status_code == 200

    # 4. A later rejection changes the report: hidden again until the Admin approves the new one
    assert client.post(f"/product-feedback/surveys/{s2}/reject", headers=auth(admin), json={"reason": "Wrong product"}).status_code == 200
    build_round_report(db, survey.id)
    seen = client.get(f"/org/products/{product.id}/report", headers=auth(org)).json()
    assert seen["report"] is None and seen["awaiting_approval"] is True
    row = next(r for r in client.get("/admin/report-reviews", headers=auth(admin)).json()["reports"] if r["round_id"] == survey.id)
    assert row["state"] == "changed" and row["report_count"] == 1
    assert client.post(f"/admin/report-reviews/{survey.id}/approve", headers=auth(admin)).status_code == 200
    assert client.get(f"/org/products/{product.id}/report", headers=auth(org)).json()["report"]["response_count"] == 1


@pytest.mark.manual_approval
def test_a_restored_survey_waits_for_approval_again(client, db, admin, product):
    person = make_user(db)
    sid = start_survey(client, person, product)["response_id"]
    save_feedback_record("r.m4a", __file__, 30, 1, 3.5, "Fine.", "It was fine.", [], response_id=sid)
    assert client.post(f"/product-feedback/surveys/{sid}/approve", headers=auth(admin)).status_code == 200
    assert client.post(f"/product-feedback/surveys/{sid}/reject", headers=auth(admin), json={"reason": "Unclear"}).status_code == 200
    assert client.post(f"/product-feedback/surveys/{sid}/approve", headers=auth(admin)).status_code == 409, "restore it first"
    assert client.post(f"/product-feedback/surveys/{sid}/restore", headers=auth(admin)).status_code == 200
    db.expire_all()
    assert db.get(SurveyResponse, sid).approved_at is None


def test_downloads_open_with_a_token_link_for_the_mobile_app(client, db, admin, product):
    """The app opens downloads in the phone's browser: export and attachment links accept ?token=."""
    org = make_user(db, role="client")
    up = client.post(f"/products/{product.id}/recipe/attachments", headers=auth(org), files={"file": ("a.pdf", b"%PDF", "application/pdf")})
    token = auth(admin)["Authorization"].removeprefix("Bearer ")
    assert client.get(f"/recipe-attachments/{up.json()['id']}/file?token={token}").status_code == 200
    assert client.get(f"/recipes?token={token}").status_code == 401, "other routes still need the header"


def test_process_attachments_are_pdf_word_or_jpg_up_to_10_mb(client, db, product):
    org = make_user(db, role="client")
    url = f"/products/{product.id}/recipe/attachments"
    assert client.post(url, headers=auth(org), files={"file": ("sheet.xlsx", b"x", "application/vnd.ms-excel")}).status_code == 400
    big = client.post(url, headers=auth(org), files={"file": ("big.pdf", b"0" * (10 * 1024 * 1024 + 1), "application/pdf")})
    assert big.status_code == 400 and "10 MB" in big.json()["detail"]
    assert client.post(url, headers=auth(org), files={"file": ("photo.jpg", b"jpgdata", "image/jpeg")}).status_code == 201


def test_the_recipe_is_checked_against_its_standards_without_saving(client, db, product):
    org = make_user(db, role="client")
    client.post("/recipe-standards", headers=auth(org), json={"name": "Needs sugar", "kind": "required_ingredient",
                                                             "ingredient": "Sugar", "product_id": product.id})
    before = client.get(f"/products/{product.id}/recipe", headers=auth(org)).json()["recipe"]
    bad = client.post(f"/products/{product.id}/recipe/check", headers=auth(org),
                      json={"ingredients": [{"name": "Milk", "quantity": "100", "unit": "kg"}]})
    assert bad.status_code == 200, bad.text
    bad = bad.json()
    assert not bad["ok"] and bad["failed_standards"][0]["name"] == "Needs sugar"
    good = client.post(f"/products/{product.id}/recipe/check", headers=auth(org),
                       json={"ingredients": [{"name": "Sugar", "quantity": "100", "unit": "kg"}]}).json()
    assert good["ok"]
    assert client.get(f"/products/{product.id}/recipe", headers=auth(org)).json()["recipe"] == before, "nothing saved"
