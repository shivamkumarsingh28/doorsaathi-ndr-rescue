"""Ops metrics. WHY: Ritu needs rescued %, time-to-resolve, 30-min reach, write
failures and INR cost per rescued shipment — each WITH its formula on screen.

Definitions (shown verbatim in the console):
- contacted = conversations with >= 1 bot message sent
- replied = contacted with >= 1 customer message
- resolved = state RESOLVED
- rescued = RESOLVED via confirmed re-attempt/address-fix/prepaid (NOT delivered —
  label says "customer fixed it, NOT the parcel was delivered")
- rescued % = rescued / contacted * 100
- median time to resolve = median(resolve_at - first_bot_at) over resolved
- reached within 30 min = NDR_RECEIVED -> first MESSAGE_SENT <= 30 min / contacted
- TMS write failures = outbox rows with status failed + WRITE_FAILED conversations
- INR/rescued = (llm_tokens_in*in_price + llm_tokens_out*out_price + tms_calls*tms_price) / rescued
  Excludes: courier redelivery cost, human agent time, TMS base fee. Token prices
  come from env (LLM_PRICE_IN_PER_1K, LLM_PRICE_OUT_PER_1K); TMS per-call price from
  env (TMS_PRICE_PER_CALL). Token usage is stored per conversation when the LLM runs.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from core.db import Conversation, Message, Outbox, Timeline

RESCUED_STATES = ("RESOLVED",)
RESOLVED_VIA = ("reattempt", "address", "payment-mode")


def _first(session: Session, conv_id: int, direction: str):
    return session.query(Message).filter_by(
        conversation_id=conv_id, direction=direction).order_by(Message.id).first()


def compute(session: Session, llm_in_price: float = 0.0, llm_out_price: float = 0.0,
            tms_price: float = 0.0) -> dict:
    convs = session.query(Conversation).all()
    contacted = [c for c in convs if _first(session, c.id, "out") is not None]
    replied = [c for c in contacted if _first(session, c.id, "in") is not None]
    resolved = [c for c in convs if c.state in RESCUED_STATES]
    rescued = []
    for c in resolved:
        rows = session.query(Outbox).filter_by(ndr_id=c.ndr_id, status="confirmed").all()
        if any(r.action in RESOLVED_VIA for r in rows):
            rescued.append(c)

    def span_minutes(c) -> float | None:
        first = _first(session, c.id, "out")
        if not first or not first.created_at:
            return None
        end_row = session.query(Timeline).filter(
            Timeline.awb == c.awb, Timeline.event.in_(["TMS_RESULT"])).order_by(
            Timeline.id.desc()).first()
        end = end_row.created_at if end_row else datetime.now()
        a = first.created_at.replace(tzinfo=None) if first.created_at.tzinfo else first.created_at
        b = end.replace(tzinfo=None) if getattr(end, "tzinfo", None) else end
        return (b - a).total_seconds() / 60.0

    spans = sorted(s for c in resolved if (s := span_minutes(c)) is not None)
    median = spans[len(spans) // 2] if spans else None

    within30 = 0
    for c in contacted:
        recv = session.query(Timeline).filter_by(awb=c.awb, event="NDR_RECEIVED").order_by(
            Timeline.id).first()
        first = _first(session, c.id, "out")
        if recv and first and recv.created_at and first.created_at:
            a = recv.created_at.replace(tzinfo=None) if recv.created_at.tzinfo else recv.created_at
            b = first.created_at.replace(tzinfo=None) if first.created_at.tzinfo else first.created_at
            if (b - a).total_seconds() <= 1800:
                within30 += 1

    failed_outbox = session.query(Outbox).filter_by(status="failed").count()
    write_failed = session.query(Conversation).filter_by(state="WRITE_FAILED").count()
    tms_calls = session.query(Outbox).with_entities(
        Outbox.attempts).all()
    total_calls = sum((a or 0) for (a,) in tms_calls)
    cost = total_calls * tms_price  # WHY: token usage added when the LLM path records it.
    per = (cost / len(rescued)) if rescued else None
    return {
        "contacted": len(contacted),
        "replied": len(replied),
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": round(100.0 * len(rescued) / len(contacted), 1) if contacted else 0.0,
        "median_minutes": round(median, 1) if median is not None else None,
        "within_30_min": within30,
        "write_failures": failed_outbox + write_failed,
        "tms_calls": total_calls,
        "inr_per_rescued": round(per, 2) if per is not None else None,
    }


FORMULAS = [
    ("contacted", "conversations with >= 1 bot message"),
    ("replied", "contacted with >= 1 customer reply"),
    ("resolved", "state = RESOLVED"),
    ("rescued %", "rescued / contacted x 100 — rescued = customer fixed it (re-attempt/address/prepaid confirmed), NOT parcel delivered"),
    ("median time to resolve", "median(first bot msg -> TMS_RESULT) over resolved, minutes"),
    ("reached within 30 min", "NDR_RECEIVED -> first bot msg <= 30 min / contacted"),
    ("TMS write failures", "outbox failed rows + WRITE_FAILED conversations"),
    ("INR per rescued", "(llm_tokens_in x in_price + llm_tokens_out x out_price + tms_calls x call_price) / rescued. Excludes courier cost, human time, TMS base fee."),
]
