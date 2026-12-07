"""Attendance tables. Employees stay on the existing users / user_identity_profiles models."""

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from database import Base


def utcnow():
    return datetime.utcnow()


class AttendanceDevice(Base):
    __tablename__ = "attendance_devices"

    id = Column(Integer, primary_key=True)
    device_key = Column(String(64), unique=True, nullable=False)
    ip = Column(String(64), nullable=False)
    role = Column(String(16), nullable=False)
    model = Column(String(64), default="")
    firmware = Column(String(64), default="")
    auth_state = Column(String(64), default="unverified")
    last_sync_at = Column(DateTime, nullable=True)
    last_status = Column(String(64), default="never")
    last_error = Column(String(500), default="")
    name = Column(String(120), default="")
    port = Column(Integer, default=80)
    protocol = Column(String(8), default="http")
    username_encrypted = Column(Text, default="")
    password_encrypted = Column(Text, default="")
    probe_path = Column(String(160), default="/ISAPI/System/deviceInfo")
    enabled = Column(Boolean, default=True)
    sync_interval_seconds = Column(Integer, default=60)
    connection_status = Column(String(64), default="never")
    last_contact_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class AttendanceEmployeeLink(Base):
    __tablename__ = "attendance_employee_links"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    hikvision_employee_no = Column(String(64), unique=True, nullable=False)
    link_source = Column(String(32), default="")
    status = Column(String(32), default="needs_review", index=True)
    review_reason = Column(String(160), default="")
    confirmed_by = Column(String(100), default="")
    confirmed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class AttendanceProfile(Base):
    __tablename__ = "attendance_profiles"

    id = Column(Integer, primary_key=True)
    hikvision_employee_no = Column(String(64), unique=True, nullable=False)
    name = Column(String(200), default="")
    user_type = Column(String(64), default="")
    valid_json = Column(Text, default="")
    extra_json = Column(Text, default="{}")
    profile_photo_sha = Column(String(64), default="")
    profile_photo_stored = Column(Boolean, default=False)
    seen_device_keys = Column(String(200), default="")
    name_conflict = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class AttendanceCard(Base):
    __tablename__ = "attendance_cards"
    __table_args__ = (
        UniqueConstraint("hikvision_employee_no", "card_no", "device_key", name="uq_attendance_card_device"),
    )

    id = Column(Integer, primary_key=True)
    hikvision_employee_no = Column(String(64), nullable=False, index=True)
    card_no = Column(String(64), nullable=False)
    card_type = Column(String(64), default="")
    card_status = Column(String(64), default="")
    device_key = Column(String(64), default="")


class AttendanceEvent(Base):
    __tablename__ = "attendance_events"
    __table_args__ = (
        UniqueConstraint("source_device_id", "serial_no", name="uq_attendance_device_serial"),
    )

    id = Column(Integer, primary_key=True)
    fingerprint = Column(String(64), unique=True, nullable=False)
    source_device_id = Column(String(64), nullable=False, index=True)
    device_ip = Column(String(64), nullable=False)
    device_role = Column(String(16), nullable=False)
    serial_no = Column(Integer, nullable=True)
    hikvision_employee_no = Column(String(64), default="", index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    event_time_tashkent = Column(String(32), nullable=False)
    event_date_tashkent = Column(String(10), nullable=False, index=True)
    major = Column(Integer, nullable=True)
    minor = Column(Integer, nullable=True)
    verification_raw = Column(String(80), default="")
    verification_kind = Column(String(32), default="raw")
    attendance_status_raw = Column(String(80), default="")
    direction = Column(String(16), default="unknown")
    direction_source = Column(String(32), default="")
    review_flag = Column(String(80), default="", index=True)
    shift_calculation_pending = Column(Boolean, default=False)
    picture_sha = Column(String(64), default="")
    raw_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class AttendancePhoto(Base):
    __tablename__ = "attendance_photos"

    id = Column(Integer, primary_key=True)
    sha256 = Column(String(64), unique=True, nullable=False)
    kind = Column(String(16), nullable=False)
    event_fingerprint = Column(String(64), default="", index=True)
    hikvision_employee_no = Column(String(64), default="", index=True)
    mime = Column(String(64), default="")
    size = Column(Integer, default=0)
    stored = Column(Boolean, default=False)
    storage_reason = Column(String(64), default="")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class AttendanceShiftRule(Base):
    __tablename__ = "attendance_shift_rules"

    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False)
    start_hhmm = Column(String(5), nullable=False)
    end_hhmm = Column(String(5), nullable=False)
    timezone = Column(String(64), default="Asia/Tashkent", nullable=False)
    active = Column(Boolean, default=True)
    break_minutes = Column(Integer, default=0, nullable=False)
    grace_minutes = Column(Integer, default=0, nullable=False)
    early_leave_grace_minutes = Column(Integer, default=0, nullable=False)
    night_shift = Column(Boolean, default=False, nullable=False)
    weekdays = Column(String(32), default="1,2,3,4,5", nullable=False)


class AttendanceAgentReport(Base):
    __tablename__ = "attendance_agent_reports"

    id = Column(Integer, primary_key=True)
    device_key = Column(String(64), unique=True, nullable=False)
    host = Column(String(64), default="")
    role = Column(String(16), default="")
    status = Column(String(64), default="never")
    last_error = Column(String(500), default="")
    reported_at = Column(DateTime, nullable=True)
    details_json = Column(Text, default="{}")


class AttendanceAgentToken(Base):
    __tablename__ = "attendance_agent_tokens"

    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    token_prefix = Column(String(12), nullable=False, default="")
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by = Column(String(100), default="")
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)


class AttendanceReview(Base):
    __tablename__ = "attendance_reviews"

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    actor = Column(String(100), default="")
    action = Column(String(80), nullable=False)
    entity_type = Column(String(40), default="")
    entity_key = Column(String(80), default="")
    details = Column(Text, default="")
