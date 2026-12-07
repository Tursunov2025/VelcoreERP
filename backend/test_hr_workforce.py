"""HR workforce checks. They refuse any production database and never call run_migrations."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.pop("AZMUS_ENV_FILE", None)
TEST_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.replace(chr(92), '/')}"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-hr-workforce")
_TEST_URL = os.environ["DATABASE_URL"].lower()
if (
    "azmus_erp" in _TEST_URL
    or _TEST_URL.startswith("postgres")
    or "velcore" in _TEST_URL
    or not _TEST_URL.startswith("sqlite")
    or "temp" not in _TEST_URL.replace("\\", "/")
):
    raise SystemExit("Refusing HR tests on a non-temporary SQLite database")

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect  # noqa: E402

from attendance.models import AttendanceEvent, AttendanceShiftRule  # noqa: E402
from auth.deps import get_current_user  # noqa: E402
from database import Base, SessionLocal, engine  # noqa: E402
from hr.roster import parse_roster_markdown  # noqa: E402
from hr.service import (  # noqa: E402
    HrError,
    apply_roster,
    assign_employee,
    attach_identity,
    brigade_kpi,
    daily_attendance,
    ensure_catalogs,
    list_employees,
    observe_person,
    preview_roster,
    rankings,
    record_kpi,
    request_correction,
    review_correction,
    set_day_mark,
)
from hr.shifts import summarize_punches  # noqa: E402
from migrations.hr_workforce import upgrade as upgrade_hr_workforce  # noqa: E402
from models import MesTerminalBrigade, User  # noqa: E402
from hr.models import HrAttendanceCorrection, HrAudit, HrEmployee, HrPosition  # noqa: E402
from routers.hr_router import router  # noqa: E402

_ENGINE_URL = str(engine.url).lower()
if "azmus_erp" in _ENGINE_URL or _ENGINE_URL.startswith("postgres") or "velcore" in _ENGINE_URL or not _ENGINE_URL.startswith("sqlite"):
    raise SystemExit("Refusing HR tests because the engine is not temporary SQLite")

import models  # noqa: E402,F401
import hr.models  # noqa: E402,F401
import attendance.models  # noqa: E402,F401

Base.metadata.create_all(bind=engine)
upgrade_hr_workforce(engine)
upgrade_hr_workforce(engine)

holder = {}
mini = FastAPI()
mini.include_router(router)


def _db():
    yield holder["db"]


def _user():
    return holder["user"]


mini.dependency_overrides[__import__("database").get_db] = _db
mini.dependency_overrides[get_current_user] = _user
client = TestClient(mini)


def _user_row(db, username, role):
    row = User(username=username, password_hash="x", role=role, department="HR", is_active=True)
    db.add(row)
    db.flush()
    return row


def _employee(db, code, name, position_name="Сварщик", status="ACTIVE", brigade_id=None):
    from hr.service import position_for_source
    position = position_for_source(db, position_name)
    row = HrEmployee(
        employee_code=code,
        full_name=name,
        position_id=position.id,
        status=status,
        source="MANUAL",
        mes_brigade_id=brigade_id,
        phone="",
        hired_on="",
    )
    db.add(row)
    db.flush()
    return row


def _shift(db, name, start, end, night=False, grace=0, early=0):
    row = AttendanceShiftRule(
        name=name,
        start_hhmm=start,
        end_hhmm=end,
        timezone="Asia/Tashkent",
        active=True,
        break_minutes=0,
        grace_minutes=grace,
        early_leave_grace_minutes=early,
        night_shift=night,
        weekdays="1,2,3,4,5",
    )
    db.add(row)
    db.flush()
    return row


def _event(db, employee_no, day, hhmm, direction, fingerprint):
    row = AttendanceEvent(
        fingerprint=fingerprint,
        source_device_id="gate-1",
        device_ip="127.0.0.1",
        device_role="entry" if direction == "in" else "exit",
        hikvision_employee_no=employee_no,
        event_time_tashkent=f"{day} {hhmm}:00",
        event_date_tashkent=day,
        direction=direction,
        raw_json='{"employeeNo":"%s"}' % employee_no,
    )
    db.add(row)
    db.flush()
    return row


def _roster(rows):
    lines = ["| № | ID | F.I.Sh. | Bo'lim | Kasb |", "| --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append("| %s | %s | %s | %s | %s |" % row)
    return "\n".join(lines)


def test_roster_parser_and_preview():
    db = SessionLocal()
    holder["db"] = db
    ensure_catalogs(db)
    synthetic = []
    for index in range(1, 144):
        synthetic.append((str(index), str(1000 + index), f"Xodim {index}", "Бригада-1", "Сварщик"))
    parsed = parse_roster_markdown(_roster(synthetic))
    assert len(parsed) == 143
    assert parsed[0]["full_name"] == "Xodim 1"
    assert parsed[0]["department_name"] == "Бригада-1"
    existing = _employee(db, "1001", "Boshqa Ism", "Резчик")
    existing.department_id = db.query(__import__("hr.models", fromlist=["HrDepartment"]).HrDepartment).filter_by(code="AUP").one().id
    db.commit()
    text = _roster([
        ("1", "1001", "Boshqa Ism", "Бригада-1", "Сварщик"),
        ("2", "1001", "Boshqa Ism", "Бригада-1", "Сварщик"),
        ("3", "2002", "Yangi Xodim", "АУП", "Водитель"),
        ("4", "2003", "Boshqa Ism", "ОТК", "Кладовщик"),
    ])
    preview = preview_roster(db, text=text)
    by_status = {}
    for row in preview["rows"]:
        by_status.setdefault(row["status"], []).append(row["employee_code"])
    assert "1001" in by_status["DUPLICATE"]
    assert "2002" in by_status["NEW"]
    assert "2003" in by_status["SUSPECT_NAME"]
    before = db.query(HrEmployee).count()
    actor = _user_row(db, "hr", "admin")
    db.commit()
    result = apply_roster(db, actor, [
        {"employee_code": "1001", "action": "create"},
        {"employee_code": "2002", "action": "create"},
        {"employee_code": "2003", "action": "create"},
    ], text=text)
    assert result["created"] == 1
    created = db.query(HrEmployee).filter(HrEmployee.employee_code == "2002").one()
    assert created.full_name == "Yangi Xodim"
    assert created.phone == ""
    assert created.hired_on == ""
    assert created.status == "DRAFT"
    assert db.query(HrEmployee).count() == before + 1
    kept = db.query(HrPosition).filter(HrPosition.id == existing.position_id).one()
    assert kept.name_source == "Резчик"
    try:
        preview_roster(db, path=Path(TEST_DB).with_suffix(".missing.md"))
        raise AssertionError("missing roster should fail")
    except HrError as exc:
        assert exc.code == "roster_missing"
    print("roster preview passed")
    return db


def test_face_and_attendance(db):
    actor = db.query(User).filter(User.username == "hr").one()
    known = _employee(db, "3001", "Face Bor")
    day = _shift(db, "Kunduz", "08:00", "17:00", grace=5)
    night = _shift(db, "Tun", "20:00", "08:00", night=True, grace=10, early=10)
    known.shift_rule_id = day.id
    db.commit()
    attach_identity(db, known, "gate-1", "3001", "2026-12-07 08:00:00")
    attach_identity(db, known, "gate-2", "3001", "2026-12-07 08:00:00")
    other = _employee(db, "3002", "Boshqa")
    try:
        attach_identity(db, other, "gate-1", "3001", "2026-12-07 08:00:00")
        raise AssertionError("identity should stay unique")
    except HrError as exc:
        assert exc.code == "device_identity_taken"
    db.rollback()
    known = db.query(HrEmployee).filter(HrEmployee.employee_code == "3001").one()
    first = observe_person(db, device_key="gate-1", device_name="Kirish", employee_no="7777", seen_name="Noma'lum", seen_at="2026-12-07 09:00:00", fingerprint="fp-1")
    again = observe_person(db, device_key="gate-1", device_name="Kirish", employee_no="7777", seen_name="Noma'lum", seen_at="2026-12-07 09:05:00", fingerprint="fp-1")
    db.commit()
    assert first["status"] == "NEW"
    assert again["duplicate"] is True
    from hr.models import HrPendingProfile
    pending = db.query(HrPendingProfile).filter(HrPendingProfile.hikvision_employee_no == "7777").one()
    assert pending.event_count == 1
    suspect = observe_person(db, device_key="gate-1", device_name="Kirish", employee_no="8888", seen_name="Face Bor", seen_at="2026-12-07 09:10:00", fingerprint="fp-2")
    db.commit()
    assert suspect["status"] == "MATCH_REVIEW"
    assert suspect["linked"] is False
    linked = observe_person(db, device_key="gate-3", device_name="Ofis", employee_no="3001", seen_name="Boshqa nom", seen_at="2026-12-07 09:20:00", fingerprint="fp-3")
    db.commit()
    assert linked["linked"] is True
    summary = summarize_punches(
        [{"day": "2026-12-07", "hhmm": "08:20", "direction": "in"}, {"day": "2026-12-07", "hhmm": "17:00", "direction": "out"}],
        {"work_date": "2026-12-07", "start_hhmm": "08:00", "end_hhmm": "17:00", "grace_minutes": 5, "break_minutes": 0, "early_leave_grace_minutes": 0},
    )
    assert summary["status"] == "LATE"
    night_summary = summarize_punches(
        [{"day": "2026-12-07", "hhmm": "20:05", "direction": "in"}, {"day": "2026-12-08", "hhmm": "07:50", "direction": "out"}],
        {"work_date": "2026-12-07", "start_hhmm": "20:00", "end_hhmm": "08:00", "grace_minutes": 10, "break_minutes": 0, "early_leave_grace_minutes": 10},
    )
    assert night_summary["crosses_midnight"] is True
    assert night_summary["status"] == "PRESENT"
    multi = summarize_punches(
        [
            {"day": "2026-12-07", "hhmm": "08:00", "direction": "in"},
            {"day": "2026-12-07", "hhmm": "12:00", "direction": "out"},
            {"day": "2026-12-07", "hhmm": "13:00", "direction": "in"},
            {"day": "2026-12-07", "hhmm": "17:00", "direction": "out"},
        ],
        {"work_date": "2026-12-07", "start_hhmm": "08:00", "end_hhmm": "17:00", "grace_minutes": 0, "break_minutes": 0, "early_leave_grace_minutes": 0},
    )
    assert multi["sessions"] == 2
    assert multi["status"] == "PRESENT"
    present = _employee(db, "4001", "Keldi")
    absent = _employee(db, "4002", "Kelmadi")
    vacation = _employee(db, "4003", "Tatil")
    for row, shift in ((present, day), (absent, day), (vacation, day)):
        assign_employee(db, actor, row.id, {"valid_from": "2026-12-01", "shift_rule_id": shift.id, "position_id": row.position_id, "department_id": None, "job_title": "", "mes_brigade_id": None})
    _event(db, "4001", "2026-12-07", "08:00", "in", "ev-1")
    _event(db, "4001", "2026-12-07", "17:00", "out", "ev-2")
    original = db.query(AttendanceEvent).filter(AttendanceEvent.fingerprint == "ev-1").one()
    raw_before = original.raw_json
    time_before = original.event_time_tashkent
    set_day_mark(db, actor, vacation.id, "2026-12-07", "VACATION")
    report = daily_attendance(db, actor, "2026-12-07")
    by_code = {row["employee_code"]: row for row in report["rows"]}
    assert by_code["4001"]["status"] == "PRESENT"
    assert by_code["4002"]["status"] == "ABSENT"
    assert by_code["4003"]["status"] == "VACATION"
    assert by_code["4003"]["counts_as_expected"] is False
    correction = request_correction(db, actor, absent.id, {"work_date": "2026-12-07", "requested_time": "08:05", "reason": "Qurilma yozmadi"})
    reviewed = review_correction(db, actor, correction["id"], True)
    assert reviewed["status"] == "APPROVED"
    untouched = db.query(AttendanceEvent).filter(AttendanceEvent.fingerprint == "ev-1").one()
    assert untouched.raw_json == raw_before
    assert untouched.event_time_tashkent == time_before
    assert db.query(HrAttendanceCorrection).filter(HrAttendanceCorrection.id == correction["id"]).one().status == "APPROVED"
    assert db.query(HrAudit).filter(HrAudit.action == "correction_review").count() >= 1
    night_worker = _employee(db, "4004", "Tunchi")
    assign_employee(db, actor, night_worker.id, {"valid_from": "2026-12-01", "shift_rule_id": night.id, "position_id": night_worker.position_id, "department_id": None, "job_title": "Brigadir", "mes_brigade_id": None})
    _event(db, "4004", "2026-12-07", "20:05", "in", "ev-n1")
    _event(db, "4004", "2026-12-08", "07:50", "out", "ev-n2")
    night_report = daily_attendance(db, actor, "2026-12-07")
    night_row = next(row for row in night_report["rows"] if row["employee_code"] == "4004")
    assert night_row["status"] == "PRESENT"
    card = night_worker
    assert card.job_title == "Brigadir"
    print("face and attendance passed")
    return actor


def test_scope_and_kpi(db, actor):
    leader = _user_row(db, "brigadier", "operator")
    other_leader = _user_row(db, "other", "operator")
    first = MesTerminalBrigade(name="Terminal 1", brigadier_user_id=leader.id, is_active=True, created_by="test", updated_by="test")
    second = MesTerminalBrigade(name="Terminal 2", brigadier_user_id=other_leader.id, is_active=True, created_by="test", updated_by="test")
    db.add_all([first, second])
    db.flush()
    own = _employee(db, "5001", "O'z xodim", brigade_id=first.id)
    foreign = _employee(db, "5002", "Begona", "Водитель", brigade_id=second.id)
    db.commit()
    holder["user"] = leader
    listed = client.get("/hr/employees")
    assert listed.status_code == 200
    codes = [row["employee_code"] for row in listed.json()["rows"]]
    assert "5001" in codes
    assert "5002" not in codes
    denied = client.get(f"/hr/employees/{foreign.id}")
    assert denied.status_code == 403
    holder["user"] = actor
    allowed = client.get(f"/hr/employees/{foreign.id}")
    assert allowed.status_code == 200
    ensure_catalogs(db)
    welder_facts = [
        {"name": "Bajarilgan topshiriq", "value": 80, "samples": 2},
        {"name": "Sifat va brak", "value": 90, "samples": 2},
        {"name": "Davomat", "value": 100, "samples": 2},
        {"name": "Muddat", "value": 70, "samples": 2},
        {"name": "Xavfsizlik", "value": 100, "samples": 2},
    ]
    ready = record_kpi(db, own.id, "2026-12", welder_facts)
    assert ready["status"] == "READY"
    assert ready["profession_key"] == "welder"
    missing = record_kpi(db, foreign.id, "2026-12", None)
    assert missing["status"] == "INSUFFICIENT"
    assert missing["score"] is None
    groups = rankings(db, actor, "2026-12")["groups"]
    assert "welder" in groups
    assert "driver" not in groups or all(item["profession_key"] == "driver" for item in groups.get("driver", []))
    assert all(item["profession_key"] == "welder" for item in groups["welder"])
    brigade = brigade_kpi(db, first.id, "2026-12")
    assert brigade["status"] == "READY"
    assert brigade["score"] == ready["score"]
    empty = brigade_kpi(db, second.id, "2026-12")
    assert empty["status"] == "INSUFFICIENT"
    holder["user"] = leader
    blocked = client.get(f"/hr/kpi/brigades/{second.id}?period_key=2026-12")
    assert blocked.status_code == 403
    old = assign_employee(db, actor, own.id, {"valid_from": "2026-11-01", "position_id": own.position_id, "department_id": None, "job_title": "Ishchi", "mes_brigade_id": first.id, "shift_rule_id": None})
    changed = assign_employee(db, actor, own.id, {"valid_from": "2026-12-01", "position_id": foreign.position_id, "department_id": None, "job_title": "Haydovchi", "mes_brigade_id": second.id, "shift_rule_id": None})
    history = changed["assignments"]
    assert history[0]["valid_to"] == "2026-11-30"
    assert history[-1]["job_title"] == "Haydovchi"
    assert history[-1]["position_id"] == foreign.position_id
    assert old["job_title"] == "Ishchi"
    columns = {column["name"] for column in inspect(engine).get_columns("attendance_shift_rules")}
    assert {"night_shift", "grace_minutes", "weekdays"} <= columns
    print("scope and kpi passed")


if __name__ == "__main__":
    database = test_roster_parser_and_preview()
    admin = test_face_and_attendance(database)
    test_scope_and_kpi(database, admin)
    print("ALL HR TESTS PASSED")
