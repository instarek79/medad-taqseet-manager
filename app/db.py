import sqlite3
from pathlib import Path

from flask import current_app, g
from werkzeug.security import generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    national_id TEXT DEFAULT '',
    address TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS contracts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'other',
    item_name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    model TEXT DEFAULT '',
    ram TEXT DEFAULT '',
    storage TEXT DEFAULT '',
    serial_number TEXT DEFAULT '',
    original_price REAL NOT NULL DEFAULT 0 CHECK(original_price >= 0),
    total_amount REAL NOT NULL CHECK(total_amount >= 0),
    down_payment REAL NOT NULL DEFAULT 0 CHECK(down_payment >= 0),
    installment_count INTEGER NOT NULL CHECK(installment_count > 0),
    start_date TEXT NOT NULL,
    notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES clients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS installments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER NOT NULL,
    installment_no INTEGER NOT NULL,
    due_date TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount >= 0),
    paid_amount REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    paid_at TEXT,
    FOREIGN KEY(contract_id) REFERENCES contracts(id) ON DELETE CASCADE,
    UNIQUE(contract_id, installment_no)
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    installment_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK(amount > 0),
    payment_date TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'cash',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(installment_id) REFERENCES installments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_clients_name ON clients(name);
CREATE INDEX IF NOT EXISTS idx_clients_phone ON clients(phone);
CREATE INDEX IF NOT EXISTS idx_installments_due_date ON installments(due_date);
CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(payment_date);
"""


def database_path():
    path = Path(current_app.config["DATABASE"])
    if not path.is_absolute():
        path = Path(current_app.root_path).parent / path
    return path


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(database_path())
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    existing_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(contracts)").fetchall()
    }
    migrations = {
        "item_type": "ALTER TABLE contracts ADD COLUMN item_type TEXT NOT NULL DEFAULT 'other'",
        "brand": "ALTER TABLE contracts ADD COLUMN brand TEXT DEFAULT ''",
        "model": "ALTER TABLE contracts ADD COLUMN model TEXT DEFAULT ''",
        "ram": "ALTER TABLE contracts ADD COLUMN ram TEXT DEFAULT ''",
        "storage": "ALTER TABLE contracts ADD COLUMN storage TEXT DEFAULT ''",
        "serial_number": "ALTER TABLE contracts ADD COLUMN serial_number TEXT DEFAULT ''",
        "original_price": "ALTER TABLE contracts ADD COLUMN original_price REAL NOT NULL DEFAULT 0",
    }
    for column, statement in migrations.items():
        if column not in existing_columns:
            db.execute(statement)
    client_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(clients)").fetchall()
    }
    if "identity_image" not in client_columns:
        db.execute("ALTER TABLE clients ADD COLUMN identity_image TEXT DEFAULT ''")
    db.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("payment_password", generate_password_hash("1234")),
    )
    db.commit()


def get_setting(key, default=None):
    row = get_db().execute(
        "SELECT value FROM settings WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    db = get_db()
    db.execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = CURRENT_TIMESTAMP
        """,
        (key, value),
    )
    db.commit()
