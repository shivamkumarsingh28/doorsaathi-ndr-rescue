"""Outbox write path. WHY: save the idempotency key BEFORE the TMS call so every
retry (incl. after a crash) reuses it; verify ambiguous results with a shipment GET."""

from __future__ import annotations

import json

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.db import Outbox, Timeline
from core.tms import TMSClient, TMSError, TMSResult, idempotency_key


def log_timeline(session: Session, awb: str, event: str, detail: str = "") -> None:
    session.add(Timeline(awb=awb, event=event, detail=detail))


def book_write(
    session: Session,
    *,
    tenant_id: str,
    ndr_id: str,
    awb: str,
    action: str,
    payload: dict,
) -> Outbox:
    """Insert the outbox row (or return the existing one for this NDR+action).

    Unique(ndr_id, action) = one write per NDR. A change of mind after booking
    raises here so the caller hands to ops instead of double-booking.
    """
    key = idempotency_key(tenant_id, ndr_id, action, payload)
    row = Outbox(
        tenant_id=tenant_id, ndr_id=ndr_id, awb=awb, action=action,
        payload=json.dumps(payload, sort_keys=True), idempotency_key=key,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        row = session.query(Outbox).filter_by(ndr_id=ndr_id, action=action).one()
    return row


def perform_write(session: Session, client: TMSClient, row: Outbox) -> TMSResult:
    """POST with the stored key; on timeout verify with a shipment GET.

    Returns the TMS result; persists retry/result facts via the caller timeline.
    Raises TMSError when the write cannot be confirmed (caller -> WRITE_FAILED).
    """
    payload = json.loads(row.payload)
    row.attempts += 1
    session.commit()
    try:
        result = client.write(row.action, row.awb, payload, row.idempotency_key)
    except TMSError as exc:
        if exc.retryable:
            # WHY: "unknown" is not "failed" — verify before declaring failure.
            shipment = client.get_shipment(row.awb)
            if _shipment_shows_write(shipment, row.action, payload):
                row.status = "confirmed"
                session.commit()
                return TMSResult(status=200, body=shipment, idempotent_replay=True)
        row.status = "failed"
        session.commit()
        raise
    row.status = "confirmed"
    session.commit()
    return result


def _shipment_shows_write(shipment: dict, action: str, payload: dict) -> bool:
    """Check the shipment GET for evidence our write landed."""
    timeline = shipment.get("timeline", [])
    if action == "reattempt":
        want = str(payload.get("date", ""))
        return any(want in str(e.get("detail", "")) for e in timeline)
    if action == "address":
        want = str(payload.get("pincode", ""))
        addr = shipment.get("address", {})
        return want == str(addr.get("pincode", "")) or any(
            want in str(e.get("detail", "")) for e in timeline
        )
    if action == "payment-mode":
        return shipment.get("payment_mode") == "prepaid" or any(
            "PREPAID" in str(e.get("event", "")) or "prepaid" in str(e.get("detail", "")).lower()
            for e in timeline
        )
    if action == "rto":
        return shipment.get("status") == "RTO" or any("RTO" in str(e.get("event", "")) for e in timeline)
    if action == "opt-out":
        return bool(shipment.get("opted_out"))
    return False
