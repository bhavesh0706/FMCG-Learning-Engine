"""
PowerPoint from a request: the request decides the slides, everything is checked against the
surveys; and a PowerPoint needs at least one consumer response per product (screens and API).
"""

import io

import pytest
from conftest import _unique, auth, make_user
from test_custom_reports import _product, data  # noqa: F401 - the shared survey data fixture

from app.database.models import Category
from app.services import report_composer as RC


def _deck_texts(content):
    from pptx import Presentation

    deck = Presentation(io.BytesIO(content))
    return deck, [" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in deck.slides]


@pytest.fixture()
def empty_product(db):
    cat = Category(name=_unique("Snacks "), is_active=1)
    db.add(cat)
    db.commit()
    return _product(db, _unique("Untested Chips "), cat)


# ---------------------------------------------------------------- no responses, no PowerPoint

def test_options_say_which_products_can_get_a_powerpoint(client, db, admin, data, empty_product):  # noqa: F811
    org = make_user(db, role="client")
    products = {p["id"]: p for p in client.get("/reports/options", headers=auth(org)).json()["products"]}
    assert products[data["flakes"].id]["responses"] == 4 and products[data["flakes"].id]["reportable"]
    assert products[empty_product.id]["responses"] == 0 and not products[empty_product.id]["reportable"]


def test_a_product_without_responses_is_refused_by_the_api(client, db, data, empty_product):  # noqa: F811
    org = make_user(db, role="client")
    r = client.post("/reports/plan", headers=auth(org), json={"prompt": "", "format": "pptx", "product_ids": [empty_product.id]})
    assert r.status_code == 400 and "no consumer responses yet" in r.json()["detail"]
    # mixed: the product without responses is left out (and said so)
    r = client.post("/reports/plan", headers=auth(org), json={"prompt": "", "format": "pptx",
                                                             "product_ids": [empty_product.id, data["flakes"].id]})
    assert r.status_code == 200 and r.json()["plan"]["product_ids"] == [data["flakes"].id]
    assert any(empty_product.name in w for w in r.json()["warnings"])
    # the per-survey PowerPoint download refuses it too
    assert client.get(f"/product-feedback/{empty_product.id}/export.pptx", headers=auth(org)).status_code == 409


def test_the_check_is_repeated_when_the_file_is_downloaded(client, db, data):  # noqa: F811
    from app.database.models import SurveyResponse

    org = make_user(db, role="client")
    plan = client.post("/reports/plan", headers=auth(org), json={"prompt": "", "format": "pptx", "product_ids": [data["oats"].id]}).json()
    # its only response is marked invalid afterwards: the file is refused
    db.query(SurveyResponse).filter(SurveyResponse.product_id == data["oats"].id).update({"status": "invalid"})
    db.commit()
    assert client.get(f"/reports/file/{plan['request_id']}", headers=auth(org)).status_code == 409


# ---------------------------------------------------------------- the request writes the slides

def test_the_request_decides_the_slides_and_nothing_is_invented(client, db, data, monkeypatch):  # noqa: F811
    flakes = data["flakes"]
    seen = {}

    def fake_ai(prompt, **kw):
        seen["prompt"] = prompt
        return """{"title": "Sweetness review for the marketing team", "slides": [
          {"layout": "cover", "kicker": "Sweetness review", "subtitle": "For the marketing team"},
          {"layout": "chart", "kicker": "How customers rated it", "data": "B1.rating_distribution", "points": [
            {"headline": "2 customers answered in this survey", "proof": {"ref": "B1.kpis", "item": "responses"}},
            {"headline": "97% of customers loved it", "proof": {"ref": "B1.kpis", "item": "positive"}}]},
          {"layout": "quotes", "kicker": "In their words", "quotes": ["NAME round two too sweet", "Best cereal I ever had"]},
          {"layout": "chart", "kicker": "Sales trend", "data": "B1.sales_by_month"},
          {"layout": "statement", "kicker": "Next steps", "statement": "Test a less sweet recipe with the same customers"}
        ], "unavailable": ["Sales figures: the surveys contain no sales data"]}""".replace("NAME", flakes.name)

    monkeypatch.setattr("app.services.ai_client.llm_generate", fake_ai)
    org = make_user(db, role="client")
    request = "Act as a senior UI/UX designer and create a clear, visually engaging PowerPoint presentation: " \
              "a 5-slide sweetness review for the marketing team with the sales trend"
    r = client.post("/reports/plan", headers=auth(org), json={"prompt": request, "format": "pptx", "product_ids": [flakes.id], "round": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    # the person's request (not the design brief) is what the AI is asked to follow, with the survey data
    assert "a 5-slide sweetness review for the marketing team" in seen["prompt"] and "Act as a senior" not in seen["prompt"]
    assert '"responses": 2' in seen["prompt"]
    assert body["composed_by"] == "ai"
    # in the request's order; the sales-trend slide had no data behind it, so it's dropped (and listed as unavailable)
    assert body["slides"] == ["Sweetness review", "How customers rated it", "In their words", "Next steps"]
    assert any("left out" in w for w in body["warnings"]) and any("Sales figures" in w for w in body["warnings"])
    outline = body["plan"]["outline"]
    chart = outline["slides"][1]
    assert [p["headline"] for p in chart["points"]] == ["2 consumers answered in this survey"], "97% isn't in the data: removed"
    assert [q["text"] for q in outline["slides"][2]["quotes"]] == [f"{flakes.name} round two too sweet"], "an invented quote is removed"
    assert any("doesn't exist" in w for w in body["warnings"]), "the missing sales data is reported"

    f = client.get(f"/reports/file/{body['request_id']}", headers=auth(org))
    assert f.status_code == 200
    deck, texts = _deck_texts(f.content)
    assert "Sweetness review" in texts[0]
    assert "How customers rated it" in texts[1] and "97%" not in " ".join(texts)
    assert "Best cereal I ever had" not in " ".join(texts)
    assert any(sh.has_chart for sh in deck.slides[1].shapes), "the chart is drawn from the survey data"
    # a 5-slide request gets no extra slide: what the data lacks is in the last slide's speaker notes
    assert len(deck.slides) == 4 and "Sales figures" in deck.slides[-1].notes_slide.notes_text_frame.text


def test_without_the_ai_the_standard_deck_is_used_and_said_so(client, db, data, monkeypatch):  # noqa: F811
    def down(*a, **k):
        raise RuntimeError("AI service unreachable")

    monkeypatch.setattr("app.services.ai_client.llm_generate", down)
    org = make_user(db, role="client")
    r = client.post("/reports/plan", headers=auth(org), json={"prompt": "only the concerns", "format": "pptx",
                                                             "product_ids": [data["flakes"].id]})
    body = r.json()
    assert body["composed_by"] == "standard_fallback" and body["plan"]["outline"] is None
    assert any("doesn't follow your instructions" in w for w in body["warnings"])
    assert client.get(f"/reports/file/{body['request_id']}", headers=auth(org)).status_code == 200


def test_number_checks():
    pack = {"blocks": [{"responses": 4, "sentiment": {"positive": 3, "mixed": 0, "negative": 1}, "aspects": [], "questions": [],
                        "breakdowns": {}, "average_rating": 3.5, "rating_distribution": {"4": 2, "3": 2}}]}
    allowed = RC.allowed_numbers(pack, "")
    assert RC.unsupported_number("3 of 4 customers were positive (75%)", allowed) is None
    assert RC.unsupported_number("an average of 3.5 / 5", allowed) is None
    assert RC.unsupported_number("90% of customers liked it", allowed) == "90%"
    assert RC.unsupported_number("12 customers complained", allowed) == "12 customers"
    assert RC.unsupported_number("Top 3 points for 2026", allowed) is None  # ordinals and years are fine


def test_claims_about_competitors_or_the_market_need_data():
    pack_text = '{"aspects": [{"name": "Price", "customer_words": ["I think the pricing is reasonable"]}]}'
    assert RC.external_claim("Our price is competitive with market standards", pack_text) == "competitor"
    assert RC.external_claim("Pricing aligns well with industry standards", pack_text) == "industry"
    assert RC.external_claim("Customers found the price reasonable", pack_text) is None
    assert RC.external_claim("Sales will grow", pack_text) == "sales"
