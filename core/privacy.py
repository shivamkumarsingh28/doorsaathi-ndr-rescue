"""PII masking. WHY: no phone/name/address may reach a third-party LLM or any log.

Design: address messages are parsed LOCALLY and never sent to the LLM at all
(see orchestrator: address intents skip the LLM path). This masker is the second
net for everything else (LLM payloads + log filter). Tests fail if PII leaks."""

from __future__ import annotations

import logging
import re

PHONE_RE = re.compile(r"\+?\d[\d\s\-]{8,14}\d")
PIN_RE = re.compile(r"(?<!\d)\d{6}(?!\d)")
# WHY: names have no reliable pattern — callers pass known names (from the NDR)
# explicitly; the masker never tries to "detect" them.
KNOWN_NAME_RE: dict[str, re.Pattern] = {}


def _name_pattern(name: str) -> re.Pattern:
    if name not in KNOWN_NAME_RE:
        parts = [re.escape(p) for p in name.split() if p]
        KNOWN_NAME_RE[name] = re.compile(r"\b(?:" + "|".join(parts) + r")\b",
                                         re.IGNORECASE) if parts else re.compile(r"(?!x)x")
    return KNOWN_NAME_RE[name]


def mask(text: str, *, names: tuple[str, ...] = ()) -> str:
    # WHY order: phone first (phones contain digit runs that look like pincodes).
    for name in names:
        if name:
            text = _name_pattern(name).sub("[NAME]", text)
    text = PHONE_RE.sub("[PHONE]", text)
    return PIN_RE.sub("[PINCODE]", text)


class MaskingFilter(logging.Filter):
    # WHY: names of active conversations are registered here so log lines carrying
    # "Kavya Sharma" etc. are scrubbed even when the logger never saw the NDR.
    names: tuple[str, ...] = ()

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask(str(record.getMessage()), names=self.names)
        record.args = ()
        return True


def install_masking(names: tuple[str, ...] = ()) -> MaskingFilter:
    """Scrub every handler in the process. WHY: a logger-level filter on the root
    runs AFTER child handlers already emitted, so the filter must sit on each
    handler (root + uvicorn + any third-party) to catch library logs too."""
    filt = MaskingFilter()
    filt.names = names
    loggers = [logging.getLogger()] + [logging.getLogger(n) for n in
                                       list(logging.root.manager.loggerDict)]
    seen: set[int] = set()
    for logger in loggers:
        for handler in logger.handlers:
            if id(handler) not in seen:
                seen.add(id(handler))
                if not any(isinstance(f, MaskingFilter) for f in handler.filters):
                    handler.addFilter(filt)
    root = logging.getLogger()
    if not any(isinstance(f, MaskingFilter) for f in root.filters):
        root.addFilter(filt)
    return filt


def mask_payload(obj: object) -> object:
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        return {k: mask_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_payload(v) for v in obj]
    return obj
