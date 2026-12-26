"""LLM fallback (layer 2). WHY: only when the deterministic parser is unsure; strict
JSON validated by Pydantic; model never calls the TMS; address texts never come here."""

from __future__ import annotations

import json

import httpx
from pydantic import BaseModel, ValidationError


class LLMIntent(BaseModel):
    intent: str  # reattempt|address|prepaid|rto|redeliver|return|no_promise|redirect|unclear|yes|no
    slot: str | None = None
    day_offset: int | None = None
    pincode: str | None = None


SYSTEM = ("Classify the customer delivery message. Reply ONLY JSON "
          '{"intent": ..., "slot": ..., "day_offset": ..., "pincode": ...}. '
          "Intents: reattempt, prepaid, rto, redeliver, return, no_promise, redirect, unclear, yes, no. "
          "No refunds or discounts exist.")


class LLMClient:
    def __init__(self, provider: str = "", model: str = "", api_key: str = "",
                 recorder: object = None) -> None:
        self.provider = provider
        self.model = model
        self.api_key = api_key
        # WHY recorder: privacy tests capture EVERY outgoing LLM payload and fail on PII.
        self._recorder = recorder
        self.tokens_in = 0
        self.tokens_out = 0

    @property
    def enabled(self) -> bool:
        return bool(self.provider and self.model and self.api_key)

    def classify(self, text: str) -> LLMIntent | None:
        if not self.enabled:
            return None  # WHY: the system must run with no LLM key.
        # WHY: mask BEFORE the HTTP call — the raw text never leaves this method unmasked.
        from core.privacy import mask
        safe = mask(text)
        if self._recorder is not None:
            self._recorder(safe)  # type: ignore[operator]
        try:
            body = self._call(safe)
            out = LLMIntent.model_validate(json.loads(body))
            self.tokens_in += len(safe) // 4
            self.tokens_out += len(body) // 4
            return out
        except (ValidationError, ValueError, httpx.HTTPError):
            return None  # WHY: invalid LLM output degrades to unclear -> ops, never a write.

    def _call(self, text: str) -> str:
        if self.provider == "openai":
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": text}]},
                timeout=15.0,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            assert isinstance(content, str)
            return content
        raise ValueError(f"unknown LLM provider {self.provider}")
