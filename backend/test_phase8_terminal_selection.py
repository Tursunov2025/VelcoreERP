# -*- coding: utf-8 -*-
"""Detail-route project selection, RBAC canonical grants, and per-line routes.

Uses a disposable sqlite file. Does not open azmus_erp.
"""
import os
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///D:/temp/azmus_commit_review/phase8-terminal-selection.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_GUARD"] = "false"
os.environ["SKIP_DEMO_SEED"] = "true"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

db_file = Path(r"D:\temp\azmus_commit_review\phase8-terminal-selection.db")
if db_file.exists():
    db_file.unlink()

from sqlalchemy.orm import sessionmaker

from database import Base, engine
from models import (
    MesBomLine,
    MesJobBomLine,
    MesProductPart,
    MesProductTemplate,
    MesProductionJob,
    MesProductionStage,
    MesYigishLine,
    ProductionProject,
    ProductionProjectLine,
    ProjectLineBomSnapshot,
    ProjectReleaseSnapshot,
    Role,
    RolePermission,
    User,
    UserPermission,
)
from routers.mes_terminal_project_context_router import _available_projects
from services.bom_line_route import BomRouteError, save_line_route
from services.detail_route_engine import (
    build_part_routes_for_jobs,
    complete_part_operation,
    start_part_operation,
    detail_terminal_project_summary,
)
from services.mes_terminal_common import filter_terminal_queue_by_project
from services.permissions import get_user_permissions

Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
db = Session()
failures = []


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL"), name, detail)
    if not ok:
        failures.append(name)


role = Role(role_key="admin", label="Admin")
db.add(role)
db.flush()
db.add(RolePermission(role_id=role.id, permission_key="mes_view", enabled=True))
admin = User(username="project-admin", password_hash="x", role="admin", department="Admin")
db.add(admin)
db.flush()
grants = get_user_permissions(db, admin)
check("admin receives missing project view", grants["production_projects_view"] is True)
check("admin receives project release", grants["production_projects_release"] is True)
check("admin does not receive finance by this grant", grants.get("finance") is not True)
db.add(RolePermission(role_id=role.id, permission_key="production_projects_dispatch", enabled=False))
db.flush()
db.expire(admin)
denied = get_user_permissions(db, admin)
check("explicit role denial stays off", denied["production_projects_dispatch"] is False)
db.add(UserPermission(user_id=admin.id, module="production_projects_view", enabled=False))
db.flush()
overridden = get_user_permissions(db, admin)
check("user denial overrides canonical grant", overridden["production_projects_view"] is False)

template = MesProductTemplate(code="BT8", name="Stol", created_by="test")
db.add(template)
db.flush()
names = ["Lazer", "Sim kesish", "Kantofka", "Laminat", "Kesish", "Qirra", "Yig'ish", "Ombor", "Trace"]
stages = {}
for name in names:
    stage = MesProductionStage(name=name, department="Ishlab chiqarish", is_active=True)
    db.add(stage)
    db.flush()
    stages[name] = stage

project = ProductionProject(project_code="BT-ACCEPT", project_name="Sinov", customer_name_snapshot="Mijoz", created_by="test", status="released")
other = ProductionProject(project_code="OTHER", project_name="Boshqa", customer_name_snapshot="Mijoz", created_by="test", status="released")
db.add_all([project, other])
db.flush()
line = ProductionProjectLine(project_id=project.id, product_id=template.id, quantity=100)
db.add(line)
db.flush()
release = ProjectReleaseSnapshot(project_id=project.id, revision=1, source_project_version=1, idempotency_key="p8", checksum="p8", released_by="test")
db.add(release)
db.flush()

parts = {
    "oyoq": MesProductPart(part_number="BT-OYOQ", name="Oyoq metal", created_by="test"),
    "sim": MesProductPart(part_number="BT-SIM", name="Sim detal", created_by="test"),
    "lam": MesProductPart(part_number="BT-LAM", name="Laminat qopqoq", created_by="test"),
}
for part in parts.values():
    db.add(part)
db.flush()
bom_lines = {}
routes = {
    "oyoq": ["Lazer", "Yig'ish"],
    "sim": ["Sim kesish", "Kantofka", "Yig'ish"],
    "lam": ["Laminat", "Kesish", "Qirra", "Yig'ish"],
}
for key, part in parts.items():
    bom = MesBomLine(template_id=template.id, part_id=part.id, required_quantity=1)
    db.add(bom)
    db.flush()
    save_line_route(
        db,
        bom,
        part.name,
        [{"stage_id": stages[name].id, "is_required": True, "estimated_minutes": 5} for name in routes[key]],
        "tester",
    )
    bom_lines[key] = bom
