# Booking platform integration

```mermaid
flowchart LR
    Booking[Booking platform] -->|Visits and slot APIs| Adapter[Dispatch adapter]
    Adapter -->|Start consented confirmation| Phone[Telephony provider]
    Phone -->|Call status and keypad events| Ingress[Webhook handler and event inbox]
    Ingress --> Graph[LangGraph call workflow]
    Graph --> PG[(PostgreSQL)]
    Graph --> Mongo[(MongoDB)]
    Graph --> Review[Dispatcher review]
    PG -->|Outbox publishes visit outcome| Booking
```

| Interface | Proposed contract |
|---|---|
| Read next-day bookings | `GET /visits?service_date=YYYY-MM-DD` returns visit IDs, booking versions, customer contact references, and assigned slots. |
| Request confirmation | `POST /confirmation-jobs` accepts a visit ID and idempotency key. The adapter checks contact preferences before placing consented calls. |
| Receive call events | `POST /webhooks/telephony` accepts call status, keypad and transcript events. Validate provider signatures, store each event ID once, and acknowledge after durable receipt. |
| Update the booking | `PATCH /visits/{id}` carries the expected booking version and idempotency key. Process remote updates through an outbox and refresh availability after a version conflict. |
| Manage escalations | The dispatch queue uses the call ID, transcript, extracted details, and reason. A reviewed update goes through the same booking API. |

**Data ownership.** The existing booking platform owns appointment truth in production. PostgreSQL stores the local booking projection, provider event IDs, outbound update state, technician slots, and call outcomes. MongoDB stores call transcripts and per-run decision documents. Keep platform booking and provider call IDs alongside the internal run ID for reconciliation.

**Failure handling.** Deduplicate webhook replays and ignore stale state transitions. Record no-answer events without freeing the slot. Retry transient provider, MongoDB, and booking API failures with capped backoff. An ambiguous or urgent reply goes to dispatch. On a slot conflict, refresh the current booking and available alternatives before attempting another update. Publish booking changes only after transaction commit and monitor outbox delivery.
