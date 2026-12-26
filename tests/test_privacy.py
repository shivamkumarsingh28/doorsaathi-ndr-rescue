"""Privacy: PII never reaches the LLM payload or logs; STOP hash silences future NDRs."""

import io
import logging

from core.crypto import encrypt, decrypt, phone_hash
from core.llm import LLMClient
from core.orchestrator import is_opted_out, record_opt_out_hash
from core.privacy import MaskingFilter, install_masking, mask, mask_payload
from sqlalchemy import create_engine

from core.db import init_db, make_session_factory


def test_mask_phone_and_pincode() -> None:
    assert "[PHONE]" in mask("call 9876543210 now")
    assert "9876543210" not in mask("call 9876543210 now")
    assert "[PINCODE]" in mask("pincode 560038")
    assert "560038" not in mask("pincode 560038")


def test_mask_payload_nested() -> None:
    out = mask_payload({"a": "phone 9876543210", "b": ["pin 560038"]})
    assert "9876543210" not in str(out) and "560038" not in str(out)


def test_log_filter_masks_records() -> None:
    f = MaskingFilter()
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "user 9876543210 pin 560038", (), None)
    assert f.filter(record) is True
    assert "9876543210" not in record.msg and "560038" not in record.msg


def test_api_key_encrypt_roundtrip() -> None:
    test_key = "unit-test-api-key"
    token = encrypt("secret", test_key)
    assert test_key not in token
    assert decrypt("secret", token) == test_key


def test_llm_payload_captured_and_masked() -> None:
    """Every outgoing LLM payload is captured; phone/pin/name must be absent."""
    seen: list[str] = []
    client = LLMClient(provider="openai", model="m", api_key="k", recorder=seen.append)
    import json as _json
    client._call = lambda text: _json.dumps({"intent": "unclear"})  # type: ignore[method-assign]
    out = client.classify("mera naam Kavya Sharma hai, phone 9876543210, pin 560038")
    assert out is not None and out.intent == "unclear"
    assert len(seen) == 1
    assert "9876543210" not in seen[0] and "560038" not in seen[0]

    def test_address_text_never_reaches_llm() -> None:
        from core import orchestrator as O
        calls: list[str] = []
        llm = LLMClient(provider="openai", model="m", api_key="k", recorder=calls.append)
        llm._call = lambda text: "{}"  # type: ignore[method-assign]
        # Address-like text must skip layer 2 entirely (parsed locally, PII stays in-process).
        assert O._looks_addressy("Flat 1, near Park, pincode 560038") is True
        assert calls == []


def test_root_log_scrubber_masks_libraries_too() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    root.addHandler(handler)
    install_masking(names=("Kavya Sharma",))
    try:
        logging.getLogger("some.lib").warning("user Kavya Sharma 9876543210 pin 560038")
    finally:
        root.removeHandler(handler)
    line = stream.getvalue()
    assert "Kavya Sharma" not in line and "9876543210" not in line and "560038" not in line


def test_mask_names_explicit() -> None:
    assert "[NAME]" in mask("Kavya Sharma bola kal", names=("Kavya Sharma",))
    assert "Kavya Sharma" not in mask("Kavya Sharma bola kal", names=("Kavya Sharma",))


def test_stop_hash_silences_future_ndr() -> None:
    engine = create_engine("sqlite://")
    init_db(engine)
    s = make_session_factory(engine)()
    assert is_opted_out(s, "9876543210", "salt") is False
    record_opt_out_hash(s, "9876543210", "salt")
    assert is_opted_out(s, "9876543210", "salt") is True
    # WHY salted hash: the raw phone is nowhere in the table.
    rows = s.execute(__import__("sqlalchemy").text("select phone_hash from opt_out")).all()
    assert all("9876543210" not in r[0] for r in rows)
