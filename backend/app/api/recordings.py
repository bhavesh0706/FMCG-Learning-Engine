"""
Encrypted consumer recordings: the key devices encrypt with, playback and the access log.
There is no passkey: who may play is decided by the role (services/recording_access.py):
the Super Admin and Admins play any recording, a survey person the recordings of their own surveys.
(services/recording_crypto.py: encryption at rest.)

GET  /recordings/public-key                 the server's PUBLIC key (devices encrypt offline with it)
POST /recordings/{feedback_id}/authorise    -> a 10-minute playback token (logged)
GET  /recordings/{feedback_id}/stream?pt=   the decrypted recording, streamed (Range supported,
                                            no-store, inline only); authenticated by the token
GET  /recordings/{feedback_id}/history      who opened this recording, when, and the outcome
GET  /org/products/{id}/recording-access/history    the product's access log (Super Admin)
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.ownership import account
from app.database.database import get_db
from app.database.models import FeedbackRecord, Product, User
from app.services import recording_access as A
from app.services import recording_crypto as C
from app.services.recordings import resolve_recording

router = APIRouter(tags=["Encrypted recordings"])

MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg",
        ".oga": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".mp4": "video/mp4", ".mov": "video/quicktime",
        ".webm": "video/webm", ".weba": "audio/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}

# Never cached, never offered as a download, never embedded by other sites.
SAFE_HEADERS = {
    "Cache-Control": "no-store, private, max-age=0",
    "Pragma": "no-cache",
    "Content-Disposition": "inline",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "cross-origin",
    "Referrer-Policy": "no-referrer",
}


def _fail(e: A.AccessError):
    raise HTTPException(status_code=e.status, detail=str(e))


def _ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


# ---------------------------------------------------------------- devices
@router.get("/recordings/public-key")
def public_key(db: Session = Depends(get_db)):
    """Not secret: it can only encrypt. The private key never leaves the server."""
    return C.public_key_info(db)


# ---------------------------------------------------------------- playback
class PasskeyIn(BaseModel):
    passkey: Optional[str] = Field(default=None, max_length=128)  # no longer needed (older apps still send it)


@router.post("/recordings/{feedback_id}/authorise")
def authorise(feedback_id: int, request: Request, body: Optional[PasskeyIn] = None, db: Session = Depends(get_db)):
    me = account(request)
    try:
        out = A.authorise_playback(db, me, feedback_id, body.passkey if body else None, _ip(request))
    except A.AccessError as e:
        _fail(e)
    return {**out, "stream_url": f"/recordings/{feedback_id}/stream?pt={out['token']}"}


_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


@router.get("/recordings/{feedback_id}/stream")
def stream(feedback_id: int, request: Request, pt: str = "", db: Session = Depends(get_db)):
    """Decrypts on the server and streams. Authenticated by the playback token (players can't send
    headers); the first request of a token is logged as "played"."""
    try:
        user_id = A.token_user(db, pt, feedback_id)
    except A.AccessError as e:
        _fail(e)
    rec = db.get(FeedbackRecord, feedback_id)
    path = resolve_recording(rec.video_path) if rec and rec.video_path else None
    if path is None:
        raise HTTPException(status_code=404, detail="The recording file isn't on the server.")
    name = Path(rec.original_filename or path.name).name
    media_type = MIME.get(Path(name).suffix.lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    user = db.get(User, user_id)
    encrypted = bool(rec.media_encrypted and rec.media_wrapped_key)
    if encrypted:
        data_key = C.unwrap_key(db, rec.media_key_id, rec.media_wrapped_key)
        size = C.layout(path).size
    else:
        data_key, size = None, path.stat().st_size  # an older recording stored before encryption

    start, end, status = 0, size - 1, 200
    match = _RANGE.match(request.headers.get("range", "").strip())
    if match and size:
        a, b = match.groups()
        if a:
            start, end = int(a), min(int(b) if b else size - 1, size - 1)
        elif b:
            start, end = max(0, size - int(b)), size - 1
        if start > end or start >= size:
            return JSONResponse(status_code=416, content={"detail": "Range not satisfiable."},
                                headers={"Content-Range": f"bytes */{size}"})
        status = 206
    if start == 0 and user is not None:
        A.log(db, {"id": user.id, "name": user.name, "role": user.role}, "played", None, feedback_id, rec.response_id, _ip(request))

    def body():
        if encrypted:
            yield from C.decrypt_range(path, data_key, start, end)
        else:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    part = f.read(min(1024 * 1024, left))
                    if not part:
                        break
                    left -= len(part)
                    yield part

    headers = {**SAFE_HEADERS, "Accept-Ranges": "bytes", "Content-Length": str(end - start + 1 if size else 0)}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(body(), status_code=status, media_type=media_type, headers=headers)


@router.get("/recordings/{feedback_id}/history")
def recording_history(feedback_id: int, request: Request, db: Session = Depends(get_db)):
    me = account(request)
    try:
        _, product_id, response_id = A.recording_of(db, feedback_id)
        if me.get("role") not in ("client", "admin"):
            raise A.AccessError("Only the Super Admin or an Admin can see who played a recording.", 403, "not_authorised")
    except A.AccessError as e:
        _fail(e)
    return {"feedback_id": feedback_id, "history": A.access_history(db, feedback_id=feedback_id)}


# ---------------------------------------------------------------- Super Admin
def _client(request: Request) -> dict:
    me = account(request)
    if me.get("role") != "client":
        raise HTTPException(status_code=403, detail="Recording passkeys are managed by the Super Admin.")
    return me


def _product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    return product


@router.get("/org/products/{product_id}/recording-access/history")
def product_history(product_id: int, request: Request, db: Session = Depends(get_db)):
    _client(request)
    return {"product_id": product_id, "history": A.access_history(db, product_id=product_id, limit=200)}
