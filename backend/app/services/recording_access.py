"""
Who may play a consumer recording (services/recording_crypto.py explains the encryption at rest).

  Super Admin and Admins  play any recording.
  Survey person           plays the recordings of their own surveys.

There is no passkey. Opening a recording gives a playback token valid for 10 minutes, for one
recording and one user; the stream decrypts on the server. Every attempt (granted, not allowed,
played) is written to recording_access_log.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.database.models import (
    FeedbackRecord,
    PlaybackToken,
    RecordingAccessLog,
    SurveyResponse,
)

TOKEN_MINUTES = 10


class AccessError(Exception):
    def __init__(self, message: str, status: int = 403, outcome: str = "not_authorised"):
        super().__init__(message)
        self.status = status
        self.outcome = outcome


def recording_of(db: Session, feedback_id: int):
    """(FeedbackRecord, product_id, response_id) of a recording."""
    rec = db.get(FeedbackRecord, feedback_id)
    if rec is None:
        raise AccessError("Recording not found.", 404, "not_found")
    product_id = None
    if rec.response_id:
        response = db.get(SurveyResponse, rec.response_id)
        product_id = response.product_id if response else None
    product_id = product_id or getattr(rec, "product_id", None)
    return rec, product_id, rec.response_id


def may_play(db: Session, user: dict, product_id: Optional[int], response_id: Optional[int] = None) -> None:
    """Role rule: the Super Admin and Admins play any recording; a survey person plays the recordings
    of their own surveys. No passkey."""
    role = user.get("role")
    if role in ("client", "admin"):
        return
    if role == "executive":
        response = db.get(SurveyResponse, response_id) if response_id else None
        if response is not None and response.user_id == user.get("id"):
            return
        raise AccessError("You can play only the recordings of your own surveys.", 403, "not_authorised")
    raise AccessError("You can't play consumer recordings.", 403, "not_authorised")


def log(db: Session, user: dict, outcome: str, product_id=None, feedback_id=None, response_id=None, ip=None) -> None:
    db.add(RecordingAccessLog(user_id=user.get("id"), user_name=user.get("name"), role=user.get("role"), product_id=product_id,
                              feedback_id=feedback_id, response_id=response_id, outcome=outcome, ip=(ip or "")[:64] or None))
    db.commit()


def authorise_playback(db: Session, user: dict, feedback_id: int, passkey: Optional[str] = None, ip: Optional[str] = None) -> dict:
    """A playback token straight away (no passkey): the Super Admin and Admins for any recording, a
    survey person for the recordings of their own surveys. `passkey` is ignored (older app versions
    still send one). Every attempt is logged."""
    rec, product_id, response_id = recording_of(db, feedback_id)
    try:
        may_play(db, user, product_id, response_id)
    except AccessError as e:
        log(db, user, e.outcome, product_id, feedback_id, response_id, ip)
        raise
    token = secrets.token_urlsafe(32)
    db.add(PlaybackToken(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.get("id"), feedback_id=feedback_id,
                         expires_at=datetime.utcnow() + timedelta(minutes=TOKEN_MINUTES)))
    db.query(PlaybackToken).filter(PlaybackToken.expires_at < datetime.utcnow()).delete(synchronize_session=False)
    log(db, user, "granted", product_id, feedback_id, response_id, ip)
    return {"token": token, "expires_in": TOKEN_MINUTES * 60, "kind": "video" if _is_video(rec) else "audio"}


def _is_video(rec: FeedbackRecord) -> bool:
    name = (getattr(rec, "original_filename", "") or "").lower()
    return not name.endswith((".m4a", ".mp3", ".wav", ".aac", ".ogg", ".opus", ".webm.audio"))


def token_user(db: Session, token: str, feedback_id: int) -> int:
    """The user a valid playback token belongs to (for this recording only)."""
    row = db.query(PlaybackToken).filter(PlaybackToken.token_hash == hashlib.sha256((token or "").encode()).hexdigest()).first()
    if row is None or row.feedback_id != feedback_id or row.expires_at < datetime.utcnow():
        raise AccessError("This playback link has expired. Open the recording again.", 403, "expired")
    return row.user_id


def access_history(db: Session, product_id: Optional[int] = None, feedback_id: Optional[int] = None, limit: int = 100) -> list:
    q = db.query(RecordingAccessLog)
    if product_id is not None:
        q = q.filter(RecordingAccessLog.product_id == product_id)
    if feedback_id is not None:
        q = q.filter(RecordingAccessLog.feedback_id == feedback_id)
    return [{"at": r.at.isoformat(timespec="seconds") + "Z", "user": r.user_name, "role": r.role, "outcome": r.outcome,
             "feedback_id": r.feedback_id, "response_id": r.response_id}
            for r in q.order_by(RecordingAccessLog.at.desc(), RecordingAccessLog.id.desc()).limit(limit)]
