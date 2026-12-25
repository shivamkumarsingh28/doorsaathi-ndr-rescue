"""PII masking. WHY: no phone/name/address may reach a third-party LLM or any log.

Design: address messages are parsed LOCALLY and never sent to the LLM at all
(see orchestrator: address intents skip the LLM path). This masker is the second
net for everything else (LLM payloads + log filter). Tests fail if PII leaks."""

from __future__ import annotations

import logging
import re

PHONE_RE = re.compile(r"\+?\d[\d\s\-]{8,14}\d")
PIN_RE = re.compile(r"(?<!\d)\d{6}(?!\d)")


def mask(text: str) -> str:
    # WHY order: phone first (phones contain digit runs that look like pincodes).
    text = PHONE_RE.sub("[PHONE]", text)
    return PIN_RE.sub("[PINCODE]", text)


class MaskingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask(str(record.getMessage()))
        record.args = ()
        return True


def mask_payload(obj: object) -> object:
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        return {k: mask_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_payload(v) for v in obj]
    return obj
