"""Phase 3: poller dedupe + cursor, webhook duplicate, reminder once then escalate,
restart-safe sweep, same-message-twice, takeover silence."""

from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

import api.routes as routes
from core import orchestrator as O
from core import store as store_mod
from core import worker as W
from core.config import Settings
from core.db import Conversation, PollCursor, Tenant, Timeline, init_db, make_session_factory
from core.llm import LLMClient
from core.tenants import TenantRegistry
from tests.fake_tms import FakeTMS


def setup_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    return engine


def fake_store(engine, fake: FakeTMS, key: str = "k"):
    from core.clock import Clock
    settings = Settings(database_url="sqlite://", app_secret_key="s",
                        opt_out_salt="salt", tms_rate_per_minute=1000,
                        tms_base_url="http://tms")
    registry = TenantRegistry(settings)

    class S:
        opt_out_salt = "salt"

        def get_session(self):
            return make_session_factory(engine)()

        def make_ctx(self, session):
            llm = LLMClient("", "", "")
            settings = Settings(database_url="sqlite://", app_secret_key="s",
                                opt_out_salt="salt", tms_rate_per_minute=1000,
                                tms_base_url="http://tms")
            ctx = O.Ctx(session=session, settings=settings, clock=Clock(), llm=llm,
                        tms_factory=lambda k: registry.client_for(
                            key, transport=fake.transport(), base_url="http://tms")[1])
            return ctx, registry

    return S(), registry


def test_poller_dedupes_and_saves_cursor() -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWBP1", ndr_id="NP1")
    engine = setup_db()
    store, registry = fake_store(engine, fake)
    tid = registry.tenant_id("k")
    assert W.ingest_ndr(store, registry, tid, fake._ndr, cap=50) is not None
    assert W.ingest_ndr(store, registry, tid, fake._ndr, cap=50) is None  # webhook+poll duplicate
    session = make_session_factory(engine)()
    assert session.query(Conversation).filter_by(ndr_id="NP1").count() == 1
    session.close()


def test_stop_then_new_ndr_silent() -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWBS1", ndr_id="NS1",
                  customer={"name": "T", "phone": "9876543210", "preferred_language": "en"})
    engine = setup_db()
    store, registry = fake_store(engine, fake)
    tid = registry.tenant_id("k")
    token = W.ingest_ndr(store, registry, tid, fake._ndr, cap=50)
    assert token is not None
    session = make_session_factory(engine)()
    conv = session.query(Conversation).filter_by(token=token).one()
    session.close()
    session2 = make_session_factory(engine)()
    ctx, _ = store.make_ctx(session2)
    ctx.session = session2
    O.handle_message(ctx, conv, "STOP", tms_key="k", tenant_id=tid)
    O.record_opt_out_hash(session2, "9876543210", "salt")
    session2.close()
    fake.seed_ndr("AWBS2", ndr_id="NS2",
                  customer={"name": "T", "phone": "9876543210", "preferred_language": "en"})
    assert W.ingest_ndr(store, registry, tid, fake._ndr, cap=50) is None


def test_reminder_once_then_escalate_restart_safe() -> None:
    engine = setup_db()
    session = make_session_factory(engine)()
    conv = Conversation(token="t-rem", tenant_id="t", awb="AWBR", ndr_id="NR",
                        reason_code="CUSTOMER_NOT_REACHABLE", state="AWAITING_REPLY",
                        language="en", last_bot_at=datetime.now() - timedelta(hours=2))
    session.add(conv)
    session.commit()
    session.close()
    class SweepStore:
        def get_session(self):
            return make_session_factory(engine)()

        def make_ctx(self, session):  # pragma: no cover - sweep no longer uses ctx
            raise AssertionError("sweep must not need a ctx")

    fake = FakeTMS()
    store, _ = fake_store(engine, fake)
    out = W.sweep_reminders(store, after_seconds=3600)
    assert out == {"reminded": 1, "escalated": 0}
    # Simulate the customer ignoring the reminder for another full window (restart-safe:
    # escalation is decided from the REMINDER_SENT timeline row + last_bot_at, not memory).
    session = make_session_factory(engine)()
    row = session.query(Timeline).filter_by(awb="AWBR", event="REMINDER_SENT").one()
    row.created_at = datetime.now() - timedelta(hours=2)
    conv = session.query(Conversation).filter_by(token="t-rem").one()
    conv.last_bot_at = datetime.now() - timedelta(hours=2)
    session.commit()
    session.close()
    out = W.sweep_reminders(store, after_seconds=3600)  # process restart: same DB
    assert out == {"reminded": 0, "escalated": 1}
    session = make_session_factory(engine)()
    assert session.query(Conversation).filter_by(token="t-rem").one().state == "HANDED_TO_OPS"
    assert session.query(Timeline).filter_by(awb="AWBR", event="REMINDER_SENT").count() == 1
    session.close()


