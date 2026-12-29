# DoorSaathi - NDR Rescue

DoorSaathi helps resolve failed deliveries (NDRs): it reads NDRs from a TMS, collects a customer-confirmed fix in a web chat, writes the outcome back, and gives operations a console.

🎥 [Watch the Project Demo on YouTube](https://youtu.be/pluijS7i32A)
🎥 [Watch the Project Demo on Linkedin](https://www.linkedin.com/posts/shivamsaeeam_doorsaathi-ai-buildinpublic-activity-7542838188348960768-jUOJ?utm_source=share&utm_medium=member_desktop&rcm=ACoAAC082l8BLBdyvYHkvcqozqGrLX8pY5uOqKE)

🚀 Live Demo & Hosting Behavior

The backend/application is deployed on Render (Free Instance). Please keep the following platform limitations in mind when testing the live link: [1] (https://render.com/docs/free)
• Auto-Sleep (Spin-Down): Render automatically puts free web services to sleep after 15 minutes of inactivity (no incoming HTTP requests or WebSocket traffic) to manage free monthly instance hours (750 hours/month).
• Wake-Up Time: Visiting the link while the server is asleep triggers an automatic spin-up, which takes approximately 50–60 seconds. Please wait a moment on the initial load.
• Ephemeral Storage: Any temporary files saved to the local disk are reset whenever the instance spins down or redeploys. [1] (https://render.com/articles/do-render-apps-sleep-or-have-cold-starts), [2] (https://render.com/docs/free)

**Live demo:** [doorsaathi.onrender.com](https://doorsaathi.onrender.com/)
**Health check:** [/api/health](https://doorsaathi.onrender.com/api/health) - returned `{"status":"ok"}` when checked.

**Console OPs password** == Hello_123  -- only for testing purpose i try i know this is bad way to show your password for test purpose


📐 [View Full System Architecture](./architecture.md)


This is a pilot web app, not a WhatsApp integration. Tests use SQLite and a fake TMS unless stated otherwise.

## Run locally

The intended container runtime is Python 3.12, PostgreSQL 16, and Docker Compose.

1. Install and start Docker Desktop.
2. Copy `.env.example` to `.env`; replace the placeholder values. Keep `.env` private.
3. Start the app from the repository root:

   ```powershell
   docker compose up --build
   ```

4. Open `http://localhost:8000`. Streamlit's page navigation opens **Chat** and **Console**. The API health route is `http://localhost:8000/api/health`.

**Verification note:** Docker commands could not be completed in this environment because Docker Desktop's engine was not running. The Compose build was attempted and failed to connect to the Docker engine. The test suite was run separately with Python 3.14; Dockerfile targets Python 3.12.

### Demo access

- **Ops console:** no username is used. For a local demo, set `OPS_PASSWORD` in `.env` to a throwaway value and enter that same value on the Console page. There is no built-in/default login. Never use a demo password in production.
- **Customer chat:** no login is required by the demo. Open the Chat page (`/chat`) and enter an AWB that already has a conversation. NDRs enter through the configured TMS poller/webhook; the eval hook can create one when explicitly enabled. An unknown AWB has no chat to open.
- **Live app:** use the Chat/Console page navigation at the live URL. The live health endpoint was checked, but a customer AWB and ops password were not supplied or tested.

## Environment variables

`.env.example` lists the application settings and the brand-config override. Compose injects `.env` into its app container and overrides `DATABASE_URL` with the internal PostgreSQL host.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy connection URL. Compose replaces the local default. |
| `TMS_BASE_URL`, `TMS_API_KEY` | TMS sandbox/service address and credential. |
| `TMS_RATE_PER_MINUTE` | Client request budget; default is 26/minute. |
| `ENABLE_EVAL_HOOKS` | Enables `/api/eval/...`; leave false outside an isolated demo/test. |
| `APP_SECRET_KEY` | Stable secret used to encrypt stored TMS keys. |
| `OPT_OUT_SALT` | Stable, unique salt for STOP phone hashes. |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Optional LLM fallback; currently provider must be `openai`. The deterministic path works without it. |
| `OPS_PASSWORD` | Password-only ops console login; no username. |
| `BRANDS_DIR` | Directory containing per-brand YAML; defaults to `brands/`. |
| `REMINDER_AFTER_SECONDS` | Delay before the reminder sweep sends its one reminder. |
| `AUTO_OUTREACH_LIMIT` | Maximum conversations opened by the worker. |
| `PORT` | Injected by Render for the web server; not needed in `.env`. |

Replace every `replace-with-...` value before using external services. Keep `APP_SECRET_KEY` and `OPT_OUT_SALT` stable across restarts and different from each other. Configure the corresponding secrets in Render as well.

## Customer chat and ops flow

The customer-facing channel is the Streamlit **Chat** page, not WhatsApp/SMS. A customer enters an AWB; the page finds the latest existing conversation for it. In a real rollout, an authenticated, private message containing the conversation link should replace guessable AWB lookup.

TMS webhooks use `POST /api/webhooks/tms`; a background worker also polls the TMS. The eval hooks are:

- `POST /api/eval/conversations` with `{"awb":"...","tms_api_key":"..."}` returns `{"conversation_id","messages":[{"text"}]}`.
- `POST /api/eval/conversations/{id}/messages` with `{"text":"..."}` returns `{"messages":[{"text"}]}` after the orchestration/write path finishes.

These exact mounted paths and response shapes are covered by `tests/test_eval_hooks.py::test_exact_contract_start_then_messages`. Both hooks return 404 unless `ENABLE_EVAL_HOOKS=true`.

## Feature status

Evidence below is automated tests against local fixtures/fakes; it does not claim production-scale or language-quality certification.

| Feature | Status | Evidence / limit |
| --- | --- | --- |
| TMS retries, 429 handling, pagination, idempotent writes and serviceability check | **Partial** | `tests/test_tms_client.py`: `test_retry_500_then_success`, `test_429_honours_retry_after_and_succeeds`, `test_lost_response_applies_exactly_once`, `test_pagination_cursor_resume`, `test_pincode_serviceable_not_valid`. These use a fake TMS, not the live service. |
| Confirm-before-write, STOP, refusal/abuse handling, and state transitions | **Working** | `tests/test_orchestrator.py` and `tests/test_states.py`; TMS actions are exercised through the fake. |
| Eval API contract at the required `/api/...` paths | **Working** | `tests/test_eval_hooks.py::test_exact_contract_start_then_messages`; disabled-by-default case is also tested. |
| Polling, cursor, dedupe and one reminder | **Partial** | `tests/test_worker.py::test_poller_dedupes_and_saves_cursor` and `test_reminder_once_then_escalate_restart_safe`; external message delivery is not integrated. |
| Customer web chat | **Partial** | `tests/test_worker.py::test_chat_api_same_path_as_eval` proves shared orchestration. Browser UI has no automated test; no WhatsApp/SMS provider or private AWB verification is built. |
| Ops console and metrics | **Partial** | `tests/test_metrics.py` covers formulas and values. Streamlit console interactions are not UI-tested; access is one configured password, not user accounts/RBAC. |
| PII masking, encrypted keys, STOP hash | **Working** | `tests/test_privacy.py`; this is not a security certification. |
| Per-brand configuration/action gate | **Working** | `tests/test_brands.py`, including a blocked-write test. |
| Eval quality harness | **Partial** | `docs/eval_report.md` records 119/200 dev (59.5%) and 63/100 held-out (63%). The held-out set is explicitly not fully blind, and its input data is not in the public repository. |
| Real WhatsApp/SMS, outbound voice, OTP/private customer verification, production alerting and schema migrations | **Not built** | No implementation or automated test for these capabilities. |

The brief/problem statement specifies **no required tool names**. Its two required HTTP test-hook paths are documented above. The public webhook route currently has no signature/authentication check.

## Tests

Run from the repository root:

The checkout verification command was `py -3.14 -m pytest -q`; it passed **72 tests**. Python 3.12 (the Docker/CI target) was not installed in the verification environment. CI runs pytest; the private-data eval harness is not part of public CI.

## AI usage log

| Tool | Use | What was checked or changed |
| --- | --- | --- |
| GitHub Copilot assistant in VS Code (this session) | Inspected the brief/source; prepared submission docs; aligned env settings and strengthened the endpoint contract test. | Checked routes, models, config reads, tests, and public health endpoint; ran the full test suite (72 passed). |
| Other AI tools used during earlier project work | Not provided by the author. | Add the tool, purpose, and what you personally verified/changed here if applicable. |

## Submission/security notes

- The public Git history still contains the two previously reported GitGuardian findings in old commits (`dc8a59c` and `6b78044`). The flagged literals are absent from current source files, but editing current files does not remove historical commits. Treat findings as unresolved until you confirm whether any value was real, rotate/revoke real credentials, and decide on an approved history-cleanup plan.
- `.env` is ignored and was not read or added to the repository. The brief and sample datasets are also excluded from the public checkout, so the eval report is not independently reproducible from this repository alone.
- Before a real rollout, add webhook authentication, replace AWB-only chat lookup with a private customer link, add channel delivery, operational monitoring, and database migrations.
