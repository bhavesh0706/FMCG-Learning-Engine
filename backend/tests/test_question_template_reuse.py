"""Question templates reused at Add project: independent copies, product name filled in, originals kept."""

from conftest import _unique, auth, make_user

from app.database.models import QuestionTemplate, SurveyQuestion

QS = [("How would you rate the taste of {name}?", "rating", None), ("How spicy is {name} for you?", "single_choice", ["Too mild", "Just right", "Too spicy"]),
      ("What would you pay for a pack?", "single_choice", ["Rs 10", "Rs 15", "Rs 20"]), ("Would you buy it again?", "yes_no", None),
      ("What should we improve?", "text", None)]


def _product(client, org, name):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Cat ")}).json()["id"]
    return client.post("/products", headers=auth(org), json={"category_id": cid, "name": name}).json()["id"]


def _active(db, pid):
    db.expire_all()
    return db.query(SurveyQuestion).filter(SurveyQuestion.product_id == pid, SurveyQuestion.is_active == 1).order_by(SurveyQuestion.position).all()


def test_save_a_set_as_template_and_reuse_it_for_another_product(client, db):
    org = make_user(db, role="client")
    peanuts = _product(client, org, _unique("Masala Peanuts "))
    pname = client.get(f"/products/{peanuts}", headers=auth(org)).json()["name"]
    for text, kind, opts in QS:
        r = client.post(f"/products/{peanuts}/questions", headers=auth(org),
                        json={"text": text.format(name=pname), "question_type": kind, **({"options": opts} if opts else {})})
        assert r.status_code == 201, r.text
    t = client.post("/question-templates", headers=auth(org), json={"name": _unique("Snack taste test "), "from_product_id": peanuts})
    assert t.status_code == 201, t.text
    tpl = t.json()
    assert tpl["question_count"] == 5 and "{product}" in tpl["questions"][0]["text"], "the product name becomes {product}"
    # another product, another category: an independent copy with its own name
    noodles = _product(client, org, _unique("Masala Noodles "))
    nname = client.get(f"/products/{noodles}", headers=auth(org)).json()["name"]
    r = client.post("/question-templates/apply", headers=auth(org), json={"product_id": noodles, "template_id": tpl["id"]})
    assert r.status_code == 200 and r.json()["question_count"] == 5
    copied = _active(db, noodles)
    assert copied[0].text == f"How would you rate the taste of {nname}?" and copied[1].options == ["Too mild", "Just right", "Too spicy"]
    assert copied[1].question_type == "single_choice"
    # editing and removing the copies changes neither the template nor the original product
    client.put(f"/questions/{copied[0].id}", headers=auth(org), json={"text": "Changed for noodles?"})
    client.delete(f"/questions/{copied[4].id}", headers=auth(org))
    db.expire_all()
    assert db.get(QuestionTemplate, tpl["id"]).questions[0]["text"] == tpl["questions"][0]["text"]
    assert [q.text for q in _active(db, peanuts)][0] == f"How would you rate the taste of {pname}?"
    assert len(_active(db, noodles)) == 4


def test_replace_keeps_old_answers_add_respects_the_limit_and_products_are_sources(client, db, alice):
    org = make_user(db, role="client")
    src = _product(client, org, _unique("Dark Chocolate "))
    sname = client.get(f"/products/{src}", headers=auth(org)).json()["name"]
    for text, kind, opts in QS:
        client.post(f"/products/{src}/questions", headers=auth(org), json={"text": text.format(name=sname), "question_type": kind, **({"options": opts} if opts else {})})
    dst = _product(client, org, _unique("Milk Chocolate "))
    dname = client.get(f"/products/{dst}", headers=auth(org)).json()["name"]
    old = client.post(f"/products/{dst}/questions", headers=auth(org), json={"text": "Old question?", "question_type": "rating"}).json()
    # earlier products are offered as starting sets
    srcs = client.get("/question-templates/products", headers=auth(org), params={"exclude_product_id": dst}).json()["products"]
    assert any(p["id"] == src and p["question_count"] == 5 for p in srcs) and all(p["id"] != dst for p in srcs)
    # replace: the old question is deactivated (kept with its answers), the new ones read this product's name
    r = client.post("/question-templates/apply", headers=auth(org), json={"product_id": dst, "from_product_id": src, "replace": True})
    assert r.status_code == 200 and r.json()["question_count"] == 5
    db.expire_all()
    assert db.get(SurveyQuestion, old["id"]).is_active == 0, "replaced, not deleted"
    assert _active(db, dst)[0].text == f"How would you rate the taste of {dname}?"
    # add: 5 + 5 = 10 fits; 10 + 5 would not
    assert client.post("/question-templates/apply", headers=auth(org), json={"product_id": dst, "from_product_id": src, "replace": False}).json()["question_count"] == 10
    over = client.post("/question-templates/apply", headers=auth(org), json={"product_id": dst, "from_product_id": src, "replace": False})
    assert over.status_code == 400 and "at most 10" in over.json()["detail"]
    # survey persons can't use templates
    assert client.get("/question-templates", headers=auth(alice)).status_code == 403

