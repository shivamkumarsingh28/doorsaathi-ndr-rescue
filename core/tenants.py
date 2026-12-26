"""Per-key tenants. WHY: each test key is a separate tenant with its own budget + data."""

from __future__ import annotations

import hashlib
import threading

from core.crypto import decrypt, encrypt
from core.tms import RateLimiter, TMSClient


class TenantRegistry:
    def __init__(self, settings) -> None:
        self.settings = settings
        self._limiters: dict[str, RateLimiter] = {}
        self._guard = threading.Lock()

    def tenant_id(self, api_key: str) -> str:
        return "t_" + hashlib.sha256(api_key.encode()).hexdigest()[:12]

    def limiter_for(self, tenant_id: str) -> RateLimiter:
        with self._guard:
            return self._limiters.setdefault(tenant_id, RateLimiter(self.settings.tms_rate_per_minute))

    def client_for(self, api_key: str, transport=None, base_url: str | None = None) -> tuple[str, TMSClient]:
        tid = self.tenant_id(api_key)
        return tid, TMSClient(base_url or self.settings.tms_base_url, api_key,
                              limiter=self.limiter_for(tid), transport=transport)

    def seal(self, api_key: str) -> str:
        # WHY: never log the key; encrypt it at rest.
        return encrypt(self.settings.app_secret_key, api_key)

    def open(self, sealed: str) -> str:
        return decrypt(self.settings.app_secret_key, sealed)
