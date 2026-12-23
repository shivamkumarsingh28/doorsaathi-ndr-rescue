# Discovery: Dellivery NDR Rescue (max 2 pages)

## Users

- **Customer (buyer):** gets one failed-delivery message on chat, replies in English / Hinglish /
  Hindi (Devanagari) / Tamil (Tamil script). Wants redelivery, address fix, pay-online link, or return.
- **NDR desk (40 agents, Gurugram, lead Fatima):** works a spreadsheet today; in the pilot they watch
  the console, take over stuck/abusive/stop conversations, and confirm failed write-backs.
- **Ritu (Head of Last-Mile Ops):** owns the pilot metrics; needs contacted/resolved/rescued %,
  time-to-resolve, TMS write failures, and INR cost per rescued shipment (< INR 10 story for finance).
- **Brands (2,000 D2C):** touchy about promises — agent must never promise refunds/discounts/free delivery.

## Today's process

Courier attempt fails -> NDR sits in TMS (webhook drops events, desk polls a spreadsheet) ->
agent calls hours later, reaches ~35% -> rest drift to RTO (INR 150-200 two-way freight each).
Desk retypes slot/address into TMS; double reschedules have put the same parcel twice in a run.

## Success metrics (4-week pilot baselines -> targets)

- RTO rate 31% -> below 24%.
- Re-attempt success above 70%.
- Median time to resolve under 2 hours.
- Leading: contact within 30 min of failed attempt; reply rate; rescued % (confirmed re-attempt /
  address fix / prepaid switch over contacted — NOT delivered); TMS write-failure rate; cost/rescue.

## Scope (5-day pilot)

M1 discovery note; M2 TMS client (retry/backoff, 26/min budget, pagination + cursor, idempotent
write-back with one-write-per-NDR rule); M3 agent (per-reason openings, confirm-before-write,
one reminder, STOP opt-out, takeover); M4 write-back + append-only timeline; M5 console + metrics;
M6 PII masking + template-only customer text. Eval hooks exactly as specified.

## Non-scope

No real WhatsApp/SMS integration (web chat only); no voice in pilot; no refund/discount logic;
no courier-route changes; no Hindi/Tamil full-script generation beyond reviewed templates (verify).

## Risks

- Flaky TMS (500s, 429s, lost write responses) -> idempotency keys + verify-by-GET; never double-book.
- Webhook loss -> poll anyway; cap outreach burn with AUTO_OUTREACH_LIMIT.
- PII in LLM/logs -> local parsing for addresses, masking + tests that fail on leaks.
- Template-bound replies can feel rigid -> brand tone variants via YAML config (G2).
