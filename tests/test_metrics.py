"""Phase 4: metrics formulas — rescued %, median, 30-min reach, write failures, cost."""

from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from core import metrics as M
from core.db import Conversation, Message, Outbox, Timeline, init_db, make_session_factory


def setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    return engine


def add_conv(session, token, state, minutes_ago=60, ndr="N", awb="A"):
    conv = Conversation(token=token, tenant_id="t", awb=awb, ndr_id=ndr,
                        reason_code="CUSTOMER_NOT_REACHABLE", state=state, language="en",
                        last_bot_at=datetime.now() - timedelta(minutes=minutes_ago),
                        created_at=datetime.now() - timedelta(minutes=minutes_ago))
    session.add(conv)
    session.commit()
    return conv


def test_rescued_pct_only_confirmed_writes() -> None:
    engine = setup()
    s = make_session_factory(engine)()
    c1 = add_conv(s, "t1", "RESOLVED", ndr="N1", awb="A1")
    s.add(Message(conversation_id=c1.id, direction="out", text="hi"))
    s.add(Message(conversation_id=c1.id, direction="in", text="haan"))
    s.add(Outbox(tenant_id="t", ndr_id="N1", awb="A1", action="reattempt",
                 payload="{}", idempotency_key="k1", status="confirmed"))
    c2 = add_conv(s, "t2", "RESOLVED", ndr="N2", awb="A2")
    s.add(Message(conversation_id=c2.id, direction="out", text="hi"))
    s.commit()
    out = M.compute(s)
    assert out["contacted"] == 2 and out["replied"] == 1 and out["resolved"] == 2
    assert out["rescued"] == 1
    assert out["rescued_pct"] == 50.0
    s.close()


def test_median_and_30min_and_failures() -> None:
    engine = setup()
    s = make_session_factory(engine)()
    c = add_conv(s, "t1", "RESOLVED", minutes_ago=90, ndr="N1", awb="A1")
    s.add(Message(conversation_id=c.id, direction="out", text="hi"))
    s.add(Timeline(awb="A1", event="NDR_RECEIVED", detail="x"))
    s.add(Timeline(awb="A1", event="TMS_RESULT", detail="ok"))
    s.add(Outbox(tenant_id="t", ndr_id="N1", awb="A1", action="reattempt",
                 payload="{}", idempotency_key="k1", status="confirmed", attempts=2))
    s.add(Outbox(tenant_id="t", ndr_id="N9", awb="A9", action="rto",
                 payload="{}", idempotency_key="k9", status="failed", attempts=5))
    s.commit()
    out = M.compute(s, tms_price=2.0)
    assert out["median_minutes"] is not None and out["median_minutes"] >= 0
    assert out["within_30_min"] == 1
    assert out["write_failures"] >= 1
    assert out["tms_calls"] == 7
    assert out["inr_per_rescued"] == round(7 * 2.0 / 1, 2)
    s.close()


def test_formulas_documented_on_screen() -> None:
    names = [n for n, _ in M.FORMULAS]
    assert "rescued %" in names and "INR per rescued" in names
    rescued = [f for n, f in M.FORMULAS if n == "rescued %"][0]
    assert "NOT" in rescued  # label says NOT delivered
    cost = [f for n, f in M.FORMULAS if n == "INR per rescued"][0]
    assert "Excludes" in cost


def test_empty_db_zeroes() -> None:
    engine = setup()
    s = make_session_factory(engine)()
    out = M.compute(s)
    assert out == {"contacted": 0, "replied": 0, "resolved": 0, "rescued": 0,
                   "rescued_pct": 0.0, "median_minutes": None, "within_30_min": 0,
                   "write_failures": 0, "tms_calls": 0, "inr_per_rescued": None}
    s.close()
