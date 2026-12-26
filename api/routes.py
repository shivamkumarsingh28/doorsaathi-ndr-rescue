"""JSON API mounted at /api. WHY: test hooks, webhook and health live here."""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from core import orchestrator as O
from core import store
from core import worker as W
from core.clock import Clock
from core.config import get_settings
from core.crypto import new_conversation_token
from core.db import Conversation, Message, Tenant, init_db, make_engine, make_session_factory
from core.outbox import log_timeline
from core.llm import LLMClient
from core.tenants import TenantRegistry

api = FastAPI(title="DoorSaathi API")


@api.get("/health")
def health() -> dict:
    return {"status": "ok"}


class EvalStart(BaseModel):
    awb: str
    tms_api_key: str


class EvalMessage(BaseModel):
    text: str


@api.on_event("startup")
def _install_log_scrubber() -> None:
    # WHY: every log line in the process (incl. uvicorn access logs) passes the masker.
    from core.privacy import install_masking
    install_masking()


def _ctx(transport=None) -> tuple[O.Ctx, TenantRegistry]:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session = make_session_factory(engine)()
    llm = LLMClient(settings.llm_provider, settings.llm_model, settings.llm_api_key)
    registry = TenantRegistry(settings)
    tms_factory = (lambda key: registry.client_for(key, transport=transport)[1]) if transport else None
    if tms_factory is None:
        tms_factory = lambda key: registry.client_for(key)[1]  # noqa: E731
    return O.Ctx(session=session, settings=settings, clock=Clock(), llm=llm, tms_factory=tms_factory), registry


@api.post("/eval/conversations")
def eval_start(body: EvalStart) -> dict:
    settings = get_settings()
    if not settings.enable_eval_hooks:
        raise HTTPException(status_code=404, detail="eval hooks disabled")
    ctx, registry = _ctx()
    # WHY: tests inject FakeTMS via ctx.tms_factory; prod path uses the real registry client.
    if getattr(ctx, "tms_factory", None) is not None:
        tenant_id = registry.tenant_id(body.tms_api_key)
        client = ctx.tms_factory(body.tms_api_key)
    else:
        tenant_id, client = registry.client_for(body.tms_api_key)
    try:
        ndr = client.get_ndr_by_awb(body.awb)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"TMS read failed: {type(exc).__name__}") from exc
    token = new_conversation_token()
    conv = Conversation(token=token, tenant_id=tenant_id, awb=body.awb,
                        ndr_id=ndr.get("ndr_id", ""), reason_code=ndr.get("reason_code", ""),
                        brand=ndr.get("brand", ""), state="NEW")
    ctx.session.add(conv)
    ctx.session.commit()
    if ctx.session.get(Tenant, tenant_id) is None:
        ctx.session.add(Tenant(id=tenant_id, encrypted_key=registry.seal(body.tms_api_key)))
        ctx.session.commit()
    log_timeline(ctx.session, body.awb, "NDR_RECEIVED", conv.reason_code)
    ctx.session.commit()
    texts = O.open_conversation(ctx, conv, ndr)
    ctx.session.commit()
    out = {"conversation_id": token, "messages": [{"text": t} for t in texts]}
    ctx.session.close()
    return out


@api.post("/eval/conversations/{conversation_id}/messages")
def eval_message(conversation_id: str, body: EvalMessage) -> dict:
    settings = get_settings()
    if not settings.enable_eval_hooks:
        raise HTTPException(status_code=404, detail="eval hooks disabled")
    ctx, registry = _ctx()
    conv = ctx.session.query(Conversation).filter_by(token=conversation_id).one_or_none()
    if conv is None:
        ctx.session.close()
        raise HTTPException(status_code=404, detail="unknown conversation")
    tenant = ctx.session.get(Tenant, conv.tenant_id)
    key = registry.open(tenant.encrypted_key) if tenant else ""
    texts = O.handle_message(ctx, conv, body.text, tms_key=key, tenant_id=conv.tenant_id)
    ctx.session.close()  # reply only after ALL work incl. TMS write is finished
    return {"messages": [{"text": t} for t in texts]}


class ChatStart(BaseModel):
    awb: str


class ChatMessage(BaseModel):
    text: str


def _chat_ctx():
    """Chat path: shared store session + registry. Tests monkeypatch store.make_ctx."""
    try:
        session = store.get_session()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"db unavailable: {type(exc).__name__}") from exc
    return store.make_ctx(session)


@api.post("/chat/start")
def chat_start(body: ChatStart) -> dict:
    """Customer web chat entry: find-or-open conversation for an AWB, return token + history."""
    ctx, registry = _chat_ctx()
    session = ctx.session
    try:
        conv = session.query(Conversation).filter_by(awb=body.awb).order_by(
            Conversation.id.desc()).first()
        if conv is None:
            raise HTTPException(status_code=404, detail="no conversation for this AWB yet")
        history = session.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id).all()
        return {"token": conv.token, "state": conv.state,
                "messages": [{"direction": m.direction, "text": m.text} for m in history]}
    finally:
        session.close()


@api.post("/chat/{token}/messages")
def chat_message(token: str, body: ChatMessage) -> dict:
    """Web chat: SAME orchestrator path as eval hooks (no separate test logic)."""
    ctx, registry = _chat_ctx()
    session = ctx.session
    try:
        conv = session.query(Conversation).filter_by(token=token).one_or_none()
        if conv is None:
            raise HTTPException(status_code=404, detail="unknown conversation")
        tenant = session.get(Tenant, conv.tenant_id)
        key = registry.open(tenant.encrypted_key) if tenant else ""
        texts = O.handle_message(ctx, conv, body.text, tms_key=key, tenant_id=conv.tenant_id)
        return {"messages": [{"text": t} for t in texts], "state": conv.state}
    finally:
        session.close()


@api.get("/ops/metrics")
def ops_metrics() -> dict:
    """Metrics JSON for the console. Formulas ship alongside in FORMULAS."""
    from core import metrics as M
    session = store.get_session()
    try:
        return {"metrics": M.compute(session), "formulas": M.FORMULAS}
    finally:
        session.close()


@api.post("/webhooks/tms")
def tms_webhook(body: dict) -> dict:
    """TMS ndr.created delivery. Same ingest path as the poller (deduped)."""
    settings = get_settings()
    try:
        session = store.get_session()
    except Exception as exc:
        # WHY: 503 (not 500) tells the TMS to retry the delivery later.
        raise HTTPException(status_code=503, detail=f"db unavailable: {type(exc).__name__}") from exc
    try:
        registry = TenantRegistry(settings)
        tenant_id = registry.tenant_id(settings.tms_api_key)
        ndr = body.get("ndr") or body
        token = W.ingest_ndr(store, registry, tenant_id, ndr, cap=settings.auto_outreach_limit)
        return {"accepted": True, "token": token}
    finally:
        session.close()
