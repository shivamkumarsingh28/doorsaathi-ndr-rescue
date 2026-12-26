"""Background worker: poller + reminder sweeper. WHY: exactly one loop per process,
started from the outer lifespan (never from a Streamlit script, which reruns).

- Poller reads the pilot key's NDR feed from the saved cursor, dedupes by
  (tenant, ndr_id), opens conversations for opted-in phones only, capped by
  AUTO_OUTREACH_LIMIT. Webhook deliveries call ingest_ndr() directly — same path.
- Reminder sweep: exactly one REMINDER_AFTER_SECONDS reminder, then HANDED_TO_OPS.
  Restart-safe: state lives in the DB (last_bot_at + reminded flag via timeline)."""

from __future__ import annotations

import threading
import time

from core import orchestrator as O
from core import states as ST
from core import templates as T
from core.crypto import new_conversation_token
from core.db import Conversation, PollCursor, Tenant, Timeline
from core.outbox import log_timeline
from core.orchestrator import is_opted_out
from core.tenants import TenantRegistry


def _get(store, model, key):
    return store.get_session().get(model, key)


def ingest_ndr(store, registry: TenantRegistry, tenant_id: str, ndr: dict, *, cap: int) -> str | None:
    """Insert one NDR -> conversation, or None when skipped (duplicate/opt-out/cap)."""
    session = store.get_session()
    try:
        existing = session.query(Conversation).filter_by(tenant_id=tenant_id, ndr_id=ndr.get("ndr_id")).one_or_none()
        if existing is not None:
            return None  # WHY: dedupe by tenant+ndr_id (webhook + poll deliver twice).
        phone = (ndr.get("customer") or {}).get("phone", "")
        if phone and is_opted_out(session, phone, store_opt_out_salt(store)):
            return None  # WHY: STOP silences future NDRs for the same phone.
        open_count = session.query(Conversation).filter_by(tenant_id=tenant_id).count()
        if open_count >= cap:
            return None  # WHY: demo cap so outreach never burns the rate budget.
        token = new_conversation_token()
        conv = Conversation(token=token, tenant_id=tenant_id, awb=ndr.get("awb", ""),
                            ndr_id=ndr.get("ndr_id", ""), reason_code=ndr.get("reason_code", ""),
                            brand=ndr.get("brand", ""), state="NEW")
        session.add(conv)
        session.commit()
        ctx, _ = store.make_ctx(session)
        log_timeline(session, conv.awb, "NDR_RECEIVED", conv.reason_code)
        session.commit()
        O.open_conversation(ctx, conv, ndr)
        session.commit()
        return token
    finally:
        session.close()


def store_opt_out_salt(store) -> str:
    # WHY: tests inject a fake store without env; prefer its salt when present.
    if hasattr(store, "opt_out_salt"):
        return store.opt_out_salt  # type: ignore[no-any-return]
    if hasattr(store, "_settings_salt"):
        return store._settings_salt  # type: ignore[no-any-return]
    from core.config import get_settings
    return get_settings().opt_out_salt


def poll_once(store, registry: TenantRegistry, tenant_id: str, api_key: str, *, cap: int) -> dict:
    """One poller pass from the saved cursor. Returns counts for the timeline/console."""
    session = store.get_session()
    try:
        cursor = session.get(PollCursor, tenant_id)
        start = cursor.last_page if cursor else 1
    finally:
        session.close()
    _, client = registry.client_for(api_key)
    counts = {"pages": 0, "opened": 0, "skipped": 0}
    for page in client.iter_open_ndr(start_page=start):
        counts["pages"] += 1
        for ndr in page.get("data", []):
            token = ingest_ndr(store, registry, tenant_id, ndr, cap=cap)
            if token:
                counts["opened"] += 1
            else:
                counts["skipped"] += 1
        session = store.get_session()
        try:
            cursor = session.get(PollCursor, tenant_id)
            if cursor is None:
                session.add(PollCursor(tenant_id=tenant_id, last_page=page.get("page", start)))
            else:
                cursor.last_page = page.get("page", start) + 1
            session.commit()
        finally:
            session.close()
        if page.get("next_page") is None:
            break
    return counts


