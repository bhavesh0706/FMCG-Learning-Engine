"""
The Whisper model behind every transcription: a primary model with an automatic fallback.

    FMCG_WHISPER_MODEL           primary model            (default "large-v3-turbo")
    FMCG_WHISPER_FALLBACK_MODEL  fallback model           (default "small"; "none" = no fallback)
    FMCG_WHISPER_DEVICE          "cpu" / "cuda" / "auto"   (default "cpu", as before)
    FMCG_WHISPER_COMPUTE_TYPE    CTranslate2 compute type (default "int8", as before)
    FMCG_WHISPER_CACHE           folder for downloaded models (default: the Hugging Face cache)

Start-up: the primary model is loaded; if that fails (download, files, memory, runtime), the
fallback model is loaded instead and the service keeps running. If both fail, start-up fails:
the service never pretends to transcribe.

Runtime: if the primary model fails while transcribing (a model/runtime error, not a bad
input), it is released, the fallback model is loaded once (thread-safe), and the same audio
is processed again with it. From then on the fallback model is used until the service
restarts. Errors that another model can't fix (invalid arguments, a bad language code) are
raised as they are, without switching. If the fallback model fails too, the error is raised.

Only one model is held at a time. One exception, for a clear reason: large-v3-turbo can't
translate (Whisper's "translate" task). Whisper's translation is only the last fallback of
the translation chain (translation models and Qwen come first); when it is needed and the
active model can't translate, the fallback model is loaded just for that call and released
right after.
"""

from __future__ import annotations

import gc
import os
import threading
import time
from contextlib import contextmanager
from typing import Callable, Optional, TypeVar

from faster_whisper import WhisperModel

T = TypeVar("T")

_NONE = {"", "none", "off", "false", "0"}


def _setting(name: str, default: str) -> str:
    return (os.environ.get(name) or "").strip() or default


PRIMARY = _setting("FMCG_WHISPER_MODEL", "large-v3-turbo")
_fallback_setting = _setting("FMCG_WHISPER_FALLBACK_MODEL", "small")
FALLBACK: Optional[str] = None if _fallback_setting.lower() in _NONE or _fallback_setting == PRIMARY else _fallback_setting
DEVICE = _setting("FMCG_WHISPER_DEVICE", "cpu")
COMPUTE_TYPE = _setting("FMCG_WHISPER_COMPUTE_TYPE", "int8")
CACHE_DIR = (os.environ.get("FMCG_WHISPER_CACHE") or "").strip() or None

# Errors from the model itself (CTranslate2 raises RuntimeError; out of memory; files on disk).
# ValueError / TypeError mean a bad argument or input: another model can't fix those.
RECOVERABLE_RUNTIME = (RuntimeError, MemoryError, OSError)


class WhisperUnavailable(RuntimeError):
    """No Whisper model could be loaded."""


def can_translate(name: str) -> bool:
    """Whisper's translate task: turbo models were trained without it."""
    return "turbo" not in name.lower()


def _build(name: str) -> WhisperModel:
    """The one place a WhisperModel is created (tests replace this)."""
    return WhisperModel(name, device=DEVICE, compute_type=COMPUTE_TYPE, download_root=CACHE_DIR)


