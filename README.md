# Repair Dispatch

Repair Dispatch simulates tomorrow’s appliance repair confirmation calls. The demo starts with 10 bookings, 3 technicians, and 4 waitlisted customers. All names, appointments, and prices are fictional.

## Run on Windows

Double-click **Launch Repair Dispatch.cmd** to open the app. You can also open PowerShell in this folder and run the launcher directly.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
```

Open [the local app](http://127.0.0.1:8501). The launcher starts Docker Desktop if needed, brings up PostgreSQL and MongoDB, and reuses the prepared Python environment on this machine. In a fresh copy it creates a project virtual environment and installs the dependencies. For an offline run, pass `-Local` to use SQLite and local audit documents.

For manual setup, create a Python virtual environment, install `requirements.txt`, copy `.env.example` to `.env`, run `docker compose up -d --wait`, and start with `python -m streamlit run app.py`.

## Try the app

1. Run **Hindi confirmation** and expand **Extracted JSON**.
2. Run **Cancel and fill from waitlist**. Open **Schedule** to see the assigned replacement.
3. Run **FAQ with known inspection fee** and **Unknown repair price**. Open **Human review** for the second outcome.
4. Use the numbered presets for the required edge cases. Tests reseed the fixture for each case, while the dashboard preserves the state of prior calls.

The offline parser recognizes the bundled bilingual examples and common phrases. For flexible extraction, configure `GOOGLE_API_KEY` or `GEMINI_API_KEY`, then enable **Use Gemini for detail extraction**. On a provider error, local urgency and contact-preference checks still run and the case goes to a human when details cannot be verified. The simulator accepts typed replies.

## Workflow and data

The interface uses graphite and steel surfaces with safety amber for actions. The Barlow Condensed and IBM Plex Sans fonts and Lucide icons are bundled for offline use. Their license notices are in [the asset directory](dispatch/assets).

See the [agent flow](docs/flow.md), [one-page integration design](docs/integration-one-page.pdf), and [training samples](data/training.jsonl). LangGraph routes typed state through three agents and a human handoff. LangChain handles model prompting and validates structured extraction against the `Details` schema. The FAQ retriever ranks matching phrases in a small set of authored documents and returns the source ID. General repair quotes go to dispatch.

PostgreSQL stores customers, technicians, visits, the waiting list, call outcomes and the final schedule. These records use joins and transactional updates. A composite primary key on technician, date and slot prevents double booking, and the unique visit ID prevents duplicate assignments. Cancels, moves, and any replacement booking commit together. Calls use a unique run ID to make retries safe.

MongoDB stores variable-length transcripts, extracted JSON, FAQ answers and decision logs together by run ID. The **Call log** shows a saved document and **Human review** shows the query used to find escalations. A PostgreSQL outbox keeps a copy of any audit document awaiting delivery. Retrying an upsert uses the same run ID, so a recovered MongoDB connection can catch up without rebooking anything.

Assumptions for the simulation are fixed time windows, interchangeable technicians, and waitlist priority by position among customers eligible for the freed window. An ambiguous reply or no answer keeps the slot reserved. A do-not-call request is enforced before later simulated calls. Asking to stop calls does not cancel a visit. A full window shows alternatives and leaves the current booking in place.

## Run checks and capture traces

```powershell
# Inside the activated virtual environment, or use its python.exe explicitly.
python -m pytest -q

# Run the same suite against disposable schemas and databases on the local Compose stack.
$env:DISPATCH_TEST_POSTGRES = 'postgresql://dispatch:dispatch@127.0.0.1:55432/dispatch'
$env:DISPATCH_TEST_MONGO = 'mongodb://127.0.0.1:57017/'
python -m pytest -q
```

For LangSmith, set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, and `LANGSMITH_PROJECT` in the ignored `.env` file or your environment. Run `python trace_demo.py` for one successful mock call and a deliberately timed-out extraction. Use `python trace_demo.py --share` to generate the two public trace links. Add `--live-model` to use the configured Gemini account in the successful run. The script uses an isolated mock dataset.

For a three-minute recording, show the Hindi confirmation and its JSON first. Then cancel a visit and show the replacement in the technician schedule. End with the unknown-price handoff, its saved MongoDB document, the schedule SQL, and the eight-case results. The [test results](docs/test-results.md) provide the expected and observed outcomes.

## Assignment checklist

| Deliverable | Evidence |
|---|---|
| Mock scenario, three agents, and reproducible setup | [Fixture](dispatch/domain.py), [workflow](dispatch/workflow.py), and the setup above |
| Agent flow and FAQ retrieval | [Flow diagram](docs/flow.md) and [retriever](dispatch/intelligence.py) |
| PostgreSQL schema and tomorrow's schedule query | [Schema](schema.sql) and [query](dispatch/store.py#L17) |
| MongoDB call document and human handoff query | [Saved document](docs/trace-evidence/mongodb-handoff.json) and [query](dispatch/store.py#L27), also visible in Human review |
| Eight edge cases and collision protection | [Test results](docs/test-results.md) and [automated tests](tests/test_dispatch.py) |
| Ten Hindi and English examples | [JSONL](data/training.jsonl) |
| One-page no-code integration design | [PDF](docs/integration-one-page.pdf) and [diagram source](docs/integration.md) |
| Successful and failed LangSmith traces | [Local run evidence](docs/trace-evidence); run `python trace_demo.py --share` with an authenticated workspace for the two hosted links |
| Three-minute demo video | Included separately in the submission package |
