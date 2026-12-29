# Assignment test results

Verified against PostgreSQL and MongoDB on December 28, 2026. The same automated suite also passed using SQLite and local audit documents. Both runs passed all 14 tests.

| Case | Observed outcome | Result |
|---|---|---|
| 1. Presses 7 | The call log saved the key and the agent repeated the menu. The booking stayed in place. | Pass |
| 2. Does not answer | The attempt was saved as unconfirmed and the slot stayed reserved. | Pass |
| 3. Confirms, then says they will be out | The earlier confirmation was withdrawn and the case appeared in human review. | Pass |
| 4. Suggests sometime after lunch | The agent asked for a fixed window and queued the unclear request for review. | Pass |
| 5. Requests a full window | The agent returned two alternatives and kept the original booking. | Pass |
| 6. Reports a burning smell | Dispatch received an urgent handoff with the original reply. | Pass |
| 7. Asks for an unknown repair price | The agent reported that the FAQ had no answer and handed the call to dispatch. | Pass |
| 8. Asks to stop calls | The preference was saved, the next call was suppressed, and the visit stayed booked. | Pass |

Additional checks covered a Hindi confirmation and grounded inspection fee, a repeated cancellation that promoted one waitlisted customer, concurrent requests for the last available slot, recovery from an audit write failure, controlled extraction failure, and validation of the 10 bilingual JSONL samples.
