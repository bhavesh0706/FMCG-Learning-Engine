"""
Custom reports from a prompt: plan (AI, or keywords when the AI is unavailable, as in
these tests), validation, real-data files, cross-product, access.
"""

import io
import json

import pytest
from conftest import _unique, auth, make_user, open_round, start_survey

from app.api.video import save_feedback_record
from app.database.models import Category, Product, Respondent, SurveyQuestion, SurveyResponse, SurveyRound


def _product(db, name, category):
    p = Product(category_id=category.id, name=name, is_active=1)
    db.add(p)
    db.commit()
    for pos in range(1, 6):
        db.add(SurveyQuestion(product_id=p.id, position=pos, text=f"Question {pos}?", question_type="text", required=1, is_active=1))
    db.commit()
    return p


def _survey(client, db, person, product, city, rtype, rating, text):
    rid = start_survey(client, person, product)["response_id"]
    resp = db.get(SurveyResponse, rid)
    who = db.get(Respondent, resp.respondent_id)
    who.location, who.respondent_type, who.country = city, rtype, "India"
    db.commit()
    save_feedback_record("a.m4a", __file__, 40, 1, rating, text, text, [], response_id=rid)
    db.expire_all()
    return rid


@pytest.fixture()
def data(client, db):
    cat = Category(name=_unique("Cereals "), is_active=1)
    db.add(cat)
    db.commit()
    flakes = _product(db, _unique("Crunchy Flakes "), cat)
    oats = _product(db, _unique("Morning Oats "), cat)
    person = make_user(db)
    city = _unique("Pune")
    r1 = [_survey(client, db, person, flakes, city, "Retailer", 4.0, f"{flakes.name} is crunchy"),
          _survey(client, db, person, flakes, "Delhi", "End consumer", 3.0, f"{flakes.name} is too sweet")]
    db.query(SurveyRound).filter(SurveyRound.product_id == flakes.id).update({"status": "closed"})
    db.commit()
    open_round(db, flakes, number=2)
    r2 = [_survey(client, db, person, flakes, city, "Retailer", 5.0, f"{flakes.name} round two"),
          _survey(client, db, person, flakes, city, "End consumer", 2.0, f"{flakes.name} round two too sweet")]
    _survey(client, db, person, oats, city, "Retailer", 4.5, f"{oats.name} is filling")
    # Each survey's report, as the worker builds it (approved for the Super Admin by conftest).
    from app.api.product_feedback import build_round_report

    for (round_id,) in db.query(SurveyRound.id).filter(SurveyRound.product_id.in_([flakes.id, oats.id])):
        build_round_report(db, round_id)
    return {"flakes": flakes, "oats": oats, "city": city, "r1": r1, "r2": r2}


