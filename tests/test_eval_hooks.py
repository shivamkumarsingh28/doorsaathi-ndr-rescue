"""Eval hooks: exact contract, gated flag, same code path as web chat."""

import os

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import api.routes as routes
from core.db import init_db
from tests.fake_tms import FakeTMS


def make_client(monkeypatch, fake: FakeTMS) -> TestClient:
    from sqlalchemy.pool import StaticPool
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    # WHY StaticPool + check_same_thread=False: one shared in-memory DB across TestClient threads.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)

    def fake_ctx(transport=None):
        from core.clock import Clock
        from core.config import get_settings
        from core.llm import LLMClient
        from core import orchestrator as O
        from core.db import make_session_factory
        from core.tenants import TenantRegistry
        from core.tms import TMSClient
        settings = get_settings()
        session = make_session_factory(engine)()
        llm = LLMClient("", "", "")
        registry = TenantRegistry(settings)
        ctx = O.Ctx(session=session, settings=settings, clock=Clock(), llm=llm,
                    tms_factory=lambda key: registry.client_for(
                        key or "k", transport=fake.transport(), base_url="http://tms")[1])
        return ctx, registry

    monkeypatch.setattr(routes, "_ctx", fake_ctx)
    client = TestClient(routes.api, raise_server_exceptions=False)
    return client


def test_disabled_by_default(monkeypatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "false")
    client = TestClient(routes.api)
    assert client.post("/eval/conversations", json={"awb": "X", "tms_api_key": "k"}).status_code == 404


def test_exact_contract_start_then_messages(monkeypatch) -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWBEVAL", ndr_id="NE1")
    client = make_client(monkeypatch, fake)
    r = client.post("/eval/conversations", json={"awb": "AWBEVAL", "tms_api_key": "tenant-key-1"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert body["messages"] and set(body["messages"][0]) == {"text"}
    cid = body["conversation_id"]
    r2 = client.post(f"/eval/conversations/{cid}/messages", json={"text": "kal subah"})
    assert r2.status_code == 200
    assert set(r2.json()) == {"messages"}


def test_unknown_conversation_404(monkeypatch) -> None:
    fake = FakeTMS()
    client = make_client(monkeypatch, fake)
    assert client.post("/eval/conversations/nope/messages", json={"text": "hi"}).status_code == 404
