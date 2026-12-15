"""
Speech-to-text for customer feedback, in the customer's own language.

Flow for every recording:
    1. Detect the spoken language from Whisper's full detection distribution
    2. Transcribe in that language    -> original_transcript
    3. Translate that text to English, most accurate first:
         a. a translation model (IndicTrans2 / NLLB-200 / Google, see
            translation_service.py), when the transcript is in the language's own script
         b. Qwen (the same Ollama model that analyses the feedback), which also
            understands Indian languages written in English letters
            ("swad manhe khoog gamyo")
         c. Whisper's own speech-to-English translation, only as the last fallback
            (the small model often gets meaning wrong, e.g. turns praise into criticism;
            large-v3-turbo can't translate, so the fallback model does this step)
                                      -> english_transcript (same timestamps style)

Models: large-v3-turbo by default, with "small" as the automatic fallback
(FMCG_WHISPER_MODEL / FMCG_WHISPER_FALLBACK_MODEL; see whisper_models.py).

`transcribe()` keeps its old return type (a list of {start, end, text}) and now
returns English, so the existing analysis pipeline works without changes.
Use `transcribe_multilingual()` when you also need the language and the
original-language transcript.

Quick test without the web app:
    python -m services.whisper_service path/to/audio.wav
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Optional

from faster_whisper import decode_audio

from services.audio_cleanup import prepare_audio
# Translation runs in a separate helper process, so a crash or stall there can never
# break the analysis (the recording then uses Whisper's own translation).
from services.translation_runner import translate_segments
# Qwen via Ollama, for translating transcripts (see _translate_with_llm).
from services import ollama_service

# Language Whisper actually used in its latest transcription (when not forced).
_last_language: Optional[str] = None

# The Whisper model: large-v3-turbo with "small" as automatic fallback (whisper_models.py).
# Loaded now, at start-up, as before; if the primary model can't load, the fallback is used.
from services.whisper_models import manager as whisper  # noqa: E402

whisper.load()

SAMPLE_RATE = 16000

# Decoding that can't get stuck. Whisper sometimes loops on one syllable ("પે પે પે ...");
# by default it then retries the whole 30-second window at 6 temperatures, each up to 448
# tokens, which took ~4 minutes per window on CPU and looked like a frozen analysis.
# No repeated 3-token phrases, a mild repetition penalty, 3 fallback temperatures and a
# token cap per window keep every pass to seconds.
LOOP_SAFE = {
    "no_repeat_ngram_size": 3,
    "repetition_penalty": 1.1,
    "temperature": [0.0, 0.4, 0.8],
    "max_new_tokens": 224,
}
# The repair step re-transcribes at most this many lines, within this many seconds.
REPAIR_MAX_LINES = int(os.environ.get("FMCG_REPAIR_MAX_LINES", "8"))
REPAIR_MAX_SECONDS = float(os.environ.get("FMCG_REPAIR_MAX_SECONDS", "60"))

# Display names for languages Whisper can recognise (used in messages too,
# so an unsupported language can be named, e.g. "Yoruba").
LANGUAGE_NAMES = {
    "en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "mr": "Marathi",
    "bn": "Bengali", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi",
    "ur": "Urdu", "as": "Assamese", "ne": "Nepali", "sa": "Sanskrit", "sd": "Sindhi",
    "si": "Sinhala", "my": "Burmese", "yo": "Yoruba", "ha": "Hausa", "sw": "Swahili",
    "ar": "Arabic", "fa": "Persian", "fr": "French", "es": "Spanish", "pt": "Portuguese",
    "de": "German", "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "id": "Indonesian",
    "th": "Thai", "vi": "Vietnamese", "ru": "Russian", "tr": "Turkish", "nn": "Norwegian Nynorsk",
    "cy": "Welsh",
}

# Languages customers are expected to speak. Detection only chooses from these.
# Default: English + Indian languages. Change it without editing code, e.g. in
# PowerShell before starting uvicorn:
#   $env:FMCG_LANGUAGES = "en,hi,ta,te,mr"
DEFAULT_LANGUAGES = ["en", "hi", "ta", "te", "mr", "bn", "gu", "kn", "ml", "pa", "ur"]
_configured = [c.strip().lower() for c in os.environ.get("FMCG_LANGUAGES", "").split(",") if c.strip()]
SUPPORTED_LANGUAGES = {c: LANGUAGE_NAMES.get(c, c) for c in (_configured or DEFAULT_LANGUAGES)}

# If Whisper is at least this sure the speech is a language outside the list,
# the result is flagged as possibly unsupported instead of being trusted.
UNSUPPORTED_WARNING_PROBABILITY = 0.60

# Spoken Hindi is often detected as Urdu (same spoken language, different script).
# Merge Urdu into Hindi so the transcript comes out in Devanagari.
MERGE_INTO = {"ur": "hi"}

# Below this (after re-scoring among supported languages) the result is flagged
# as uncertain so it can be shown or reviewed.
MIN_CONFIDENCE = 0.50

# If Whisper's own top guess (over all languages) is below this, it did not
# really recognise the speech, e.g. "my" at 27%. Treated as uncertain.
MIN_RAW_PROBABILITY = 0.35

# If almost none of the probability is on a supported language, the audio is
# most likely silence or noise.
MIN_SUPPORTED_MASS = 0.05
FALLBACK_LANGUAGE = "en" if "en" in SUPPORTED_LANGUAGES else next(iter(SUPPORTED_LANGUAGES))

# Number of 30-second windows sampled for detection (not only the first one).
DETECTION_WINDOWS = 4

# Brand and product names Whisper should listen for, so "Dove Daily Shine
# Shampoo" isn't written as "D'Auf" or "Delishein Shape". Keep the list short
# and relevant: a long list of unrelated names can make results worse.
# Override without editing code, e.g. in PowerShell before starting uvicorn:
#   $env:FMCG_BRAND_HINTS = "Dove, Daily Shine, Sunsilk, Clinic Plus"
DEFAULT_BRAND_HINTS = [
    "Dove", "Daily Shine", "Sunsilk", "Clinic Plus", "Pantene", "Head & Shoulders",
    "Surf Excel", "Ariel", "Tide", "Rin", "Lux", "Lifebuoy", "Dettol", "Colgate",
    "Maggi", "Amul", "Tata Sampann", "Britannia", "Parle-G", "Nivea", "shampoo", "detergent",
]
BRAND_HINTS = [
    w.strip() for w in os.environ.get("FMCG_BRAND_HINTS", "").split(",") if w.strip()
] or DEFAULT_BRAND_HINTS
HOTWORDS = ", ".join(BRAND_HINTS)


# A short sentence in the language's own script, given to Whisper as the start of the
# conversation. Without it the "small" model often drifts into English half-way through
# Indian-language speech, or writes only punctuation ("। । ।") for the last sentences,
# so whole parts of the feedback were lost before translation.
SCRIPT_PROMPTS = {
    "hi": "यह ग्राहक की प्रतिक्रिया हिंदी में है।",
    "mr": "हा ग्राहकाचा अभिप्राय मराठीत आहे.",
    "gu": "આ ગ્રાહકનો પ્રતિસાદ ગુજરાતીમાં છે.",
    "ta": "இது தமிழில் வாடிக்கையாளர் கருத்து.",
    "te": "ఇది తెలుగులో కస్టమర్ అభిప్రాయం.",
    "bn": "এটি বাংলায় গ্রাহকের মতামত।",
    "kn": "ಇದು ಕನ್ನಡದಲ್ಲಿ ಗ್ರಾಹಕರ ಅಭಿಪ್ರಾಯ.",
    "ml": "ഇത് മലയാളത്തിലുള്ള ഉപഭോക്താവിന്റെ അഭിപ്രായമാണ്.",
    "pa": "ਇਹ ਪੰਜਾਬੀ ਵਿੱਚ ਗਾਹਕ ਦੀ ਰਾਏ ਹੈ।",
    "ur": "یہ اردو میں گاہک کی رائے ہے۔",
    "or": "ଏହା ଓଡ଼ିଆରେ ଗ୍ରାହକଙ୍କ ମତାମତ।",
    "ne": "यो नेपालीमा ग्राहकको प्रतिक्रिया हो।",
}


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

def choose_language(all_language_probs) -> dict:
    """
    Choose the language Whisper itself considers most likely.

    We do NOT restrict detection to the FMCG/Indian language list.
    Whisper's detected language is preserved so that non-Indian languages
    can also be transcribed and translated into English.
    """
    probs = {
        code: float(prob)
        for code, prob in (all_language_probs or [])
    }

    if not probs:
        return {
            "language": FALLBACK_LANGUAGE,
            "language_name": LANGUAGE_NAMES.get(
                FALLBACK_LANGUAGE,
                FALLBACK_LANGUAGE
            ),
            "confidence": 0.0,
            "low_confidence": True,
            "reason": "no language probabilities returned",
            "raw_language": FALLBACK_LANGUAGE,
            "raw_probability": 0.0,
            "top_candidates": [],
            "possibly_unsupported": False,
            "unsupported_language": None,
            "unsupported_language_name": None,
        }

    # Merge Urdu into Hindi as before.
    for src, dst in MERGE_INTO.items():
        if src in probs:
            probs[dst] = probs.get(dst, 0.0) + probs.pop(src)

    # IMPORTANT:
    # Choose from Whisper's COMPLETE language distribution,
    # not only SUPPORTED_LANGUAGES.
    ranked = sorted(
        probs.items(),
        key=lambda kv: kv[1],
        reverse=True
    )

    raw_top = ranked[0]
    raw_language = raw_top[0]
    raw_probability = raw_top[1]

    total_probability = sum(probs.values())

    confidence = (
        raw_probability / total_probability
        if total_probability > 0
        else 0.0
    )

    language_name = LANGUAGE_NAMES.get(
        raw_language,
        raw_language
    )

    possibly_unsupported = (
        raw_language not in SUPPORTED_LANGUAGES
    )

    low_confidence = (
        confidence < MIN_CONFIDENCE
        or raw_probability < MIN_RAW_PROBABILITY
    )

    if raw_probability < MIN_RAW_PROBABILITY:
        reason = "Whisper did not clearly recognise the language."
    elif possibly_unsupported:
        reason = (
            f"Whisper detected {language_name}, "
            "which is outside the configured FMCG language list."
        )
    else:
        reason = ""

    return {
        "language": raw_language,
        "language_name": language_name,
        "confidence": round(confidence, 4),
        "low_confidence": low_confidence,
        "reason": reason,
        "raw_language": raw_language,
        "raw_probability": round(raw_probability, 4),
        "top_candidates": [
            (code, round(prob / total_probability, 4))
            for code, prob in ranked[:5]
        ],
        "possibly_unsupported": possibly_unsupported,
        "unsupported_language": (
            raw_language
            if possibly_unsupported
            else None
        ),
        "unsupported_language_name": (
            language_name
            if possibly_unsupported
            else None
        ),
    }


def detect_language(audio_path_or_array) -> dict:
    """Detect the spoken language from Whisper's full distribution."""
    audio = _load(audio_path_or_array)

    def detect(model):
        try:
            _, _, probs = model.detect_language(
                audio=audio,
                vad_filter=True,  # ignore silence, which otherwise looks like random languages
                language_detection_segments=DETECTION_WINDOWS,
            )
            return probs
        except (AttributeError, TypeError):
            # Older faster-whisper: detection still runs inside transcribe(), before any text.
            _, info = model.transcribe(audio, vad_filter=True, beam_size=1)
            return info.all_language_probs or [(info.language, info.language_probability)]

    all_probs = whisper.run(detect)

    result = choose_language(all_probs)

    print("\n========== WHISPER LANGUAGE DETECTION ==========")
    print(f"Whisper's raw guess : {result['raw_language']} ({result['raw_probability']:.2%})")
    print(f"Chosen language     : {result['language_name']} ({result['language']})")
    print(f"Confidence          : {result['confidence']:.2%}"
          + ("  <- uncertain" if result["low_confidence"] else ""))
    if result["top_candidates"]:
        print("Top candidates      : " + ", ".join(f"{c} {p:.0%}" for c, p in result["top_candidates"]))
    if result["reason"]:
        print(f"Note                : {result['reason']}")
    if result.get("possibly_unsupported"):
        print("WARNING             : results for this recording may be unreliable")
    print("================================================\n")
    return result