def test_a_prompt_for_one_product_filters_compares_rounds_and_limits_slides(client, db, admin, data):
    flakes, city = data["flakes"], data["city"]
    prompt = f"5 slides about concerns, only retailers in {city}, compare round 1 and round 2"
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": prompt, "format": "pptx", "product_ids": [flakes.id]})
    assert r.status_code == 200, r.text
    body = r.json()
    plan = body["plan"]
    assert body["planned_by"] == "keywords"  # no AI service in the tests
    assert plan["product_ids"] == [flakes.id] and plan["rounds"] == [1, 2] and plan["compare_rounds"]
    assert plan["filters"]["respondent_types"] == ["Retailer"] and plan["filters"]["cities"] == [city]
    assert plan["max_slides"] == 5 and plan["focus"] == "negative"
    # real numbers: one retailer from that city in each round
    assert [b["surveys"] for b in body["blocks"]] == [1, 1] and body["surveys"] == 2
    assert "surveys compared" in body["summary"] and "Retailer" in body["summary"]
    f = client.get(f"/reports/file/{body['request_id']}", headers=auth(admin))
    assert f.status_code == 200
    from pptx import Presentation

    deck = Presentation(io.BytesIO(f.content))
    assert 2 <= len(deck.slides) <= 5
    texts = [" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in deck.slides]
    assert any("CONCERNS" in t or "COMPARISON" in t for t in texts), "the designed deck labels each slide (kicker)"


def test_cross_product_prompts_use_the_real_numbers(client, db, admin, data):
    org = make_user(db, role="client")
    r = client.post("/reports/plan", headers=auth(org), json={"prompt": "compare all products in the latest round", "format": "pptx"})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert {data["flakes"].id, data["oats"].id} <= set(plan["product_ids"]) and "comparison" in plan["sections"]
    blocks = {b["label"]: b["surveys"] for b in r.json()["blocks"]}
    assert blocks[f"{data['flakes'].name} · Survey 2"] == 2 and blocks[f"{data['oats'].name} · Survey 1"] == 1
    f = client.get(f"/reports/file/{r.json()['request_id']}", headers=auth(org))
    from pptx import Presentation

    deck = Presentation(io.BytesIO(f.content))
    comparison = next(s for s in deck.slides if any(sh.has_text_frame and sh.text_frame.text == "COMPARISON" for sh in s.shapes))
    tables = [sh.table for sh in comparison.shapes if sh.has_table]
    if tables:  # more than 4 products / surveys: a ranked table
        t = tables[0]
        shown = {t.cell(r, 0).text: t.cell(r, 1).text for r in range(1, len(t.rows))}
    else:  # 2–4: columns, each with its consumers
        texts = [sh.text_frame.text for sh in comparison.shapes if sh.has_text_frame]
        names = {**{label.split(" · ")[0]: label for label in blocks}, **{label: label for label in blocks}}
        shown = {names[t]: texts[texts.index("Consumers", i) + 1] for i, t in enumerate(texts) if t in names}
    # each product / survey shown has its real number of consumers
    assert shown and all(blocks[label] == int(count) for label, count in shown.items())


def test_prompts_are_for_powerpoint_only(client, db, admin, data):
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": "everything", "format": "xlsx", "product_ids": [data["flakes"].id]})
    assert r.status_code == 422


def test_an_empty_prompt_is_the_standard_report(client, db, admin, data):
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": "", "format": "pptx", "product_ids": [data["flakes"].id], "round": 1})
    body = r.json()
    assert body["planned_by"] == "standard" and body["plan"]["rounds"] == [1] and body["surveys"] == 2
    assert len(body["plan"]["sections"]) >= 10


def test_an_ai_plan_is_checked_against_what_exists(client, db, admin, data, monkeypatch):
    monkeypatch.setattr("app.services.custom_reports._llm_plan", lambda *a, **k: {
        "product_ids": [data["flakes"].id, 999999], "rounds": "latest",
        "filters": {"cities": ["Atlantis"], "respondent_types": ["retailer"]}, "sections": ["kpis", "made_up"], "max_slides": 500})
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": "anything for retailers in Atlantis", "format": "pptx",
                                                                  "product_ids": [data["flakes"].id]})
    body = r.json()
    assert body["planned_by"] == "ai" and body["plan"]["product_ids"] == [data["flakes"].id]
    assert body["plan"]["filters"]["cities"] == [] and body["plan"]["filters"]["respondent_types"] == ["Retailer"]
    assert body["plan"]["sections"] == ["kpis"] and body["plan"]["max_slides"] == 40
    assert any("Atlantis" in w for w in body["warnings"])


def test_access(client, db, admin, data):
    person = make_user(db)
    assert client.post("/reports/plan", headers=auth(person), json={"prompt": "", "format": "pptx", "product_ids": [data["flakes"].id]}).status_code == 403
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": "", "format": "pptx", "product_ids": [data["flakes"].id]})
    other = make_user(db, role="admin")
    assert client.get(f"/reports/file/{r.json()['request_id']}", headers=auth(other)).status_code == 404
    assert client.get("/reports/options", headers=auth(admin)).json()["products"]

# ---------------------------------------------------------------- a request's PowerPoint: the content model and layouts

MASALA_RECIPE = {"batch_size": "100 kg", "ingredients": [
    {"name": "Peanuts", "quantity": "90", "unit": "kg", "cost_per_kg": 120},
    {"name": "Salt", "quantity": "1.5", "unit": "kg", "cost_per_kg": 20},
    {"name": "Oil", "quantity": "4", "unit": "kg", "cost_per_kg": 140},
    {"name": "Spice mix", "quantity": "4.5", "unit": "kg", "cost_per_kg": 300}]}
MASALA_REQUEST = ("Make exactly 4 slides. Slide 2 is called \"Top 2 Complaints\" and shows only salt balance and pack quantity, "
                  "written as counts like \"2 of 5\". Slide 3 is called \"Recipe Changes\" with the cost impact per kg. "
                  "Use counts instead of percentages everywhere.")
LONG = ("Consumers repeatedly said the masala coating was uneven across the pack and wanted a stronger, more even spice "
        "level in every single bite, especially in the larger family packs bought for evening tea with guests ") * 2
HINDI = "मसाला मूंगफली का स्वाद बहुत अच्छा है लेकिन नमक थोड़ा कम है"
SHOPS = ["Kirana", "Supermarket", "Online", "Petrol pump", "Railway station", "Cinema", "Office canteen", "College"]


def _proposed():
    import copy

    new = copy.deepcopy(MASALA_RECIPE)
    new["ingredients"][1]["quantity"], new["ingredients"][2]["quantity"] = "2", "3"
    return new


