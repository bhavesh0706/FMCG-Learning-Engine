"""Answer By Voice: a recording of the consumer answering fills the survey's answers."""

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
    heard = {"english_text": "How often? I eat it at the weekend market. Taste? Teen. Buy again? Haan ji. "
                             "Flavours? Masala and chicken. What would you change? Less salt please."}

    async def fake_transcribe(path, filename, timeout=600):
        return {"seconds": 12, "language": "hi", "language_name": "Hindi", "original_text": "…", **heard}

    def no_llm(*a, **k):
        raise AssertionError("Answer By Voice must not call the language model (no AI tokens)")

    monkeypatch.setattr(ai_client, "transcribe", fake_transcribe)
    monkeypatch.setattr(ai_client, "llm_generate", no_llm)
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id},
                    files={"file": ("answer.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 200, r.text
    got = {a["question_id"]: a["value"] for a in r.json()["answers"]}
    assert got == {qs[0].id: "Other: I eat it at the weekend market", qs[1].id: "3", qs[2].id: "Yes",
                   qs[3].id: "Masala | Chicken", qs[4].id: "Less salt please"}, "Hindi teen = 3, haan = Yes"
    assert r.json()["language"] == "Hindi"

    # One open question recorded on its own (not read out): what was said is the answer.
    heard["english_text"] = "Less salt and more masala."
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id, "question_id": qs[4].id},
                    files={"file": ("answer.webm", b"fake-audio", "audio/webm")})
    assert r.json()["answers"] == [{"question_id": qs[4].id, "value": "Less salt and more masala"}]

    # Empty recordings and unknown products are refused.
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": product.id},
                    files={"file": ("answer.webm", b"", "audio/webm")})
    assert r.status_code == 400
    r = client.post("/surveys/voice-answers", headers=auth(person), data={"product_id": 99999999},
                    files={"file": ("answer.webm", b"x", "audio/webm")})
    assert r.status_code == 404


def test_ratings_in_hindi_and_options_said_loosely_are_read_without_a_model():
    from types import SimpleNamespace as Q

    from app.services.voice_extract import extract_answers

    qs = [Q(id=1, text="How do you rate the taste of these butter cookies?", question_type="rating", options=None, allow_other=0),
          Q(id=2, text="How do you rate the crunchiness?", question_type="rating", options=None, allow_other=0),
          Q(id=3, text="Would you buy these cookies again?", question_type="yes_no", options=None, allow_other=0),
          Q(id=4, text="What price would you pay for a 200 g pack?", question_type="single_choice",
            options=["Below 30", "30 to 40", "40 to 50", "Above 50"], allow_other=0),
          Q(id=5, text="When do you usually eat cookies?", question_type="multiple_choice",
            options=["With tea", "Breakfast", "Evening snack", "While travelling"], allow_other=1),
          Q(id=6, text="What should we improve in these cookies?", question_type="text", options=None, allow_other=0)]
    # Whisper's real transcript of a demo interview ("pants" = paanch, misheard)
    said = ("How do you rate the taste of this buttercookies? Teen How do You rate the crunchiness? Pants Would you buy these "
            "cookies again? Haan What price would you pay for a 200 gram pack? 40 to 50 When do you usually eat cookies? "
            "While tea, with tea while traveling and even snacks. What should we improve in these cookies? "
            "The cookies are a little bit on the sweeter side.")
    assert extract_answers(qs, said) == {1: "3", 2: "5", 3: "Yes", 4: "40 to 50", 5: "With tea | Evening snack | While travelling",
                                         6: "The cookies are a little bit on the sweeter side"}


def test_hindi_and_urdu_option_words_pick_the_option():
    from types import SimpleNamespace as Q

    from app.services.voice_extract import extract_answers

    q = Q(id=4, text="What price would you pay for a 200 g pack?", question_type="single_choice",
          options=["Below 30", "30 to 40", "40 to 50", "Above 50"], allow_other=0)
    # Whisper's real transcript: "50 se oopar" (Urdu script for "se")
    assert extract_answers([q], "What price would you pay for a 200 gram pack? 50 سے oopar") == {4: "Above 50"}
    assert extract_answers([q], "40 se 50") == {4: "40 to 50"}
    assert extract_answers([q], "tees se chalis") == {4: "30 to 40"}


def test_options_said_in_hindi_are_picked():
    from types import SimpleNamespace as Q

    from app.services.voice_extract import extract_answers

    q = Q(id=5, text="When do you usually eat cookies?", question_type="multiple_choice",
          options=["With tea", "Breakfast", "Evening snack", "While travelling"], allow_other=1)
    # Whisper's real transcript (Hindi answers inside an English recording)
    said = "When do you usually eat cookies? चाई के साथ, नास्ता, सफर के दौरान, Evening Snacks, What Should We Improve"
    assert extract_answers([q], said) == {5: "With tea | Breakfast | Evening snack | While travelling"}
