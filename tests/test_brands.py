"""Brand config G2: default fallback, disallowed action offered to ops never executed."""

import os

from core import brands as B


def test_default_allows_all_core_actions() -> None:
    B.clear_cache()
    for action in ("reattempt", "address", "prepaid", "rto"):
        assert B.is_allowed("NoSuchBrand", action) is True


def test_disallowed_action_offered_to_ops(tmp_path) -> None:
    cfg = tmp_path / "Strict.yaml"
    cfg.write_text("allowed_actions: [reattempt]\nlanguages: [en]\n", encoding="utf-8")
    os.environ["BRANDS_DIR"] = str(tmp_path)
    B.clear_cache()
    try:
        assert B.is_allowed("Strict", "reattempt") is True
        assert B.is_allowed("Strict", "prepaid") is False
        assert B.language_allowed("Strict", "ta") is False
    finally:
        del os.environ["BRANDS_DIR"]
        B.clear_cache()


def test_gated_write_never_executes(tmp_path) -> None:
    """A brand that disallows prepaid must not POST — timeline gets BRAND_BLOCKED."""
    from datetime import date
    from sqlalchemy import create_engine
    from core import orchestrator as O
    from core.clock import FrozenClock
    from core.config import Settings
    from core.db import Conversation, Timeline, init_db, make_session_factory
    from core.llm import LLMClient
    from tests.fake_tms import FakeTMS
    cfg = tmp_path / "Strict.yaml"
    cfg.write_text("allowed_actions: [reattempt]\nlanguages: [en]\n", encoding="utf-8")
    os.environ["BRANDS_DIR"] = str(tmp_path)
    B.clear_cache()
    try:
        fake = FakeTMS()
        fake.seed_ndr("AWBG", ndr_id="NG", reason_code="COD_NOT_READY")
        engine = create_engine("sqlite://")
        init_db(engine)
        session = make_session_factory(engine)()
        settings = Settings(database_url="sqlite://")
        ctx = O.Ctx(session=session, settings=settings, clock=FrozenClock(date(2026, 12, 21)),
                    llm=LLMClient("", "", ""),
                    tms_factory=lambda k: __import__("core.tms", fromlist=["TMSClient"]).TMSClient(
                        "http://tms", k, transport=fake.transport()))
        conv = Conversation(token="t-bg", tenant_id="t", awb="AWBG", ndr_id="NG",
                            reason_code="COD_NOT_READY", brand="Strict", state="NEW")
        session.add(conv)
        session.commit()
        O.open_conversation(ctx, conv, fake._ndr)
        O.handle_message(ctx, conv, "online pay karunga", tms_key="k", tenant_id="t")
        O.handle_message(ctx, conv, "haan", tms_key="k", tenant_id="t")
        assert fake.writes == []
        events = [t.event for t in session.query(Timeline).filter_by(awb="AWBG").all()]
        assert "BRAND_BLOCKED" in events
        session.close()
    finally:
        del os.environ["BRANDS_DIR"]
        B.clear_cache()
