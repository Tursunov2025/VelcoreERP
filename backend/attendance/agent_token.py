"""ERP-managed attendance agent tokens. Only the SHA-256 hash is stored."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime

from sqlalchemy.orm import Session

from attendance.models import AttendanceAgentToken
from services.audit import log_action

TOKEN_BYTES = 32
PREFIX_LEN = 8


def generate_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_prefix(token: str) -> str:
    return token[:PREFIX_LEN]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def legacy_env_configured() -> bool:
    return bool(os.getenv("ATTENDANCE_AGENT_TOKEN"))


def active_tokens(db: Session) -> list[AttendanceAgentToken]:
    return (
        db.query(AttendanceAgentToken)
        .filter(AttendanceAgentToken.revoked_at.is_(None))
        .order_by(AttendanceAgentToken.id.desc())
        .all()
    )


def latest_token(db: Session) -> AttendanceAgentToken | None:
    return db.query(AttendanceAgentToken).order_by(AttendanceAgentToken.id.desc()).first()


def status_view(db: Session) -> dict:
    row = latest_token(db)
    active = next(iter(active_tokens(db)), None)
    return {
        "configured": active is not None or legacy_env_configured(),
        "created_at": _iso(row.created_at) if row else None,
        "created_by": row.created_by if row else "",
        "last_used_at": _iso(row.last_used_at) if row else None,
        "revoked_at": _iso(row.revoked_at) if row else None,
        "token_prefix": row.token_prefix if row else "",
        "legacy_env_configured": legacy_env_configured(),
    }


def _insert(db: Session, username: str) -> tuple[AttendanceAgentToken, str]:
    raw = generate_token()
    row = AttendanceAgentToken(
        token_hash=hash_token(raw),
        token_prefix=token_prefix(raw),
        created_by=username,
        created_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row, raw


def create_token(db: Session, username: str) -> dict:
    if active_tokens(db):
        raise ValueError("agent_token_exists")
    row, raw = _insert(db, username)
    log_action(
        db,
        username,
        "attendance.agent_token_created",
        "attendance_agent_token",
        row.id,
        f'{{"token_prefix":"{row.token_prefix}"}}',
    )
    return {"token": raw, **status_view(db)}


def rotate_token(db: Session, username: str) -> dict:
    now = datetime.utcnow()
    for row in active_tokens(db):
        row.revoked_at = now
    row, raw = _insert(db, username)
    log_action(
        db,
        username,
        "attendance.agent_token_rotated",
        "attendance_agent_token",
        row.id,
        f'{{"token_prefix":"{row.token_prefix}"}}',
    )
    return {"token": raw, **status_view(db)}


def revoke_token(db: Session, username: str) -> dict:
    rows = active_tokens(db)
    if not rows:
        raise ValueError("agent_token_missing")
    now = datetime.utcnow()
    for row in rows:
        row.revoked_at = now
        log_action(
            db,
            username,
            "attendance.agent_token_revoked",
            "attendance_agent_token",
            row.id,
            f'{{"token_prefix":"{row.token_prefix}"}}',
        )
    return status_view(db)


def accept_bearer(db: Session, token: str) -> bool:
    if not token:
        return False
    digest = hash_token(token)
    for row in active_tokens(db):
        if hmac.compare_digest(row.token_hash, digest):
            row.last_used_at = datetime.utcnow()
            db.commit()
            return True
    expected = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if expected and hmac.compare_digest(expected, token):
        return True
    return False