# ---------------------------------------------------------------------------
# Transcription
# ---------------------------------------------------------------------------

def _load(audio_path_or_array):
    if isinstance(audio_path_or_array, (str, bytes)) or hasattr(audio_path_or_array, "__fspath__"):
        return decode_audio(str(audio_path_or_array), sampling_rate=SAMPLE_RATE)
    return audio_path_or_array  # already a numpy array


_HINT_WORDS = {
    w for name in BRAND_HINTS for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1
}


def _segment_is_hint_loop(text: str) -> bool:
    """
    One segment that is a long, repeating list of hint words, e.g.
    "Tata Sampann, Britannia, Parle-G, Nivea, Tata Sampann, Britannia, ...".
    Needs length, mostly hint words AND repetition, so a normal sentence that
    names a brand ("I use Dove Daily Shine shampoo") is never caught.
    """
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) < 12:
        return False
    hinted = sum(1 for w in words if w in _HINT_WORDS)
    repeated = len(set(words)) / len(words) < 0.5
    return hinted / len(words) >= 0.6 and repeated


def looks_like_hint_echo(segments: list[dict]) -> bool:
    """
    True when Whisper repeated its brand hints instead of real words.
    It does this when it can't follow the speech: it writes its hints
    ("Dettol, Parle-G, Nivea, ...") instead of what was said.
      - the whole transcript is mostly hint words, or
      - one segment is a long repeating loop of hint words (real speech in the
        other segments used to hide it from the whole-transcript check)
    """
    if not _HINT_WORDS:
        return False
    if any(_segment_is_hint_loop(str(s.get("text", ""))) for s in segments):
        return True
    words = re.findall(r"[a-z0-9]+", " ".join(s["text"] for s in segments).lower())
    if len(words) < 4:
        return False
    hinted = sum(1 for w in words if w in _HINT_WORDS)
    return hinted / len(words) >= 0.4


