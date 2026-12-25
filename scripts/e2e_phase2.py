"""Phase 2 live check: real sandbox opener + reattempt write verified by shipment GET.

Usage: $env:TMS_API_KEY='<key from POST /v1/sandbox/tenants>'; py scripts/e2e_phase2.py
Never commits keys; prints only AWB + event names, no PII.
"""

from __future__ import annotations

import os
from datetime import date

from sqlalchemy import create_engine

from core import orchestrator as O
from core.clock import FrozenClock
from core.config import get_settings
from core.db import Conversation, init_db, make_session_factory
from core.llm import LLMClient
from core.tenants import TenantRegistry

KEY = os.environ.get("TMS_API_KEY", "")
assert KEY, "set TMS_API_KEY first"


def main() -> None:
    settings = get_settings()
    engine = create_engine("sqlite://")
    init_db(engine)
    session = make_session_factory(engine)()
    registry = TenantRegistry(settings)
    tenant_id, client = registry.client_for(KEY)
    # Fresh NDR so the write path is exercised for real.
    import urllib.request, json
    req = urllib.request.Request(
        settings.tms_base_url + "/v1/sandbox/ndr",
        data=json.dumps({"reason_code": "CUSTOMER_NOT_REACHABLE",
                         "language": "hinglish", "customer_name": "E2E Probe"}).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}, method="POST")
    created = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
    awb = created["awb"]
    ndr = client.get_ndr_by_awb(awb)
    print("NDR", ndr["ndr_id"], ndr["reason_code"], "lang:", ndr["customer"].get("preferred_language"))
    llm = LLMClient("", "", "")  # no-LLM path must work
    ctx = O.Ctx(session=session, settings=settings, clock=FrozenClock(date(2026, 12, 24)),
                llm=llm, tms_factory=lambda k: registry.client_for(k or KEY)[1])
    conv = Conversation(token="e2e", tenant_id=tenant_id, awb=awb, ndr_id=ndr["ndr_id"],
                        reason_code=ndr["reason_code"], brand=ndr.get("brand", ""), state="NEW")
    session.add(conv)
    session.commit()
    print("OPENER:", O.open_conversation(ctx, conv, ndr)[0][:100])
    print("ASK:", O.handle_message(ctx, conv, "parso subah theek hai", tms_key=KEY, tenant_id=tenant_id)[0][:100])
    print("BOOK:", O.handle_message(ctx, conv, "Haan sahi hai", tms_key=KEY, tenant_id=tenant_id)[0][:100])
    print("STATE:", conv.state)
    ship = client.get_shipment(awb)
    print("SHIPMENT next_attempt:", ship.get("next_attempt"), "status:", ship.get("status"))
    assert conv.state == "RESOLVED" and ship.get("next_attempt"), "live write not verified"
    print("LIVE E2E OK")


if __name__ == "__main__":
    main()
