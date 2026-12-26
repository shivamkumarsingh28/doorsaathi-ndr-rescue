"""Shared request store. WHY: API routes and worker need engine/session without
importing streamlit; one engine per process, one session per request."""

from __future__ import annotations

import threading

from core import orchestrator as O
from core.clock import Clock
from core.config import get_settings
from core.db import init_db, make_engine, make_session_factory
from core.llm import LLMClient
from core.tenants import TenantRegistry

_engine = None
_session_factory = None
_guard = threading.Lock()


def setup() -> None:
    """Create engine + tables once per process. Safe to call repeatedly."""
    global _engine, _session_factory
    with _guard:
        if _engine is not None:
            return
        settings = get_settings()
        _engine = make_engine(settings.database_url)
        init_db(_engine)
        _session_factory = make_session_factory(_engine)


def get_session():
    setup()
    assert _session_factory is not None
    return _session_factory()


def make_ctx(session, tms_factory=None) -> tuple[O.Ctx, TenantRegistry]:
    """Fresh orchestrator ctx around the given session. Tests pass a fake factory."""
    settings = get_settings()
    llm = LLMClient(settings.llm_provider, settings.llm_model, settings.llm_api_key)
    registry = TenantRegistry(settings)
    if tms_factory is None:
        tms_factory = lambda key: registry.client_for(key)[1]  # noqa: E731
    return O.Ctx(session=session, settings=settings, clock=Clock(), llm=llm,
                 tms_factory=tms_factory), registry