def test_same_message_twice_one_write() -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWBD", ndr_id="ND1")
    from core.clock import FrozenClock
    from datetime import date
    engine = setup_db()
    registry = TenantRegistry(Settings(database_url="sqlite://", app_secret_key="s",
                                       opt_out_salt="salt", tms_rate_per_minute=1000,
                                       tms_base_url="http://tms"))
    session = make_session_factory(engine)()
    settings = Settings(database_url="sqlite://")
    ctx = O.Ctx(session=session, settings=settings, clock=FrozenClock(date(2026, 12, 21)),
                llm=LLMClient("", "", ""),
                tms_factory=lambda k: registry.client_for("k", transport=fake.transport(),
                                                          base_url="http://tms")[1])
    conv = Conversation(token="t-dup", tenant_id="t", awb="AWBD", ndr_id="ND1",
                        reason_code="CUSTOMER_NOT_REACHABLE", state="NEW")
    session.add(conv)
    session.commit()
    O.open_conversation(ctx, conv, fake._ndr)
    O.handle_message(ctx, conv, "kal subah", tms_key="k", tenant_id="t")
    O.handle_message(ctx, conv, "haan", tms_key="k", tenant_id="t")
    assert conv.state == "RESOLVED"
    assert O.handle_message(ctx, conv, "haan", tms_key="k", tenant_id="t") == []  # duplicate after resolve
    assert len([w for w in fake.writes if w["kind"] == "reattempt"]) == 1
    session.close()


def test_chat_api_same_path_as_eval(monkeypatch) -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWBC", ndr_id="NC1")
    engine = setup_db()
    session = make_session_factory(engine)()
    from core.config import get_settings as _gs
    from core.crypto import encrypt as _enc
    session.add(Tenant(id="t1", encrypted_key=_enc(_gs().app_secret_key, "k")))
    conv = Conversation(token="tok-chat", tenant_id="t1", awb="AWBC", ndr_id="NC1",
                        reason_code="CUSTOMER_NOT_REACHABLE", state="NEW", language="en")
    session.add(conv)
    session.commit()
    session.close()

    def fake_make_ctx(session):
        from core.clock import Clock
        settings = Settings(database_url="sqlite://", app_secret_key=_gs().app_secret_key,
                            opt_out_salt="salt", tms_rate_per_minute=1000,
                            tms_base_url="http://tms")
        llm = LLMClient("", "", "")
        registry = TenantRegistry(settings)
        ctx = O.Ctx(session=session, settings=settings, clock=Clock(), llm=llm,
                    tms_factory=lambda k: registry.client_for(
                        "k", transport=fake.transport(), base_url="http://tms")[1])
        return ctx, registry

    monkeypatch.setattr(store_mod, "make_ctx", fake_make_ctx)
    monkeypatch.setattr(store_mod, "get_session", lambda: make_session_factory(engine)())
    client = TestClient(routes.api, raise_server_exceptions=False)
    r = client.post("/chat/tok-chat/messages", json={"text": "kal subah"})
    assert r.status_code == 200
    assert "messages" in r.json() and "state" in r.json()
