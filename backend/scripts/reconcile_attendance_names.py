"""Reconcile attendance names/links on the ERP database.

Default is dry-run (no commit). Use --apply after backup.

Examples:
  python scripts/reconcile_attendance_names.py
  python scripts/reconcile_attendance_names.py --apply
  python scripts/reconcile_attendance_names.py --apply --create-missing
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile attendance employee names and ERP links")
    parser.add_argument("--apply", action="store_true", help="Commit changes (default: dry-run rollback)")
    parser.add_argument("--create-missing", action="store_true", help="Create ERP users for named unmatched employees")
    parser.add_argument("--department", default="Kesish", help="Department for newly created ERP users")
    parser.add_argument("--actor", default="reconcile_script", help="Audit actor name")
    args = parser.parse_args()

    from database import SessionLocal
    from attendance.erp_store import reconcile_attendance_links
    from attendance.models import AttendanceEmployeeLink, AttendanceProfile

    db = SessionLocal()
    try:
        before_profiles = db.query(AttendanceProfile).count()
        before_links = {
            "linked": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "linked").count(),
            "needs_review": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "needs_review").count(),
        }
        result = reconcile_attendance_links(
            db,
            args.actor,
            create_missing=bool(args.create_missing),
            department=args.department,
        )
        result["profiles_before"] = before_profiles
        result["links_before_query"] = before_links
        if args.apply:
            db.commit()
            result["committed"] = True
        else:
            db.rollback()
            result["committed"] = False
            result["note"] = "dry-run: rolled back; re-run with --apply after backup"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
