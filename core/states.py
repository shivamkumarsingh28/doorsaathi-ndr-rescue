"""Conversation state machine. WHY: every transition is reviewed in ONE table,
so a wrong reschedule path is visible in an interview and testable."""

from __future__ import annotations

NEW = "NEW"
AWAITING_REPLY = "AWAITING_REPLY"
COLLECTING = "COLLECTING"
AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
WRITING = "WRITING"
RESOLVED = "RESOLVED"
CLOSED = "CLOSED"
HANDED_TO_OPS = "HANDED_TO_OPS"
HUMAN_TAKEOVER = "HUMAN_TAKEOVER"
OPTED_OUT = "OPTED_OUT"
WRITE_FAILED = "WRITE_FAILED"

ALL_STATES = frozenset({
    NEW, AWAITING_REPLY, COLLECTING, AWAITING_CONFIRMATION, WRITING,
    RESOLVED, CLOSED, HANDED_TO_OPS, HUMAN_TAKEOVER, OPTED_OUT, WRITE_FAILED,
})

# (from_state, event) -> to_state. No entry = illegal (stay + hand to ops only via events below).
TRANSITIONS: dict[tuple[str, str], str] = {
    (NEW, "open"): AWAITING_REPLY,
    (AWAITING_REPLY, "customer_reply"): COLLECTING,
    (AWAITING_REPLY, "reminder_sent"): AWAITING_REPLY,
    (AWAITING_REPLY, "no_reply_timeout"): HANDED_TO_OPS,
    (AWAITING_REPLY, "takeover"): HUMAN_TAKEOVER,
    (AWAITING_REPLY, "stop"): OPTED_OUT,
    (AWAITING_REPLY, "abuse"): CLOSED,
    (COLLECTING, "customer_reply"): COLLECTING,
    (COLLECTING, "intent_ready"): AWAITING_CONFIRMATION,
    (COLLECTING, "unclear_twice"): HANDED_TO_OPS,
    (COLLECTING, "stop"): OPTED_OUT,
    (COLLECTING, "abuse"): CLOSED,
    (COLLECTING, "takeover"): HUMAN_TAKEOVER,
    (COLLECTING, "no_reply_timeout"): HANDED_TO_OPS,
    (AWAITING_CONFIRMATION, "confirm_yes"): WRITING,
    (AWAITING_CONFIRMATION, "confirm_no"): COLLECTING,
    (AWAITING_CONFIRMATION, "customer_reply"): COLLECTING,
    (AWAITING_CONFIRMATION, "stop"): OPTED_OUT,
    (AWAITING_CONFIRMATION, "takeover"): HUMAN_TAKEOVER,
    (WRITING, "write_ok"): RESOLVED,
    (WRITING, "write_failed"): WRITE_FAILED,
    (WRITING, "takeover"): HUMAN_TAKEOVER,
    (WRITE_FAILED, "retry_ok"): RESOLVED,
    (WRITE_FAILED, "retry_failed"): WRITE_FAILED,
    (WRITE_FAILED, "retry"): WRITING,
    (WRITE_FAILED, "takeover"): HUMAN_TAKEOVER,
    (HUMAN_TAKEOVER, "release"): COLLECTING,
    (HUMAN_TAKEOVER, "resolve"): RESOLVED,
    (HANDED_TO_OPS, "takeover"): HUMAN_TAKEOVER,
    # Terminal states: none. RESOLVED/CLOSED/OPTED_OUT never transition.
}


def next_state(current: str, event: str) -> str | None:
    """Return the next state, or None when the transition is illegal."""
    return TRANSITIONS.get((current, event))
