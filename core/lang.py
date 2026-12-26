"""Language detection. WHY: reply in the customer's own script; bare ok/number/pin never flips it."""

from __future__ import annotations

import re
import unicodedata

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
INDIC_DIGITS = str.maketrans("०१२३४५६७८९০১২৩৪৫৬৭৮৯௦௧௨௩௪௫௬௭௮௯", "012345678901234567890123456789")


def normalize_digits(text: str) -> str:
    # WHY: customers type pincodes in Devanagari/Bengali/Tamil digits; TMS wants ASCII.
    return text.translate(INDIC_DIGITS)


def detect_script(text: str) -> str:
    if TAMIL.search(text):
        return "ta"
    if DEVANAGARI.search(text):
        return "hi"
    return "latin"


def detect_language(text: str, current: str | None = None) -> str:
    """Follow the customer's script/language; short neutral texts keep the current one."""
    script = detect_script(text)
    if script == "ta":
        return "ta"
    if script == "hi":
        return "hi"
    low = text.strip().lower()
    if current and (len(low) <= 4 or low.isdigit() or _is_bare_pincode(low)):
        return current  # WHY: "ok", "haan", numbers must not flip the language.
    if any(w in low for w in ("hai", "nahi", "haan", "theek", "kal", "parso", "mera", "nahin")):
        return "hinglish"
    return current or "en"


def _is_bare_pincode(low: str) -> bool:
    digits = "".join(ch for ch in normalize_digits(low) if ch.isdigit())
    return len(digits) == 6 and len(low) <= 30