def test_category_templates_are_offered_first_and_managed_by_category(client, db):
    """A template made for a category comes first for that category's products, then the general ones,
    then other categories'; a template can be created, moved to another category and removed."""
    org = make_user(db, role="client")
    bev = client.post("/categories", headers=auth(org), json={"name": _unique("Beverage ")}).json()["id"]
    snacks = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    questions = [{"text": "How would you rate the taste of {product}?", "question_type": "rating"},
                 {"text": "Would you buy {product} again?", "question_type": "yes_no"}]
    made = {}
    for key, cat in (("bev", bev), ("general", None), ("snacks", snacks)):
        r = client.post("/question-templates", headers=auth(org),
                        json={"name": _unique(f"{key} set "), "category_id": cat, "questions": questions})
        assert r.status_code == 201, r.text
        made[key] = r.json()
    assert made["bev"]["category_id"] == bev and made["general"]["category_id"] is None
    listed = client.get(f"/question-templates?category_id={bev}", headers=auth(org)).json()["templates"]
    mine = [t for t in listed if t["id"] in {m["id"] for m in made.values()}]
    assert [t["id"] for t in mine] == [made["bev"]["id"], made["general"]["id"], made["snacks"]["id"]]
    assert [t["relevance"] for t in mine] == ["category", "general", "other"]
    # move the snacks template to Beverage, then remove it
    r = client.put(f"/question-templates/{made['snacks']['id']}", headers=auth(org), json={"category_id": bev})
    assert r.status_code == 200 and r.json()["category_id"] == bev
    assert client.delete(f"/question-templates/{made['snacks']['id']}", headers=auth(org)).status_code == 200
    ids = {t["id"] for t in client.get("/question-templates", headers=auth(org)).json()["templates"]}
    assert made["snacks"]["id"] not in ids and made["bev"]["id"] in ids
    # applied to a Beverage product, {product} reads its name
    pid = client.post("/products", headers=auth(org), json={"category_id": bev, "name": _unique("Mango Lassi ")}).json()["id"]
    pname = client.get(f"/products/{pid}", headers=auth(org)).json()["name"]
    r = client.post("/question-templates/apply", headers=auth(org), json={"product_id": pid, "template_id": made["bev"]["id"]})
    assert r.status_code == 200, r.text
    assert _active(db, pid)[0].text == f"How would you rate the taste of {pname}?"


def test_questions_by_recipe_version_and_by_category(client, db):
    """An earlier recipe version that asked different questions is offered on its own (and can be
    applied); the same questions as now are not repeated. Each category offers one starting set."""
    from app.database.models import RecipeVersion, Respondent, SurveyAnswer, SurveyResponse, SurveyRound

    org = make_user(db, role="client")
    cat = client.post("/categories", headers=auth(org), json={"name": _unique("Cereals ")}).json()["id"]
    src = client.post("/products", headers=auth(org), json={"category_id": cat, "name": _unique("Corn Flakes ")}).json()["id"]
    sname = client.get(f"/products/{src}", headers=auth(org)).json()["name"]
    old = [client.post(f"/products/{src}/questions", headers=auth(org),
                       json={"text": f"Old question {i} about {sname}?", "question_type": "rating"}).json() for i in range(5)]
    # Survey 1 (recipe v1) asked the old questions
    db.add_all([RecipeVersion(product_id=src, version=1), RecipeVersion(product_id=src, version=2)])
    rnd = SurveyRound(product_id=src, number=1, recipe_version=1, target=5, status="closed")
    who = Respondent(name="Test consumer")
    db.add_all([rnd, who])
    db.flush()
    resp = SurveyResponse(product_id=src, respondent_id=who.id, round_id=rnd.id, status="submitted")
    db.add(resp)
    db.flush()
    db.add_all([SurveyAnswer(response_id=resp.id, question_id=q["id"], question_text=q["text"], question_type="rating") for q in old])
    db.commit()
    # Recipe v2 has new questions
    r = client.post("/question-templates/apply", headers=auth(org), json={"product_id": src, "template_id": client.post(
        "/question-templates", headers=auth(org), json={"name": _unique("v2 set "), "questions": [
            {"text": f"New question {i} about {{product}}?", "question_type": "yes_no"} for i in range(5)]}).json()["id"]})
    assert r.status_code == 200, r.text
    listed = client.get(f"/question-templates/products?category_id={cat}", headers=auth(org)).json()["products"]
    mine = next(p for p in listed if p["id"] == src)
    assert [(v["version"], v["current"]) for v in mine["versions"]] == [(2, True), (1, False)]
    assert mine["versions"][1]["questions"][0]["text"] == f"Old question 0 about {sname}?"
    # applying recipe v1's questions to another product of the category
    dst = client.post("/products", headers=auth(org), json={"category_id": cat, "name": _unique("Choco Flakes ")}).json()["id"]
    dname = client.get(f"/products/{dst}", headers=auth(org)).json()["name"]
    r = client.post("/question-templates/apply", headers=auth(org), json={"product_id": dst, "from_product_id": src, "from_version": 1})
    assert r.status_code == 200, r.text
    assert _active(db, dst)[0].text == f"Old question 0 about {dname}?"
    bad = client.post("/question-templates/apply", headers=auth(org), json={"product_id": dst, "from_product_id": src, "from_version": 7})
    assert bad.status_code == 404
    # By category: this category first, its latest product with questions (other than dst itself)
    cats = client.get(f"/question-templates/categories?product_id={dst}", headers=auth(org)).json()["categories"]
    assert cats[0]["id"] == cat and cats[0]["source_kind"] == "product" and cats[0]["source_id"] == src
    assert "{product}" in cats[0]["questions"][0]["text"]