def _masala(with_cost=True):
    """One survey of Masala Peanuts: 5 consumers, 3.88 average, four questions (a 1–5 scale, 8 shops, 2 samples,
    one answer everyone gave) and a consumer report recommending salt 1.5 -> 2 kg and oil 4 -> 3 kg."""
    from types import SimpleNamespace

    questions = [
        {"question_id": 1, "question": "How would you rate the overall taste?", "type": "rating", "answered": 5,
         "distribution": {"1": 0, "2": 0, "3": 1, "4": 3, "5": 1}, "average": 3.8},
        {"question_id": 2, "question": "Where do you buy snacks?", "type": "choice", "answered": 5,
         "distribution": {s: 2 if i == 0 else 1 for i, s in enumerate(SHOPS)}},
        {"question_id": 3, "question": "Which sample do you prefer?", "type": "choice", "answered": 5,
         "distribution": {"Sample A": 3, "Sample B": 2}},
        {"question_id": 4, "question": "How often do you eat it?", "type": "choice", "answered": 5, "distribution": {"Weekly": 5}}]
    stats = {"response_count": 5, "overall_rating": 3.88, "sentiment_distribution": {"positive": 3, "mixed": 2, "negative": 0},
             "rating_distribution": {"3": 1, "4": 3, "5": 1}, "questions": questions, "breakdowns": {},
             "aspects": [{"name": "Texture", "customers": 2, "positive": 0, "negative": 2, "evidence": ["a bit hard"]},
                         {"name": "Taste", "customers": 3, "positive": 2, "negative": 1, "evidence": []},
                         {"name": "Quantity", "customers": 1, "positive": 0, "negative": 1, "evidence": []},
                         {"name": "Saltiness", "customers": 1, "positive": 0, "negative": 1, "evidence": []},
                         {"name": "Oiliness", "customers": 1, "positive": 0, "negative": 1, "evidence": []}]}
    narrative = {"recipe_recommendations": [
        {"change": "Increase salt from 1.5 kg to 2 kg", "ingredient": "Salt", "reason": "Not salty enough", "customers": 1},
        {"change": "Reduce oil from 4 kg to 3 kg", "ingredient": "Oil", "reason": "Too oily", "customers": 1}]}
    product = SimpleNamespace(id=-1, name="Masala Peanuts", category_id=None, description="", recipe=MASALA_RECIPE)
    return {"product": product, "rounds": [], "label": "Masala Peanuts · Survey 1", "items": [], "stats": stats,
            "narrative": narrative, "report": object() if with_cost else None, "pairs": [], "people": {}}


@pytest.fixture()
def masala(db, monkeypatch):
    from app.services import recipe_economics as RE

    monkeypatch.setattr(RE, "report_cost_comparison",
                        lambda db, rep: {**RE.compare(MASALA_RECIPE, _proposed(), {}), "recipe_version": 1, "applied": []})

    def make(with_cost=True):
        from app.services.report_composer import data_pack

        blocks = [_masala(with_cost)]
        pack, refs = data_pack(db, {"title": "Masala Peanuts"}, blocks)
        return blocks, pack, refs
    return make


def _outline(pack, refs, slides, request=MASALA_REQUEST, **extra):
    """check_outline on what a fake AI (generate) answered."""
    from app.services.report_composer import check_outline, compose_outline

    raw = json.dumps({"title": "Masala Peanuts – What to Fix Next", "slides": slides, **extra})
    return check_outline(compose_outline(request, {}, pack, generate=lambda *a, **k: raw), pack, refs, request)


