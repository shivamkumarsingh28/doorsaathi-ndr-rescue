# DoorSaathi Architecture

## Request and event flow

```mermaid
flowchart LR
    TMS[TMS sandbox/service]
    WH[FastAPI webhook /api/webhooks/tms]
    POLL[Background poller]
    WORKER[Worker ingest + reminder sweep]
    DB[(PostgreSQL)]
    ORCH[Conversation orchestrator]
    PARSER[Deterministic parser + state machine]
    LLM[Optional masked intent classifier]
    TEMPLATES[Reviewed response templates]
    OUTBOX[Persistent outbox]
    UI[Streamlit Chat page]
    OPS[Streamlit Ops Console]
    EVAL[Eval API /api/eval]

    TMS --> WH
    TMS --> POLL
    WH --> WORKER
    POLL --> WORKER
    WORKER --> DB
    UI --> ORCH
    EVAL --> ORCH
    ORCH --> PARSER
    PARSER -. uncertain, non-address text .-> LLM
    LLM --> PARSER
    ORCH --> TEMPLATES
    ORCH --> DB
    ORCH --> OUTBOX
    OUTBOX --> TMS
    OPS <--> DB
    DB --> UI
    DB --> OPS
```

`main.py` mounts the Streamlit app at `/` and FastAPI at `/api` in one process. Its outer lifespan initializes the shared database store and starts one worker thread. The customer page and eval routes use the same orchestrator; the model classifies only when deterministic parsing is unclear and the text does not look like an address. Customer replies are selected from reviewed templates, and only validated, confirmed actions reach the TMS.

The outbox stores the idempotency key before a write. Retryable/ambiguous writes reuse that key and verify the shipment when necessary. The worker can ingest from either polling or webhook delivery; NDR dedupe and STOP checks are in the ingest path.

## Database model

These are the models declared in `core/db.py`. Arrows show **logical joins used by the application**; the SQLAlchemy models currently declare no foreign-key constraints.

```mermaid
erDiagram
    TENANT {
        string id PK
        text encrypted_key
        datetime created_at
    }
    POLL_CURSOR {
        string tenant_id PK
        int last_page
        datetime updated_at
    }
    CONVERSATION {
        int id PK
        string token UK
        string tenant_id
        string awb
        string ndr_id
        string reason_code
        string brand
        string language
        string state
        int unclear_count
        datetime last_bot_at
        datetime created_at
    }
    MESSAGE {
        int id PK
        int conversation_id
        string direction
        text text
        datetime created_at
    }
    OUTBOX {
        int id PK
        string tenant_id
        string ndr_id
        string awb
        string action
        text payload
        string idempotency_key UK
        string status
        int attempts
        datetime created_at
    }
    TIMELINE {
        int id PK
        string awb
        string event
        text detail
        datetime created_at
    }
    OPT_OUT {
        string phone_hash PK
        datetime created_at
    }

    TENANT ||--o{ CONVERSATION : "tenant_id (logical)"
    TENANT ||--o| POLL_CURSOR : "tenant_id (logical)"
    CONVERSATION ||--o{ MESSAGE : "conversation_id (logical)"
    CONVERSATION }o..o{ OUTBOX : "ndr_id/action (logical)"
    CONVERSATION }o..o{ TIMELINE : "awb (logical)"
```

Additional uniqueness rules: `Conversation.token` and `Outbox.idempotency_key` are unique; the database also enforces one outbox action per `(ndr_id, action)`. `Timeline` is append-only by convention. `OptOut` stores only a salted phone hash. There is no separate NDR or shipment table; the TMS remains the source of truth for shipment state.

## Main modules

| Area | Responsibility |
| --- | --- |
| `api/routes.py` | Health, eval hooks, customer-chat API, TMS webhook and ops metrics endpoints. |
| `core/worker.py` | Poll cursor, webhook/poller ingestion, dedupe, opt-out and reminder sweep. |
| `core/orchestrator.py`, `core/parser.py`, `core/states.py`, `core/templates.py` | Interpret messages, validate state/action, collect confirmation and choose reviewed replies. |
| `core/tms.py`, `core/outbox.py` | Rate-limited TMS client, retry policy, idempotent writes and ambiguous-write verification. |
| `core/db.py`, `core/store.py` | SQLAlchemy models, engine/session lifecycle and shared app store. |
| `core/privacy.py`, `core/crypto.py` | PII masking, TMS-key encryption and salted STOP hashes. |
| `ui/pages/chat.py`, `ui/pages/console.py` | Customer web chat and operations interface. |

## Trade-offs and known limits

- **One web service:** Streamlit, FastAPI and a worker share a process to keep the pilot deploy simple. They cannot be scaled independently; multiple app replicas can each start a worker.
- **Deterministic-first conversation:** reviewed templates and validated actions reduce unsafe free-form replies. The trade-off is brittle language coverage; the evaluation report scores are 59.5% dev and 63% held-out, with the held-out set not fully blind.
- **Web chat only:** there is no WhatsApp/SMS provider. The customer page currently finds a conversation from an entered AWB; this is demo convenience, not secure customer authentication.
- **Unauthenticated webhook:** `/api/webhooks/tms` accepts a JSON body without verifying a TMS signature or shared secret. Do not expose it to untrusted callers in production.
- **Outbox scope:** uniqueness is `(ndr_id, action)`, not `(tenant_id, ndr_id, action)`. Timeline events are keyed by AWB and conversation/message relationships are not database foreign keys. If identifiers can collide across tenants, scope these constraints/queries before a multi-tenant rollout.
- **Pilot schema lifecycle:** `init_db()` uses SQLAlchemy `create_all`; there are no versioned migrations. Use a migration system before evolving a persistent production schema.
- **Limited operational observability:** the worker loop catches background exceptions; centralized alerting/recovery is not implemented. Monitor it before relying on automatic outreach.
- **Evaluation data:** the brief and sample conversations are excluded from the public repository. The report documents results and its limitations, but the full evaluation cannot be rerun from a public clone.
