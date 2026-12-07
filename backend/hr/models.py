"""HR profiles beside the existing user login and Hikvision attendance tables."""

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from database import Base


def utcnow():
    return datetime.utcnow()


class HrDepartment(Base):
    __tablename__ = "hr_departments"

    id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, nullable=False)
    name_source = Column(String(180), nullable=False)
    kind = Column(String(24), nullable=False, default="DEPARTMENT")
    responsible_name = Column(String(120), nullable=False, default="")
    mes_brigade_id = Column(Integer, ForeignKey("mes_terminal_brigades.id"), nullable=True, index=True)
    is_active = Column(Boolean, default=True, nullable=False)


class HrPosition(Base):
    __tablename__ = "hr_positions"

    id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, nullable=False)
    name_source = Column(String(180), nullable=False)
    normalized_key = Column(String(80), nullable=False, default="", index=True)
    description = Column(String(400), nullable=False, default="")
    is_active = Column(Boolean, default=True, nullable=False)


class HrEmployee(Base):
    __tablename__ = "hr_employees"

    id = Column(Integer, primary_key=True)
    employee_code = Column(String(64), unique=True, nullable=False, index=True)
    full_name = Column(String(200), nullable=False)
    phone = Column(String(40), nullable=False, default="")
    address = Column(String(255), nullable=False, default="")
    document_note = Column(String(255), nullable=False, default="")
    photo_url = Column(String(500), nullable=False, default="")
    position_id = Column(Integer, ForeignKey("hr_positions.id"), nullable=True)
    job_title = Column(String(120), nullable=False, default="")
    qualification = Column(String(80), nullable=False, default="")
    department_id = Column(Integer, ForeignKey("hr_departments.id"), nullable=True)
    mes_brigade_id = Column(Integer, ForeignKey("mes_terminal_brigades.id"), nullable=True, index=True)
    shift_rule_id = Column(Integer, ForeignKey("attendance_shift_rules.id"), nullable=True)
    hired_on = Column(String(10), nullable=False, default="")
    left_on = Column(String(10), nullable=False, default="")
    status = Column(String(24), nullable=False, default="DRAFT", index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    source = Column(String(24), nullable=False, default="MANUAL")
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class HrDeviceIdentity(Base):
    __tablename__ = "hr_device_identities"
    __table_args__ = (
        UniqueConstraint("device_key", "hikvision_employee_no", name="uq_hr_device_person"),
    )

    id = Column(Integer, primary_key=True)
    device_key = Column(String(64), nullable=False, index=True)
    hikvision_employee_no = Column(String(64), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=True, index=True)
    sync_status = Column(String(32), nullable=False, default="SEEN")
    last_seen_at = Column(String(32), nullable=False, default="")
    enrolled = Column(Boolean, default=False, nullable=False)


class HrPendingProfile(Base):
    __tablename__ = "hr_pending_profiles"
    __table_args__ = (
        UniqueConstraint("device_key", "hikvision_employee_no", name="uq_hr_pending_device_person"),
    )

    id = Column(Integer, primary_key=True)
    device_key = Column(String(64), nullable=False)
    device_name = Column(String(120), nullable=False, default="")
    hikvision_employee_no = Column(String(64), nullable=False, index=True)
    seen_name = Column(String(200), nullable=False, default="")
    first_seen_at = Column(String(32), nullable=False, default="")
    last_seen_at = Column(String(32), nullable=False, default="")
    event_count = Column(Integer, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="NEW", index=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=True)
    assignee = Column(String(100), nullable=False, default="")


class HrPendingSighting(Base):
    __tablename__ = "hr_pending_sightings"

    id = Column(Integer, primary_key=True)
    fingerprint = Column(String(80), unique=True, nullable=False)
    pending_id = Column(Integer, ForeignKey("hr_pending_profiles.id"), nullable=False, index=True)


class HrAssignment(Base):
    __tablename__ = "hr_assignments"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=False, index=True)
    department_id = Column(Integer, ForeignKey("hr_departments.id"), nullable=True)
    position_id = Column(Integer, ForeignKey("hr_positions.id"), nullable=True)
    job_title = Column(String(120), nullable=False, default="")
    mes_brigade_id = Column(Integer, ForeignKey("mes_terminal_brigades.id"), nullable=True)
    shift_rule_id = Column(Integer, ForeignKey("attendance_shift_rules.id"), nullable=True)
    valid_from = Column(String(10), nullable=False)
    valid_to = Column(String(10), nullable=False, default="")
    changed_by = Column(String(100), nullable=False, default="")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class HrDayMark(Base):
    __tablename__ = "hr_day_marks"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", name="uq_hr_day_mark"),
    )

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=False, index=True)
    work_date = Column(String(10), nullable=False, index=True)
    status = Column(String(24), nullable=False)


class HrAttendanceCorrection(Base):
    __tablename__ = "hr_attendance_corrections"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=False, index=True)
    work_date = Column(String(10), nullable=False)
    requested_time = Column(String(5), nullable=False, default="")
    reason = Column(Text, nullable=False, default="")
    evidence_note = Column(String(500), nullable=False, default="")
    status = Column(String(24), nullable=False, default="PENDING", index=True)
    requested_by = Column(String(100), nullable=False, default="")
    reviewed_by = Column(String(100), nullable=False, default="")
    reviewed_at = Column(DateTime, nullable=True)
    old_json = Column(Text, nullable=False, default="{}")
    new_json = Column(Text, nullable=False, default="{}")


class HrKpiDefinition(Base):
    __tablename__ = "hr_kpi_definitions"

    id = Column(Integer, primary_key=True)
    profession_key = Column(String(80), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    weight = Column(Integer, nullable=False, default=0)
    formula_note = Column(String(400), nullable=False, default="")
    min_samples = Column(Integer, nullable=False, default=1)
    period = Column(String(24), nullable=False, default="MONTH")
    source = Column(String(80), nullable=False, default="MES")
    is_active = Column(Boolean, default=True, nullable=False)


class HrKpiSnapshot(Base):
    __tablename__ = "hr_kpi_snapshots"
    __table_args__ = (
        UniqueConstraint("employee_id", "period_key", "profession_key", name="uq_hr_kpi_snapshot"),
    )

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=False, index=True)
    period_key = Column(String(16), nullable=False)
    profession_key = Column(String(80), nullable=False)
    score = Column(Integer, nullable=True)
    status = Column(String(32), nullable=False, default="INSUFFICIENT")
    formula_note = Column(Text, nullable=False, default="")
    sample_count = Column(Integer, nullable=False, default=0)


class HrAudit(Base):
    __tablename__ = "hr_audits"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("hr_employees.id"), nullable=True, index=True)
    action = Column(String(64), nullable=False)
    username = Column(String(100), nullable=False, default="")
    created_at = Column(DateTime, default=utcnow, nullable=False)
    old_json = Column(Text, nullable=False, default="{}")
    new_json = Column(Text, nullable=False, default="{}")
