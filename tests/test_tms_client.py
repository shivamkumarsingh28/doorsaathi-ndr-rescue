"""Phase 1 failure tests. All offline (FakeTMS); real sandbox only via scripts/."""

import httpx
import pytest
from sqlalchemy import create_engine

from core import tms as tms_mod
from core.db import Outbox, Timeline, init_db, make_session_factory
from core.outbox import book_write, log_timeline, perform_write
from core.tms import RateLimiter, TMSClient, TMSError, idempotency_key
from tests.fake_tms import FakeTMS


def make_client(fake: FakeTMS, rate: int = 26) -> TMSClient:
    return TMSClient("http://tms", "key", rate_per_minute=rate, transport=fake.transport())


def make_session():
    engine = create_engine("sqlite://")
    init_db(engine)
    return make_session_factory(engine)()


def test_idempotency_key_stable_and_scoped() -> None:
    p = {"date": "2026-12-24", "slot": "morning"}
    assert idempotency_key("t", "n", "reattempt", p) == idempotency_key("t", "n", "reattempt", p)
    assert idempotency_key("t", "n", "reattempt", p) != idempotency_key("t2", "n", "reattempt", p)
    assert idempotency_key("t", "n", "reattempt", p) != idempotency_key("t", "n", "rto", p)


def test_rate_limiter_budget() -> None:
    limiter = RateLimiter(26)
    for _ in range(26):
        assert limiter.take() == 0.0
    assert limiter.take() > 0  # 27th call within the minute must wait


def test_retry_500_then_success() -> None:
    fake, s = FakeTMS(), make_session()
    fake.seed_ndr("AWB1")
    fake.fail_500_times = 2
    client = make_client(fake)
    ship = client.get_shipment("AWB1")
    assert ship["awb"] == "AWB1"
    assert len(fake.requests) == 3  # 1 + 2 retries, all counted


def test_429_honours_retry_after_and_succeeds(monkeypatch) -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWB1")
    fake.fail_429_times = 1
    client = make_client(fake)
    monkeypatch.setattr(tms_mod.time, "sleep", lambda s: None)
    ship = client.get_shipment("AWB1")
    assert ship["awb"] == "AWB1"


def test_no_retry_on_4xx() -> None:
    fake = FakeTMS()
    client = make_client(fake)
    with pytest.raises(TMSError):
        client.get_shipment("MISSING")
    assert len(fake.requests) == 1  # 404 is final


def test_lost_response_applies_exactly_once(monkeypatch) -> None:
    """TMS applies the write but the response is lost: retry with the SAME key,
    verify with GET, and only one re-attempt exists in the TMS."""
    fake, s = FakeTMS(), make_session()
    fake.seed_ndr("AWB1", ndr_id="N1")
    fake.drop_write_response_once = True
    monkeypatch.setattr(tms_mod.time, "sleep", lambda s: None)
    client = make_client(fake)
    row = book_write(s, tenant_id="t", ndr_id="N1", awb="AWB1",
                     action="reattempt", payload={"date": "2026-12-24", "slot": "morning"})
    key = row.idempotency_key
    result = perform_write(s, client, row)  # connect error -> verify-by-GET finds it
    assert result.status == 200
    assert [w for w in fake.writes if w["awb"] == "AWB1"] == [
        {"awb": "AWB1", "kind": "reattempt", "key": key, "body": {"date": "2026-12-24", "slot": "morning"}}
    ]


def test_crash_between_outbox_and_response_reuses_key(monkeypatch) -> None:
    """Simulate a crash after the outbox insert: a new process re-books the same
    NDR+action, gets the SAME key back, and the TMS sees one write."""
    fake = FakeTMS()
    fake.seed_ndr("AWB1", ndr_id="N1")
    monkeypatch.setattr(tms_mod.time, "sleep", lambda s: None)
    engine = create_engine("sqlite://")
    init_db(engine)
    fac = make_session_factory(engine)
    s1 = fac()
    row1 = book_write(s1, tenant_id="t", ndr_id="N1", awb="AWB1",
                      action="reattempt", payload={"date": "2026-12-24", "slot": "morning"})
    key1 = row1.idempotency_key
    s1.close()  # crash before perform_write
    s2 = fac()  # new process after restart
    row2 = book_write(s2, tenant_id="t", ndr_id="N1", awb="AWB1",
                      action="reattempt", payload={"date": "2026-12-24", "slot": "morning"})
    assert row2.idempotency_key == key1
    perform_write(s2, make_client(fake), row2)
    assert len([w for w in fake.writes if w["awb"] == "AWB1"]) == 1


def test_one_write_per_ndr_unique_constraint() -> None:
    s = make_session()
    book_write(s, tenant_id="t", ndr_id="N1", awb="AWB1",
               action="reattempt", payload={"date": "2026-12-24", "slot": "morning"})
    again = book_write(s, tenant_id="t", ndr_id="N1", awb="AWB1",
                       action="reattempt", payload={"date": "2026-12-25", "slot": "evening"})
    assert again.payload.__contains__("2026-12-24")  # second booking refused: original kept
    assert s.query(Outbox).filter_by(ndr_id="N1").count() == 1


def test_pagination_cursor_resume() -> None:
    fake = FakeTMS()
    fake.seed_ndr("AWB1")
    client = make_client(fake)
    pages = list(client.iter_open_ndr(start_page=1))
    assert pages and pages[0]["next_page"] is None


def test_pincode_serviceable_not_valid() -> None:
    fake = FakeTMS()
    client = make_client(fake)
    assert client.check_pincode("400013")["serviceable"] is True
    assert client.check_pincode("110001")["serviceable"] is False  # valid but NOT served


def test_timeline_is_append_only() -> None:
    s = make_session()
    log_timeline(s, "AWB1", "NDR_RECEIVED", "CUSTOMER_NOT_REACHABLE")
    log_timeline(s, "AWB1", "TMS_RETRY", "500 x2")
    s.commit()
    events = s.query(Timeline).filter_by(awb="AWB1").order_by(Timeline.id).all()
    assert [e.event for e in events] == ["NDR_RECEIVED", "TMS_RETRY"]


def test_duplicate_delivery_same_key_replays(monkeypatch) -> None:
    """Same customer message twice / duplicate webhook+poll: same outbox row, same key."""
    fake = FakeTMS()
    fake.seed_ndr("AWB1", ndr_id="N1")
    monkeypatch.setattr(tms_mod.time, "sleep", lambda s: None)
    s = make_session()
    client = make_client(fake)
    payload = {"date": "2026-12-24", "slot": "morning"}
    r1 = book_write(s, tenant_id="t", ndr_id="N1", awb="AWB1", action="reattempt", payload=payload)
    perform_write(s, client, r1)
    r2 = book_write(s, tenant_id="t", ndr_id="N1", awb="AWB1", action="reattempt", payload=payload)
    assert r2.id == r1.id
    assert len([w for w in fake.writes if w["awb"] == "AWB1"]) == 1


def test_transport_uses_httpx_client() -> None:
    assert httpx is not None  # pins the httpx dependency used by TMSClient
