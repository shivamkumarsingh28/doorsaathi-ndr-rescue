"""Customer web chat page. WHY: unguessable per-conversation token in the URL
(?token=...); no login, no AWB enumeration — token IS the auth."""

import streamlit as st

from core import store as store_mod

st.title("DoorSaathi — Delivery Help")

params = st.query_params
token = params.get("token", "")

if not token:
    awb = st.text_input("Apna AWB / tracking number likhiye")
    if st.button("Chat kholo") and awb:
        session = store_mod.get_session()
        try:
            from core.db import Conversation
            conv = session.query(Conversation).filter_by(awb=awb.strip()).order_by(
                Conversation.id.desc()).first()
            if conv is None:
                st.warning("Is AWB ke liye abhi koi conversation nahi hai. Thodi der me koshish karein.")
            else:
                st.query_params["token"] = conv.token
                st.rerun()
        finally:
            session.close()
    st.stop()


@st.fragment(run_every=3)
def chat_body(token: str) -> None:
    session = store_mod.get_session()
    try:
        from core.db import Conversation, Message
        conv = session.query(Conversation).filter_by(token=token).one_or_none()
        if conv is None:
            st.error("Galat link hai.")
            return
        if conv.state == "HUMAN_TAKEOVER":
            st.info("Hamari team jud gayi hai — ve yahin jawab denge.")
        for m in session.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id).all():
            with st.chat_message("user" if m.direction == "in" else "assistant"):
                st.write(m.text)
    finally:
        session.close()


chat_body(token)

text = st.chat_input("Yahan likhiye…")
if text:
    session = store_mod.get_session()
    try:
        from core.db import Conversation, Tenant
        from core import store as s2
        ctx, registry = s2.make_ctx(session)
        conv = session.query(Conversation).filter_by(token=token).one_or_none()
        if conv is None:
            st.error("Galat link hai.")
        elif conv.state == "OPTED_OUT":
            st.info("Aapne STOP kiya tha — ab koi message nahi aayega.")
        else:
            tenant = session.get(Tenant, conv.tenant_id)
            key = registry.open(tenant.encrypted_key) if tenant else ""
            from core import orchestrator as O
            replies = O.handle_message(ctx, conv, text, tms_key=key, tenant_id=conv.tenant_id)
            for r in replies:
                with st.chat_message("assistant"):
                    st.write(r)
    finally:
        session.close()
    st.rerun()
