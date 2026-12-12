CREATE TABLE IF NOT EXISTS generations (
    generation TEXT PRIMARY KEY,
    row_id TEXT NOT NULL,
    parent_generation TEXT,
    payload TEXT NOT NULL,
    payload_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_generation
ON generations(active) WHERE active = 1;
CREATE TABLE IF NOT EXISTS plans (
    plan_id TEXT PRIMARY KEY,
    generation TEXT NOT NULL,
    row_id TEXT NOT NULL,
    strategy TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS work_orders (
    order_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    row_id TEXT NOT NULL,
    rack_id TEXT NOT NULL,
    action TEXT NOT NULL,
    capacity_kw TEXT NOT NULL,
    status TEXT NOT NULL,
    claim_receipt TEXT,
    claimed_by TEXT,
    completion_note TEXT,
    FOREIGN KEY(generation) REFERENCES generations(generation)
);
