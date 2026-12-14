"""
Answers spoken during a survey's questions (web and phone "Answer By Voice").

The survey person records the consumer answering, for one question or for all of them. The
recording is turned into text (AI service, Whisper) and a language model picks each question's
answer from it. Nothing is saved here: the answers come back to fill the form, where the survey
person checks and changes them like typed answers, then saves them the usual way. The recording
itself is deleted straight away (the full feedback recording is a separate step).
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.ownership import account
from app.database.database import get_db
from app.database.models import Product, SurveyQuestion, User
from app.services import ai_client

router = APIRouter(tags=["Surveys"])

MAX_BYTES = 40 * 1024 * 1024  # 10 minutes of compressed audio is far below this
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def _questions(db: Session, product_id: int, question_id: Optional[int]) -> list:
    q = db.query(SurveyQuestion).filter(SurveyQuestion.product_id == product_id, SurveyQuestion.is_active == 1)
    if question_id:
        q = q.filter(SurveyQuestion.id == question_id)
    return q.order_by(SurveyQuestion.position, SurveyQuestion.id).all()


def _describe(q: SurveyQuestion) -> dict:
    kind = q.question_type
    out = {"id": q.id, "question": q.text}
    if kind == "rating":
        out["answer"] = "a whole number from 1 (poor) to 5 (excellent)"
    elif kind == "yes_no":
        out["answer"] = "Yes or No"
    elif kind in ("single_choice", "preference"):
        out["answer"] = "exactly one of these options"
        out["options"] = list(q.options or ["Sample A", "Sample B"])
        if q.allow_other:
            out["answer"] += ', or "Other: <their words>" when none of them fits'
    elif kind == "multiple_choice":
        out["answer"] = "a list of every option they chose"
        out["options"] = list(q.options or [])
        if q.allow_other:
            out["answer"] += ', plus "Other: <their words>" for anything else they named'
    else:
        out["answer"] = (f"their {q.type_label}, in a few words" if q.type_label
                         else "what the consumer said, in one or two short English sentences")
    return out


def _prompt(questions: list, transcript: str) -> str:
    return (
        "You fill in a product survey from a recorded interview between a survey person and a consumer.\n"
        "Only use what the CONSUMER said in the transcript. Skip a question the consumer did not clearly answer: "
        "never guess.\n"
        "Questions (JSON):\n" + json.dumps([_describe(q) for q in questions], ensure_ascii=False) + "\n\n"
        "Transcript (English):\n\"\"\"\n" + transcript[:12000] + "\n\"\"\"\n\n"
        'Reply with JSON only: {"answers": {"<question id>": <answer>}}. Use the options\' exact words; '
        "a multiple-choice answer is a JSON list."
    )


def _other(value: str) -> Optional[str]:
    m = re.match(r"^\s*other\s*[:\-]\s*(.+)$", value, re.I)
    return " ".join(m.group(1).replace("|", " ").split())[:200] if m else None


def _match(value: str, options: list) -> Optional[str]:
    v = " ".join(str(value).split()).lower().strip(" .")
    for o in options:
        if str(o).strip().lower() == v:
            return str(o).strip()
    return None


def clean_answer(q: SurveyQuestion, raw) -> Optional[str]:
    """The model's answer in the form the survey stores, or None when it doesn't fit the question."""
    if raw is None or raw == "" or raw == []:
        return None
    kind = q.question_type
    if kind == "rating":
        text = str(raw).strip().lower()
        n = WORDS.get(text)
        if n is None:
            m = re.search(r"[1-5](?:\.\d+)?", text)
            n = round(float(m.group(0))) if m else None
        return str(n) if n and 1 <= n <= 5 else None
    if kind == "yes_no":
        text = str(raw).strip().lower().strip(".!")
        return "Yes" if text in ("yes", "y", "true") else "No" if text in ("no", "n", "false") else None
    if kind in ("single_choice", "preference"):
        value = raw[0] if isinstance(raw, list) and raw else raw
        picked = _match(value, q.options or ["Sample A", "Sample B"])
        if picked:
            return picked
        words = _other(str(value)) if kind == "single_choice" and q.allow_other else None
        return f"Other: {words}" if words else None
    if kind == "multiple_choice":
        items = raw if isinstance(raw, list) else re.split(r"\s*[|,]\s*", str(raw))
        picked, other = [], None
        for item in items:
            hit = _match(item, q.options or [])
            if hit and hit not in picked:
                picked.append(hit)
            elif q.allow_other and other is None:
                other = _other(str(item))
        ordered = [o for o in (q.options or []) if o in picked]
        parts = ordered + ([f"Other: {other}"] if other else [])
        return " | ".join(parts) or None
    text = " ".join(str(raw if not isinstance(raw, list) else ", ".join(map(str, raw))).split())
    return text[:1000] or None


def extract_answers(questions: list, transcript: str) -> dict:
    """{question id: answer} picked from the transcript by the language model."""
    from app.services.consolidation import _parse_json

    reply = ai_client.llm_generate(_prompt(questions, transcript), num_predict=900, json_mode=True, timeout=240)
    data = _parse_json(reply)
    found = data.get("answers") if isinstance(data.get("answers"), dict) else data
    by_id = {str(q.id): q for q in questions}
    out = {}
    for key, raw in (found or {}).items():
        q = by_id.get(str(key).strip())
        value = clean_answer(q, raw) if q is not None else None
        if value:
            out[q.id] = value
    return out


@router.post("/surveys/voice-answers")
async def voice_answers(
    request: Request,
    product_id: int = Form(...),
    question_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Turn a recording of the consumer answering into answers for the product's questions
    (one question when question_id is given). Returns them without saving anything."""
    me = account(request)
    product = db.get(Product, product_id)
    if product is None or not product.is_active:
        raise HTTPException(status_code=404, detail="Product not found.")
    if me.get("role") == "executive":
        from app.services.product_access import hidden_product_ids

        if product.id in hidden_product_ids(db, db.get(User, me.get("id"))):
            raise HTTPException(status_code=404, detail="Product not found.")
    questions = _questions(db, product.id, question_id)
    if not questions:
        raise HTTPException(status_code=404, detail="Question not found.")

    suffix = Path(file.filename or "answer.webm").suffix[:8] or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        size = 0
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                Path(tmp.name).unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="The recording is too large. Record a shorter answer.")
            tmp.write(chunk)
        path = Path(tmp.name)
    try:
        if size == 0:
            raise HTTPException(status_code=400, detail="The recording is empty. Record the answer again.")
        try:
            heard = await ai_client.transcribe(path, f"answer{suffix}")
        except ai_client.AIServiceError as e:
            if e.status_code == 404:  # an AI service started before Answer By Voice existed
                raise HTTPException(status_code=503, detail="Answer By Voice isn't ready on the server yet: the AI service "
                                                            "needs a restart. Type or tap the answers meanwhile.")
            raise HTTPException(status_code=e.status_code if e.status_code < 500 else 503, detail=e.detail)
    finally:
        path.unlink(missing_ok=True)

    english = (heard.get("english_text") or "").strip()
    if not english:
        return {"answers": [], "transcript": "", "heard_nothing": True,
                "message": "No words were heard. Hold the device closer and record again."}
    try:
        found = await run_in_threadpool(extract_answers, questions, english)
    except ai_client.AIServiceError as e:
        raise HTTPException(status_code=503, detail=e.detail)
    except (ValueError, json.JSONDecodeError):
        found = {}
    # One open question recorded on its own: what was said is the answer.
    if not found and len(questions) == 1 and questions[0].question_type == "text":
        found = {questions[0].id: english[:1000]}
    return {
        "answers": [{"question_id": qid, "value": value} for qid, value in found.items()],
        "transcript": english,
        "original_transcript": heard.get("original_text") or "",
        "language": heard.get("language_name") or heard.get("language"),
        "seconds": heard.get("seconds"),
    }
