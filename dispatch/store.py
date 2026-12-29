import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from dispatch.domain import CUSTOMERS, SLOT_IDS, SLOTS, TECHNICIANS

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_SQL = """
    SELECT s.service_date, t.name AS technician, s.slot, v.id AS visit_id,
           c.name AS customer, v.appliance, v.status
    FROM schedule s
    JOIN technicians t ON t.id = s.technician_id
    JOIN visits v ON v.id = s.visit_id
    JOIN customers c ON c.id = v.customer_id
    WHERE s.service_date = ?
    ORDER BY t.name, s.slot
"""
HUMAN_FILTER = {"human_reason": {"$type": "string"}}


class Database:
    def __init__(self, dsn, local_path):
        self.dsn = dsn
        self.local_path = local_path

    @contextmanager
    def connect(self):
        if self.dsn:
            with psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=4) as conn:
                yield conn
            return
        self.local_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.local_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def execute(self, conn, sql, *values):
        return conn.execute(sql.replace("?", "%s") if self.dsn else sql, values)

    def rows(self, conn, sql, *values):
        return [dict(row) for row in self.execute(conn, sql, *values).fetchall()]

    def initialize(self):
        with self.connect() as conn:
            for statement in (ROOT / "schema.sql").read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    self.execute(conn, statement)


class Audit:
    def __init__(self, uri, path):
        self.path = path
        self.client = MongoClient(uri, serverSelectionTimeoutMS=2500) if uri else None
        self.collection = self.client[os.getenv("DISPATCH_MONGO_DB", "repair_dispatch")].calls if uri else None

    def put(self, payload):
        run_id = payload["run_id"]
        if self.collection is not None:
            self.collection.replace_one({"_id": run_id}, {"_id": run_id, **payload}, upsert=True)
            return
        self.path.mkdir(parents=True, exist_ok=True)
        temporary = self.path / f"{uuid4().hex}.tmp"
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path / f"{run_id}.json")

    def list(self, service_date, *, human_only=False):
        if self.collection is not None:
            query = {"service_date": service_date, **(HUMAN_FILTER if human_only else {})}
            return list(self.collection.find(query, {"_id": 0}).sort("created_at", -1))
        docs = [json.loads(path.read_text(encoding="utf-8")) for path in self.path.glob("*.json")]
        return sorted(
            (doc for doc in docs if doc["service_date"] == service_date
             and (not human_only or doc.get("human_reason"))),
            key=lambda doc: doc["created_at"], reverse=True,
        )

    def get(self, run_id):
        if self.collection is not None:
            return self.collection.find_one({"_id": run_id}, {"_id": 0})
        path = self.path / f"{run_id}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


