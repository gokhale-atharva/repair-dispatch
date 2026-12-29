# Agent flow

```mermaid
flowchart TD
    Start[Simulated call] --> Call[Calling agent]
    Call -->|Confirm or reschedule| Detail[Detail agent]
    Call -->|Cancel, invalid key, no answer, or opted out| Decision[Decision agent]
    Detail -->|Retrieve a FAQ answer when asked| FAQ[(FAQ and price list)]
    FAQ --> Detail
    Detail -->|Validated JSON and evidence| Decision
    Decision --> Save[Save outcome and apply schedule change]
    Save --> SQL[(PostgreSQL schedule and call outcomes)]
    Save --> Mongo[(MongoDB call and decision document)]
    Save -->|Unclear, urgent, unsupported, or no alternative| Human[Human review queue]
    Save -->|Routine outcome| Done[Show decision and schedule]
```

The graph carries the visit and run IDs, keypad response, transcript, extracted details, and decision reason. The decision agent selects a scheduling policy and the database applies it against current availability. A human handoff stores the full context so dispatch can review it without redoing the conversation.
