"""Read-only roster preview. It selects rows and never inserts, updates, or deletes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from hr.roster import PREVIEW_STATUSES, classify_roster, load_roster


def assert_preview_database(path: Path) -> Path:
    resolved = path.resolve()
    token = str(resolved).lower().replace("\\", "/")
    if "azmus_erp" in token or "velcore" in token or resolved.suffix != ".db":
        raise RuntimeError("refusing preview on a production-like database")
    if not resolved.is_file():
        raise RuntimeError("preview database file is missing")
    return resolved


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def _ident(name: str) -> bool:
    return bool(name) and name.replace("_", "").isalnum()


def table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY 1"
        )
    ]
    counts = {}
    for name in names:
        if not _ident(name):
            continue
        counts[name] = connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
    return counts


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    if not _ident(table):
        return set()
    found = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    if not found:
        return set()
    return {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}


def _records(connection: sqlite3.Connection) -> list[dict]:
    records = []
    identity = _columns(connection, "user_identity_profiles")
    if {"employee_id", "full_name"} <= identity:
        position = "position" if "position" in identity else "''"
        for row in connection.execute(
            f'SELECT employee_id, full_name, {position} AS position FROM user_identity_profiles'
        ):
            if str(row["employee_id"] or "").strip():
                records.append({
                    "code": str(row["employee_id"]).strip(),
                    "full_name": row["full_name"] or "",
                    "position": row["position"] or "",
                    "kind": "identity",
                })
    profiles = _columns(connection, "attendance_profiles")
    if "hikvision_employee_no" in profiles:
        name = "name" if "name" in profiles else "''"
        for row in connection.execute(
            f'SELECT hikvision_employee_no, {name} AS name FROM attendance_profiles'
        ):
            if str(row["hikvision_employee_no"] or "").strip():
                records.append({
                    "code": str(row["hikvision_employee_no"]).strip(),
                    "full_name": row["name"] or "",
                    "position": "",
                    "kind": "device",
                })
    links = _columns(connection, "attendance_employee_links")
    if "hikvision_employee_no" in links:
        for row in connection.execute("SELECT hikvision_employee_no FROM attendance_employee_links"):
            if str(row["hikvision_employee_no"] or "").strip():
                records.append({
                    "code": str(row["hikvision_employee_no"]).strip(),
                    "full_name": "",
                    "position": "",
                    "kind": "device",
                })
    employees = _columns(connection, "hr_employees")
    if {"employee_code", "full_name"} <= employees:
        for row in connection.execute("SELECT employee_code, full_name FROM hr_employees"):
            if str(row["employee_code"] or "").strip():
                records.append({
                    "code": str(row["employee_code"]).strip(),
                    "full_name": row["full_name"] or "",
                    "position": "",
                    "kind": "employee",
                })
    return records


def preview_database(database_path: Path, roster_path: Path) -> dict:
    safe_path = assert_preview_database(database_path)
    connection = _connect(safe_path)
    try:
        before = table_counts(connection)
        classified = classify_roster(load_roster(roster_path), _records(connection))
        after = table_counts(connection)
    finally:
        connection.close()
    if before != after:
        raise RuntimeError("read-only preview changed table counts")
    counts = {status: sum(1 for row in classified if row["status"] == status) for status in PREVIEW_STATUSES}
    if sum(counts.values()) != len(classified):
        raise RuntimeError("preview status count does not equal the source row count")
    return {
        "total": len(classified),
        "counts": counts,
        "counts_sum": sum(counts.values()),
        "company_database_confirmed": False,
        "conclusion": "unverified_local_database",
        "import_blocked": True,
        "mapping_written": False,
        "database_unchanged": True,
        "tables_compared": len(before),
        "rows": classified,
    }
