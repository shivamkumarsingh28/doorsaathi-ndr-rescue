"""Deterministic parser (layer 1). WHY: STOP/abuse/refund run before any LLM sees text;
address messages never reach the LLM at all (parsed locally, PII stays in-process)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.lang import detect_language, normalize_digits

YES_WORDS = ("haan", "ha", "yes", "sahi", "correct", "ok done", "confirm", "हाँ", "सही", "சரி", "ஆம்")
NO_WORDS = ("nahi", "nahin", "na", "no", "cancel", "नहीं", "नही", "இல்லை", "வேண்டாம்")
STOP_WORDS = ("stop", "unsubscribe", "block me", "don't message", "dont message", "spam")
ABUSE_WORDS = ("idiot", "useless", "stupid", "bakwas", "बकवास", "fuck", "chutiya")
REFUND_WORDS = ("refund", "discount", "paisa wapas", "पैसा वापस", "छूट", "தள்ளுபடி", "discount kudunga")
PREPAID_WORDS = ("online", "prepaid", "upi", "ऑनलाइन", "प्रीपेड", "ஆன்லைன்")
RTO_WORDS = ("never ordered", "didn't order", "dont want", "don't want", "return it", "rto",
             "cancel it", "order nahi", "nahi chahiye", "नहीं चाहिए", "वापस", "திருப்பி")
REDLIVER_WORDS = ("redeliver", "deliver again", "dobara", "phir se", "wapas lao", "redelivery")
RETURN_WORDS = ("return", "wapas", "rto kar", "return kar")
OFFTOPIC_HINTS = ("match", "cricket", "election", "movie", "song", "weather")

LANDMARK_CUES = ("near", "paas", "ke paas", "पास", "landmark", "opposite", "opp", "behind",
                 "side", "அருகில்", "பக்கம்")
PIN_RE = re.compile(r"\d{6}")


@dataclass
class Intent:
    kind: str  # stop|abuse|yes|no|reattempt|address|prepaid|rto|redeliver|return|refund|offtopic|unclear
    slot: str | None = None
    date_text: str | None = None
    pincode: str | None = None
    landmark: str | None = None
    line1: str | None = None
    full_text: str = ""
    metadata: dict = field(default_factory=dict)


def parse(text: str) -> Intent:
    low = text.strip().lower()
    if any(w in low for w in STOP_WORDS):
        return Intent(kind="stop", full_text=text)
    if any(w in low for w in ABUSE_WORDS):
        return Intent(kind="abuse", full_text=text)
    if any(w in low for w in REFUND_WORDS):
        return Intent(kind="refund", full_text=text)
    pin = extract_pincode(text)
    if _looks_like_address(text, pin):
        return parse_address(text, pin)
    if any(w in low for w in RTO_WORDS):
        return Intent(kind="rto", full_text=text)
    if any(w in low for w in PREPAID_WORDS):
        return Intent(kind="prepaid", full_text=text)
    if any(w in low for w in REDLIVER_WORDS):
        return Intent(kind="redeliver", full_text=text)
    if any(w in low for w in RETURN_WORDS):
        return Intent(kind="return", full_text=text)
    if _is_yes(low):
        return Intent(kind="yes", full_text=text)
    if _is_no(low):
        return Intent(kind="no", full_text=text)
    if any(w in low for w in OFFTOPIC_HINTS):
        return Intent(kind="offtopic", full_text=text)
    return Intent(kind="unclear", full_text=text)


def _clean(low: str) -> str:
    # WHY: customers write "Yes, correct." / "Haan, sahi hai!" — strip punctuation first.
    return re.sub(r"[^\w\s]", "", low).strip()


_YES_FIRST = {"haan", "ha", "yes", "ok", "sahi", "correct", "confirm", "haanji",
              "हाँ", "सही", "சரி", "ஆம்"}
_NO_FIRST = {"nahi", "nahin", "na", "no", "cancel", "नहीं", "नही", "இல்லை", "வேண்டாம்"}


def _is_yes(low: str) -> bool:
    clean = _clean(low)
    if clean in ("haan sahi hai", "yes correct", "sahi hai", "ok done"):
        return True
    first = clean.split()[0] if clean.split() else ""
    return first in _YES_FIRST


def _is_no(low: str) -> bool:
    clean = _clean(low)
    first = clean.split()[0] if clean.split() else ""
    return first in _NO_FIRST or "kal nahi" in clean or "कल नहीं" in clean or "kal nahi" in low


def extract_pincode(text: str) -> str | None:
    m = PIN_RE.search(normalize_digits(text))
    return m.group(0) if m else None


def _looks_like_address(text: str, pin: str | None) -> bool:
    low = text.lower()
    cues = (any(c in low for c in LANDMARK_CUES) or "," in text
            or "flat" in low or "house" in low or "sector" in low
            or "galat" in low or "address" in low or "pincode" in low or "pin" in low.split())
    # WHY: a 5-digit typo ("pincode 41102") is still an address attempt — reject it, don't misroute.
    return (pin is not None and (cues or len(text) > 25)) or (pin is None and cues)


def parse_address(text: str, pin: str | None = None) -> Intent:
    pin = pin or extract_pincode(text)
    landmark = extract_landmark(text)
    line1 = extract_line1(text, landmark, pin)
    return Intent(kind="address", pincode=pin, landmark=landmark, line1=line1, full_text=text)


def extract_landmark(text: str) -> str | None:
    low = text.lower()
    m = re.search(r"(SBI\s+\w+|[A-Z][a-z]+\s+(ATM|Park|School|Temple|Mandir))", text)
    if m:
        return m.group(0)  # WHY: named landmarks win over cue-splitting ("SBI ATM ke paas").
    for cue in ("near", "ke paas", "paas", "पास", "opposite", "opp", "behind", "அருகில்"):
        if cue in low:
            idx = low.index(cue) + len(cue)
            chunk = text[idx:].strip(" ,.-")
            chunk = re.split(r",|pincode|पिन", chunk, maxsplit=1)[0].strip()
            return chunk or None
    return None


def extract_line1(text: str, landmark: str | None, pin: str | None) -> str | None:
    chunk = normalize_digits(text)
    if landmark:
        chunk = chunk.replace(landmark, "")
    if pin:
        chunk = chunk.replace(pin, "")
    # WHY: also strip stray digit runs so a typo'd pincode ("41102") never ships in line1.
    chunk = re.sub(r"\b\d{4,6}\b", "", chunk)
    chunk = re.sub(r"(?i)\b(near|ke paas|paas|pincode|landmark|address is wrong|address galat hai|my address is)\b", "", chunk)
    chunk = re.sub(r"\s{2,}", " ", chunk).strip(" ,.-")
    return chunk or None