def _render(blocks, refs, outline):
    from pptx import Presentation

    from app.services.report_composer import render_outline

    deck = Presentation(io.BytesIO(render_outline({"title": "Masala Peanuts"}, blocks, outline, refs)))
    texts = [" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in deck.slides]
    return deck, texts


def _layouts(outline):
    return [s["layout"] for s in outline["slides"]]


def _chart_xml(slide) -> str:
    from lxml import etree

    return " ".join(etree.tostring(sh.chart._chartSpace, encoding="unicode") for sh in slide.shapes if sh.has_chart)


def _problems(prs) -> list:
    """Shapes off the slide, text under 11 pt, text taller than its box, cards on top of each other."""
    from itertools import combinations

    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE

    from app.services.pptx_design import text_lines

    inch = 914400
    out = []
    for i, s in enumerate(prs.slides, 1):
        cards = []
        for sh in s.shapes:
            decoration = sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.auto_shape_type == MSO_SHAPE.OVAL and not sh.text_frame.text
            if decoration:  # the cover's circles bleed off the edge on purpose
                continue
            if sh.left < 0 or sh.top < 0 or sh.left + sh.width > prs.slide_width + 9525 or sh.top + sh.height > prs.slide_height + 9525:
                out.append(f"slide {i}: {sh.name} is off the slide")
            if sh.has_text_frame and sh.text_frame.text.strip():
                runs = [r for p in sh.text_frame.paragraphs for r in p.runs if r.text.strip() and r.font.size]
                if any(r.font.size.pt < 11 for r in runs):
                    out.append(f"slide {i}: text under 11 pt: {sh.text_frame.text[:40]!r}")
                if runs and sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX:
                    size = max(r.font.size.pt for r in runs)
                    need = text_lines(sh.text_frame.text, sh.width / inch, size, any(r.font.bold for r in runs)) * size * 1.2 / 72
                    if need > sh.height / inch + 0.12:
                        out.append(f"slide {i}: text overflows its box: {sh.text_frame.text[:40]!r}")
            if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE \
                    and sh.width > 1.5 * inch and sh.height > 0.9 * inch:
                cards.append(sh)
        for a, b in combinations(cards, 2):
            ox = min(a.left + a.width, b.left + b.width) - max(a.left, b.left)
            oy = min(a.top + a.height, b.top + b.height) - max(a.top, b.top)
            inside = all(getattr(x, k) >= getattr(y, k) for k in ("left", "top") for x, y in ((a, b), (b, a)) if x is a) and \
                a.left + a.width <= b.left + b.width and a.top + a.height <= b.top + b.height
            inside = inside or (b.left >= a.left and b.top >= a.top and b.left + b.width <= a.left + a.width
                                and b.top + b.height <= a.top + a.height)
            if ox > 0.02 * inch and oy > 0.02 * inch and not inside:
                out.append(f"slide {i}: {a.name} and {b.name} overlap")
    return out


@pytest.mark.parametrize("n", [1, 2, 4, 8])
@pytest.mark.parametrize("long", [False, True])
def test_every_layout_stays_inside_the_slide(n, long):
    from pptx import Presentation

    from app.services.pptx_design import CH, CW, CX, CY, Deck

    words = LONG if long else "Salt balance"
    detail = LONG if long else "Raised in the interviews"
    deck = Deck(footer=words)
    deck.cover(LONG if long else "Masala Peanuts", words, [(f"{i} of 5", words[:30]) for i in range(min(n, 3))], "07 December 2026")
    deck.divider(words, LONG if long else "Masala Peanuts", words)

    def frame():
        return deck.frame(words[:60], LONG if long else "Salt balance is the main concern", chip="Masala Peanuts",
                          tag="Directional · n = 5", source=words)

    points = [{"headline": f"{i + 1}. {words}", "detail": detail, "chip": "1 of 5 consumers · interviews",
               "tone": ("pos", "neg", "mix", None)[i % 4]} for i in range(n)]
    deck.point_cards(frame(), points)
    deck.big_numbers(frame(), [{"value": "3.9 / 5", "label": words, "chip": "Average of 5 consumers"} for _ in range(n)])
    s = frame()
    deck.chart_takeaways(s, lambda x, y, w, h: deck.bar_chart(s, x, y, w, h, [f"{i} {words}" for i in range(n)], list(range(1, n + 1)),
                                                              horizontal=True), points[:3])
    deck.before_after(frame(), [{"name": words, "before": "1.5 kg", "after": "2 kg", "direction": "Increase", "detail": detail,
                                 "chip": "Recipe v1 · Step 5"} for _ in range(n)],
                      [("Cost per kg", "Rs 136.18 → Rs 135.45", "−Rs 0.73")] * min(n, 3))
    deck.comparison(frame(), [{"name": words, "value": "4.2 / 5", "value_label": "average rating", "leader": i == 0,
                               "metrics": [("Consumers", "5"), ("Positive", "3 of 5")]} for i in range(n)])
    deck.quotes(frame(), [{"text": HINDI if i % 2 else LONG if long else "Crunchy and fresh", "original": HINDI if i == 0 else "",
                           "who": words, "tone": "pos", "tone_label": "Positive"} for i in range(n)])
    deck.statement(frame(), LONG if long else "Run Survey 2 with more consumers", [(words, "pos")] * min(n, 3))
    deck.action_plan(frame(), [{"headline": words, "detail": detail, "owner": "Recipe team", "priority": "High",
                                "measure": "Fewer salt complaints"} for _ in range(n)])
    deck.table(frame(), CX, CY, CW, ["Aspect", "Consumers"], [[words, "1 of 5"]] * n, h=CH)
    deck.unavailable(frame(), [words] * n)
    buf = io.BytesIO()
    deck.save(buf)
    prs = Presentation(io.BytesIO(buf.getvalue()))
    assert len(prs.slides) == 12
    assert _problems(prs) == []
    # the fonts render Devanagari: every run names a script font for it
    run = next(r for s in prs.slides for sh in s.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs
               if HINDI[:5] in r.text)
    assert run._r.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}cs") is not None