def sweep_reminders(store, after_seconds: int) -> dict:
    """Send due reminders once; escalate overdue-with-reminder to ops. Restart-safe."""
    from datetime import datetime
    session = store.get_session()
    try:
        convs = session.query(Conversation).filter_by(state=ST.AWAITING_REPLY).all()
        counts = {"reminded": 0, "escalated": 0}
        # WHY: sqlite drops tzinfo (wall-clock kept), postgres keeps it — naive-now matches both.
        now = datetime.now()
        for conv in convs:
            if conv.last_bot_at is None:
                continue
            last = conv.last_bot_at.replace(tzinfo=None) if conv.last_bot_at.tzinfo else conv.last_bot_at
            if (now - last).total_seconds() < after_seconds:
                continue
            already = session.query(Timeline).filter_by(
                awb=conv.awb, event="REMINDER_SENT").first()
            if already is None:
                _send_reminder(session, conv)
                counts["reminded"] += 1
            else:
                # WHY: escalate only when the reminder itself is old too (customer had
                # a full window AFTER the reminder and still said nothing).
                first = session.query(Timeline).filter_by(
                    awb=conv.awb, event="REMINDER_SENT").order_by(Timeline.id).first()
                sent_at = first.created_at.replace(tzinfo=None) if first.created_at.tzinfo else first.created_at
                if (now - sent_at).total_seconds() < after_seconds:
                    continue
                conv.state = ST.HANDED_TO_OPS
                log_timeline(session, conv.awb, "HAND_TO_OPS", "no reply after reminder")
                session.commit()
                counts["escalated"] += 1
        return counts
    finally:
        session.close()


def _send_reminder(session, conv: Conversation) -> None:
    from core.orchestrator import _say
    session.add(Timeline(awb=conv.awb, event="REMINDER_SENT", detail="one reminder"))
    session.commit()
    # WHY: same state machine + templates as the orchestrator, but no extra
    # session/ctx juggling here — the sweep owns this session already.
    nxt = ST.next_state(conv.state, "reminder_sent")
    if nxt is not None:
        conv.state = nxt
    _say_ctx(session, conv, T.render(T.REMINDER, conv.language))
    conv.state = ST.AWAITING_REPLY  # WHY: reminder keeps the state; the sweep escalates next pass.
    session.commit()


def _say_ctx(session, conv: Conversation, text: str) -> None:
    from datetime import datetime
    from core.db import Message
    session.add(Message(conversation_id=conv.id, direction="out", text=text))
    # WHY: bot texts are templates (no PII by construction) — log a prefix for debugging.
    session.add(Timeline(awb=conv.awb, event="MESSAGE_SENT", detail=text[:80]))
    conv.last_bot_at = datetime.now()
    session.add(conv)


def _ctx_for(session):
    from core import store as store_mod
    return store_mod.make_ctx(session)


def _go_state(ctx, conv) -> None:
    nxt = ST.next_state(conv.state, "reminder_sent")
    if nxt is not None:
        conv.state = nxt


class Worker(threading.Thread):
    """Daemon loop: poll every 60s, sweep reminders every 60s. One per process."""

    daemon = True

    def __init__(self, store, registry: TenantRegistry, tenant_id: str, api_key: str,
                 poll_seconds: int = 60, reminder_seconds: int = 60, cap: int = 50) -> None:
        super().__init__(name="doorsaathi-worker")
        self.store = store
        self.registry = registry
        self.tenant_id = tenant_id
        self.api_key = api_key
        self.poll_seconds = poll_seconds
        self.reminder_seconds = reminder_seconds
        self.cap = cap
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:  # pragma: no cover - timing loop; logic tested via poll_once/sweep
        from core.config import get_settings
        after = get_settings().reminder_after_seconds
        while not self._stop.wait(self.poll_seconds):
            try:
                if self.api_key:
                    poll_once(self.store, self.registry, self.tenant_id, self.api_key, cap=self.cap)
            except Exception:
                pass
            try:
                sweep_reminders(self.store, after)
            except Exception:
                pass
            time.sleep(0)
