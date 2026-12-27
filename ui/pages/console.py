"""Ops console: login, live list with filters, conversation + timeline, takeover /
release, human reply, safe retry of failed writes. Bot stays silent on takeover."""

import secrets

import streamlit as st

from core import store as store_mod
from core.config import get_settings

st.title("DoorSaathi — Ops Console")

if not st.session_state.get("ops_ok"):
    password = st.text_input("Password", type="password")
    if st.button("Login"):
        configured_password = get_settings().ops_password
        if not configured_password:
            st.error("Ops login is disabled until OPS_PASSWORD is configured.")
        elif password and secrets.compare_digest(password, configured_password):
            st.session_state["ops_ok"] = True
            st.rerun()
        else:
            st.error("Galat password.")
    st.stop()

status = st.selectbox("State", ["all", "AWAITING_REPLY", "COLLECTING", "AWAITING_CONFIRMATION",
                                "RESOLVED", "WRITE_FAILED", "HANDED_TO_OPS", "HUMAN_TAKEOVER", "OPTED_OUT"])
reason = st.selectbox("Reason", ["all", "CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE",
                                 "CUSTOMER_REFUSED", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED"])
language = st.selectbox("Language", ["all", "en", "hinglish", "hi", "ta"])
query = st.text_input("Khoj (AWB / brand)")

with st.expander("Metrics (formula ke saath)"):
    from core import metrics as M
    session_m = store_mod.get_session()
    try:
        data = M.compute(session_m)
    finally:
        session_m.close()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Contacted", data["contacted"])
    c2.metric("Replied", data["replied"])
    c3.metric("Resolved", data["resolved"])
    c4.metric("Rescued %", f"{data['rescued_pct']}%")
    st.caption("Rescued = customer fixed it (confirmed re-attempt / address fix / prepaid), NOT parcel delivered.")
    st.write(f"Median resolve: {data['median_minutes']} min | 30-min reach: {data['within_30_min']} | "
             f"Write failures: {data['write_failures']} | INR/rescued: {data['inr_per_rescued']}")
    for name, formula in M.FORMULAS:
        st.caption(f"{name}: {formula}")

with st.expander("Waiting NDRs (poller ne dekhe, outreach baaki)"):
    session_w = store_mod.get_session()
    try:
        from core.db import Conversation as _C
        from datetime import datetime as _dt
        waiting = session_w.query(_C).filter(_C.state.in_(["NEW", "AWAITING_REPLY"])).order_by(
            _C.id.desc()).limit(20).all()
        for w in waiting:
            age = ""
            if w.created_at:
                mins = int((_dt.now() - w.created_at.replace(tzinfo=None)).total_seconds() // 60)
                age = f"{mins} min old"
            st.write(f"- {w.awb} · {w.reason_code} · {w.state} · {age}")
    finally:
        session_w.close()


@st.fragment(run_every=5)
def conv_list(status: str, reason: str, query: str) -> None:
    session = store_mod.get_session()
    try:
        from core.db import Conversation
        q = session.query(Conversation).order_by(Conversation.id.desc()).limit(100).all()
        if status != "all":
            q = [c for c in q if c.state == status]
        if reason != "all":
            q = [c for c in q if c.reason_code == reason]
        if language != "all":
            q = [c for c in q if c.language == language]
        if query:
            q = [c for c in q if query.lower() in c.awb.lower() or query.lower() in c.brand.lower()]
        for c in q[:50]:
            # WHY: phone numbers are masked in the console (M6) — AWB is the identifier.
            label = f"{c.awb} · {c.reason_code} · {c.state} · {c.language} · {c.brand}"
            if st.button(label, key=f"conv-{c.id}"):
                st.session_state["selected"] = c.id
                st.rerun()
    finally:
        session.close()


conv_list(status, reason, query)

sel = st.session_state.get("selected")
if not sel:
    st.info("Upar list me se ek conversation chuniye.")
    st.stop()

session = store_mod.get_session()
try:
    from core.db import Conversation, Message, Timeline
    conv = session.get(Conversation, sel)
    if conv is None:
        st.warning("Ye conversation ab nahi hai.")
        st.stop()
    st.subheader(f"{conv.awb} · {conv.state}")
    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button("Take over", disabled=conv.state == "HUMAN_TAKEOVER"):
            conv.state = "HUMAN_TAKEOVER"
            session.add(Timeline(awb=conv.awb, event="TAKEOVER", detail="ops took over"))
            session.commit()
            st.rerun()
    with c2:
        if st.button("Release", disabled=conv.state != "HUMAN_TAKEOVER"):
            conv.state = "COLLECTING"
            session.add(Timeline(awb=conv.awb, event="RELEASE", detail="ops released"))
            session.commit()
            st.rerun()
    with c3:
        if st.button("Retry write", disabled=conv.state != "WRITE_FAILED"):
            from core.db import Outbox
            from core import orchestrator as O
            from core.tenants import TenantRegistry
            from core.config import get_settings
            settings = get_settings()
            row = session.query(Outbox).filter_by(ndr_id=conv.ndr_id).order_by(
                Outbox.id.desc()).first()
            if row is not None:
                settings2 = settings
                from core.llm import LLMClient
                llm = LLMClient(settings2.llm_provider, settings2.llm_model, settings2.llm_api_key)
                from core.tms import TMSClient
                registry = TenantRegistry(settings2)
                from core.db import Tenant
                tenant = session.get(Tenant, conv.tenant_id)
                key = registry.open(tenant.encrypted_key) if tenant else ""
                client = TMSClient(settings2.tms_base_url, key,
                                   limiter=registry.limiter_for(conv.tenant_id))
                from core.outbox import perform_write
                try:
                    perform_write(session, client, row)
                    conv.state = "RESOLVED"
                    session.add(Timeline(awb=conv.awb, event="TMS_RESULT", detail="manual retry ok"))
                except Exception as exc:
                    session.add(Timeline(awb=conv.awb, event="TMS_RESULT",
                                         detail=f"manual retry failed {type(exc).__name__}"))
                session.commit()
                st.rerun()

    for m in session.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id).all():
        with st.chat_message("user" if m.direction == "in" else "assistant"):
            st.write(m.text)

    st.markdown("**Timeline** (sabse naya sabse upar)")
    for t in session.query(Timeline).filter_by(awb=conv.awb).order_by(Timeline.id.desc()).limit(50).all():
        st.write(f"- {t.event}: {t.detail}")

    human = st.chat_input("Ops reply…")
    if human:
        from datetime import datetime
        session.add(Message(conversation_id=conv.id, direction="out", text=human))
        session.add(Timeline(awb=conv.awb, event="MESSAGE_SENT", detail="ops: " + human[:200]))
        conv.last_bot_at = datetime.now()
        session.commit()
        st.rerun()
finally:
    session.close()