def test_the_layout_follows_the_content(masala):
    blocks, pack, refs = masala()
    outline, _ = _outline(pack, refs, [
        # 2 table rows -> cards (the request didn't ask for a table)
        {"layout": "table", "kicker": "Top 2 Complaints", "data": "B1.concerns", "rows": ["salt balance", "pack quantity"]},
        # one sentence -> a statement, never a lone card
        {"layout": "cards", "kicker": "Next Step", "points": [{"headline": "Run Survey 2 with more consumers before launch",
                                                                 "proof": {"ref": "B1.kpis", "item": "responses"}}]},
        # many answers -> a chart
        {"layout": "cards", "kicker": "Where they buy", "data": "B1.q2"},
        # one answer everyone gave -> a big number
        {"layout": "chart", "kicker": "How often", "data": "B1.q4"},
        # before and after values -> before -> after
        {"layout": "cards", "kicker": "Recipe Changes", "points": [
            {"headline": "More salt", "proof": {"ref": "B1.recipe_changes", "item": "Salt"}},
            {"headline": "Less oil", "proof": {"ref": "B1.recipe_changes", "item": "Oil"}}]},
        # one step -> a statement
        {"layout": "actions", "kicker": "Next", "steps": [{"headline": "test the new salt level"}]},
    ], request="a deck about the complaints")
    assert _layouts(outline) == ["cards", "statement", "chart", "big_numbers", "before_after", "statement"]
    assert outline["slides"][0]["rows"] == ["Saltiness", "Quantity"]
    assert outline["slides"][5]["statement"] == "Test the new salt level"
    # more points than a grid holds -> a table
    many = [{"headline": a, "proof": {"ref": "B1.concerns", "item": a}} for a in ("Texture", "Taste", "Quantity", "Saltiness", "Oiliness")]
    many += [{"headline": s, "proof": {"ref": "B1.q2", "item": s}} for s in SHOPS[:3]]
    outline, _ = _outline(pack, refs, [{"layout": "cards", "kicker": "Everything", "points": many}], request="everything")
    assert _layouts(outline) == ["table"]
    deck, _ = _render(blocks, refs, outline)
    assert _problems(deck) == []


def test_proof_chips_are_built_from_the_data_and_unproven_points_are_dropped(masala):
    from app.services.report_composer import resolve_proof

    blocks, pack, refs = masala()
    assert resolve_proof({"ref": "B1.concerns", "item": "salt balance"}, refs, True)["chip"] == "1 of 5 consumers · interviews"
    assert resolve_proof({"ref": "B1.q3", "item": "Sample A"}, refs, True)["chip"] == "3 of 5 consumers · Q3"
    assert resolve_proof({"ref": "B1.recipe_changes", "item": "cost"}, refs)["chip"] == "Cost comparison"
    assert resolve_proof({"ref": "B1.recipe", "item": "Salt"}, refs)["chip"].startswith("Recipe")
    # the AI's near misses: an aspect under the wrong id, a question's "average" (or its value)
    assert resolve_proof({"ref": "B1.kpis", "item": "Oiliness"}, refs)["ref"] == "B1.concerns"
    assert resolve_proof({"ref": "B1.aspects", "item": "Texture"}, refs)["ref"] == "B1.concerns"
    assert resolve_proof({"ref": "B1.questions", "item": "B1.q3"}, refs)["chip"] == "n = 5 · Q3"
    assert resolve_proof({"ref": "B1.q1", "item": "average"}, refs)["value"] == "3.8"
    assert resolve_proof({"ref": "B1.q1", "item": "3.8"}, refs)["chip"] == "n = 5 · Q1"
    assert resolve_proof({"ref": "B1.concerns", "item": "Moon dust"}, refs) is None
    # a number is an exact answer ("4") or the average, never the closest answer ("4.7" isn't "4")
    assert resolve_proof({"ref": "B1.q1", "item": "4"}, refs, True)["chip"] == "3 of 5 consumers · Q1"
    assert resolve_proof({"ref": "B1.q1", "item": "4.7"}, refs) is None
    assert resolve_proof({"ref": "B9.likes", "item": "Taste"}, refs) is None

    outline, warnings = _outline(pack, refs, [{"layout": "cards", "kicker": "Top 2 Complaints", "points": [
        {"headline": "Salt balance is off", "detail": "Some want more salt", "proof": {"ref": "B1.concerns", "item": "Saltiness"}},
        {"headline": "Packs feel light", "detail": "Wanted more in the pack", "proof": {"ref": "B1.concerns", "item": "Quantity"}},
        {"headline": "Moon dust flavour", "detail": "Nobody said this", "proof": {"ref": "B1.concerns", "item": "Moon dust"}},
        {"headline": "No proof at all", "detail": "Made up"}]}])
    assert [p["headline"] for p in outline["slides"][0]["points"]] == ["Salt balance is off", "Packs feel light"]
    assert any("left out" in w for w in warnings)
    deck, texts = _render(blocks, refs, outline)
    assert texts[0].count("1 of 5 consumers · interviews") == 2 and "Moon dust" not in texts[0]


