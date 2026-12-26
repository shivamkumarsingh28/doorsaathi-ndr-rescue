# DoorSaathi — Full Project Hinglish Guide

## 1. Ye project hai kya?
Dellivery ke failed delivery (NDR) ko chat pe fix karna. Courier fail -> customer se chat (Hinglish/Hindi/Tamil/English) -> naya slot / address fix / online pay / return -> TMS me write. Ops team console se dekhti hai.

Ek parcel example: AWB fail hua (CUSTOMER_NOT_REACHABLE) -> poller/webhook ne pakda -> opener gaya "kal/parso?" -> customer bola "parso subah" -> bot ne confirm karaya "YES likho" -> YES aaya -> outbox me key save -> TMS POST -> shipment GET se verify -> RESOLVED + timeline.

## 2. System design (short me)
TMS (poll + webhook) -> ingest (tenant+ndr_id dedupe) -> orchestrator (state machine) -> template reply -> confirm -> outbox (Idempotency-Key) -> TMS client -> timeline -> console.
Model kabhi TMS ko call nahi karta, sirf intent batata hai. Write sirf YES ke baad. Address text LLM ko kabhi nahi jata.

States: NEW, AWAITING_REPLY, COLLECTING, AWAITING_CONFIRMATION, WRITING, RESOLVED, CLOSED, HANDED_TO_OPS, HUMAN_TAKEOVER, OPTED_OUT, WRITE_FAILED. Table ek jagah: `core/states.py -> next_state()`.

## 3. File = kaam (sirf function-funda)

**core/states.py** — `next_state(cur, event)`: konsa state se konsa allowed, galat move pe None.
**core/clock.py** — `Clock.today_ist()`, `FrozenClock`: test ke liye date freeze (Sunday rule).
**core/schedule.py** — `allowed_dates()` (today..+3, Sunday skip), `parse_day_offset()` (kal/parso/நாளை, lamba Tamil pehle), `parse_slot()`, `resolve_date()`, `is_allowed()`.
**core/lang.py** — `normalize_digits()` (Indic digit->ASCII), `detect_language()` (ok/number/pin se lang nahi badalta).
**core/parser.py** — `parse()` (STOP/abuse/refund/RTO/prepaid/address/yes/no/offtopic), `extract_pincode()`, `parse_address()`, `extract_landmark()`, `extract_line1()`. Layer-1, no LLM.
**core/templates.py** — `opener(reason, lang)`, `render(table, lang)`: har bot line yahin se, isliye refund/discount promise impossible.
**core/tms.py** — `idempotency_key()`, `RateLimiter.take()/penalize()` (26/min, Retry-After), `TMSClient.request()` (5xx/timeout retry+jitter, 4xx no-retry), `get_ndr_by_awb/list_ndr/iter_open_ndr/get_shipment/check_pincode/write()`. Timeout = unknown, phir GET se verify.
**core/outbox.py** — `book_write()` (pehle key save, one-write-per-NDR), `perform_write()` (same key retry + GET verify), `log_timeline()`.
**core/db.py** — tables: Outbox, PollCursor, Timeline, Tenant, Conversation, Message, OptOut. `init_db()`.
**core/crypto.py** — `encrypt/decrypt` (API key at rest), `phone_hash()` (STOP list), `new_conversation_token()`.
**core/privacy.py** — `mask/mask_payload/MaskingFilter/install_masking()`: phone/pin/name LLM/log me nahi.
**core/llm.py** — `LLMClient.classify()`: sirf unclear pe, masked text, JSON else ops. Bina key bhi chalta hai.
**core/orchestrator.py** — `open_conversation()` (reason-wise opener), `handle_message()` (chat+eval same path, lock ke saath), `_collect/_collect_slot/_collect_address` (slot/address jama), `_confirmation` (no/change wapas COLLECTING), `_do_write` (brand-gate + book+perform), `_do_stop/_unclear`, `due_for_reminder()`.
**core/brands.py** — `load_brand/is_allowed/language_allowed()`: disallowed action -> BRAND_BLOCKED, write nahi.
**core/store.py** — `setup/get_session/make_ctx()`: ek engine, har request naya session.
**core/worker.py** — `ingest_ndr()` (dedupe+STOP-skip+cap), `poll_once()` (cursor resume), `sweep_reminders()` (1 reminder phir ops, restart-safe), `Worker` (60s loop).
**core/metrics.py** — `compute()`: contacted/replied/resolved/rescued% (rescued=customer ne fix kiya, NOT delivered), median, 30-min, failures, INR/rescued + FORMULAS.
**core/tenants.py** — `tenant_id/limiter_for/client_for/seal/open()`: har key alag budget+data.
**core/config.py** — `get_settings()`: env sab yahin.
**api/routes.py** — `health`, `eval_start/message` (flag gated, write ke baad reply), `chat_start/message` (same orchestrator), `webhooks/tms` (503 pe TMS retry), `ops/metrics`.
**main.py** — lifespan me worker once + `st.App` mount (/ pe UI, /api pe API).
**ui/pages/chat.py** — token auth chat, takeover notice.
**ui/pages/console.py** — login, filter, takeover/release, human reply, retry write, metrics+waiting-age.
**scripts/eval.py** — 200 dev / 100 heldout (not-blind, report me likha) + 60 messy. Abhi dev 59.5%, held 63%.
**scripts/e2e_phase2.py / probe_tms.py** — live sandbox check, sirf key se.

## 4. Chalana
`py -m pip install -r requirements.txt` -> `.env` banao -> `py -m pytest tests -q` (71 pass) -> `docker compose up -d --build` -> health: `localhost:8000/api/health`, UI: `localhost:8000/`, metrics: `/api/ops/metrics`.

## 5. Interview one-liner
Idempotency = shaadi-card jaisa ek hi order dobara aaye to ek hi chhapta hai — key pehle save, retry same key, GET se verify.