def transcript_is_usable(segments: list[dict]) -> bool:
    """
    Reject obviously unreliable Whisper output using both:
    1. transcript structure
    2. Whisper's confidence metadata
    """
    if not segments:
        return False

    valid_texts = []
    for segment in segments:
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        avg_logprob = float(segment.get("avg_logprob", -10.0))
        no_speech_prob = float(segment.get("no_speech_prob", 1.0))
        compression_ratio = float(segment.get("compression_ratio", 0.0))

        # Very poor Whisper confidence.
        if avg_logprob < -1.2:
            continue
        # Whisper thinks this is probably not speech.
        if no_speech_prob > 0.75 and avg_logprob < -0.8:
            continue
        # Abnormal compression ratio often means looping/hallucination.
        if compression_ratio > 2.4:
            continue

        valid_texts.append(text)

    if not valid_texts:
        return False

    full_text = " ".join(valid_texts)
    # \w matches letters of every script (Devanagari, Gujarati, Tamil, ...), not only a-z.
    words = re.findall(r"\w+", full_text.lower())
    unique_words = set(words)
    
    # Reject empty or extremely short results
    if len(words) < 4:
        return False
        
    # Reject a transcript where one word dominates almost everything.
    if unique_words:
        most_common_count = max(
            words.count(word)
            for word in unique_words
        )
        if len(words) >= 6 and (
            most_common_count / len(words)
        ) >= 0.60:
            return False

    # Require a reasonable amount of actual text.
    if len(full_text) < 12:
        return False
        
    return True