def test_slide_data_is_recovered_from_the_proofs_layout_and_rows(masala):
    blocks, pack, refs = masala()
    outline, warnings = _outline(pack, refs, [
        {"layout": "before_after", "kicker": "Recipe", "data": "Adjustments to improve the product", "rows": ["Salt", "Oil"]},
        {"layout": "big_numbers", "kicker": "Ratings", "data": {"numbers": [{"proof": {"ref": "B1.kpis", "item": "rating"}}]}}],
        request="recipe changes and the rating")
    assert [(s["layout"], s["data"]) for s in outline["slides"]] == [("before_after", "B1.recipe_changes"), ("big_numbers", None)]
    assert outline["slides"][1]["numbers"][0]["proof"]["item"] == "rating"
    assert not any("doesn't exist" in w for w in warnings), "text in data is not a missing data id"


def test_a_request_to_compare_gets_its_comparison(db, masala):
    from app.services.report_composer import data_pack

    masala()  # the cost comparison stub
    blocks = [_masala(), {**_masala(), "label": "Masala Peanuts · Survey 2"}]
    pack, refs = data_pack(db, {"title": "Masala Peanuts"}, blocks)
    slides = [{"layout": "cards", "kicker": "Survey 1", "points": [{"headline": "Texture", "proof": {"ref": "B1.concerns", "item": "Texture"}},
                                                                 {"headline": "Taste", "proof": {"ref": "B1.concerns", "item": "Taste"}}]}]
    outline, warnings = _outline(pack, refs, slides, request="Compare both surveys")
    assert [(s["layout"], s["data"]) for s in outline["slides"]][0] == ("comparison", "compare.table")
    assert any("comparison slide" in w for w in warnings)
    outline, _ = _outline(pack, refs, slides, request="Compare both surveys in 1 slide")
    assert len(outline["slides"]) == 1, "a fixed number of slides gets no extra slide"


def test_takeaways_never_repeat_what_the_chart_shows(masala):
    blocks, pack, refs = masala()
    outline, _ = _outline(pack, refs, [{"layout": "chart", "kicker": "Where they buy", "data": "B1.q2", "points": [
        {"headline": "Kirana leads with 2 of 5", "detail": "2 consumers buy there", "proof": {"ref": "B1.q2", "item": "Kirana"}},
        {"headline": "Shops are spread out", "detail": "No single channel dominates", "proof": {"ref": "B1.q2", "item": "Online"}}]}],
        request="a chart of where consumers buy")
    deck, texts = _render(blocks, refs, outline)
    assert outline["slides"][0]["layout"] == "chart"
    assert "Shops are spread out" in texts[0] and "Kirana leads" not in texts[0]


def test_no_two_slides_in_a_row_share_a_layout(masala):
    blocks, pack, refs = masala()
    outline, _ = _outline(pack, refs, [
        {"layout": "cards", "kicker": "Complaints", "data": "B1.concerns"},
        {"layout": "cards", "kicker": "Samples", "data": "B1.q3"},
        {"layout": "big_numbers", "kicker": "Key numbers", "numbers": [{"proof": {"ref": "B1.kpis", "item": "rating"}},
                                                                      {"proof": {"ref": "B1.kpis", "item": "responses"}}]},
        {"layout": "big_numbers", "kicker": "Sentiment", "numbers": [{"proof": {"ref": "B1.kpis", "item": "positive"}},
                                                                    {"proof": {"ref": "B1.kpis", "item": "mixed"}}]}],
        request="complaints, samples and the key numbers")
    layouts = _layouts(outline)
    assert len(layouts) == 4 and all(a != b for a, b in zip(layouts, layouts[1:])), layouts
    deck, _ = _render(blocks, refs, outline)
    assert _problems(deck) == []


