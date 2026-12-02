"""Limits on free text the people type in (descriptions)."""

from typing import Annotated, Optional

from pydantic import AfterValidator, Field

MAX_DESCRIPTION_WORDS = 500


def word_count(text: Optional[str]) -> int:
    return len(str(text or "").split())


def within_description_words(text: Optional[str]) -> Optional[str]:
    n = word_count(text)
    if n > MAX_DESCRIPTION_WORDS:
        raise ValueError(f"Keep the description to {MAX_DESCRIPTION_WORDS} words: it has {n}.")
    return text


# A description: at most 500 words (the character cap only guards against abuse).
Description = Annotated[Optional[str], Field(default=None, max_length=5000), AfterValidator(within_description_words)]
RequiredDescription = Annotated[str, Field(min_length=1, max_length=5000), AfterValidator(within_description_words)]


# ---------------------------------------------------------------- person names
# Letters only (any language: Latin, Devanagari, Tamil … with their vowel signs) and single
# spaces between words: no numbers, dots or other special characters.
import unicodedata  # noqa: E402

from pydantic import BeforeValidator  # noqa: E402

NAME_RULE = "Use letters only for a name: no numbers or special characters."


def _name_char(ch: str) -> bool:
    return ch == " " or unicodedata.category(ch)[0] in ("L", "M")


def clean_person_name(text) -> str:
    """The name with everything but letters and spaces removed, spaces collapsed."""
    return " ".join("".join(ch if _name_char(ch) else " " for ch in str(text or "")).split())


def require_person_name(text):
    if text is None:
        return text
    text = " ".join(str(text).split())
    if not all(_name_char(ch) for ch in text):
        raise ValueError(NAME_RULE)
    return text


# Accounts (team members, Super Admins): refused unless letters only.
PersonName = Annotated[str, Field(min_length=2, max_length=150), AfterValidator(require_person_name)]
OptionalPersonName = Annotated[Optional[str], Field(default=None, max_length=150), AfterValidator(require_person_name)]
# Customers' names on surveys: cleaned instead of refused, so a survey recorded offline earlier
# (e.g. "Mr. Sharma 2") still uploads; the forms accept letters only.
CustomerName = Annotated[str, BeforeValidator(clean_person_name), Field(min_length=2, max_length=150)]
