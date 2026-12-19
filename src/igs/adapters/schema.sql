-- Spec §8. Every table has a natural key; every write is an insert-or-ignore or an upsert on it.
-- INTEGER PRIMARY KEY without AUTOINCREMENT: no sqlite_sequence, so dumps stay identical across runs.
-- Money is integer cents (*_usd_cents). Raw columns hold the value as received, empty string included.

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    dedup_key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    email_raw TEXT NOT NULL,
    email_norm TEXT,
    phone_norm TEXT
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    customer_id INTEGER REFERENCES customers (id),
    name_raw TEXT NOT NULL,
    trip TEXT NOT NULL,
    trip_date TEXT,
    amount_usd_cents INTEGER,
    amount_raw TEXT NOT NULL,
    source_status TEXT NOT NULL,
    status TEXT NOT NULL
);

-- booking_id has no foreign key: orphan payments are stored and flagged.
-- amount_usd_cents is nullable: a malformed notice is still stored (raw_json keeps it) and flagged.
CREATE TABLE IF NOT EXISTS payment_events (
    event_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    amount_usd_cents INTEGER,
    provider_status TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    outcome TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    text TEXT NOT NULL,
    category TEXT,
    intents TEXT,
    confidence REAL,
    reason TEXT,
    classifier TEXT
);

-- status: 'resolved' means a person decided; 'auto_closed' means the program stopped
-- raising it (a raised auto_closed item reopens). A database created before
-- 'auto_closed' existed keeps the old CHECK: run with --reset once.
CREATE TABLE IF NOT EXISTS review_items (
    id INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_ref TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    details TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'auto_closed')),
    UNIQUE (entity_type, entity_ref, reason_code)
);