def test_counts_only_is_respected_in_every_layout_and_chart_label(masala):
    from app.services.report_composer import _count_text

    blocks, pack, refs = masala()
    outline, _ = _outline(pack, refs, [
        {"layout": "cover", "kicker": "Masala Peanuts", "stats": True},
        {"layout": "big_numbers", "kicker": "Key numbers", "numbers": [{"proof": {"ref": "B1.kpis", "item": "positive"}}],
         "headline": "60% are positive"},
        {"layout": "cards", "kicker": "Complaints", "data": "B1.concerns"},
        {"layout": "chart", "kicker": "Where they buy", "data": "B1.q2"},
        {"layout": "chart", "kicker": "Taste", "data": "B1.q1"},
        {"layout": "statement", "kicker": "Next", "statement": "40% want more salt, so test it",
         "why": [{"ref": "B1.concerns", "item": "Saltiness"}]},
        {"layout": "table", "kicker": "Table", "data": "B1.q3"}],
        request="Use counts instead of percentages everywhere, with a table of the samples and charts")
    assert outline["counts_only"]
    deck, texts = _render(blocks, refs, outline)
    for i, (slide, text) in enumerate(zip(deck.slides, texts)):
        assert "%" not in text and "%" not in _chart_xml(slide), (i, text)
    assert any("3 of 5" in t for t in texts) and any(" of 5" in _chart_xml(s) for s in deck.slides)
    # a percentage of a small sample is written as its count (and checked like one)
    outline, _ = _outline(pack, refs, [{"layout": "cards", "kicker": "Samples", "points": [
        {"headline": "Sample A: 60%", "detail": "Preferred by most", "proof": {"ref": "B1.q3", "item": "Sample A"}},
        {"headline": "Sample B: 40%", "detail": "The rest", "proof": {"ref": "B1.q3", "item": "Sample B"}}]}], request="the samples")
    assert [p["headline"] for p in outline["slides"][0]["points"]] == ["Sample A: 3 of 5", "Sample B: 2 of 5"]
    # small samples always read "X of N"; large ones read % unless counts were asked for
    assert _count_text(3, 5, False) == "3 of 5" and _count_text(30, 60, False) == "50%" and _count_text(30, 60, True) == "30 of 60"


def test_the_request_decides_slide_count_titles_and_order(masala):
    blocks, pack, refs = masala()
    slides = [{"layout": "cover", "kicker": "Masala Peanuts – What to Fix Next"},
              {"layout": "cards", "kicker": "Top 2 Complaints", "data": "B1.concerns", "rows": ["salt balance", "pack quantity"]},
              {"layout": "before_after", "kicker": "Recipe Changes", "data": "B1.recipe_changes"},
              {"layout": "statement", "kicker": "Next Step", "statement": "Run Survey 2 with more consumers."}]
    outline, _ = _outline(pack, refs, slides, unavailable=["Price feedback by city"])
    assert [s["title"] for s in outline["slides"]] == ["Masala Peanuts – What to Fix Next", "Top 2 Complaints", "Recipe Changes", "Next Step"]
    deck, texts = _render(blocks, refs, outline)
    assert len(deck.slides) == 4, "a fixed number of slides gets no extra slide"
    assert all(t.upper() in text.upper() for t, text in zip(["Top 2 Complaints", "Recipe Changes", "Next Step"], texts[1:]))
    assert "Texture" not in texts[1] and "Taste" not in texts[1]
    # every slide has speaker notes, data slides say they are directional (5 consumers)
    assert all(s.has_notes_slide and s.notes_slide.notes_text_frame.text.strip() for s in deck.slides)
    assert all("Directional · n = 5" in t for t in texts[1:3])


def test_numbers_in_the_request_are_not_data(masala):
    from app.services import report_composer as RC

    _, pack, refs = masala()
    allowed = RC.allowed_numbers(pack, "17 consumers liked it")
    assert RC.unsupported_number("17 consumers liked it", allowed) == "17 consumers"
    outline, warnings = _outline(pack, refs, [{"layout": "cards", "kicker": "Top 2 Complaints", "points": [
        {"headline": "Pack quantity", "detail": "2 of 5 consumers want more", "proof": {"ref": "B1.concerns", "item": "Quantity"}},
        {"headline": "Texture", "detail": "2 customers found it hard", "proof": {"ref": "B1.concerns", "item": "Texture"}},
        {"headline": "Taste", "detail": "Raised by 2 of 9 consumers", "proof": {"ref": "B1.concerns", "item": "Taste"}},
        {"headline": "3 found salt balance off", "detail": "3 out of 5 want more salt", "proof": {"ref": "B1.concerns", "item": "Saltiness"}}]}],
        request="Top 2 complaints, as counts like 2 of 5 and 2 of 9")
    assert [(p["headline"], p["detail"]) for p in outline["slides"][0]["points"]] == [
        ("Pack quantity", "1 of 5 consumers want more"), ("Texture", "2 consumers found it hard"), ("Taste", ""),
        ("1 found salt balance off", "1 out of 5 want more salt")], "a point's counts are its proof's count"
    assert any("corrected" in w for w in warnings)


