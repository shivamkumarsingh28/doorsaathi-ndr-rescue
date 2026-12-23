# TMS findings (recorded 2026-12-23 from the live sandbox, key kept out of git)

Base: `https://d2fx6o52qv8n2b.cloudfront.net`. Auth: `Authorization: Bearer <key>`.
Tenant key used for probing was a throwaway (`POST /v1/sandbox/tenants {"name"}`).

## Endpoints actually called

- `POST /v1/sandbox/tenants {"name"}` -> `201 {"tenant_id","api_key":"tms_...","ndr_events":2000}`
- `GET /v1/ndr?status=open&page=1&per_page=2` -> `200 {"data":[...]}` (also `page`, `per_page`, `total`, `next_page`)
  - `per_page=50` works. Unknown: exact per_page max; assume 50 from docs.
  - Random `500 {"error":{"code":"INTERNAL","message":"Upstream timeout"}}` observed on this call. Retry it.
- `GET /v1/ndr?awb=<AWB>` -> `200 {"data":[{...,"status":"open"}], "page":1, "per_page":1, "total":1, "next_page":null}`
- `GET /v1/shipments/{awb}` -> `200` with `awb, brand, status, payment_mode, cod_amount,
  address{line1,city,pincode}, next_attempt{date,slot}|null, opted_out, timeline[{at,event,detail}]`.
  Events seen: `DELIVERY_FAILED` (detail = reason_code), `REATTEMPT_SCHEDULED` (detail = "YYYY-MM-DD slot: note").
- `GET /v1/pincodes/{pincode}` -> `200 {"pincode","valid":true,"serviceable":false}` for both
  `110001` and `999999`. So: always check `serviceable`, not `valid`; treat unknown pincodes as unserviceable until proven otherwise.
- `POST /v1/shipments/{awb}/reattempt {"date","slot","note"}` with `Idempotency-Key` header
  -> `200` with shipment + `next_attempt`. Same key + same body replays the stored result
  with response header `idempotent-replay: true`. Bad date -> `422
  {"error":{"code":"BAD_DATE","message":"date must be between 2026-12-23 and 2026-12-26"}}`
  (window = today..today+3 in IST; Sunday rule enforced conversationally, server message is the backstop).
- `POST /v1/webhooks {"url"}` -> `200 {"url": ...}` (accepted; delivery not verified yet — poll anyway).
- `POST /v1/sandbox/ndr {"reason_code","language","customer_name"}` -> `201` with a fresh NDR-shaped object.

## Rate limiting (measured)

- Burst of 40 fast `GET /v1/pincodes/110001`: request 31 returned
  `429 {"error":{"code":"RATE_LIMITED","message":"Too many requests"}}`
  with lowercase response header `retry-after: 14` (seconds).
- So: limit ~= 30/min/key (matches "30 a minute" from kickoff, not "26"; we still budget 26/min
  internally to leave headroom). No `X-RateLimit-*` headers observed. Honour `Retry-After`,
  count retries against the budget, prioritise customer-facing calls over the poller (Phase 1/2).

## Timeline behaviour

- `GET /v1/shipments/{awb}` timeline is the verification source after an ambiguous write
  (timeout / lost response): poll it for the expected event rather than blindly re-POSTing.
- Errors are `{"error":{"code":...,"message":...}}` with codes seen: `INTERNAL`, `BAD_DATE`, `RATE_LIMITED`.

## Still unverified (do in Phase 1/2)

- `address`, `payment-mode`, `rto`, `opt-out` write shapes + their validation errors.
- Webhook payload shape (register a real public URL in Phase 3 and log one delivery).
- Whether `Idempotency-Key` is honoured on all write endpoints (verified only on `reattempt` so far).