db.flush()

job = MesProductionJob(job_number="J-P8", template_id=template.id, quantity=100, status="released", created_by="test", project_id=project.id, project_line_id=line.id, project_release_snapshot_id=release.id)
db.add(job)
db.flush()
snapshots = {}
for key, part in parts.items():
    snapshot = ProjectLineBomSnapshot(
        release_id=release.id, project_line_id=line.id, product_id=template.id,
        source_bom_line_id=bom_lines[key].id, detail_id=part.id,
        product_code=template.code, product_name=template.name,
        detail_code=part.part_number, detail_name=part.name, unit="dona",
        source_quantity=1, product_quantity=100, gross_quantity=100,
    )
    db.add(snapshot)
    db.flush()
    snapshots[key] = snapshot
    db.add(MesJobBomLine(
        job_id=job.id, part_id=part.id, part_number=part.part_number, part_name=part.name,
        unit="dona", allocated_quantity=100, stock_reserved_quantity=0, production_required_quantity=100,
        project_line_bom_snapshot_id=snapshot.id, source_template_name=template.name,
    ))
db.flush()
created = build_part_routes_for_jobs(db, [job])
check("five-family routes become snapshots", len(created) == 2 + 3 + 4)
again = build_part_routes_for_jobs(db, [job])
check("second release build does not duplicate", again == [])
save_line_route(db, bom_lines["oyoq"], "Ozgartirilgan", [{"stage_id": stages["Lazer"].id, "is_required": True, "estimated_minutes": 9}], "tester")
db.flush()
check("editing the library after release adds no steps", build_part_routes_for_jobs(db, [job]) == [])

lazer_projects = _available_projects(db, stages["Lazer"].id)
sim_projects = _available_projects(db, stages["Sim kesish"].id)
lam_projects = _available_projects(db, stages["Laminat"].id)
kantofka_projects = _available_projects(db, stages["Kantofka"].id)
check("project is selectable on lazer", any(item["id"] == project.id and item["active_detail_count"] == 1 for item in lazer_projects))
check("same project is selectable on sim", any(item["id"] == project.id for item in sim_projects))
check("same project is selectable on laminat", any(item["id"] == project.id for item in lam_projects))
check("kantofka waits for the previous operation", all(item["id"] != project.id for item in kantofka_projects))
check("other project is absent", all(item["id"] != other.id for item in lazer_projects + sim_projects + lam_projects))

sim_step = next(step for step in created if step.operation_code == "SIM_KESISH")
started = start_part_operation(db, sim_step.id, ("SIM_KESISH",), project.id, sim_step.version, "tester")
partial = complete_part_operation(db, started.id, ("SIM_KESISH",), project.id, 60, started.version, "tester")
check("sixty stays sixty", partial.completed_quantity == 60)
summary = detail_terminal_project_summary(db, "Sim kesish")
check("remaining forty keeps the project on sim", summary[project.id]["ready_quantity"] == 40)
kantofka = detail_terminal_project_summary(db, "Kantofka")
check("kantofka receives the finished sixty", kantofka[project.id]["ready_quantity"] == 60)

stock = MesYigishLine(template_id=template.id, part_id=parts["oyoq"].id, usage_type="warehouse", required_quantity=1)
db.add(stock)
db.flush()
try:
    save_line_route(db, stock, "Ombor", [{"stage_id": stages["Lazer"].id, "is_required": True, "estimated_minutes": 1}], "tester")
    check("warehouse rejects production operation", False)
except BomRouteError:
    check("warehouse rejects production operation", True)
save_line_route(
    db,
    stock,
    "Ombor",
    [
        {"stage_id": stages["Ombor"].id, "is_required": True, "estimated_minutes": None},
        {"stage_id": stages["Trace"].id, "is_required": True, "estimated_minutes": None},
        {"stage_id": stages["Yig'ish"].id, "is_required": True, "estimated_minutes": None},
    ],
    "tester",
)
check("warehouse route saved", stock.id > 0)

visible = filter_terminal_queue_by_project(
    [{"project_id": project.id, "step_state": "pending_accept"}, {"project_id": None, "step_state": "pending_accept"}],
    None,
)
check("qc-style counter sees only the unselected queue", len(visible) == 1 and visible[0]["project_id"] is None)

print("FAILURES", len(failures))
raise SystemExit(1 if failures else 0)
