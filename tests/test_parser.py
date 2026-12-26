"""Parser + schedule + language tests (deterministic layer 1)."""

from datetime import date

from core import parser as P
from core import schedule as S
from core.clock import FrozenClock
from core.lang import detect_language, normalize_digits

MON = FrozenClock(date(2026, 12, 21))  # a Monday


def test_stop_and_abuse_first() -> None:
    assert P.parse("STOP please").kind == "stop"
    assert P.parse("you people are useless idiots").kind == "abuse"


def test_refund_never_writes() -> None:
    assert P.parse("refund chahiye mujhe").kind == "refund"


def test_offtopic_steers_back() -> None:
    assert P.parse("Aaj match kaun jeeta?").kind == "offtopic"


def test_rto_needs_confirm_not_write() -> None:
    assert P.parse("I never ordered this. Cancel it.").kind == "rto"


def test_prepaid_intent() -> None:
    assert P.parse("kya main online bhugtan kar sakta hun?").kind == "prepaid"


def test_kal_parso_offsets() -> None:
    assert S.parse_day_offset("Main ghar pe nahi tha, parso subah theek hai") == 2
    assert S.parse_day_offset("kal bhej do") == 1
    assert S.parse_day_offset("कल भेज दो") == 1
    assert S.parse_day_offset("நாளை வாருங்கள்") == 1
    # WHY long-phrase-first: short "நாளை" sits inside "நாளை மறுநாள்".
    assert S.parse_day_offset("நாளை மறுநாள் சரி") == 2


def test_sunday_excluded_and_window() -> None:
    days = S.allowed_dates(FrozenClock(date(2026, 12, 26)))  # Saturday
    assert days[0] == date(2026, 12, 26)
    assert all(d.weekday() != 6 for d in days)  # no Sunday
    assert S.resolve_date("kal", MON) == date(2026, 12, 22)
    assert S.is_allowed(date(2026, 12, 22), MON) is True
    assert S.is_allowed(date(2026, 12, 27), MON) is False  # Sunday
    assert S.is_allowed(date(2026, 12, 26), MON) is False  # +5 days


def test_indic_digits_pincode() -> None:
    assert normalize_digits("४११०२१") == "411021"
    assert P.extract_pincode("pincode ४११०२१ hai") == "411021"


def test_address_extract_line1_landmark_pincode() -> None:
    intent = P.parse("Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038")
    assert intent.kind == "address"
    assert intent.pincode == "560038"
    assert intent.landmark and "SBI" in intent.landmark


def test_bare_ok_number_pincode_keep_language() -> None:
    assert detect_language("ok", "hinglish") == "hinglish"
    assert detect_language("560038", "ta") == "ta"
    assert detect_language("Haan sahi hai", "hinglish") == "hinglish"


def test_script_follows_customer() -> None:
    assert detect_language("कल भेज दो", "en") == "hi"
    assert detect_language("நாளை வாருங்கள்", "en") == "ta"
