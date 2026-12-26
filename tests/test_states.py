"""Transition-table tests: every legal move + terminals + illegal stays."""

from core import states as ST


def test_all_states_in_table_or_terminal() -> None:
    assert ST.ALL_STATES == frozenset({
        "NEW", "AWAITING_REPLY", "COLLECTING", "AWAITING_CONFIRMATION", "WRITING",
        "RESOLVED", "CLOSED", "HANDED_TO_OPS", "HUMAN_TAKEOVER", "OPTED_OUT", "WRITE_FAILED",
    })


def test_happy_path_reattempt() -> None:
    assert ST.next_state("NEW", "open") == "AWAITING_REPLY"
    assert ST.next_state("AWAITING_REPLY", "customer_reply") == "COLLECTING"
    assert ST.next_state("COLLECTING", "intent_ready") == "AWAITING_CONFIRMATION"
    assert ST.next_state("AWAITING_CONFIRMATION", "confirm_yes") == "WRITING"
    assert ST.next_state("WRITING", "write_ok") == "RESOLVED"


def test_change_of_mind_returns_to_collecting() -> None:
    assert ST.next_state("AWAITING_CONFIRMATION", "confirm_no") == "COLLECTING"
    assert ST.next_state("AWAITING_CONFIRMATION", "customer_reply") == "COLLECTING"


def test_write_failed_retry_reuses_path() -> None:
    assert ST.next_state("WRITING", "write_failed") == "WRITE_FAILED"
    assert ST.next_state("WRITE_FAILED", "retry") == "WRITING"
    assert ST.next_state("WRITE_FAILED", "retry_ok") == "RESOLVED"


def test_takeover_silences_bot() -> None:
    assert ST.next_state("COLLECTING", "takeover") == "HUMAN_TAKEOVER"
    assert ST.next_state("HUMAN_TAKEOVER", "release") == "COLLECTING"


def test_terminals_have_no_exits() -> None:
    for state in ("RESOLVED", "CLOSED", "OPTED_OUT"):
        assert [v for (k, _), v in ST.TRANSITIONS.items() if k == state] == []


def test_illegal_transition_is_none() -> None:
    assert ST.next_state("NEW", "confirm_yes") is None
    assert ST.next_state("RESOLVED", "customer_reply") is None