def retry_transcription(audio, task: str) -> list[dict]:
    """
    Second-pass Whisper attempt for a bad/uncertain transcript.
    This deliberately does NOT force a language because the first
    language detection was already unreliable.
    """
    print(
        f"Retrying Whisper transcription "
        f"(task={task}, automatic language detection)..."
    )
    global _last_language

    def run(model):
        segments, info = model.transcribe(
            audio,
            language=None,
            task=task,
            beam_size=8,
            vad_filter=False,
            condition_on_previous_text=True,
            **{**LOOP_SAFE, "temperature": 0.0},
        )
        return list(segments), info  # decode here, so a model error is caught by the fallback

    segments, info = whisper.run_task(task, run)
    results = []
    for s in segments:
        text = s.text.strip()
        if not text:
            continue
        results.append({
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": text,
            "avg_logprob": float(s.avg_logprob),
            "no_speech_prob": float(s.no_speech_prob),
            "compression_ratio": float(s.compression_ratio),
        })
    if task == "transcribe":
        _last_language = getattr(info, "language", None)
    return results


def _run(audio, language: str, task: str, use_hints: bool = True) -> list[dict]:
    # The brand hints are English words. For speech in another language they pull Whisper
    # into English after a few seconds (and end in "। । ।"), so there the native-script
    # starting hint (SCRIPT_PROMPTS) is used instead.
    if task == "transcribe" and SCRIPT_PROMPTS.get(language):
        use_hints = False
    segments = _transcribe_once(audio, language, task, HOTWORDS if use_hints else None)
    # Whisper sometimes just copies the end of the starting hint (e.g. "છે." from the Gujarati
    # hint) and skips the speech that follows: then transcribe once more without the hint.
    if task == "transcribe" and SCRIPT_PROMPTS.get(language) and _echoes_prompt(segments, language):
        print("Transcript copied the starting hint; transcribing again without it.")
        plain = _transcribe_once(audio, language, task, None, prompt="")
        if sum(len(s["text"]) for s in plain) > sum(len(s["text"]) for s in segments):
            segments = plain
    if task == "transcribe" and language:
        segments = _repair_segments(audio, segments, language)
    if use_hints and HOTWORDS and looks_like_hint_echo(segments):
        print("Transcript repeated the brand hints instead of real speech; redoing without hints.")
        segments = _transcribe_once(audio, language, task, None)
    # A loop that survived the redo is never real speech: leave it out, so it
    # can't reach the translation or the analysis.
    kept = [s for s in segments if not _segment_is_hint_loop(str(s.get("text", "")))]
    if len(kept) < len(segments):
        print(f"Removed {len(segments) - len(kept)} segment(s) that only repeated brand names.")
    return kept


def _echoes_prompt(segments: list[dict], lang: str) -> bool:
    """A line that is only a piece of the language's starting hint (not real speech)."""
    import re as _re

    hint = _re.sub(r"[\W_]+", "", SCRIPT_PROMPTS.get(lang, ""))
    for seg in segments:
        text = _re.sub(r"[\W_]+", "", str(seg.get("text", "")))
        if text and len(text) <= 12 and text in hint:
            return True
    return False


def _transcribe_once(audio, language: str, task: str, hotwords, vad: bool = True, prompt: Optional[str] = None) -> list[dict]:
    """prompt: "" = no starting hint; None = the language's script hint (SCRIPT_PROMPTS)."""
    global _last_language

    def run(model):
        segments, info = model.transcribe(
            audio,
            language=language,          # fixed, so Whisper doesn't re-guess per window
            task=task,                  # "transcribe" (same language) or "translate" (to English)
            beam_size=5,
            vad_filter=vad,
            condition_on_previous_text=False,  # stops repeated / invented lines
            hotwords=hotwords or None,  # brand names to listen for
            # Keeps Whisper writing the speaker's own language and script (see SCRIPT_PROMPTS).
            initial_prompt=prompt if prompt is not None else (SCRIPT_PROMPTS.get(language) if task == "transcribe" else None),
            **LOOP_SAFE,
        )
        return list(segments), info  # decode here, so a model error is caught by the fallback

    segments, info = whisper.run_task(task, run)
    results = []
    for s in segments:
        text = s.text.replace("\ufffd", "").strip()  # "�": a broken character, never speech
        if not text:
            continue
        results.append({
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": text,
            # Whisper confidence / quality signals
            "avg_logprob": float(s.avg_logprob),
            "no_speech_prob": float(s.no_speech_prob),
            "compression_ratio": float(s.compression_ratio),
        })
    if task == "transcribe":
        _last_language = language or getattr(info, "language", None)
    return results


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text or "")


def _in_script_share(text: str, lang: str) -> float:
    """Share of the letters written in the language's own script (1.0 when it has none)."""
    script = LANGUAGE_SCRIPT.get(lang)
    letters = [ch for ch in text or "" if ch.isalpha()]
    if not script or not letters:
        return 1.0
    return sum(1 for ch in letters if _script_of(ch) == script) / len(letters)


def _segment_broken(seg: dict, lang: str) -> str:
    """Why a transcribed line can't be trusted ("" when it is fine)."""
    text = str(seg.get("text", ""))
    if not _has_letters(text):
        return "no words"  # e.g. "। । । ।" or "....": speech that wasn't recognised
    if LANGUAGE_SCRIPT.get(lang) and _in_script_share(text, lang) < 0.3:
        return "drifted out of the language"  # e.g. Whisper switched to English
    return ""