class Store:
    def __init__(self, dsn=None, mongo=None, local_dir=None):
        local_dir = Path(local_dir or os.getenv("DISPATCH_RUNTIME", ROOT / ".runtime"))
        self.db = Database(dsn, local_dir / "dispatch.sqlite")
        self.audit = Audit(mongo, local_dir / "audit")
        self.read = self.db.rows
        self.write = self.db.execute
        self.db.initialize()

    @classmethod
    def from_env(cls):
        if os.getenv("DISPATCH_LOCAL") == "1":
            return cls()
        return cls(os.getenv("DISPATCH_POSTGRES"), os.getenv("DISPATCH_MONGO"))

    @property
    def mode(self):
        return f"{'PostgreSQL' if self.db.dsn else 'SQLite'} + {'MongoDB' if self.audit.client else 'local documents'}"

    def seed(self, service_date):
        with self.db.connect() as conn:
            self.write(conn, "UPDATE dispatch_lock SET id=id WHERE id=1")
            if self.read(conn, "SELECT id FROM visits WHERE service_date=? LIMIT 1", service_date):
                return
            for i, name in enumerate(TECHNICIANS, 1):
                self.write(conn, "INSERT INTO technicians VALUES (?, ?) ON CONFLICT DO NOTHING", f"T{i}", name)
            for i, (name, appliance) in enumerate(CUSTOMERS, 1):
                customer = f"C{i:02}"
                self.write(conn, "INSERT INTO customers (id,name) VALUES (?, ?) ON CONFLICT DO NOTHING", customer, name)
                if i <= 10:
                    visit = f"{service_date}-V{i:02}"
                    tech, slot = divmod(i - 1, len(SLOTS))
                    self.write(conn, "INSERT INTO visits VALUES (?, ?, ?, ?, 'booked')", visit, customer, service_date, appliance)
                    self.write(conn, "INSERT INTO schedule VALUES (?, ?, ?, ?)", f"T{tech+1}", service_date, slot, visit)
                else:
                    preference = None if i < 13 else i - 12
                    self.write(conn, "INSERT INTO waitlist VALUES (?, ?, ?, ?, ?, ?, NULL)",
                               f"{service_date}-W{i-10}", customer, service_date, appliance, preference, i - 10)

    def visits(self, service_date):
        with self.db.connect() as conn:
            return self.read(conn, """
                SELECT v.id, v.status, v.appliance, c.name, c.do_not_call, s.slot, t.name AS technician
                FROM visits v JOIN customers c ON c.id=v.customer_id
                LEFT JOIN schedule s ON s.visit_id=v.id
                LEFT JOIN technicians t ON t.id=s.technician_id
                WHERE v.service_date=? ORDER BY v.id
            """, service_date)

    def schedule(self, service_date):
        with self.db.connect() as conn:
            return self.read(conn, SCHEDULE_SQL, service_date)

    def waiting(self, service_date):
        with self.db.connect() as conn:
            return self.read(conn, """
                SELECT c.name, w.appliance, w.preferred_slot, w.promoted_visit_id
                FROM waitlist w JOIN customers c ON c.id=w.customer_id
                WHERE w.service_date=? ORDER BY w.position
            """, service_date)

    def opted_out(self, visit_id):
        with self.db.connect() as conn:
            rows = self.read(conn, """
                SELECT c.do_not_call FROM visits v JOIN customers c ON c.id=v.customer_id WHERE v.id=?
            """, visit_id)
            return bool(rows and rows[0]["do_not_call"])

    def _fill(self, conn, current, service_date, decisions):
        if not current:
            return
        candidates = self.read(conn, """
            SELECT w.* FROM waitlist w JOIN customers c ON c.id=w.customer_id
            WHERE w.service_date=? AND w.promoted_visit_id IS NULL AND c.do_not_call=0
              AND (w.preferred_slot IS NULL OR w.preferred_slot=?)
            ORDER BY w.position, w.id LIMIT 1
        """, service_date, current["slot"])
        if candidates:
            entry = candidates[0]
            visit_id = f"{entry['id']}-visit"
            self.write(conn, "INSERT INTO visits VALUES (?, ?, ?, ?, 'waitlist_assigned')",
                       visit_id, entry["customer_id"], service_date, entry["appliance"])
            self.write(conn, "INSERT INTO schedule VALUES (?, ?, ?, ?)",
                       current["technician_id"], service_date, current["slot"], visit_id)
            self.write(conn, "UPDATE waitlist SET promoted_visit_id=? WHERE id=?", visit_id, entry["id"])
            decisions.append({"action": "waitlist_assigned", "reason": "Assigned the released slot to the first eligible waitlisted customer.", "visit_id": visit_id})

    def apply(self, state):
        with self.db.connect() as conn:
            # One short, transactional scheduling lock for this small dispatch demo.
            self.write(conn, "UPDATE dispatch_lock SET id=id WHERE id=1")
            saved = self.read(conn, "SELECT id FROM call_responses WHERE id=?", state["run_id"])
            if not saved:
                payload = self._decide(conn, state)
                self.write(conn, "INSERT INTO call_responses VALUES (?, ?, ?, ?, ?, ?)", payload["run_id"],
                           payload["visit_id"], payload["key"], payload["outcome"],
                           payload["decisions"][0]["reason"], payload["created_at"])
                self.write(conn, "INSERT INTO audit_outbox VALUES (?, ?)", payload["run_id"], json.dumps(payload))
            else:
                pending = self.read(conn, "SELECT payload FROM audit_outbox WHERE id=?", state["run_id"])
                payload = json.loads(pending[0]["payload"]) if pending else None
        if payload is None:
            payload = self.audit.get(state["run_id"])
            if payload is None:
                raise RuntimeError("The recorded call's audit document is missing.")
        return {**payload, "audit_pending": not self.flush(state["run_id"])}

    def flush(self, run_id=None):
        with self.db.connect() as conn:
            pending = self.read(conn, "SELECT id,payload FROM audit_outbox WHERE id=?", run_id) if run_id else self.read(conn, "SELECT id,payload FROM audit_outbox")
        try:
            for row in pending:
                self.audit.put(json.loads(row["payload"]))
                with self.db.connect() as conn:
                    self.write(conn, "DELETE FROM audit_outbox WHERE id=?", row["id"])
        except (OSError, PyMongoError):
            return False
        return True

    def _decide(self, conn, state):
        visit_id = state["visit_id"]
        visit = self.read(conn, """
            SELECT v.*, c.do_not_call FROM visits v JOIN customers c ON c.id=v.customer_id WHERE v.id=?
        """, visit_id)[0]
        date = visit["service_date"]
        slots = self.read(conn, "SELECT technician_id,slot FROM schedule WHERE visit_id=?", visit_id)
        current = slots[0] if slots else None
        details = state.get("details") or {}
        action, reason = state["request"], state["decisions"][0]["reason"]
        human_reason = state.get("human_reason")
        additions = []
        alternatives = []
        transcript = list(state["transcript"])

        if visit["do_not_call"] and action != "suppressed":
            action, reason, human_reason = "suppressed", "Skipped because this customer has opted out of calls.", None
            transcript = []
        elif details.get("do_not_call"):
            self.write(conn, "UPDATE customers SET do_not_call=1 WHERE id=?", visit["customer_id"])

        if action == "cancelled" and current:
            self.write(conn, "DELETE FROM schedule WHERE visit_id=?", visit_id)
            self.write(conn, "UPDATE visits SET status=? WHERE id=?", action, visit_id)
            self._fill(conn, current, date, additions)
        elif action in {"confirmed", "rescheduled", "unconfirmed", "needs_human"} and current:
            target = details.get("preferred_slot")
            if target and (action == "rescheduled" or (action == "confirmed" and SLOT_IDS[current["slot"]] != target)):
                requested = SLOT_IDS.index(target)
                open_slots = self.read(conn, """
                    SELECT t.id AS technician_id, slots.slot
                    FROM technicians t CROSS JOIN
                        (SELECT 0 AS slot UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) slots
                    LEFT JOIN schedule s ON s.technician_id=t.id AND s.slot=slots.slot AND s.service_date=?
                    WHERE s.visit_id IS NULL ORDER BY slots.slot,t.id
                """, date)
                match = next((slot for slot in open_slots if slot["slot"] == requested), None)
                if requested == current["slot"]:
                    action, reason = "confirmed", "The customer's requested window matches the existing booking."
                elif match:
                    action, reason = "rescheduled", "Moved the visit to an available technician in the requested window."
                    self.write(conn, "UPDATE schedule SET technician_id=?,slot=? WHERE visit_id=?",
                               match["technician_id"], requested, visit_id)
                    self._fill(conn, current, date, additions)
                else:
                    alternatives = [SLOTS[i] for i in sorted({slot["slot"] for slot in open_slots})]
                    action = "slot_full"
                    reason = "The requested window is full. The previous slot stays reserved during follow-up."
                    human_reason = reason if not alternatives else None
            status = {"slot_full": "pending_reschedule"}.get(action, action)
            self.write(conn, "UPDATE visits SET status=? WHERE id=?", status, visit_id)
        elif action in {"confirmed", "rescheduled", "cancelled"} and not current:
            action, reason = "needs_human", "The visit no longer has a slot. Dispatch must review the request."
            human_reason = reason

        response = {
            "confirmed": "Your visit is confirmed.",
            "cancelled": "Your visit is cancelled.",
            "opted_out": "We’ve recorded your request to stop future calls.",
        }.get(action)
        if action == "rescheduled":
            response = f"Your visit is moved to {SLOTS[SLOT_IDS.index(details['preferred_slot'])]}."
        if action == "slot_full":
            response = ("That window is full. Available alternatives: " + ", ".join(alternatives)) if alternatives else "Dispatch will help find another time."
        if action == "needs_human":
            response = "I’ll pass this to dispatch for review."
        if human_reason and details.get("do_not_call") and action != "suppressed":
            response = "We’ve stopped future calls and passed this to dispatch for review."
        if response:
            transcript.append({"speaker": "agent", "text": response})
        return {
            "run_id": state["run_id"], "visit_id": visit_id, "service_date": date, "key": state.get("key"),
            "created_at": datetime.now(UTC).isoformat(), "outcome": action, "human_reason": human_reason,
            "transcript": transcript, "details": state.get("details"), "faq": state.get("faq"),
            "source": state.get("source", "Call routing"), "alternatives": alternatives,
            "decisions": [{"action": action, "reason": reason}, *additions],
        }