def test_recipe_quantities_and_costs_come_from_the_data(masala):
    from app.services import recipe_economics as RE
    from app.services.report_composer import _money

    blocks, pack, refs = masala()
    changes = pack["blocks"][0]["recipe_changes"]["changes"]
    assert [(c["ingredient"], c["current"], c["recommended"], c["direction"]) for c in changes] == [
        ("Salt", "1.5 kg", "2 kg", "increase"), ("Oil", "4 kg", "3 kg", "decrease")]
    cc = RE.compare(MASALA_RECIPE, _proposed(), {})
    outline, warnings = _outline(pack, refs, [{"layout": "statement", "kicker": "Recipe Changes", "statement": "Salt: 1.5 kg → 1 kg"},
                                              {"layout": "before_after", "kicker": "Recipe Changes", "data": "B1.recipe_changes",
                                               "headline": f"Cost per kg moves from Rs {cc['old']['cost_per_kg']} to Rs {cc['new']['cost_per_kg']}"}])
    assert [s["layout"] for s in outline["slides"]] == ["before_after"], "the wrong quantity is left out"
    assert _money(cc["old"]["cost_per_kg"]) in outline["slides"][0]["headline"] and _money(1361805 / 100) == "GHS 13,618.05"
    deck, texts = _render(blocks, refs, outline)
    assert "1.5 kg  →  2 kg" in texts[0] and "4 kg  →  3 kg" in texts[0]
    assert f"{_money(cc['old']['cost_per_kg'])} → {_money(cc['new']['cost_per_kg'])}" in texts[0]
    # without a cost comparison: no cost strip, and the cost is listed as not in the data (never "not available" on a slide)
    blocks, pack, refs = masala(with_cost=False)
    outline, _ = _outline(pack, refs, [{"layout": "before_after", "kicker": "Recipe Changes", "data": "B1.recipe_changes",
                                        "headline": "Cost impact per kg: Not available"}], request="recipe changes with the cost impact per kg")
    deck, texts = _render(blocks, refs, outline)
    assert "Cost per kg" not in texts[0] and "not available" not in texts[0].lower()
    assert outline["unavailable"] == ["Cost impact per kg"]


def test_the_standard_deck_is_built_on_the_layouts(masala):
    from app.services.custom_reports import STANDARD
    from app.services.report_composer import render_outline, standard_outline

    blocks, pack, refs = masala()
    outline, _ = standard_outline({"title": "Masala Peanuts", "sections": STANDARD}, blocks, pack, refs)
    layouts = _layouts(outline)
    assert layouts[0] == "cover" and "big_numbers" in layouts and "before_after" in layouts and "quotes" not in layouts[:2]
    assert all(a != b for a, b in zip(layouts, layouts[1:])), layouts
    from pptx import Presentation

    deck = Presentation(io.BytesIO(render_outline({"title": "Masala Peanuts"}, blocks, outline, refs)))
    assert _problems(deck) == []
    texts = " ".join(sh.text_frame.text for s in deck.slides for sh in s.shapes if sh.has_text_frame)
    assert "customers" not in texts.lower()


def test_a_filter_that_leaves_out_nobody_keeps_the_consolidated_report(db, data):
    from app.database.models import ConsolidatedReport

    from app.services.custom_reports import FILTER_KEYS, build_dataset

    flakes = data["flakes"]
    rnd = db.query(SurveyRound).filter(SurveyRound.product_id == flakes.id, SurveyRound.number == 2).first()
    db.add(ConsolidatedReport(product_id=flakes.id, round_id=rnd.id, response_ids=data["r2"], response_count=2,
                              narrative={"recipe_recommendations": [{"change": "Reduce sugar", "reason": "Too sweet"}]}))
    db.commit()

    def plan(**filters):
        return {"product_ids": [flakes.id], "rounds": [2], "compare_rounds": False,
                "filters": {**{k: [] for k in FILTER_KEYS}, "audience": None, **filters}}

    # both round-2 surveys are from this city: the report covers exactly them
    assert build_dataset(db, plan(cities=[data["city"]]))[0]["narrative"]["recipe_recommendations"]
    # only the retailer: the report covers other surveys too, so it is not used
    assert build_dataset(db, plan(respondent_types=["Retailer"]))[0]["narrative"] is None


def test_the_planner_keeps_only_the_filters_the_request_names(client, db, admin, data, monkeypatch):
    city = data["city"]
    monkeypatch.setattr("app.services.custom_reports._llm_plan", lambda *a, **k: {
        "product_ids": [data["flakes"].id], "rounds": "latest", "sections": ["kpis"],
        "filters": {"cities": [city, "Delhi"], "respondent_types": ["Retailer", "End consumer"]}})
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": f"what consumers in {city} think", "format": "pptx",
                                                                  "product_ids": [data["flakes"].id]})
    filters = r.json()["plan"]["filters"]
    assert filters["cities"] == [city], "Delhi isn't named"
    assert filters["respondent_types"] == [], "“consumers” is everyone surveyed, not the type End consumer"
    # a value the request names is a filter even when the planner missed it
    monkeypatch.setattr("app.services.custom_reports._llm_plan", lambda *a, **k: {
        "product_ids": [data["flakes"].id], "rounds": "latest", "sections": ["kpis"], "filters": {}})
    r = client.post("/reports/plan", headers=auth(admin), json={"prompt": "Only retailers, by city", "format": "pptx",
                                                                  "product_ids": [data["flakes"].id]})
    assert r.json()["plan"]["filters"]["respondent_types"] == ["Retailer"]
