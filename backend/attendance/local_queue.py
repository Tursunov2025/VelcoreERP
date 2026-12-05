"""Office-side queue. It is not the production database."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalQueue:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.photos = self.root / "photos"
        self.photos.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "queue.sqlite"
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS profiles (
                    employee_no TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    fingerprint TEXT PRIMARY KEY,
                    serial_no INTEGER,
                    employee_no TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS photos (
                    sha256 TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    picture_url TEXT,
                    content_type TEXT,
                    size INTEGER,
                    local_path TEXT,
                    production_status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS errors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    message TEXT NOT NULL,
                    attempts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS heartbeat (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    seen_at TEXT NOT NULL,
                    status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS device_status (
                    device_id TEXT PRIMARY KEY,
                    host TEXT NOT NULL,
                    role TEXT NOT NULL,
                    seen_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    last_error TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS device_cursor (
                    device_id TEXT PRIMARY KEY,
                    last_serial INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(events)").fetchall()}
            if "pushed" not in columns:
                conn.execute("ALTER TABLE events ADD COLUMN pushed INTEGER NOT NULL DEFAULT 0")

    def heartbeat_device(self, device_id: str, host: str, role: str, status: str, last_error: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO device_status (device_id, host, role, seen_at, status, last_error)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    host = excluded.host,
                    role = excluded.role,
                    seen_at = excluded.seen_at,
                    status = excluded.status,
                    last_error = excluded.last_error
                """,
                (device_id, host, role, _now(), status, last_error[:500]),
            )

    def device_statuses(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT device_id, host, role, seen_at, status, last_error FROM device_status ORDER BY device_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_event_time(self, device_id: str) -> str | None:
        """Read the newest stored punch time. Does not update the queue."""
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT json_extract(payload, '$.time') AS event_time
                    FROM events
                    WHERE json_extract(payload, '$.source_device_id') = ?
                      AND json_extract(payload, '$.time') IS NOT NULL
                    ORDER BY event_time DESC
                    LIMIT 1
                    """,
                    (device_id,),
                ).fetchone()
        except sqlite3.Error:
            return None
        if row is None or not row["event_time"]:
            return None
        return str(row["event_time"])

    def last_serial(self, device_id: str) -> int | None:
        with self._connect() as conn:
            row = conn.execute("SELECT last_serial FROM device_cursor WHERE device_id = ?", (device_id,)).fetchone()
        return None if row is None else int(row["last_serial"])

    def note_serial(self, device_id: str, serial_no: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO device_cursor (device_id, last_serial, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    last_serial = CASE WHEN excluded.last_serial > device_cursor.last_serial THEN excluded.last_serial ELSE device_cursor.last_serial END,
                    updated_at = excluded.updated_at
                """,
                (device_id, int(serial_no), _now()),
            )

    def pending_events(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT fingerprint, payload FROM events WHERE pushed = 0 ORDER BY created_at"
            ).fetchall()
        return [{"fingerprint": row["fingerprint"], "payload": json.loads(row["payload"])} for row in rows]

    def mark_pushed(self, fingerprints: list[str]) -> None:
        if not fingerprints:
            return
        with self._connect() as conn:
            conn.executemany("UPDATE events SET pushed = 1 WHERE fingerprint = ?", [(item,) for item in fingerprints])

    def heartbeat(self, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO heartbeat (id, seen_at, status) VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET seen_at = excluded.seen_at, status = excluded.status
                """,
                (_now(), status),
            )

    def remember_profile(self, device_key: str, profile: dict) -> None:
        employee = str(profile.get("employeeNo") or "")
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM profiles WHERE employee_no = ?", (employee,)).fetchone()
            merged = dict(profile)
            devices = {device_key}
            if row:
                previous = json.loads(row["payload"])
                cards = {str(card.get("cardNo") or ""): card for card in previous.get("cards") or []}
                for card in profile.get("cards") or []:
                    cards[str(card.get("cardNo") or "")] = card
                devices.update(previous.get("devices") or [])
                merged = {**previous, **profile, "cards": list(cards.values())}
            merged["devices"] = sorted(devices)
            conn.execute(
                """
                INSERT INTO profiles (employee_no, payload, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(employee_no) DO UPDATE SET payload = excluded.payload, updated_at = excluded.updated_at
                """,
                (employee, json.dumps(merged, ensure_ascii=False), _now()),
            )

    def replace_profiles(self, profiles: list[dict]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM profiles")
            conn.executemany(
                "INSERT INTO profiles (employee_no, payload, updated_at) VALUES (?, ?, ?)",
                [
                    (str(profile.get("employeeNo") or ""), json.dumps(profile, ensure_ascii=False), _now())
                    for profile in profiles
                ],
            )

    def profile_payloads(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload FROM profiles").fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def remember_event(self, fingerprint: str, serial_no: int | None, employee_no: str, payload: dict) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO events (fingerprint, serial_no, employee_no, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                (fingerprint, serial_no, employee_no, json.dumps(payload, ensure_ascii=False), _now()),
            )
            return cur.rowcount == 1

    def remember_photo(
        self,
        sha256: str,
        fingerprint: str,
        picture_url: str,
        content: bytes,
        content_type: str,
        production_status: str,
    ) -> bool:
        target = self.photos / f"{sha256}.jpg"
        created = not target.exists()
        if created:
            target.write_bytes(content)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO photos
                    (sha256, fingerprint, picture_url, content_type, size, local_path, production_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sha256, fingerprint, picture_url, content_type, len(content), str(target), production_status, _now()),
            )
        return created

    def log_error(self, operation: str, message: str, attempts: int) -> None:
        safe = message.replace("\n", " ")[:500]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO errors (created_at, operation, message, attempts) VALUES (?, ?, ?, ?)",
                (_now(), operation, safe, attempts),
            )

    def counts(self) -> dict:
        with self._connect() as conn:
            events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            photos = conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
            errors = conn.execute("SELECT COUNT(*) FROM errors").fetchone()[0]
            beat = conn.execute("SELECT seen_at, status FROM heartbeat WHERE id = 1").fetchone()
        return {
            "events": events,
            "photos": photos,
            "errors": errors,
            "heartbeat_at": beat["seen_at"] if beat else None,
            "heartbeat_status": beat["status"] if beat else None,
        }
