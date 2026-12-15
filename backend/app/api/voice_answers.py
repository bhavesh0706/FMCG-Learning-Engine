"""
Answers spoken during a survey's questions (web and phone "Answer By Voice").

The survey person records the consumer answering, for one question or for all of them. The
recording is turned into text (AI service, Whisper, on this server) and each question's answer is
read from that text by services/voice_extract.py: no language model, no AI tokens. Nothing is saved here: the answers come back to fill the form, where the survey
person checks and changes them like typed answers, then saves them the usual way. The recording
itself is deleted straight away (the full feedback recording is a separate step).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.ownership import account
from app.database.database import get_db
from app.database.models import Product, SurveyQuestion, User
from app.services import ai_client, voice_extract

router = APIRouter(tags=["Surveys"])

MAX_BYTES = 40 * 1024 * 1024  # 10 minutes of compressed audio is far below this


def _questions(db: Session, product_id: int, question_id: Optional[int]) -> list:
    q = db.query(SurveyQuestion).filter(SurveyQuestion.product_id == product_id, SurveyQuestion.is_active == 1)
    if question_id:
        q = q.filter(SurveyQuestion.id == question_id)
    return q.order_by(SurveyQuestion.position, SurveyQuestion.id).all()


def extract_answers(questions: list, english: str, original: str = "") -> dict:
    """{question id: answer} read from the transcript on the server (services/voice_extract.py): no
    language model, so no AI tokens (they are kept for the feedback analysis). The words as spoken
    (e.g. Hindi "teen", "haan") are tried too, for the questions the English text didn't answer."""
    found = voice_extract.extract_answers(questions, english)
    if original and original.strip() != english.strip():
        for qid, value in voice_extract.extract_answers(questions, original).items():
            found.setdefault(qid, value)
    return found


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
    found = await run_in_threadpool(extract_answers, questions, english, heard.get("original_text") or "")
    return {
        "answers": [{"question_id": qid, "value": value} for qid, value in found.items()],
        "transcript": english,
        "original_transcript": heard.get("original_text") or "",
        "language": heard.get("language_name") or heard.get("language"),
        "seconds": heard.get("seconds"),
    }
