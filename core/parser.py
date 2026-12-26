"""Deterministic parser (layer 1). WHY: STOP/abuse/refund run before any LLM sees text;
address messages never reach the LLM at all (parsed locally, PII stays in-process)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.lang import detect_language, normalize_digits

YES_WORDS = ("haan", "ha", "yes", "sahi", "correct", "ok done", "confirm", "हाँ", "सही", "சரி", "ஆம்")
NO_WORDS = ("nahi", "nahin", "na", "no", "cancel", "नहीं", "नही", "இல்லை", "வேண்டாம்")
STOP_WORDS = ("stop", "unsubscribe", "block me", "don't message", "dont message", "spam")
ABUSE_WORDS = ("idiot", "useless", "stupid", "bakwas", "बकवास", "fuck", "chutiya",
               "pagal", "पागल", "wasting my time", "பயனற்ற", "தொல்லை",
               "bekar", "बेकार", "pareshan mat", "परेशान मत")
REFUND_WORDS = ("refund", "discount", "paisa wapas", "पैसा वापस", "छूट", "தள்ளுபடி", "discount kudunga")
PREPAID_WORDS = ("online", "prepaid", "upi", "ऑनलाइन", "प्रीपेड", "ஆன்லைன்")
RTO_WORDS = ("never ordered", "didn't order", "dont want", "don't want", "return it", "rto",
             "cancel it", "order nahi", "nahi chahiye", "नहीं चाहिए", "वापस", "திருப்பி",
             "wapas le", "वापस ले", "return kar", "rto kar", "le jaiye", "ले जाइए")
REDLIVER_WORDS = ("redeliver", "deliver again", "dobara", "phir se", "wapas lao", "redelivery")
RETURN_WORDS = ("return", "wapas", "rto kar", "return kar")
OFFTOPIC_HINTS = ("match", "cricket", "election", "movie", "song", "weather")

LANDMARK_CUES = ("near", "paas", "ke paas", "पास", "landmark", "opposite", "opp", "behind",
                 "side", "அருகில்", "பக்கம்", "reliance", "fresh", "school", "temple", "mandir",
                 "masjid", "park", "hospital", "station")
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
    if _is_yes(low) or _is_no(low):
        pass  # WHY: confirmations handled below — never derive address/RTO from them.
    elif any(w in low for w in ABUSE_WORDS):
        return Intent(kind="abuse", full_text=text)  # WHY: abuse wins over STOP ("stop wasting my time").
    elif any(w in low for w in STOP_WORDS):
        if "wasting my time" in low or "stop calling" in low:
            return Intent(kind="abuse", full_text=text)
        return Intent(kind="stop", full_text=text)
    elif any(w in low for w in REFUND_WORDS):
        return Intent(kind="refund", full_text=text)
    elif any(w in low for w in RTO_WORDS):
        return Intent(kind="rto", full_text=text)
    pin = extract_pincode(text)
    if _looks_like_address(text, pin):
        return parse_address(text, pin)
    # WHY: "वापस ले जाइए" etc. contain no standalone keyword after cleanup — check RTO again post-address.
    if any(w in low for w in RTO_WORDS):
        return Intent(kind="rto", full_text=text)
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
    # WHY: only SHORT confirmations are yes — "haan chahiye, parson..." is a proposal, not a confirm.
    # ("haan" as a sentence-starter before a demand must not swallow the demand.)
    if clean.split() and clean.split()[0] in ("haan", "ha", "हाँ") and len(clean.split()) > 2:
        return False
    if len(clean.split()) > 4:
        return False
    if clean in ("haan sahi hai", "yes correct", "sahi hai", "ok done"):
        return True
    first = clean.split()[0] if clean.split() else ""
    return first in _YES_FIRST and len(clean.split()) <= 2


def _is_no(low: str) -> bool:
    clean = _clean(low)
    first = clean.split()[0] if clean.split() else ""
    return first in _NO_FIRST or "kal nahi" in clean or "कल नहीं" in clean or "kal nahi" in low


def extract_pincode(text: str) -> str | None:
    m = PIN_RE.search(normalize_digits(text))
    return m.group(0) if m else None


def _looks_like_address(text: str, pin: str | None) -> bool:
    low = text.lower()
    # WHY: bare confirmations ("haan, sahi hai") must never become addresses.
    if _is_yes(low) or _is_no(low):
        return False
    # WHY: a day/slot proposal ("parson shaam") is not an address — unless it ALSO
    # carries address evidence (pincode/landmark/comma), e.g. "parso ... pincode 226010".
    from core import schedule as _S
    if pin is None and (_S.parse_day_offset(text) is not None or _S.parse_slot(text) is not None):
        if not any(c in low for c in LANDMARK_CUES) and "pincode" not in low and "," not in text:
            return False
    cues = (any(c in low for c in LANDMARK_CUES) or "," in text
            or "flat" in low or "house" in low or "sector" in low
            or "galat" in low or "address" in low or "pincode" in low or "pin" in low.split())
    # WHY: a 5-digit typo ("pincode 41102") is still an address attempt — reject it, don't misroute.
    return (pin is not None and (cues or len(text) > 25)) or (pin is None and cues)


def parse_address(text: str, pin: str | None = None) -> Intent:
    pin = pin or extract_pincode(text)
    # WHY: "Ghar ka number missing tha. House 14..." — the complaint prefix is not the address.
    clean = re.sub(r"(?i)^.*?\b(ghar ka number missing tha|address.*missing|number missing)\b[.,:]*\s*", "", text).strip()
    clean = clean or text
    landmark = extract_landmark(clean)
    line1 = extract_line1(clean, landmark, pin)
    return Intent(kind="address", pincode=pin, landmark=landmark, line1=line1, full_text=text)


def extract_landmark(text: str) -> str | None:
    low = text.lower()
    m = re.search(r"(SBI\s+\w+|[A-Z][a-z]+\s+(ATM|Park|School|Temple|Mandir))", text)
    if m:
        return m.group(0)  # WHY: named landmarks win over cue-splitting ("SBI ATM ke paas").
    m2 = re.search(r"(?i)(reliance fresh|hanuman temple|government school|[a-z]+\s+(park|school|temple|mandir|masjid|hospital|station))", text)
    if m2:
        return m2.group(0).strip()
    for cue in ("near", "ke paas", "paas", "पास", "opposite", "opp", "behind", "அருகில்"):
        if cue in low:
            idx = low.index(cue) + len(cue)
            chunk = text[idx:].strip(" ,.-")
            chunk = re.split(r",|pincode|पिन", chunk, maxsplit=1)[0].strip()
            # WHY: "226010" after a cue is the pincode, not the landmark.
            chunk = re.sub(r"\b\d{5,6}\b", "", chunk).strip(" ,.-")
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
    chunk = re.sub(r"(?i)\b(near|ke paas|paas|pincode|pin|landmark|the address is wrong|address is wrong|address galat hai|my address is|it is)\b", "", chunk)
    chunk = re.sub(r"\s{2,}", " ", chunk).strip(" ,.-")
    return chunk or None
