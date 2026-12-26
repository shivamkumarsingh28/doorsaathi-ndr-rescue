"""TMS HTTP client: rate limit, retries, pagination, idempotent writes.

WHY each rule exists:
- 26/min token bucket per API key: TMS allows ~30/min; headroom avoids 429 storms.
- Honour Retry-After on 429 + count retries against the budget: measured
  `retry-after: 14` (lowercase) after 30 fast calls.
- Retry 5xx/timeout/connection with backoff+jitter; never retry other 4xx.
- Idempotency-Key = hash(tenant, ndr_id, action, canonical payload), saved in
  the outbox BEFORE the write, reused on every retry incl. after a restart.
  A timeout means "unknown": retry with the same key, then verify with
  GET /v1/shipments/{awb}. The TMS may apply a write and lose the response.
"""

from __future__ import annotations

import hashlib
import json
import random
import threading
import time
from dataclasses import dataclass

import httpx

RETRYABLE_5XX = {500, 502, 503, 504}


def idempotency_key(tenant_id: str, ndr_id: str, action: str, payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    raw = "|".join([tenant_id, ndr_id, action, canonical])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


class RateLimiter:
    """Token bucket: `rate_per_minute` tokens, refilled continuously."""

    def __init__(self, rate_per_minute: int = 26) -> None:
        self.capacity = rate_per_minute
        self._tokens = float(rate_per_minute)
        self._updated = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._updated
        self._tokens = min(self.capacity, self._tokens + elapsed * self.capacity / 60.0)
        self._updated = now

    def take(self, n: int = 1) -> float:
        """Take n tokens; returns seconds to wait (0 = go now)."""
        with self._lock:
            self._refill()
            if self._tokens >= n:
                self._tokens -= n
                return 0.0
            needed = n - self._tokens
            wait = needed * 60.0 / self.capacity
            self._tokens = 0.0
            return wait

    def penalize(self, seconds: float) -> None:
        """Apply a Retry-After penalty: drain tokens for `seconds`."""
        with self._lock:
            self._refill()
            self._tokens = max(0.0, self._tokens - seconds * self.capacity / 60.0)


@dataclass
class TMSResult:
    status: int
    body: dict
    idempotent_replay: bool = False


class TMSError(Exception):
    def __init__(self, message: str, *, status: int = 0, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class TMSClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        rate_per_minute: int = 26,
        limiter: RateLimiter | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.limiter = limiter or RateLimiter(rate_per_minute)
        self._http = httpx.Client(base_url=self.base_url, timeout=15.0, transport=transport)

    def _headers(self, idempotency_key_: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key_:
            headers["Idempotency-Key"] = idempotency_key_
        return headers

    def _sleep_budget(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def _request(self, method: str, path: str, *, priority: bool, **kwargs) -> httpx.Response:
        """One attempt incl. rate-limit wait and 429 handling. Retries are in `request`."""
        wait = self.limiter.take()
        self._sleep_budget(wait)
        try:
            resp = self._http.request(method, path, **kwargs)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            raise TMSError(str(exc), retryable=True) from exc
        if resp.status_code == 429:
            retry_after = float(resp.headers.get("retry-after", "5"))
            self.limiter.penalize(retry_after + (0.0 if priority else 2.0))
            raise TMSError("rate limited", status=429, retryable=True)
        if resp.status_code in RETRYABLE_5XX:
            raise TMSError(f"server error {resp.status_code}", status=resp.status_code, retryable=True)
        if 400 <= resp.status_code < 500:
            raise TMSError(f"client error {resp.status_code}: {resp.text[:200]}", status=resp.status_code)
        return resp

    def request(self, method: str, path: str, *, priority: bool = True, max_retries: int = 4, **kwargs) -> httpx.Response:
        """Retry loop with exponential backoff + jitter. Customer calls pass priority=True."""
        delay = 0.5
        last: TMSError | None = None
        for attempt in range(max_retries + 1):
            try:
                return self._request(method, path, priority=priority, **kwargs)
            except TMSError as exc:
                last = exc
                if not exc.retryable or attempt == max_retries:
                    raise
                # WHY: jitter stops a fleet of retries from hammering the TMS in lockstep.
                time.sleep(delay + random.uniform(0, delay / 2))
                delay = min(delay * 2, 8.0)
        assert last is not None
        raise last

    # -- reads -------------------------------------------------------------
    def get_ndr_by_awb(self, awb: str) -> dict:
        resp = self.request("GET", "/v1/ndr", params={"awb": awb}, headers=self._headers())
        data = resp.json()["data"]
        if not data:
            raise TMSError(f"no NDR for awb {awb}", status=404)
        return data[0]

    def list_ndr(self, page: int, per_page: int = 50) -> dict:
        resp = self.request(
            "GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": per_page},
            headers=self._headers(), priority=False,
        )
        return resp.json()

    def iter_open_ndr(self, start_page: int = 1):
        """Follow next_page until null. Caller saves the cursor to resume after a crash."""
        page = start_page
        while True:
            body = self.list_ndr(page)
            yield body
            nxt = body.get("next_page")
            if not nxt:
                return
            page = nxt

    def get_shipment(self, awb: str) -> dict:
        resp = self.request("GET", f"/v1/shipments/{awb}", headers=self._headers())
        return resp.json()

    def check_pincode(self, pincode: str) -> dict:
        """Return the raw body; callers must check `serviceable`, not `valid`."""
        resp = self.request("GET", f"/v1/pincodes/{pincode}", headers=self._headers())
        return resp.json()

    # -- writes (always with Idempotency-Key) --------------------------------
    def write(self, kind: str, awb: str, payload: dict, idem_key: str) -> TMSResult:
        paths = {
            "reattempt": f"/v1/shipments/{awb}/reattempt",
            "address": f"/v1/shipments/{awb}/address",
            "payment-mode": f"/v1/shipments/{awb}/payment-mode",
            "rto": f"/v1/shipments/{awb}/rto",
            "opt-out": f"/v1/shipments/{awb}/opt-out",
        }
        resp = self.request("POST", paths[kind], json=payload, headers=self._headers(idem_key))
        replay = resp.headers.get("idempotent-replay", "").lower() == "true"
        return TMSResult(status=resp.status_code, body=resp.json(), idempotent_replay=replay)
