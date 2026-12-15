"""
Answer By Voice, without a language model: picks each question's answer out of the interview's
transcript on the server, so no AI tokens are spent on it (they are kept for the feedback analysis).

1. Each question is found where the survey person read it out (fuzzy word match, in survey order).
2. What was said between that question and the next one is the consumer's answer to it.
3. That answer is read for the question's type: a rating (1-5, in English or Hindi words, e.g.
   "teen" = 3, "paanch" = 5), Yes / No ("haan", "nahi" too), the options named (choice and
   multiple choice, e.g. "even snacks" -> "Evening snack"), or the words themselves (text answers).

A question that wasn't read out, or whose answer doesn't fit, is left empty for the survey person.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Optional

# Ratings. Hindi words as Whisper writes them in English letters (and its common mishearings,
# e.g. "paanch" heard as "pants"), plus Devanagari. Short words like "do" only count in a short answer.
RATING_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "ek": 1, "aek": 1, "teen": 3, "tin": 3, "teeen": 3, "char": 4, "chaar": 4, "chhar": 4,
    "paanch": 5, "panch": 5, "paach": 5, "panche": 5, "paunch": 5, "punch": 5, "pants": 5, "paanc": 5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
}
SHORT_ONLY_RATING = {"do": 2, "doh": 2, "dho": 2, "to": 2}  # also English words: only when the answer is just that
YES = {"yes", "yeah", "yep", "yup", "sure", "definitely", "absolutely", "ofcourse", "haan", "han", "haa", "ha", "haanji",
       "ji", "bilkul", "zaroor", "jarur", "jaroor", "हाँ", "हां", "जी", "बिल्कुल", "ज़रूर"}
NO = {"no", "nope", "nah", "never", "not", "nahi", "nahin", "nai", "naa", "na", "mat", "नहीं", "ना"}
STOP = {"the", "a", "an", "of", "to", "in", "for", "and", "or", "is", "are", "do", "does", "you", "your", "this", "these",
        "that", "it", "be", "would", "will", "what", "how", "we", "i", "me", "my", "at", "on", "with", "while", "during",
        "ke", "ki", "ka", "के", "की", "का", "दौरान", "daura", "dauran"}

# Hindi / Urdu words (Latin, Devanagari and Urdu script, as Whisper writes them) read as the English word
# the options use, e.g. "50 se oopar" = "above 50", "40 se 50" = "40 to 50", "pachaas" = "50".
SAME_AS = {
    **dict.fromkeys(("upar", "oopar", "ooper", "uppar", "upper", "zyada", "jyada", "ziyada", "over", "more", "ऊपर", "उपर",
                     "ज़्यादा", "ज्यादा", "اوپر", "زیادہ"), "above"),
    **dict.fromkeys(("neeche", "niche", "nichay", "kam", "less", "under", "नीचे", "कम", "نیچے", "کم"), "below"),
    **dict.fromkeys(("se", "tak", "till", "until", "से", "तक", "سے", "تک"), "to"),
    # everyday survey words
    **dict.fromkeys(("chai", "chaay", "chaai", "chay", "चाय", "चाई", "چائے"), "tea"),
    **dict.fromkeys(("nashta", "naashta", "nasta", "नाश्ता", "नास्ता", "ناشتہ"), "breakfast"),
    **dict.fromkeys(("safar", "safer", "सफर", "सफ़र", "سفر", "travel", "travelling", "traveling", "journey", "trip"), "travelling"),
    **dict.fromkeys(("shaam", "sham", "शाम", "شام"), "evening"),
    **dict.fromkeys(("saath", "sath", "साथ", "ساتھ"), "with"),
    **{w: n for n, ws in {"10": ("das", "दस"), "20": ("bees", "बीस"), "30": ("tees", "तीस"), "40": ("chalis", "chaalis", "चालीस"),
                          "50": ("pachas", "pachaas", "पचास"), "60": ("saath", "साठ"), "70": ("sattar", "सत्तर"),
                          "80": ("assi", "अस्सी"), "90": ("nabbe", "नब्बे"), "100": ("sau", "सौ")}.items() for w in ws},
}

# words, with Hindi (Devanagari) and Urdu vowel signs kept inside the word
_WORD = re.compile(r"[0-9]+(?:\.[0-9]+)?|(?:[^\W\d_]|[\u0900-\u0963\u0600-\u065F\u0670-\u06FF])+", re.UNICODE)


def _words(text: str) -> list[tuple]:
    """[(normalised word, original word, start, end)] of a text (Hindi / Urdu option words in English)."""
    out = []
    for m in _WORD.finditer(text or ""):
        w = m.group(0).lower()
        out.append((SAME_AS.get(w, w), m.group(0), m.start(), m.end()))
    return out


def _stem(w: str) -> str:
    for end in ("ing", "ies", "es", "s"):
        if len(w) > len(end) + 2 and w.endswith(end):
            return w[: -len(end)]
    return w


def _same(a: str, b: str) -> bool:
    """Two spoken words are the same word: equal, same stem, one starts the other, or nearly spelt alike.
    Numbers must be equal."""
    if a == b:
        return True
    if a[0].isdigit() or b[0].isdigit():
        return False
    if _stem(a) == _stem(b):
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and long_.startswith(short):
        return True  # "even" -> "evening"
    return len(short) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8  # "traveling" / "travelling"


def _find_question(words: list, start: int, question: str) -> Optional[tuple[int, int, float]]:
    """(first word, end word, score) of where the question was read out at or after `start`."""
    q = [w for w, *_ in _words(question)]
    if not q:
        return None
    width = len(q) + 3
    best = None
    for i in range(start, len(words)):
        window = [w for w, *_ in words[i:i + width]]
        used, hits, last = set(), 0, -1
        for qw in q:
            for j, ww in enumerate(window):
                if j not in used and _same(qw, ww):
                    used.add(j)
                    hits += 1
                    last = max(last, j)
                    break
        score = hits / len(q)
        if not window or not _same(q[0], window[0]) and score < 0.8:
            continue  # a question is read from its first word (or almost all of it is there)
        if score >= 0.6 and (best is None or score > best[2]):
            best = (i + min(used), i + last + 1, score)  # from the first word of the question that was heard
            if score == 1:
                break
    return best


def _segments(questions: list, text: str) -> dict:
    """{question id: what was said after the question, up to the next question}."""
    words = _words(text)
    found = []
    pos = 0
    for q in questions:
        hit = _find_question(words, pos, q.text)
        if hit:
            found.append((hit[0], hit[1], q))
            pos = hit[1]
    found.sort(key=lambda f: f[0])
    out = {}
    for k, (start, end, q) in enumerate(found):
        stop = found[k + 1][0] if k + 1 < len(found) else len(words)
        out[q.id] = words[end:stop]
    return out


def _rating(answer: list) -> Optional[str]:
    short = len(answer) <= 4
    for w, *_ in answer:
        if re.fullmatch(r"[1-5](?:\.\d+)?", w):
            return str(round(float(w)))
        n = RATING_WORDS.get(w) or (SHORT_ONLY_RATING.get(w) if short else None)
        if n:
            return str(n)
    return None


def _yes_no(answer: list) -> Optional[str]:
    for w, *_ in answer:  # the first yes / no word decides
        if w in YES:
            return "Yes"
        if w in NO:
            return "No"
    return None


def _named(option: str, answer: list) -> bool:
    """Every word of the option was said (its small words may be missing, except in a number range)."""
    words = [w for w, *_ in _words(option)]
    needed = [w for w in words if w not in STOP] or words
    if any(w[0].isdigit() for w in words):
        needed = words  # "30 to 40": every word, so "40 to 50" isn't picked too
    said = [w for w, *_ in answer]
    return bool(needed) and all(any(_same(n, s) for s in said) for n in needed)


def _choices(options: list, answer: list) -> list[str]:
    return [str(o).strip() for o in options if _named(str(o), answer)]


def _sentence(raw_text: str, answer: list) -> str:
    """The answer's words as said (punctuation kept), from the transcript."""
    if not answer:
        return ""
    piece = raw_text[answer[0][2]:answer[-1][3]].strip(" ,")
    piece = re.sub(r"\s+", " ", piece)
    return (piece[:1].upper() + piece[1:])[:1000]