def _trustworthy_redo(seg: dict, lang: str) -> bool:
    """A re-transcribed line is used only if it is real, confident speech, not an echo of
    the starting hint (on a few seconds of audio Whisper sometimes just repeats it)."""
    from difflib import SequenceMatcher

    if _segment_broken(seg, lang):
        return False
    if seg.get("avg_logprob", 0) < -1.0 or seg.get("no_speech_prob", 0) > 0.6:
        return False
    text = str(seg.get("text", ""))
    return SequenceMatcher(None, text, SCRIPT_PROMPTS.get(lang, "")).ratio() < 0.45


def _repair_segments(audio, segments: list[dict], lang: str) -> list[dict]:
    """
    Lines that came out as punctuation only, or that drifted into another language,
    are transcribed again on their own (with the language hint, a little audio either
    side). Fixed lines replace them; lines with no words that can't be fixed are left
    out, so nothing like "......" reaches the translation.
    """
    if not segments or not SCRIPT_PROMPTS.get(lang):
        return segments
    # Most lines in another script: the whole transcript is written that way (e.g. Gujarati
    # speech in Devanagari letters). Re-transcribing line by line can't change that and only
    # costs minutes, so keep it as it is; the translation step works from it.
    drifted = sum(1 for seg in segments if _segment_broken(seg, lang) == "drifted out of the language")
    if drifted > len(segments) / 2:
        print(f"Transcript check ({LANGUAGE_NAMES.get(lang, lang)}): {drifted} of {len(segments)} lines are in another "
              "script; kept as they are (no line-by-line repair).")
        return segments
    import time as _time

    started = _time.monotonic()
    tried = 0
    total = len(audio) / SAMPLE_RATE
    out: list[dict] = []
    repaired = dropped = 0
    for seg in segments:
        problem = _segment_broken(seg, lang)
        if not problem:
            out.append(seg)
            continue
        start = max(0.0, float(seg["start"]) - 0.3)
        end = min(total, float(seg["end"]) + 0.3)
        redo = []
        out_of_budget = tried >= REPAIR_MAX_LINES or _time.monotonic() - started > REPAIR_MAX_SECONDS
        if end - start >= 0.5 and not out_of_budget:
            tried += 1
            piece = audio[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
            try:
                redo = _transcribe_once(piece, lang, "transcribe", None, vad=False)
            except Exception as e:  # a repair attempt must never break the transcript
                print(f"Re-transcribing {seg['start']}-{seg['end']}s failed: {e}")
        redo = [r for r in redo if _trustworthy_redo(r, lang)]
        if redo:
            for r in redo:
                r["start"] = round(start + r["start"], 2)
                r["end"] = round(min(end, start + r["end"]), 2)
            out.extend(redo)
            repaired += 1
        elif problem == "no words":
            dropped += 1
        else:
            out.append(seg)  # e.g. a sentence really spoken in English: keep it
    if repaired or dropped:
        print(f"Transcript check ({LANGUAGE_NAMES.get(lang, lang)}): re-transcribed {repaired} line(s), "
              f"left out {dropped} line(s) with no recognisable words.")
    return out


# Unicode ranges of the script each language is written in.
SCRIPTS = {
    "devanagari": (0x0900, 0x097F), "bengali": (0x0980, 0x09FF), "gurmukhi": (0x0A00, 0x0A7F),
    "gujarati": (0x0A80, 0x0AFF), "oriya": (0x0B00, 0x0B7F), "tamil": (0x0B80, 0x0BFF),
    "telugu": (0x0C00, 0x0C7F), "kannada": (0x0C80, 0x0CFF), "malayalam": (0x0D00, 0x0D7F),
    "sinhala": (0x0D80, 0x0DFF), "arabic": (0x0600, 0x06FF), "myanmar": (0x1000, 0x109F),
    "cjk": (0x3040, 0x9FFF), "hangul": (0xAC00, 0xD7AF), "cyrillic": (0x0400, 0x04FF), "thai": (0x0E00, 0x0E7F),
}
LANGUAGE_SCRIPT = {
    "hi": "devanagari", "mr": "devanagari", "ne": "devanagari", "sa": "devanagari",
    "bn": "bengali", "as": "bengali", "pa": "gurmukhi", "gu": "gujarati", "or": "oriya",
    "ta": "tamil", "te": "telugu", "kn": "kannada", "ml": "malayalam", "si": "sinhala",
    "ur": "arabic", "sd": "arabic", "ar": "arabic", "fa": "arabic", "my": "myanmar",
    "zh": "cjk", "ja": "cjk", "ko": "hangul", "ru": "cyrillic", "uk": "cyrillic", "th": "thai",
}


def _script_of(ch: str) -> Optional[str]:
    code = ord(ch)
    for name, (lo, hi) in SCRIPTS.items():
        if lo <= code <= hi:
            return name
    return "latin" if ch.isascii() and ch.isalpha() else None


def transcript_problem(segments: list[dict], lang: Optional[str]) -> str:
    """
    Why Whisper's own-language transcript can't be trusted for translation, or "".
    Catches the typical hallucinations of a small model on a language it writes badly:
    the wrong script (Gujarati detected, Telugu letters written), mixed foreign scripts,
    and long run-on "words" without spaces.
    """
    text = " ".join(str(s.get("text", "")) for s in segments).strip()
    if not text:
        return "empty transcript"
    letters = [ch for ch in text if ch.isalpha() or 0x0900 <= ord(ch) <= 0x0DFF]
    if len(letters) < 8:
        return "too little text"
    counts = {}
    for ch in letters:
        sc = _script_of(ch)
        if sc:
            counts[sc] = counts.get(sc, 0) + 1
    total = sum(counts.values()) or 1
    expected = LANGUAGE_SCRIPT.get(lang or "")
    # English words inside Indian-language speech (brands, "packaging") are normal:
    # judge the script only on the non-English letters.
    native = total - counts.get("latin", 0)
    if expected:
        if native == 0:
            return "written only in English letters"
        share = counts.get(expected, 0) / native
        if share < 0.6:
            others = {k: v for k, v in counts.items() if k != "latin"}
            main = max(others, key=others.get) if others else "unknown"
            return f"written in {main} script, not {expected} ({share:.0%})"
    foreign = [sc for sc, n in counts.items() if sc not in (expected, "latin") and n / max(1, native) > 0.03]
    if expected and foreign:
        return f"mixed scripts ({', '.join(foreign)})"
    long_words = [w for w in text.split() if len(w) > 40]
    if long_words and sum(len(w) for w in long_words) / max(1, len(text)) > 0.3:
        return "run-on text without word breaks"
    return ""


# ---------------------------------------------------------------------------
# Translation with Qwen (the Ollama model already used for the analysis)
# ---------------------------------------------------------------------------

# "0" turns Qwen translation off (then Whisper's own translation is the fallback).
LLM_TRANSLATE = os.environ.get("FMCG_LLM_TRANSLATE", "1").strip().lower() not in ("0", "false", "off", "no")
LLM_BATCH = 15          # transcript lines per request
LLM_TIMEOUT = 300       # seconds per request

# Words that look like English in romanized speech but mean something else.
# Whisper's own translation misread Gujarati "no swad" ("its taste") as "no taste".
LANGUAGE_NOTES = {
    "gu": 'In Gujarati, "no", "nu", "ni", "na", "ne" after a word mean "of / its / to". '
          'They are NOT the English word "no" and do not make a sentence negative. '
          'Negation in Gujarati is "nathi", "na" before a verb, or "nahi".',
    "hi": 'In Hindi, "ka", "ki", "ke" mean "of". Negation is "nahi", "na", "mat".',
    "mr": 'In Marathi, "cha", "chi", "che" mean "of". Negation is "nahi", "nako".',
}

TRANSLATE_PROMPT = """You are translating a customer's spoken product review into English.
Language: {language}. The text may be written in {language} script or in English letters
(romanized), and may mix in English words and brand names.

Rules:
- Translate the MEANING faithfully and completely: every detail the customer says
  (numbers, durations, quantities, suggestions) must be in the English. Do not summarise.
- The text comes from automatic speech recognition, so words can be misspelled by sound
  (e.g. Hindi "साथ दिन" written for "सात दिन" = "seven days", "सुदार" for "सुधार" = "improvement").
  Use the context to translate what the speaker meant.
- Lines already in English: keep them as they are (fix only obvious recognition errors).
- Keep praise as praise and complaints as complaints. Never add, remove or reverse a negation.
- Keep brand and product names exactly as written.
- Translate every line on its own; return exactly {count} translations, in order.
- If a line is unclear, translate it as literally as you can. Never leave a line out.
{notes}
Lines:
{lines}

Reply with JSON only: {{"translations": ["line 1 in English", "line 2 in English", ...]}}"""


def _llm_translate_batch(texts: list[str], lang: str) -> Optional[list[str]]:
    """One request to Qwen. Returns one English line per input line, or None."""
    language = LANGUAGE_NAMES.get(lang, lang)
    prompt = TRANSLATE_PROMPT.format(
        language=language,
        count=len(texts),
        notes=("- " + LANGUAGE_NOTES[lang] + "\n") if lang in LANGUAGE_NOTES else "",
        lines="\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts)),
    )
    try:
        raw = ollama_service.call_llm(
            prompt=prompt,
            num_predict=min(4000, 80 * len(texts) + 120),
            temperature=0.1,
            timeout=LLM_TIMEOUT,
            json_mode=True,
        )
        data = json.loads(raw)
    except Exception as e:
        print(f"Qwen translation request failed: {e.__class__.__name__}: {e}")
        return None
    out = data.get("translations") if isinstance(data, dict) else data
    if not isinstance(out, list) or len(out) != len(texts):
        got = len(out) if isinstance(out, list) else "no list"
        print(f"Qwen returned {got} translations for {len(texts)} lines.")
        return None
    cleaned = []
    for item in out:
        text = item.get("text", "") if isinstance(item, dict) else item
        text = re.sub(r"^\s*\d+[.)]\s*", "", str(text or "")).strip()  # drop "1. " numbering
        if not text:
            return None
        cleaned.append(text)
    return cleaned


def _translate_with_llm(original: list[dict], lang: Optional[str]) -> Optional[list[dict]]:
    """
    Original-language segments -> English segments with the same timestamps, using
    Qwen. None if it isn't available or its answer can't be trusted (then the caller
    falls back to Whisper's translation).
    """
    if not LLM_TRANSLATE or not lang or not original:
        return None
    texts = [str(s.get("text", "")).strip() for s in original]
    english: list[str] = []
    for start in range(0, len(texts), LLM_BATCH):
        batch = texts[start:start + LLM_BATCH]
        result = _llm_translate_batch(batch, lang)
        if result is None and len(batch) > 1:
            # Smaller requests are easier to answer line for line: one more try.
            result = []
            for small in range(0, len(batch), 5):
                part = _llm_translate_batch(batch[small:small + 5], lang)
                if part is None:
                    result = None
                    break
                result.extend(part)
        if result is None:
            return None
        english.extend(result)
    return [
        {"start": seg["start"], "end": seg["end"], "text": text}
        for seg, text in zip(original, english)
    ]


def _to_english(original: list[dict], lang: Optional[str], audio, use_hints: bool, whisper_lang) -> tuple[list[dict], str]:
    """
    Original-language transcript -> English, most accurate first:
      1. a translation model (IndicTrans2 / NLLB / Google) for text in the language's own script
      2. Qwen, which also reads Indian languages written in English letters
      3. Whisper's own speech-to-English translation (last fallback)
    """
    if not original:
        return [], "none"
    lang = MERGE_INTO.get(lang, lang) if lang else None
    if lang == "en":
        return original, "none"

    problem = transcript_problem(original, lang)
    romanized = problem == "written only in English letters"
    if problem and not romanized:
        # Wrong or mixed script, run-on text: the transcript itself is garbled, so
        # translating it only produces nonsense. Translate the speech directly.
        print(f"Transcript unreliable ({problem}); using Whisper's direct translation instead.")
        return _run(audio, whisper_lang, "translate", use_hints), "whisper"

    # Translation models expect the language's own script, not English letters.
    if lang and not romanized:
        translated = translate_segments(original, lang)
        if translated is not None:
            english, engine = translated
            if english:
                return english, engine

    if romanized:
        print(f"Transcript is {LANGUAGE_NAMES.get(lang, lang)} written in English letters; translating it with Qwen.")
    english = _translate_with_llm(original, lang)
    if english:
        print(f"Translated {len(english)} lines with Qwen ({ollama_service.MODEL}).")
        return english, "qwen"

    print("Using Whisper's built-in translation.")
    return _run(audio, whisper_lang, "translate", use_hints), "whisper"


def transcribe_multilingual(audio_path, language: Optional[str] = None) -> dict:
    """
    Full result for one audio file.

    language: pass a code (e.g. "hi") to skip detection, for example to reuse the
              language detected on the first part for every later part.
    """
    whisper.begin_recording()  # records which Whisper model(s) processed this audio
    # Measure background noise and remove it if the recording is noisy
    # (see audio_cleanup.py; controlled by FMCG_DENOISE).
    if isinstance(audio_path, (str, bytes)) or hasattr(audio_path, "__fspath__"):
        try:
            audio, cleanup = prepare_audio(audio_path)
        except Exception as e:  # never let cleaning break transcription
            print(f"Noise removal skipped: {e}")
            audio, cleanup = _load(audio_path), {"method": "none"}
    else:
        audio, cleanup = _load(audio_path), {"method": "none"}

    if language:
        language = MERGE_INTO.get(language, language)
        detection = {
            "language": language,
            "language_name": SUPPORTED_LANGUAGES.get(language, LANGUAGE_NAMES.get(language, language)),
            "confidence": 1.0,
            "low_confidence": False,
            "possibly_unsupported": False,
            "unsupported_language_name": None,
        }
    else:
        detection = detect_language(audio)

    lang = detection["language"]
    translation_engine = "none"
    # Brand hints help only when the language is clear. On speech Whisper
    # doesn't recognise, it tends to repeat the hints instead of real words.
    use_hints = not detection["low_confidence"]
    if not use_hints:
        print(
            "Language uncertain: letting Whisper auto-detect "
            "during transcription and translation."
        )
        # Do NOT force Whisper to use the weak language guess.
        # Let Whisper determine the language again while decoding.
        original = _run(
            audio,
            None,
            "transcribe",
            False
        )
        if not transcript_is_usable(original):
            print(
                "Initial transcription failed the quality check."
            )
            # -----------------------------------------------------
            # SECOND ATTEMPT
            # -----------------------------------------------------
            original = retry_transcription(
                audio,
                "transcribe"
            )
        if not transcript_is_usable(original):
            print(
                "Retry transcription also failed the quality check."
            )
            # Do not send garbage to translation/Qwen.
            english = []
        else:
            # -----------------------------------------------------
            # TRANSLATE ONLY AFTER ORIGINAL TRANSCRIPT PASSES
            # -----------------------------------------------------
            # The language Whisper actually wrote the transcript in.
            used_lang = _last_language or lang
            if used_lang and used_lang != lang:
                print(f"Whisper transcribed the speech as {LANGUAGE_NAMES.get(used_lang, used_lang)} ({used_lang}).")
                lang = used_lang
            english, translation_engine = _to_english(original, used_lang, audio, False, None)
            if translation_engine == "whisper" and not transcript_is_usable(english):
                print(
                    "English translation failed the quality check."
                )
                # Retry translation with stronger decoding.
                english = retry_transcription(
                    audio,
                    "translate"
                )
            if not english or (translation_engine == "whisper" and not transcript_is_usable(english)):
                print(
                    "English translation still failed the quality check."
                )
                english = []
    else:
        original = _run(
            audio,
            lang,
            "transcribe",
            True
        )
        english, translation_engine = _to_english(original, lang, audio, True, lang)

    print("\n========== TRANSCRIPTION RESULT ==========")
    print(
        f"Detected language: "
        f"{detection['language_name']} "
        f"({detection['language']})"
    )
    print("\n--- ORIGINAL LANGUAGE TRANSCRIPT ---")
    for segment in original:
        print(
            f"[{segment['start']:06.2f} - "
            f"{segment['end']:06.2f}] "
            f"{segment['text']}"
        )
    print(f"\n--- ENGLISH TRANSLATION ({translation_engine}) ---")
    for segment in english:
        print(
            f"[{segment['start']:06.2f} - "
            f"{segment['end']:06.2f}] "
            f"{segment['text']}"
        )
    print("==========================================\n")
    used = whisper.used_models()
    print(f"Whisper model used for this audio: {', '.join(used) or 'none'}")

    return {
        "language": lang,
        "language_name": detection["language_name"],
        "language_confidence": detection["confidence"],
        "low_confidence": detection["low_confidence"],
        "possibly_unsupported": detection.get("possibly_unsupported", False),
        "audio_cleanup": cleanup,
        "unsupported_language_name": detection.get("unsupported_language_name"),
        "original_transcript": original,
        "english_transcript": english,
        "translation_engine": translation_engine,
        "whisper_models": used,
    }


# Indian-language letters (Devanagari) or Urdu letters inside a transcript Whisper wrote as English.
_OTHER_SCRIPT = re.compile(r"[\u0900-\u097F\u0600-\u06FF]")


def redo_mixed_language(audio_path, result: dict) -> dict:
    """Answer By Voice: a recording detected as English (the survey person reads the questions in
    English) whose answers were spoken in Hindi comes back in mixed Hindi / Urdu letters and is
    never translated. Each such part is heard again as Hindi and translated to English on this
    machine: a translation model if installed, else Whisper's own translation. Never the language
    model (no AI tokens). Other recordings are returned as they are."""
    if MERGE_INTO.get(result.get("language"), result.get("language")) != "en":
        return result
    original = [dict(s) for s in result.get("original_transcript") or []]
    redo = [i for i, s in enumerate(original) if _OTHER_SCRIPT.search(s.get("text") or "")]
    if not redo:
        return result
    english = [dict(s) for s in result.get("english_transcript") or []]
    if len(english) != len(original):
        english = [dict(s) for s in original]
    audio = _load(audio_path)

    def joined(parts):
        return " ".join(str(p.get("text") or "").strip() for p in parts or []).strip()

    for i in redo:
        seg = original[i]
        piece = audio[int(max(0.0, seg["start"] - 0.2) * SAMPLE_RATE):int((seg["end"] + 0.2) * SAMPLE_RATE)]
        try:
            native = _run(piece, "hi", "transcribe", False)
            words = None
            if native:
                translated = translate_segments(native, "hi")
                if translated is not None and translated[0]:
                    words = joined(translated[0])
            if not words:
                words = joined(_run(piece, "hi", "translate", False))
        except Exception as e:  # a repair must never break the transcript
            print(f"Re-hearing {seg['start']:.2f}-{seg['end']:.2f}s as Hindi failed: {e}")
            continue
        if native and joined(native):
            original[i]["text"] = joined(native)
        if words:
            english[i]["text"] = words
            print(f"Heard {seg['start']:06.2f}-{seg['end']:06.2f}s again as Hindi -> {words}")
    return {**result, "original_transcript": original, "english_transcript": english}


def transcribe(audio_path, language: Optional[str] = None) -> list[dict]:
    """
    Backward compatible: same return type as before, a list of
    {"start", "end", "text"}, now always in English, so the existing
    Qwen analysis keeps working for Hindi, Tamil, Telugu, Marathi, etc.
    """
    return transcribe_multilingual(audio_path, language=language)["english_transcript"]


# ---------------------------------------------------------------------------
# Manual test:  python -m services.whisper_service path/to/audio.wav
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m services.whisper_service <audio-file> [language-code]")
        sys.exit(1)

    from pathlib import Path

    target = Path(sys.argv[1])
    if not target.exists():
        print(f"File not found: {target.resolve()}")
        print("Pass the path of a real audio or video file, for example one in ..\\uploads\\videos")
        sys.exit(1)

    result = transcribe_multilingual(target, language=sys.argv[2] if len(sys.argv) > 2 else None)

    print(f"Language: {result['language_name']} ({result['language']}), "
          f"confidence {result['language_confidence']:.0%}"
          + (" (uncertain)" if result["low_confidence"] else ""))
    if result["possibly_unsupported"]:
        print(f"WARNING: speech sounds like {result['unsupported_language_name']}, "
              "which is not in the supported list. Results may be unreliable.")
    print("\n--- Original transcript ---")
    for s in result["original_transcript"]:
        print(f"[{s['start']:7.2f}] {s['text']}")
    if result["language"] != "en":
        print("\n--- English translation ---")
        for s in result["english_transcript"]:
            print(f"[{s['start']:7.2f}] {s['text']}")