import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from langchain_core.runnables import RunnableLambda
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic import ValidationError

from dispatch.domain import Details
from dispatch.intelligence import extract_local, retriever
from dispatch.scenarios import CASES, DEMO
from dispatch.store import ROOT, Store
from dispatch.workflow import build_workflow, run_call

DATE = "2030-01-02"


@pytest.fixture
def store(tmp_path, monkeypatch):
    postgres = os.getenv("DISPATCH_TEST_POSTGRES")
    mongo = os.getenv("DISPATCH_TEST_MONGO")
    name = "dispatch_test_" + uuid4().hex
    monkeypatch.setenv("DISPATCH_MONGO_DB", name)
    if postgres:
        with psycopg.connect(postgres, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    instance = Store(make_conninfo(postgres, options=f"-c search_path={name}") if postgres else None,
                     mongo, tmp_path)
    instance.seed(DATE)
    try:
        yield instance
    finally:
        if postgres:
            with psycopg.connect(postgres, autocommit=True) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))
        if mongo:
            instance.audit.client.drop_database(name)
            instance.audit.client.close()


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_assignment_cases(store, case):
    graph = build_workflow(store)
    visit = f"{DATE}-V{case.visit:02}"
    original = next(row for row in store.schedule(DATE) if row["visit_id"] == visit)
    result = run_call(graph, visit, case.key, case.reply)
    assert result["outcome"] == case.outcome
    assert result["decisions"][0]["reason"]
    assert result["transcript"][0]["speaker"] == "agent"
    assert store.audit.get(result["run_id"])["outcome"] == case.outcome
    final = next(row for row in store.schedule(DATE) if row["visit_id"] == visit)
    assert (final["technician"], final["slot"]) == (original["technician"], original["slot"])
    with store.db.connect() as conn:
        rows = store.read(conn, "SELECT key_pressed, outcome FROM call_responses WHERE id=?", result["run_id"])
    assert rows == [{"key_pressed": case.key, "outcome": case.outcome}]
    review = store.audit.list(DATE, human_only=True)
    if case.outcome == "needs_human":
        assert len(review) == 1 and review[0]["human_reason"] == result["human_reason"]
    if case.outcome == "slot_full":
        assert result["alternatives"] == ["1–3 PM", "3–5 PM"]
    if case.outcome == "opted_out":
        followup = run_call(graph, visit, "1", case.reply)
        assert followup["outcome"] == "suppressed" and followup["transcript"] == []


def test_hindi_confirmation_and_known_faq(store):
    graph = build_workflow(store)
    hindi = run_call(graph, f"{DATE}-V09", "1", DEMO[0].reply)
    assert hindi["outcome"] == "confirmed" and hindi["details"]["preferred_slot"] == "09-11"
    known = run_call(graph, f"{DATE}-V01", "1", DEMO[2].reply)
    assert known["outcome"] == "confirmed" and known["faq"]["source"] == "inspection"
    assert "₹299" in known["faq"]["answer"]
    assert retriever.invoke("What is the repair cost and inspection fee?")["source"] is None


def test_cancel_and_idempotent_waitlist_promotion(store):
    graph = build_workflow(store)
    visit = f"{DATE}-V10"
    token = uuid4()
    first = run_call(graph, visit, "2", run_id=token)
    repeated = run_call(graph, visit, "2", run_id=token)
    assert first["outcome"] == repeated["outcome"] == "cancelled"
    assert first["decisions"] == repeated["decisions"]
    assert len(store.schedule(DATE)) == 10
    assert len(store.audit.list(DATE)) == 1
    assert [row["name"] for row in store.waiting(DATE) if row["promoted_visit_id"]] == ["Tara Jain"]


def test_concurrent_requests_only_one_takes_last_slot(store):
    graph = build_workflow(store)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda n: run_call(
            graph, f"{DATE}-V{n:02}", "3", "Washer leaks; near the park; 1 to 3"), [1, 2]))
    assert sorted(result["outcome"] for result in results) == ["rescheduled", "slot_full"]
    schedule = store.schedule(DATE)
    assert len({(row["technician"], row["slot"]) for row in schedule}) == len(schedule)
    assert len(store.audit.list(DATE)) == 2


def test_audit_write_recovers_without_replaying_schedule(store, monkeypatch):
    graph = build_workflow(store)
    token = uuid4()

    def fail_write(_document):
        raise OSError("Mock audit store outage")

    with monkeypatch.context() as patch:
        patch.setattr(store.audit, "put", fail_write)
        output = run_call(graph, f"{DATE}-V10", "2", run_id=token)
        assert output["audit_pending"] and not store.audit.get(str(token))
    assert store.flush()
    assert store.audit.get(str(token))["outcome"] == "cancelled"
    assert len([row for row in store.waiting(DATE) if row["promoted_visit_id"]]) == 1


def test_extraction_error_reaches_review_and_strict_trace_fails(store):
    def error(_reply):
        raise TimeoutError("Simulated extraction timeout")

    extractor = RunnableLambda(error)
    result = run_call(build_workflow(store, extractor=extractor), f"{DATE}-V01", "1", "Mock reply")
    assert "model failed" in result["human_reason"]
    token = uuid4()
    graph = build_workflow(store, extractor=extractor, strict_errors=True)
    with pytest.raises(TimeoutError):
        run_call(graph, f"{DATE}-V02", "1", "Mock reply", run_id=token)
    assert store.audit.get(str(token)) is None


def test_examples_are_bilingual_and_valid():
    lines = (ROOT / "data" / "training.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    assert len(rows) == 10
    assert {row["language"] for row in rows} == {"hi", "en"}
    for row in rows:
        assert extract_local(row["input"]) == Details.model_validate(row["output"])
    with pytest.raises(ValidationError):
        Details(preferred_slot="maybe")
