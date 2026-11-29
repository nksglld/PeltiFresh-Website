import os
import sqlite3
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "peltifresh.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    # 1. Users & Admins
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 2. Admin Threshold & Hysteresis Settings (single row, id = 1)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            temp_min REAL NOT NULL DEFAULT 10.0,
            temp_max REAL NOT NULL DEFAULT 13.0,
            cool_on REAL NOT NULL DEFAULT 13.0,
            cool_off REAL NOT NULL DEFAULT 10.5,
            last_saved TEXT NOT NULL DEFAULT '--/--'
        )
    """)

    # 3. Mango Storage Batches (slots 1 to 4 while active)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS batches (
            id TEXT PRIMARY KEY,
            slot INTEGER,
            user_id INTEGER,
            mangos INTEGER NOT NULL DEFAULT 5,
            date_in TEXT NOT NULL,
            initial_weight REAL NOT NULL,
            previous_weight REAL NOT NULL,
            current_weight REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
        )
    """)

    # 4. Weight Update History (Dashboard Batch Log)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS batch_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recorded_at TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            slot INTEGER,
            weight_last REAL NOT NULL,
            weight_latest REAL NOT NULL,
            FOREIGN KEY (batch_id) REFERENCES batches (id) ON DELETE CASCADE
        )
    """)

    # 5. Chamber Temperature & Door Sensor Readings (ESP32 + RTC)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sensor_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recorded_at TEXT NOT NULL,
            temperature REAL NOT NULL,
            door_open INTEGER NOT NULL DEFAULT 0
        )
    """)

    # Seed default threshold settings if empty
    cur.execute("""
        INSERT OR IGNORE INTO settings (id, temp_min, temp_max, cool_on, cool_off, last_saved)
        VALUES (1, 10.0, 13.0, 13.0, 10.5, '--/--')
    """)

    # Seed a default Admin account if no admin exists yet
    admin_exists = cur.execute(
        "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()

    if not admin_exists:
        cur.execute(
            """
            INSERT INTO users (name, email, password_hash, role, active)
            VALUES (?, ?, ?, 'admin', 1)
            """,
            ("Admin", "admin@peltifresh.local", generate_password_hash("admin123")),
        )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at: {DB_PATH}")