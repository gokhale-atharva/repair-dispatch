CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    do_not_call INTEGER NOT NULL DEFAULT 0 CHECK (do_not_call IN (0, 1))
);
CREATE TABLE IF NOT EXISTS technicians (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visits (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    service_date TEXT NOT NULL,
    appliance TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedule (
    technician_id TEXT NOT NULL REFERENCES technicians(id),
    service_date TEXT NOT NULL,
    slot INTEGER NOT NULL CHECK (slot BETWEEN 0 AND 3),
    visit_id TEXT NOT NULL UNIQUE REFERENCES visits(id),
    PRIMARY KEY (technician_id, service_date, slot)
);
CREATE TABLE IF NOT EXISTS waitlist (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    service_date TEXT NOT NULL,
    appliance TEXT NOT NULL,
    preferred_slot INTEGER CHECK (preferred_slot BETWEEN 0 AND 3),
    position INTEGER NOT NULL,
    promoted_visit_id TEXT REFERENCES visits(id)
);
CREATE TABLE IF NOT EXISTS call_responses (
    id TEXT PRIMARY KEY,
    visit_id TEXT NOT NULL REFERENCES visits(id),
    key_pressed TEXT,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_outbox (
    id TEXT PRIMARY KEY REFERENCES call_responses(id),
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dispatch_lock (
    id INTEGER PRIMARY KEY
);
INSERT INTO dispatch_lock (id) VALUES (1) ON CONFLICT DO NOTHING;