class _Manager:
    def __init__(self):
        self._lock = threading.RLock()
        self._model = None
        self.active: Optional[str] = None
        self.status = "not loaded"      # loading | ready | fallback | failed
        self.fallback_reason: Optional[str] = None
        self.fallback_at: Optional[float] = None
        self._local = threading.local()

    # -- loading -----------------------------------------------------------------
    def _load(self, name: str) -> None:
        started = time.monotonic()
        print(f"Loading Whisper model: {name} (device={DEVICE}, compute_type={COMPUTE_TYPE})")
        self._model = _build(name)
        self.active = name
        print(f"Whisper model ready: {name} ({time.monotonic() - started:.1f}s)")

    def _release(self) -> None:
        self._model = None
        self.active = None
        gc.collect()

    def _switch_to_fallback(self, reason: str) -> None:
        """Called with the lock held. Loads the fallback model or raises WhisperUnavailable."""
        failed = self.active or PRIMARY
        self._release()
        if not FALLBACK:
            self.status = "failed"
            raise WhisperUnavailable(f"Whisper model {failed} failed ({reason}) and no fallback model is configured.")
        print(f"WHISPER FALLBACK: {failed} -> {FALLBACK}. Reason: {reason}")
        self.status = "loading"
        try:
            self._load(FALLBACK)
        except Exception as e:  # noqa: BLE001 - both models failed: say so
            self.status = "failed"
            raise WhisperUnavailable(f"Whisper model {failed} failed ({reason}); fallback {FALLBACK} failed too: {_brief(e)}") from e
        self.status = "fallback"
        self.fallback_reason = reason
        self.fallback_at = time.time()

    def load(self) -> None:
        """Start-up: the primary model, else the fallback model."""
        with self._lock:
            if self._model is not None:
                return
            self.status = "loading"
            try:
                self._load(PRIMARY)
                self.status = "ready"
            except Exception as e:  # noqa: BLE001 - any start-up failure of the primary model
                self._switch_to_fallback(f"could not load {PRIMARY}: {_brief(e)}")

    # -- use ---------------------------------------------------------------------
    def run(self, fn: Callable[[WhisperModel], T]) -> T:
        """Runs fn(model). fn must finish all work (consume lazy segments) before returning."""
        self.load()
        with self._lock:
            model, name = self._model, self.active
        try:
            result = fn(model)
        except RECOVERABLE_RUNTIME as e:
            if isinstance(e, WhisperUnavailable) or name != PRIMARY or not FALLBACK:
                raise
            reason = f"{name} failed during transcription: {_brief(e)}"
        else:
            self._note_used(name)
            return result
        # Outside the except block: the error (and its traceback) no longer holds the failed
        # model, so it is really released before the fallback model is loaded.
        failed, model = name, None
        with self._lock:
            # Another thread may already have switched: then just retry with its model.
            if self.active == failed:
                self._switch_to_fallback(reason)
            model, name = self._model, self.active
        print(f"Retrying this audio with Whisper model {name}.")
        result = fn(model)
        self._note_used(name)
        return result

    def run_task(self, task: str, fn: Callable[[WhisperModel], T]) -> T:
        """run(fn), except Whisper's translate task on a model that can't translate (turbo):
        that one call uses the fallback model, loaded for it and released right after."""
        self.load()
        with self._lock:
            name = self.active
        if task != "translate" or can_translate(name):
            return self.run(fn)
        with self._translator(name) as model:
            result = fn(model)
        self._note_used(f"{FALLBACK} (translation)")
        return result

    @contextmanager
    def _translator(self, active: str):
        if not FALLBACK or not can_translate(FALLBACK):
            raise WhisperUnavailable(f"{active} can't translate and no translation-capable fallback model is configured.")
        with self._lock:  # one temporary model at a time
            print(f"{active} can't translate: loading {FALLBACK} for Whisper's translation only.")
            temp = _build(FALLBACK)
            try:
                yield temp
            finally:
                del temp
                gc.collect()

    # -- per-recording record of the models used ---------------------------------
    def begin_recording(self) -> None:
        self._local.used = []

    def used_models(self) -> list[str]:
        return list(dict.fromkeys(getattr(self._local, "used", [])))

    def _note_used(self, name: str) -> None:
        if hasattr(self._local, "used"):
            self._local.used.append(name)

    def status_info(self) -> dict:
        return {
            "primary_model": PRIMARY,
            "fallback_model": FALLBACK,
            "active_model": self.active,
            "status": self.status,
            "fallback_active": self.status == "fallback",
            "fallback_reason": self.fallback_reason,
            "device": DEVICE,
            "compute_type": COMPUTE_TYPE,
        }


def _brief(e: BaseException) -> str:
    text = " ".join(str(e).split())
    return f"{type(e).__name__}: {text[:200]}" if text else type(e).__name__


manager = _Manager()
