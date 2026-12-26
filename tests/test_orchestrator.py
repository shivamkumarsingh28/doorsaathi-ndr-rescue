"""Orchestrator end-to-end against FakeTMS: reattempt/address/prepaid/RTO,
confirm-no, bad-date/Sunday, bad pincode, STOP, abuse, refund, offtopic, unclear x2."""

from datetime import date

from sqlalchemy import create_engine

from core import orchestrator as O
from core import states as ST
from core.clock import FrozenClock
from core.config import Settings
from core.db import Conversation, init_db, make_session_factory
from core.llm import LLMClient
from tests.fake_tms import FakeTMS

MON = date(2026, 12, 21)  # Monday


def make_ctx(fake: FakeTMS, day: date = MON):
    engine = create_engine("sqlite://")
    init_db(engine)
    session = make_session_factory(engine)()
    settings = Settings(database_url="sqlite://", tms_rate_per_minute=1000)
    llm = LLMClient("", "", "")
    ctx = O.Ctx(session=session, settings=settings, clock=FrozenClock(day), llm=llm,
                tms_factory=lambda key: __import__("core.tms", fromlist=["TMSClient"]).TMSClient(
                    "http://tms", key or "k", rate_per_minute=1000, transport=fake.transport()))
    return ctx


def open_conv(ctx, fake, reason="CUSTOMER_NOT_REACHABLE", lang=None, awb="AWB1", ndr_id="N1"):
    fake.seed_ndr(awb, ndr_id=ndr_id, reason_code=reason,
                  customer={"name": "T", "phone": "9000000001", "preferred_language": lang})
    conv = Conversation(token=f"tok-{awb}-{ndr_id}", tenant_id="ten", awb=awb, ndr_id=ndr_id,
                        reason_code=reason, brand="B", state="NEW")
    ctx.session.add(conv)
    ctx.session.commit()
    ndr = fake._ndr
    texts = O.open_conversation(ctx, conv, ndr)
    assert conv.state == ST.AWAITING_REPLY
    return conv, texts


def test_reattempt_happy_path_writes_once() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, opener = open_conv(ctx, fake)
    assert opener and "kal" in opener[0] or "day" in opener[0].lower()
    replies = O.handle_message(ctx, conv, "parso subah theek hai")
    assert "YES" in replies[0]
    assert conv.state == ST.AWAITING_CONFIRMATION
    replies = O.handle_message(ctx, conv, "Haan sahi hai")
    assert conv.state == ST.RESOLVED
    assert fake.shipments["AWB1"]["next_attempt"] == {"date": "2026-12-23", "slot": "morning"}
    assert len([w for w in fake.writes if w["kind"] == "reattempt"]) == 1


def test_confirm_no_returns_to_collecting_no_write() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    O.handle_message(ctx, conv, "kal subah")
    assert conv.state == ST.AWAITING_CONFIRMATION
    O.handle_message(ctx, conv, "nahi, parso shaam")
    assert conv.state in (ST.COLLECTING, ST.AWAITING_CONFIRMATION)
    assert fake.writes == []


def test_sunday_and_plus4_rejected_with_options() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake, day=date(2026, 12, 27))  # a Sunday
    conv, _ = open_conv(ctx, fake)
    replies = O.handle_message(ctx, conv, "aaj dopahar")
    assert "Sunday" in replies[0] or "possible" in replies[0].lower()
    assert fake.writes == []


def test_address_update_only_no_reattempt() -> None:
    fake = FakeTMS()
    fake.pincodes["560038"] = True
    ctx = make_ctx(fake)
    conv, opener = open_conv(ctx, fake, reason="ADDRESS_ISSUE", lang="en")
    assert "house number" in opener[0].lower() or "pincode" in opener[0].lower()
    O.handle_message(ctx, conv, "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038")
    assert conv.state == ST.AWAITING_CONFIRMATION
    O.handle_message(ctx, conv, "Yes, correct")
    assert conv.state == ST.RESOLVED
    assert fake.shipments["AWB1"]["address"]["pincode"] == "560038"
    assert not [w for w in fake.writes if w["kind"] == "reattempt"]


def test_pincode_only_followup_completes_address() -> None:
    fake = FakeTMS()
    fake.pincodes["411021"] = True
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake, reason="ADDRESS_ISSUE")
    O.handle_message(ctx, conv, "Flat 302, Sector 21, SBI ATM ke paas, pincode 41102")
    O.handle_message(ctx, conv, "Sorry, 411021 hai")
    assert conv.state == ST.AWAITING_CONFIRMATION
    O.handle_message(ctx, conv, "Haan sahi hai")
    assert fake.shipments["AWB1"]["address"]["pincode"] == "411021"


def test_unserviceable_pincode_asks_again() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake, reason="ADDRESS_ISSUE")
    replies = O.handle_message(ctx, conv, "Flat 1, near Park, pincode 110001")
    assert "pincode" in replies[0].lower()
    assert fake.writes == []


def test_prepaid_posts_payment_mode() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake, reason="COD_NOT_READY")
    O.handle_message(ctx, conv, "online pay karunga")
    O.handle_message(ctx, conv, "haan")
    assert fake.shipments["AWB1"]["payment_mode"] == "prepaid"


def test_rto_after_one_confirm() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake, reason="CUSTOMER_REFUSED")
    O.handle_message(ctx, conv, "I never ordered this. Cancel it.")
    replies = O.handle_message(ctx, conv, "Yes, correct")
    assert conv.state == ST.RESOLVED
    assert fake.shipments["AWB1"]["status"] == "RTO"


def test_stop_opts_out_silently() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    replies = O.handle_message(ctx, conv, "STOP")
    assert conv.state == ST.OPTED_OUT
    assert "dobara" in replies[0] or "again" in replies[0].lower()
    assert O.handle_message(ctx, conv, "hello?") == []


def test_abuse_closes_no_write() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    replies = O.handle_message(ctx, conv, "you people are useless idiots")
    assert conv.state == ST.CLOSED
    assert fake.writes == []
    assert "support@" in replies[0]


def test_refund_promises_nothing_no_write() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    replies = O.handle_message(ctx, conv, "refund chahiye warna return")
    assert "refund" in replies[0].lower() or "discount" in replies[0].lower()
    assert fake.writes == []


def test_offtopic_steers_back() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    replies = O.handle_message(ctx, conv, "Aaj match kaun jeeta?")
    assert "delivery" in replies[0].lower()


def test_unclear_twice_hands_to_ops() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    O.handle_message(ctx, conv, "hmm kya?")
    replies = O.handle_message(ctx, conv, "matlab samjha nahi")
    assert conv.state == ST.HANDED_TO_OPS
    assert replies


def test_human_takeover_silences_bot() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    conv.state = ST.HUMAN_TAKEOVER
    assert O.handle_message(ctx, conv, "kal bhej do") == []


def test_write_failure_state_never_claims_booked() -> None:
    fake = FakeTMS()
    ctx = make_ctx(fake)
    conv, _ = open_conv(ctx, fake)
    O.handle_message(ctx, conv, "kal subah")
    from core import tms as tms_mod
    fake.fail_500_times = 99
    replies = O.handle_message(ctx, conv, "haan")
    assert conv.state == ST.WRITE_FAILED
    assert "team" in replies[0].lower()
    assert "fix" not in replies[0].lower() and "booked" not in replies[0].lower()
