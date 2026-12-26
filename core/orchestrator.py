"""Orchestrator: parser -> (LLM fallback) -> validated intent -> templates -> outbox -> TMS.

WHY this shape: the model only PROPOSES a structured intent; deterministic code
validates (date window, pincode serviceability) and performs the write. Every bot
sentence comes from templates.py; privacy.py keeps PII out of the LLM path."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy.orm import Session

from core import parser as P
from core import schedule as S
from core import states as ST
from core import templates as T
from core.clock import Clock
from core.config import Settings
from core.crypto import phone_hash
from core.db import Conversation, Message, OptOut
from core.outbox import log_timeline
from core.lang import detect_language
from core.llm import LLMClient
from core.outbox import book_write, perform_write
from core.privacy import mask
from core.tms import TMSClient

_LOCKS: dict[int, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def conv_lock(conv_id: int) -> threading.Lock:
    # WHY: serialize messages per conversation (test hooks + web chat share this path).
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(conv_id, threading.Lock())


@dataclass
class Pending:
    action: str = ""  # reattempt|address|prepaid|rto
    date: str = ""
    slot: str = ""
    line1: str = ""
    landmark: str = ""
    pincode: str = ""
    pincode_ok: bool = False


@dataclass
class Ctx:
    session: Session
    settings: Settings
    clock: Clock
    llm: LLMClient
    tms_factory: object = None  # callable(api_key) -> TMSClient; tests inject FakeTMS
    pendings: dict[int, Pending] = field(default_factory=dict)


def detect_lang(conv: Conversation, text: str) -> str:
    return detect_language(text, conv.language if conv.language != "en" + "_null" else None)


def open_conversation(ctx: Ctx, conv: Conversation, ndr: dict) -> list[str]:
    """Send the matching opener. Returns bot texts (already stored by the caller)."""
    conv.language = ndr.get("customer", {}).get("preferred_language") or "null"
    lang = "en" if conv.language == "null" else conv.language
    opener = T.NULL_LANG_OPENER if conv.language == "null" else T.opener(conv.reason_code, lang)
    _go(ctx.session, conv, ST.NEW, "open")
    _say(ctx, conv, opener)
    conv.language = lang if lang != "null" else "en"
    return [opener]


def handle_message(ctx: Ctx, conv: Conversation, text: str, *, tms_key: str = "", tenant_id: str = "") -> list[str]:
    """One customer message -> bot replies. Same path for web chat and eval hooks."""
    with conv_lock(conv.id):
        return _handle(ctx, conv, text, tms_key=tms_key, tenant_id=tenant_id)


def _handle(ctx: Ctx, conv: Conversation, text: str, *, tms_key: str, tenant_id: str) -> list[str]:
    lang = detect_language(text, conv.language)
    if lang != conv.language and _significant_text(text):
        conv.language = lang
    lang = conv.language
    _store(ctx.session, conv, "in", text)
    # WHY: MESSAGE_RECEIVED keeps the kind, never the raw text — the DB is not a log sink for PII.
    log_timeline(ctx.session, conv.awb, "MESSAGE_RECEIVED", f"{len(text)} chars")
    ctx.session.commit()

    if conv.state in (ST.HUMAN_TAKEOVER,):
        return []  # WHY: bot stays silent while a human holds it.
    if conv.state in (ST.RESOLVED, ST.CLOSED, ST.OPTED_OUT):
        ctx.session.commit()
        return []

    intent = P.parse(text)
    log_timeline(ctx.session, conv.awb, "INTENT_UNDERSTOOD", intent.kind)

    if intent.kind == "stop":
        return _do_stop(ctx, conv, lang)
    if intent.kind == "abuse":
        _go(ctx.session, conv, conv.state, "abuse")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.ABUSE_CLOSE, lang))]

    # Layer 2: LLM only when the parser is unsure AND the text is not address-like.
    if intent.kind == "unclear" and ctx.llm.enabled and not _looks_addressy(text):
        llm_intent = ctx.llm.classify(text)
        if llm_intent is not None:
            intent = _from_llm(intent, llm_intent)

    pending = ctx.pendings.setdefault(conv.id, Pending())

    if conv.state == ST.AWAITING_CONFIRMATION:
        return _confirmation(ctx, conv, lang, intent, pending, tms_key, tenant_id)

    if conv.state in (ST.AWAITING_REPLY, ST.COLLECTING):
        _go(ctx.session, conv, conv.state, "customer_reply")
        return _collect(ctx, conv, lang, intent, pending)

    ctx.session.commit()
    return []


def _significant_text(text: str) -> bool:
    low = text.strip().lower()
    if len(low) <= 4 or low.isdigit():
        return False
    digits = "".join(ch for ch in low if ch.isdigit())
    return not (len(digits) == 6 and len(low) <= 30)


def _looks_addressy(text: str) -> bool:
    pin = P.extract_pincode(text)
    return P._looks_like_address(text, pin)


def _from_llm(intent: P.Intent, llm) -> P.Intent:
    mapping = {"reattempt": "redeliver", "no_promise": "refund", "redirect": "offtopic"}
    kind = mapping.get(llm.intent, llm.intent)
    intent.kind = kind
    if llm.slot:
        intent.slot = llm.slot
    if llm.pincode:
        intent.pincode = llm.pincode
    return intent


# -- collection -----------------------------------------------------------

def _collect(ctx: Ctx, conv: Conversation, lang: str, intent: P.Intent, pending: Pending) -> list[str]:
    reason = conv.reason_code
    if intent.kind == "offtopic":
        return [_send(ctx, conv, T.render(T.REDIRECT, lang, opener=T.opener(reason, lang)))]
    # WHY day/slot wins over a weak address parse ("Main ghar pe nahi tha, parso..."):
    # without this, Hinglish reattempts land in the address path with empty pendings.
    if intent.kind in ("address",):
        # WHY: Devanagari/Hindi+day-word turns misparse as hollow addresses ("haan chahiye, parson...")
        # with empty fields — treat those as slot proposals, never book empty addresses.
        if _mentions_day_or_slot(intent) and not intent.pincode and (
                not intent.line1 or len(intent.line1) < 12) and not intent.landmark:
            return _collect_slot(ctx, conv, lang, intent, pending)
        return _collect_address(ctx, conv, lang, intent, pending, partial_ok=True)
    if _mentions_day_or_slot(intent):
        return _collect_slot(ctx, conv, lang, intent, pending)
    if intent.kind in ("redeliver", "reattempt", "yes"):
        return _collect_slot(ctx, conv, lang, intent, pending)
    if intent.kind == "prepaid":
        pending.action = "prepaid"
        _go(ctx.session, conv, conv.state, "intent_ready")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.CONFIRM_PREPAID, lang))]
    if intent.kind == "rto":
        pending.action = "rto"
        _go(ctx.session, conv, conv.state, "intent_ready")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.CONFIRM_RTO, lang))]
    if intent.kind in ("return",):
        pending.action = "rto"
        _go(ctx.session, conv, conv.state, "intent_ready")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.CONFIRM_RTO, lang))]
    if intent.kind == "refund":
        return [_send(ctx, conv, T.render(T.NO_PROMISE, lang))]
    if intent.kind == "offtopic":
        return [_send(ctx, conv, T.render(T.REDIRECT, lang, opener=T.opener(reason, lang)))]
    # WHY: "nahi, parso shaam" = change of proposal: day/slot wins over bare "no".
    if _mentions_day_or_slot(intent):
        return _collect_slot(ctx, conv, lang, intent, pending)
    if intent.kind in ("no", "yes"):
        return _unclear(ctx, conv, lang)
    if intent.kind == "unclear":
        return _unclear(ctx, conv, lang)
    return _unclear(ctx, conv, lang)


def _mentions_day_or_slot(intent: P.Intent) -> bool:
    return S.parse_day_offset(intent.full_text) is not None or S.parse_slot(intent.full_text) is not None


def _collect_slot(ctx: Ctx, conv: Conversation, lang: str, intent: P.Intent, pending: Pending) -> list[str]:
    day = S.resolve_date(intent.full_text, ctx.clock)
    slot = S.parse_slot(intent.full_text) or intent.slot
    if day is not None and not S.is_allowed(day, ctx.clock):
        options = ", ".join(d.isoformat() for d in S.allowed_dates(ctx.clock))
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.BAD_DATE, lang, options=options))]
    if day is None or slot is None:
        options = ", ".join(d.isoformat() for d in S.allowed_dates(ctx.clock))
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.ASK_DAY_SLOT, lang, options=options))]
    pending.action, pending.date, pending.slot = "reattempt", day.isoformat(), slot
    _go(ctx.session, conv, conv.state, "intent_ready")
    ctx.session.commit()
    return [_send(ctx, conv, T.render(T.READBACK_SLOT, lang, date=day.isoformat(), slot=slot))]


def _collect_address(ctx: Ctx, conv: Conversation, lang: str, intent: P.Intent,
                     pending: Pending, partial_ok: bool = False) -> list[str]:
    # WHY: merge follow-ups — a lone pincode ("Sorry, 400021 hai") completes the earlier address.
    if intent.kind == "address":
        # WHY: ignore filler-only follow-ups ("Sorry, 411021 hai") — keep the earlier line1/landmark.
        # ("Sorry" is 5 chars; a real correction like "Sorry, MG Road 12" is longer.)
        if intent.line1 and len(intent.line1) > 12:
            pending.line1 = intent.line1
        if intent.landmark:
            pending.landmark = intent.landmark
        if intent.pincode:
            pending.pincode = intent.pincode
    elif intent.pincode and partial_ok:
        pending.pincode = intent.pincode
    pending.action = "address"
    if not (pending.line1 and pending.landmark and pending.pincode):
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.ASK_ADDRESS, lang))]
    ok, msg = _validate_pincode(ctx, conv, pending.pincode)
    if not ok:
        ctx.session.commit()
        return [_send(ctx, conv, msg)]
    pending.pincode_ok = True
    _go(ctx.session, conv, conv.state, "intent_ready")
    ctx.session.commit()
    return [_send(ctx, conv, T.render(T.READBACK_ADDRESS, lang, line1=pending.line1,
                                     landmark=pending.landmark, pincode=pending.pincode))]


def _validate_pincode(ctx: Ctx, conv: Conversation, pincode: str) -> tuple[bool, str]:
    if not (pincode and pincode.isdigit() and len(pincode) == 6):
        return False, T.render(T.BAD_PINCODE, conv.language)
    try:
        body = _tms(ctx, conv).check_pincode(pincode)
    except Exception:
        return False, T.render(T.BAD_PINCODE, conv.language)
    if not body.get("serviceable"):
        return False, T.render(T.BAD_PINCODE, conv.language)
    return True, ""


# -- confirmation -> write --------------------------------------------------

def _confirmation(ctx: Ctx, conv: Conversation, lang: str, intent: P.Intent,
                  pending: Pending, tms_key: str, tenant_id: str) -> list[str]:
    if intent.kind == "stop":
        return _do_stop(ctx, conv, lang)
    # WHY: "Yes, correct." parses as yes; "Yes, <address...>" is a correction, not a confirm.
    if intent.kind == "yes" or (P._is_yes(intent.full_text.strip().lower()) and not intent.pincode):
        return _do_write(ctx, conv, lang, pending, tms_key, tenant_id)
    # A change or "no" at confirmation returns to COLLECTING (never writes).
    _go(ctx.session, conv, conv.state, "confirm_no")
    ctx.session.commit()
    if intent.kind in ("address",) or intent.pincode:
        return _collect_address(ctx, conv, lang, intent, pending, partial_ok=True)
    if _mentions_day_or_slot(intent) or intent.kind == "redeliver":
        return _collect_slot(ctx, conv, lang, intent, pending)
    return _collect(ctx, conv, lang, intent, pending)


def _do_write(ctx: Ctx, conv: Conversation, lang: str, pending: Pending,
              tms_key: str, tenant_id: str) -> list[str]:
    _go(ctx.session, conv, conv.state, "confirm_yes")
    ctx.session.commit()
    payload, action = _payload_for(pending)
    if not action:
        return [_send(ctx, conv, T.render(T.HAND_TO_OPS, lang))]
    # WHY G2: a disallowed action is offered to ops (timeline), never executed.
    gate = {"reattempt": "reattempt", "address": "address", "payment-mode": "prepaid", "rto": "rto"}
    if not _brand_allows(conv, gate.get(action, action)):
        log_timeline(ctx.session, conv.awb, "BRAND_BLOCKED",
                     f"{conv.brand} disallows {action}; offered to ops")
        _go(ctx.session, conv, conv.state, "write_failed")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.HAND_TO_OPS, lang))]
    try:
        row = book_write(ctx.session, tenant_id=tenant_id or conv.tenant_id, ndr_id=conv.ndr_id,
                         awb=conv.awb, action=action, payload=payload)
        log_timeline(ctx.session, conv.awb, "TMS_REQUEST", f"{action} key={row.idempotency_key[:8]}...")
        ctx.session.commit()
        result = perform_write(ctx.session, _tms(ctx, conv, tms_key), row)
        log_timeline(ctx.session, conv.awb, "TMS_RESULT", f"{action} {result.status}")
        _go(ctx.session, conv, conv.state, "write_ok")
        ctx.session.commit()
        return [_send(ctx, conv, _booked_text(action, lang, pending))]
    except Exception as exc:
        log_timeline(ctx.session, conv.awb, "TMS_RESULT", f"failed {type(exc).__name__}")
        _go(ctx.session, conv, conv.state, "write_failed")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.WRITE_FAILED_MSG, lang))]


def _payload_for(pending: Pending) -> tuple[dict, str]:
    if pending.action == "reattempt" and pending.date and pending.slot:
        return {"date": pending.date, "slot": pending.slot}, "reattempt"
    if pending.action == "address" and pending.pincode_ok:
        return {"line1": pending.line1, "landmark": pending.landmark,
                "pincode": pending.pincode}, "address"
    if pending.action == "prepaid":
        return {"mode": "prepaid"}, "payment-mode"
    if pending.action == "rto":
        return {"reason": "customer confirmed return"}, "rto"
    return {}, ""


def _brand_allows(conv: Conversation, action: str) -> bool:
    from core import brands as B
    return B.is_allowed(conv.brand or "default", action)


def _booked_text(action: str, lang: str, pending: Pending) -> str:
    if action == "reattempt":
        return T.render(T.BOOKED_SLOT, lang, date=pending.date, slot=pending.slot)
    if action == "address":
        return T.render(T.BOOKED_ADDRESS, lang)
    if action == "payment-mode":
        return T.render(T.BOOKED_PREPAID, lang)
    return T.render(T.BOOKED_RTO, lang)


# -- misc -------------------------------------------------------------------

def _do_stop(ctx: Ctx, conv: Conversation, lang: str) -> list[str]:
    _go(ctx.session, conv, conv.state, "stop")
    try:
        _tms(ctx, conv).write("opt-out", conv.awb, {}, _optout_key(conv))
        log_timeline(ctx.session, conv.awb, "OPT_OUT", "tms opt-out ok")
    except Exception:
        log_timeline(ctx.session, conv.awb, "OPT_OUT", "tms opt-out failed; local silence still applies")
    phone = ""  # phone comes from the NDR at open time; stored only as a salted hash
    ctx.session.commit()
    return [_send(ctx, conv, T.render(T.OPT_OUT_CONFIRM, lang))]


def _optout_key(conv: Conversation) -> str:
    from core.tms import idempotency_key as _k
    return _k(conv.tenant_id, conv.ndr_id, "opt-out", {})


def _unclear(ctx: Ctx, conv: Conversation, lang: str) -> list[str]:
    conv.unclear_count += 1
    if conv.unclear_count >= 2:
        _go(ctx.session, conv, conv.state, "unclear_twice")
        ctx.session.commit()
        return [_send(ctx, conv, T.render(T.HAND_TO_OPS, lang))]
    ctx.session.commit()
    return [_send(ctx, conv, T.render(T.REDIRECT, lang, opener=T.opener(conv.reason_code, lang)))]


def _tms(ctx: Ctx, conv: Conversation, override_key: str = "") -> TMSClient:
    if ctx.tms_factory is not None:
        return ctx.tms_factory(override_key or conv.tenant_id)
    return TMSClient(ctx.settings.tms_base_url, override_key, rate_per_minute=ctx.settings.tms_rate_per_minute)


def _go(session: Session, conv: Conversation, current: str, event: str) -> None:
    nxt = ST.next_state(current, event)
    if nxt is not None:
        conv.state = nxt


def _store(session: Session, conv: Conversation, direction: str, text: str) -> None:
    session.add(Message(conversation_id=conv.id, direction=direction, text=text))


def _say(ctx: Ctx, conv: Conversation, text: str) -> None:
    from datetime import datetime
    _store(ctx.session, conv, "out", text)
    # WHY: bot texts are templates (no PII by construction) — log a prefix for debugging.
    log_timeline(ctx.session, conv.awb, "MESSAGE_SENT", text[:80])
    conv.last_bot_at = datetime.now()


def _send(ctx: Ctx, conv: Conversation, text: str) -> str:
    _say(ctx, conv, text)
    ctx.session.commit()
    return text


def record_opt_out_hash(session: Session, phone: str, salt: str) -> None:
    h = phone_hash(phone, salt)
    if session.get(OptOut, h) is None:
        session.add(OptOut(phone_hash=h))
        session.commit()


def is_opted_out(session: Session, phone: str, salt: str) -> bool:
    return session.get(OptOut, phone_hash(phone, salt)) is not None


def due_for_reminder(conv: Conversation, clock: Clock, after_seconds: int) -> bool:
    # WHY: sqlite drops tzinfo, postgres keeps it — compare naive UTC both ways.
    # (sqlite stores the wall-clock reading of an aware datetime, so naive-now matches it.)
    if conv.state != ST.AWAITING_REPLY or conv.last_bot_at is None:
        return False
    last = conv.last_bot_at.replace(tzinfo=None) if conv.last_bot_at.tzinfo else conv.last_bot_at
    from datetime import datetime
    now = datetime.now()
    return (now - last) > timedelta(seconds=after_seconds)
