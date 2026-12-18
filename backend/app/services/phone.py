"""Consumer mobile numbers: the Ghana standard.

Accepted: 0XX XXX XXXX (10 digits with the leading 0), +233 XX XXX XXXX (country code, no 0),
or the 9-digit national number. Stored as +233 XX XXX XXXX.
"""
import re
from typing import Optional

GHANA_MOBILE_PROBLEM = "Enter a Ghana mobile number: 0XX XXX XXXX or +233 XX XXX XXXX."


def ghana_mobile(value: Optional[str]) -> Optional[str]:
    """The number in +233 XX XXX XXXX form; None when empty. Raises ValueError when it isn't a Ghana number."""
    if value is None or not str(value).strip():
        return None
    digits = re.sub(r"\D", "", str(value))
    if digits.startswith("00233"):
        digits = digits[2:]
    if digits.startswith("233") and len(digits) == 12:
        national = digits[3:]
    elif digits.startswith("0") and len(digits) == 10:
        national = digits[1:]
    elif len(digits) == 9:
        national = digits
    else:
        raise ValueError(GHANA_MOBILE_PROBLEM)
    if national.startswith("0"):
        raise ValueError(GHANA_MOBILE_PROBLEM)
    return f"+233 {national[:2]} {national[2:5]} {national[5:]}"
