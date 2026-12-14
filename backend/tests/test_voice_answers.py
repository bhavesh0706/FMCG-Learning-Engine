"""Answer By Voice: a recording of the consumer answering fills the survey's answers."""

import json

from conftest import _unique, assign, auth, make_user, open_round

from app.database.models import Category, Product, SurveyQuestion
from app.services import ai_client


def _setup(db):
    category = Category(name=_unique("Category "), is_active=1)
    db.add(category)
    db.commit()
    product = Product(category_id=category.id, name=_unique("Noodles "), is_active=1, min_responses=1)
    db.add(product)
    db.commit()
    qs = [
        SurveyQuestion(product_id=product.id, position=1, text="How often?", question_type="single_choice",
                       options=["Daily", "Once a week"], allow_other=1, required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=2, text="Taste?", question_type="rating", required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=3, text="Buy again?", question_type="yes_no", required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=4, text="Flavours?", question_type="multiple_choice",
                       options=["Masala", "Chicken"], required=1, is_active=1),
        SurveyQuestion(product_id=product.id, position=5, text="What would you change?", question_type="text", required=1, is_active=1),
    ]
    db.add_all(qs)
    db.commit()
    return product, qs


def test_voice_fills_answers_in_the_survey_form(client, db, monkeypatch):
    product, qs = _setup(db)
    person = make_user(db, name=_unique("Ishaan "))
    open_round(db, product)
    assign(db, product, person)
    prompts = []

    async def fake_transcribe(path, filename, timeout=600):
        return {"seconds": 12, "language": "hi", "language_name": "Hindi", "original_text": "…",
                "english_text": "I eat it at the weekend market. Taste is four. Yes I would buy. Masala and chicken."}

    def fake_llm(prompt, num_predict, json_mode=True, timeout=300):
        prompts.append(prompt)
        return json.dumps({"answers": {str(qs[0].id): "Other: weekend market", str(qs[1].id): "four",
                                       str(qs[2].id): "yes", str(qs[3].id): ["chicken", "Masala", "Beef"],
                                       str(qs[4].id): "", "999": "x"}})

    monkeypatch.setattr(ai_client, "transcribe", fake_transcribe)
    monkeypatch.setattr(ai_client, "llm_generate", fake_llm)
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id},
                    files={"file": ("answer.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 200, r.text
    got = {a["question_id"]: a["value"] for a in r.json()["answers"]}
    assert got == {qs[0].id: "Other: weekend market", qs[1].id: "4", qs[2].id: "Yes", qs[3].id: "Masala | Chicken"}
    assert r.json()["language"] == "Hindi" and "weekend market" in prompts[0]

    # One open question recorded on its own: the words are the answer even if the model gives none.
    monkeypatch.setattr(ai_client, "llm_generate", lambda *a, **k: "{}")
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id, "question_id": qs[4].id},
                    files={"file": ("answer.webm", b"fake-audio", "audio/webm")})
    assert r.json()["answers"] == [{"question_id": qs[4].id, "value": "I eat it at the weekend market. Taste is four. "
                                                                       "Yes I would buy. Masala and chicken."}]

    # Empty recordings and unknown products are refused.
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id},
                    files={"file": ("answer.webm", b"", "audio/webm")})
    assert r.status_code == 400
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": 99999999},
                    files={"file": ("answer.webm", b"x", "audio/webm")})
    assert r.status_code == 404