def answer_for(q, answer: list, raw_text: str) -> Optional[str]:
    kind = q.question_type
    if not answer:
        return None
    if kind == "rating":
        return _rating(answer)
    if kind == "yes_no":
        return _yes_no(answer)
    if kind in ("single_choice", "preference"):
        options = list(q.options or ["Sample A", "Sample B"])
        picked = _choices(options, answer)
        if picked:
            return max(picked, key=lambda o: len(_words(o)))  # the fullest match ("40 to 50", not "50")
        if kind == "single_choice" and q.allow_other:
            words = _sentence(raw_text, answer)
            return f"Other: {words[:200]}" if words else None
        return None
    if kind == "multiple_choice":
        picked = _choices(list(q.options or []), answer)
        return " | ".join(picked) or None
    return _sentence(raw_text, answer) or None


def extract_answers(questions: list, transcript: str) -> dict:
    """{question id: answer} read from the transcript (no language model)."""
    if len(questions) == 1:
        # One question recorded on its own: everything said is its answer (minus the question, if read out).
        segs = _segments(questions, transcript)
        answer = segs.get(questions[0].id) or _words(transcript)
        value = answer_for(questions[0], answer, transcript)
        return {questions[0].id: value} if value else {}
    out = {}
    segs = _segments(questions, transcript)
    for q in questions:
        value = answer_for(q, segs.get(q.id) or [], transcript)
        if value:
            out[q.id] = value
    return out
