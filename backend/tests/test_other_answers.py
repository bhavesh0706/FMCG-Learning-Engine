"""Answer type "Other" (the Super Admin writes the answer type) and "Other (please specify)" on
choice questions (the respondent writes their own answer)."""

from conftest import _unique, auth, make_user, start_survey

from app.database.models import Category, Product, SurveyQuestion
from app.services.consolidation import build_stats


def _product(client, org):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Cat ")}).json()["id"]
    return client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Granola ")}).json()["id"]


def test_question_form_rules(client, db):
    org = make_user(db, role="client")
    pid = _product(client, org)
    url = f"/products/{pid}/questions"

    # "Other" needs its answer type written; it is answered in words.
    r = client.post(url, headers=auth(org), json={"text": "How old are you?", "question_type": "other"})
    assert r.status_code == 422 and "answer type" in r.text
    r = client.post(url, headers=auth(org), json={"text": "How old are you?", "question_type": "other", "type_label": " Age  in years "})
    assert r.status_code == 201, r.text
    q = r.json()
    assert (q["question_type"], q["type_code"], q["type_label"], q["allow_other"]) == ("text", "other", "Age in years", False)

    # Choice + "Other (please specify)": the options themselves may not hold "Other".
    body = {"text": "Where do you buy it?", "question_type": "single_choice", "allow_other": True}
    r = client.post(url, headers=auth(org), json={**body, "options": ["Shop", "Other"]})
    assert r.status_code == 422
    r = client.post(url, headers=auth(org), json={**body, "options": ["Shop", "Online"]})
    assert r.status_code == 201 and r.json()["allow_other"] is True and r.json()["type_label"] is None

    # A text question never keeps allow_other; changing away from "Other" drops the label.
    r = client.put(f"/questions/{q['id']}", headers=auth(org), json={"question_type": "text", "allow_other": True})
    assert r.status_code == 200 and r.json()["type_label"] is None and r.json()["allow_other"] is False


def test_respondents_can_write_an_other_answer(client, db):
    from app.database.models import User

    category = Category(name=_unique("Category "), is_active=1)
    db.add(category)
    db.commit()
    product = Product(category_id=category.id, name=_unique("Product "), is_active=1, min_responses=1)
    db.add(product)
    db.commit()
    qs = [
        SurveyQuestion(product_id=product.id, position=1, text="Where?", question_type="single_choice",
                       options=["Shop", "Online"], allow_other=1, required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=2, text="Which flavours?", question_type="multiple_choice",
                       options=["Honey", "Nut"], allow_other=1, required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=3, text="Pick one", question_type="single_choice",
                       options=["A", "B"], allow_other=0, required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=4, text="Age?", question_type="text", type_code="other",
                       type_label="Age in years", required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=5, text="Anything else?", question_type="text", required=0, is_active=1),
    ]
    db.add_all(qs)
    db.commit()
    person = make_user(db, name=_unique("Ishaan "))
    rid = start_survey(client, db.get(User, person.id), product)["response_id"]
    url = f"/surveys/responses/{rid}/answers"

    def put(*values):
        return client.put(url, headers=auth(person), json={"answers": [
            {"question_id": q.id, "value": v} for q, v in zip(qs, values)]})

    assert put("Other:", "Honey", "A", "31").status_code == 400            # Other left empty
    assert put("Shop", "Honey", "Other: C", "31").status_code == 400        # not offered on this question
    r = put("other:  Weekly  market ", "Nut | Other: Mango lime", "B", "31")
    assert r.status_code == 200, r.text
    saved = {a["question_id"]: a["value"] for a in r.json()["answers"]}
    assert saved[qs[0].id] == "Other: Weekly market"
    assert saved[qs[1].id] == "Nut | Other: Mango lime"
    # Answer type "Other" takes any answer: words, numbers, symbols or a mix.
    for anything in ("31", "4.5", "₹45.50 a pack, 2–3 times a week!", "Amul", "No idea"):
        r = put("Shop", "Honey", "A", anything)
        assert r.status_code == 200, r.text
        assert {a["question_id"]: a["value"] for a in r.json()["answers"]}[qs[3].id] == anything

    # The report counts them as one "Other" bar and lists their words.
    base = {"rating": None, "tone": "neutral", "aspects": [], "gender": None, "age": None, "location": None, "usage_period": None}
    report = build_stats([{**base, "answers": [
        {"question_id": 1, "question_text": "Where?", "question_type": "single_choice", "value": "Other: Weekly market"},
        {"question_id": 2, "question_text": "Which?", "question_type": "multiple_choice", "value": "Nut | Other: Mango"},
    ]}])
    by_id = {q["question_id"]: q for q in report["questions"]}
    assert by_id[1]["distribution"] == {"Other": 1} and by_id[1]["other_answers"] == ["Weekly market"]
    assert by_id[2]["distribution"] == {"Nut": 1, "Other": 1} and by_id[2]["other_answers"] == ["Mango"]


def test_a_template_keeps_its_other_question(client, db):
    """Saving a template keeps an "Other" question as Other, with its written answer type."""
    org = make_user(db, role="client")
    qs = [{"text": f"Question {i} about {{product}}?", "question_type": "rating"} for i in range(4)]
    qs.append({"text": "Where would you buy it?", "question_type": "other", "type_label": "Preferred Location"})
    made = client.post("/question-templates", headers=auth(org), json={"name": _unique("Other kept "), "questions": qs})
    assert made.status_code == 201, made.text
    last = made.json()["questions"][-1]
    assert (last["type_code"], last["type_label"]) == ("other", "Preferred Location")
    again = client.put(f"/question-templates/{made.json()['id']}", headers=auth(org), json={"name": made.json()["name"], "questions": qs})
    assert again.status_code == 200 and again.json()["questions"][-1]["type_code"] == "other"
