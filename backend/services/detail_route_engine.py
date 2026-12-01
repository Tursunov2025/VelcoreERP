"""Detail route engine for newly released project orders.

Legacy MesJobRouteStep rows are not read or written here. Routes are created
only for project jobs that already carry a BOM snapshot id, and only when this
function is called by a new release. Existing jobs are never backfilled.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from models import (
    AssemblyGateAudit,
    AssemblyGatePolicy,
    AssemblyGateTransfer,
    AuditLog,
    MesDetailQR,
    MesJobBomLine,
    MesJobLaminateLine,
    MesJobPartRouteDependency,
    MesJobPartRouteStep,
    MesJobYigishLine,
    MesProductionJob,
    MesProductionStage,
    MesProductPart,
    MesRouteLibrary,
    MesYigishLine,
    ProjectLineBomSnapshot,
)
from services.audit import log_action

GATE_MODES = ("FULL_ONLY", "PARTIAL_ALLOWED", "BLOCKED")
DEFAULT_GATE_MODE = "FULL_ONLY"

_METAL_TOKENS = ("karkas", "temir", "metal", "metall", "polat", "po'lat", "po‘lat", "steel", "profil")
_DSP_TOKENS = ("dsp", "ldsp", "mdf", "fanera", "plywood", "faner")
_LAMINATE_TOKENS = ("laminat", "laminate", "requires_laminate")
_BEND_TOKENS = ("gipka", "bukish", "bukil", "bend")
_NO_WELD_TOKENS = ("payvandsiz", "no_weld", "no-weld")
_NO_PAINT_TOKENS = ("boyoqsiz", "bo'yoqsiz", "bo‘yoqsiz", "no_paint", "no-paint")
_NO_EDGE_TOKENS = ("qirrasiz", "no_edge", "no-edge")
_METAL_CATEGORIES = {"METAL", "STEEL", "IRON"}
_DSP_CATEGORIES = {"DSP", "LDSP", "MDF", "PLYWOOD", "FANERA"}
_METAL_PROFILES = {"pipe", "tube", "sheet", "angle", "profile", "steel", "bar"}

_STAGE_CANDIDATES = {
    "KESISH": ("kesish",),
    "SVARKA": ("svarshik", "svarka", "payvandlash", "payvand"),
    "KRASKA": ("kraska", "boyash", "bo'yash"),
    "QIRRA": ("qirra",),
    "LAMINAT": ("laminat",),
    "LAZER": ("lazer",),
    "GIPKA": ("bukish", "gipka", "gidka"),
    "YIGISH": ("yig'ish", "yigish"),
    "PROBIVKA": ("probivka",),
    "TEMIR": ("temirtozalash", "temir"),
    "SIM_KESISH": ("simkesish",),
    "KANTOFKA": ("kantofka",),
    "OMBOR": ("ombor",),
    "TRACE": ("trace",),
}
_STAGE_LABELS = {
    "KESISH": "Kesish",
    "SVARKA": "Payvandlash",
    "KRASKA": "Bo'yash",
    "QIRRA": "Qirra",
    "LAMINAT": "Laminat",
    "LAZER": "Lazer",
    "GIPKA": "Gipka",
    "YIGISH": "Yig'ish",
    "PROBIVKA": "Probivka",
    "TEMIR": "Temir tozalash",
    "SIM_KESISH": "Sim kesish",
    "KANTOFKA": "Kantofka",
    "OMBOR": "Ombordan ajratish",
    "TRACE": "Traceability tekshiruvi",
}
_WAREHOUSE_CODES = {"OMBOR", "TRACE"}


class DetailRouteError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class DetailTechnologyProfile:
    family: str
    needs_weld: bool
    needs_paint: bool
    needs_edge: bool
    needs_laminate: bool
    needs_bend: bool
    needs_probivka: bool


@dataclass(frozen=True)
class PlannedOperation:
    code: str
    execution_source: str
    predecessor_codes: tuple[str, ...]
    is_required: bool = True
    standard_minutes: int | None = None


def _qty(value: float | None) -> float:
    return round(float(value or 0), 6)


def _within(value: float, limit: float) -> bool:
    return value <= limit + 1e-6


def _blob(*parts: str | None) -> str:
    return " ".join((part or "") for part in parts).casefold()


def _has(text: str, tokens: tuple[str, ...]) -> bool:
    return any(token.casefold() in text for token in tokens)


def technology_profile(
    *,
    usage_type: str = "",
    category_code: str = "",
    material_name: str = "",
    profile_type: str = "",
    steel_grade: str = "",
    part_name: str = "",
    part_description: str = "",
) -> DetailTechnologyProfile:
    """Choose a route family and drop operations the detail does not need."""
    usage = (usage_type or "").strip().lower()
    category = (category_code or "").strip().upper()
    profile = (profile_type or "").strip().lower()
    text = _blob(material_name, part_name, part_description, usage_type)
    wire = _has(text, ("sim kesish", "sim", "wire", "kantofka")) and not _has(text, _METAL_TOKENS)
    laminate = _has(text, _LAMINATE_TOKENS) or usage == "laminate_cut"
    metal = (
        usage == "metal"
        or bool((steel_grade or "").strip())
        or profile in _METAL_PROFILES
        or category in _METAL_CATEGORIES
        or _has(text, _METAL_TOKENS)
    )
    dsp = usage in {"laminate_cut", "plywood_cut"} or category in _DSP_CATEGORIES or _has(text, _DSP_TOKENS)
    if wire and not laminate:
        family = "wire"
    elif laminate and not metal:
        family = "laminate"
    elif metal and not dsp:
        family = "metal_profile"
    elif dsp and not (usage == "metal" or category in _METAL_CATEGORIES):
        family = "dsp"
    elif metal:
        family = "metal_profile"
    else:
        family = "other"
    return DetailTechnologyProfile(
        family=family,
        needs_weld=family == "metal_profile" and not _has(text, _NO_WELD_TOKENS),
        needs_paint=family == "metal_profile" and not _has(text, _NO_PAINT_TOKENS),
        needs_edge=family in {"dsp", "laminate"} and not _has(text, _NO_EDGE_TOKENS),
        needs_laminate=family == "laminate",
        needs_bend=family == "other" and _has(text, _BEND_TOKENS),
        needs_probivka=family == "metal_profile" and _has(text, ("probivka", "teshik", "perfor")),
    )


def warehouse_operations() -> list[PlannedOperation]:
    """Stock pieces go to assembly. They do not re-enter cutting or painting."""
    return [
        PlannedOperation("OMBOR", "route", ()),
        PlannedOperation("TRACE", "route", ("OMBOR",)),
        PlannedOperation("YIGISH", "route", ("TRACE",)),
    ]


def plan_operations(profile: DetailTechnologyProfile) -> list[PlannedOperation]:
    included = {
        "LAZER": profile.family in {"metal_profile", "other"},
        "PROBIVKA": profile.family == "metal_profile" and profile.needs_probivka,
        "SVARKA": profile.family == "metal_profile" and profile.needs_weld,
        "TEMIR": profile.family == "metal_profile",
        "KRASKA": profile.family == "metal_profile" and profile.needs_paint,
        "SIM_KESISH": profile.family == "wire",
        "KANTOFKA": profile.family == "wire",
        "LAMINAT": profile.family == "laminate",
        "KESISH": profile.family in {"laminate", "dsp"},
        "QIRRA": profile.family in {"laminate", "dsp"} and profile.needs_edge,
        "GIPKA": profile.family == "other" and profile.needs_bend,
        "YIGISH": True,
    }
    template = {
        "metal_profile": ("LAZER", "PROBIVKA", "SVARKA", "TEMIR", "KRASKA", "YIGISH"),
        "wire": ("SIM_KESISH", "KANTOFKA", "YIGISH"),
        "laminate": ("LAMINAT", "KESISH", "QIRRA", "YIGISH"),
        "dsp": ("KESISH", "QIRRA", "YIGISH"),
        "other": ("LAZER", "GIPKA", "YIGISH"),
    }[profile.family]
    selected = [code for code in template if included[code]]
    predecessors: dict[str, tuple[str, ...]] = {}
    for previous, current in zip(selected, selected[1:]):
        predecessors[current] = (previous,)
    return [
        PlannedOperation(
            code=code,
            execution_source="route",
            predecessor_codes=predecessors.get(code, ()),
            is_required=True,
        )
        for code in selected
    ]


def _norm_stage(value: str) -> str:
    return (
        value.casefold()
        .replace("‘", "'")
        .replace("’", "'")
        .replace("`", "'")
        .replace(" ", "")
    )


def _stage_index(db: Session) -> dict[str, MesProductionStage]:
    indexed: dict[str, MesProductionStage] = {}
    for stage in db.query(MesProductionStage).all():
        indexed.setdefault(_norm_stage(stage.name), stage)
    return indexed


def _match_stage(indexed: dict[str, MesProductionStage], code: str) -> MesProductionStage | None:
    for candidate in _STAGE_CANDIDATES.get(code, ()):
        stage = indexed.get(_norm_stage(candidate))
        if stage is not None:
            return stage
    return None


def _library_plan(
    db: Session,
    part_id: int | None,
    *,
    source_bom_line_id: int | None = None,
    source_yigish_line_id: int | None = None,
) -> list[PlannedOperation] | None:
    """Copy the line's saved library, then a library named exactly as the part number.

    A released MesJobPartRouteStep snapshot is written once. Later library edits
    do not rewrite it.
    """
    names: list[str] = []
    if source_bom_line_id:
        names.append(f"bom-line-{int(source_bom_line_id)}")
    if source_yigish_line_id:
        names.append(f"yigish-line-{int(source_yigish_line_id)}")
    part = db.get(MesProductPart, part_id) if part_id else None
    if part is not None and part.part_number:
        names.append(part.part_number)
    library = None
    for name in names:
        library = (
            db.query(MesRouteLibrary)
            .filter(
                MesRouteLibrary.name == name,
                MesRouteLibrary.is_active.is_(True),
            )
            .first()
        )
        if library is not None and library.steps:
            break
        library = None
    if library is None or not library.steps:
        return None
    ordered = sorted(library.steps, key=lambda item: (item.step_order, item.id))
    codes: list[tuple[str, bool, int | None]] = []
    for step in ordered:
        stage_name = step.stage.name if step.stage is not None else ""
        normalized = _norm_stage(stage_name)
        mapped = None
        for code, candidates in _STAGE_CANDIDATES.items():
            if normalized in {_norm_stage(candidate) for candidate in candidates}:
                mapped = code
                break
        minutes = int(step.estimated_minutes) if step.estimated_minutes is not None else None
        codes.append((mapped or (stage_name or "STEP")[:16], bool(step.is_required), minutes))
    predecessors: dict[str, tuple[str, ...]] = {}
    for previous, current in zip(codes, codes[1:]):
        if previous[1]:
            predecessors[current[0]] = (previous[0],)
    return [
        PlannedOperation(code, "route", predecessors.get(code, ()), required, minutes)
        for code, required, minutes in codes
    ]


def _profile_for_snapshot(db: Session, snapshot: ProjectLineBomSnapshot) -> DetailTechnologyProfile:
    usage = ""
    if snapshot.source_yigish_line_id:
        source = db.get(MesYigishLine, snapshot.source_yigish_line_id)
        usage = (source.usage_type if source else "") or ""
    part = db.get(MesProductPart, snapshot.detail_id)
    material = part.material if part is not None else None
    category = material.category if material is not None and material.category is not None else None
    return technology_profile(
        usage_type=usage,
        category_code=(category.code if category is not None else "") or "",
        material_name=(material.name if material is not None else "") or "",
        profile_type=(material.profile_type if material is not None else "") or "",
        steel_grade=(material.steel_grade if material is not None else "") or "",
        part_name=(part.name if part is not None else snapshot.detail_name) or "",
        part_description=(part.description if part is not None else "") or "",
    )


def _matching_yigish_line(db: Session, job: MesProductionJob, snapshot: ProjectLineBomSnapshot) -> MesJobYigishLine | None:
    lines = (
        db.query(MesJobYigishLine)
        .filter(
            MesJobYigishLine.job_id == job.id,
            MesJobYigishLine.part_id == snapshot.detail_id,
        )
        .order_by(MesJobYigishLine.id)
        .all()
    )
    if snapshot.source_yigish_line_id:
        for line in lines:
            if line.source_yigish_line_id == snapshot.source_yigish_line_id:
                return line
    return lines[0] if lines else None


def build_part_routes_for_jobs(db: Session, jobs: list[MesProductionJob]) -> list[MesJobPartRouteStep]:
    """Create detail routes for this release only. Older jobs are not passed in."""
    created: list[MesJobPartRouteStep] = []
    stages = _stage_index(db)
    for job in jobs:
        if not job.project_id or not job.project_line_id:
            continue
        bom_lines = (
            db.query(MesJobBomLine)
            .filter(MesJobBomLine.job_id == job.id)
            .order_by(MesJobBomLine.id)
            .all()
        )
        for bom_line in bom_lines:
            snapshot_id = bom_line.project_line_bom_snapshot_id
            if not snapshot_id:
                continue
            already = (
                db.query(MesJobPartRouteStep.id)
                .filter(MesJobPartRouteStep.project_line_bom_snapshot_id == snapshot_id)
                .first()
            )
            if already:
                continue
            production_qty = _qty(bom_line.production_required_quantity)
            stock_qty = _qty(bom_line.stock_reserved_quantity)
            if production_qty <= 0 and stock_qty <= 0 and _qty(bom_line.allocated_quantity) > 0:
                production_qty = _qty(bom_line.allocated_quantity)
            if production_qty <= 0 and stock_qty <= 0:
                continue
            snapshot = db.get(ProjectLineBomSnapshot, snapshot_id)
            if snapshot is None or snapshot.project_line_id != job.project_line_id:
                raise DetailRouteError(
                    "detail_project_mismatch",
                    "BOM snapshot does not belong to this project line",
                )
            if snapshot.release_id != job.project_release_snapshot_id and job.project_release_snapshot_id:
                release_project_id = snapshot.release.project_id if snapshot.release is not None else None
                if release_project_id != job.project_id:
                    raise DetailRouteError(
                        "detail_project_mismatch",
                        "BOM snapshot belongs to another project",
                    )
            profile = _profile_for_snapshot(db, snapshot)
            library_plan = _library_plan(
                db,
                snapshot.detail_id,
                source_bom_line_id=snapshot.source_bom_line_id,
                source_yigish_line_id=snapshot.source_yigish_line_id,
            )
            if production_qty > 0:
                planned = library_plan or plan_operations(profile)
                family = profile.family if library_plan is None else "library"
            else:
                warehouse_library = (
                    library_plan
                    if library_plan and all(item.code in {"OMBOR", "TRACE", "YIGISH"} for item in library_plan)
                    else None
                )
                planned = warehouse_library or warehouse_operations()
                family = "warehouse"
            if production_qty > 0 and stock_qty > 0:
                planned = [item for item in planned if item.code != "YIGISH"]
                planned.extend([
                    PlannedOperation("OMBOR", "route", ()),
                    PlannedOperation("TRACE", "route", ("OMBOR",)),
                    PlannedOperation("YIGISH", "route", (planned[-1].code, "TRACE") if planned else ("TRACE",)),
                ])
            yigish_line = _matching_yigish_line(db, job, snapshot)
            steps_by_code: dict[str, MesJobPartRouteStep] = {}
            for order, operation in enumerate(planned, start=1):
                stage = _match_stage(stages, operation.code)
                if operation.code == "YIGISH":
                    required = _qty(production_qty + stock_qty)
                elif operation.code in _WAREHOUSE_CODES:
                    required = stock_qty
                else:
                    required = production_qty
                step = MesJobPartRouteStep(
                    job_id=job.id,
                    project_id=job.project_id,
                    project_line_id=job.project_line_id,
                    project_line_bom_snapshot_id=snapshot.id,
                    part_id=snapshot.detail_id,
                    job_yigish_line_id=yigish_line.id if yigish_line is not None else None,
                    operation_code=operation.code,
                    route_family=family,
                    stage_id=stage.id if stage is not None else None,
                    stage_name=_STAGE_LABELS.get(operation.code, operation.code),
                    step_order=order,
                    required_quantity=required,
                    completed_quantity=0.0,
                    transferred_to_assembly_quantity=0.0,
                    is_required=operation.is_required,
                    execution_source=operation.execution_source,
                    standard_minutes=operation.standard_minutes,
                    run_status="pending",
                    defect_quantity=0.0,
                    rework_quantity=0.0,
                    active_seconds=0,
                )
                db.add(step)
                steps_by_code[operation.code] = step
                created.append(step)
            db.flush()
            for operation in planned:
                step = steps_by_code[operation.code]
                for predecessor_code in operation.predecessor_codes:
                    db.add(
                        MesJobPartRouteDependency(
                            step_id=step.id,
                            predecessor_step_id=steps_by_code[predecessor_code].id,
                        )
                    )
            db.flush()
    return created


def job_has_part_routes(db: Session, job_id: int) -> bool:
    return (
        db.query(MesJobPartRouteStep.id)
        .filter(MesJobPartRouteStep.job_id == job_id)
        .first()
        is not None
    )


def _lock_step(db: Session, step_id: int) -> MesJobPartRouteStep:
    step = (
        db.query(MesJobPartRouteStep)
        .filter(MesJobPartRouteStep.id == step_id)
        .with_for_update()
        .one_or_none()
    )
    if step is None:
        raise DetailRouteError("part_route_step_not_found", "Detail route step not found", 404)
    return step


def _predecessor_steps(db: Session, step: MesJobPartRouteStep) -> list[MesJobPartRouteStep]:
    rows = (
        db.query(MesJobPartRouteStep)
        .join(
            MesJobPartRouteDependency,
            MesJobPartRouteDependency.predecessor_step_id == MesJobPartRouteStep.id,
        )
        .filter(MesJobPartRouteDependency.step_id == step.id)
        .with_for_update()
        .all()
    )
    return rows


def laminate_completed_quantity(db: Session, job_id: int, part_id: int | None) -> float:
    if part_id is None:
        return 0.0
    lines = (
        db.query(MesJobLaminateLine)
        .join(MesJobYigishLine, MesJobLaminateLine.source_yigish_line_id == MesJobYigishLine.id)
        .filter(
            MesJobYigishLine.job_id == job_id,
            MesJobYigishLine.part_id == part_id,
        )
        .all()
    )
    return _qty(sum(float(line.completed_quantity or 0) for line in lines))


def effective_completed(db: Session, step: MesJobPartRouteStep) -> float:
    if step.execution_source == "laminate_task":
        return min(float(step.required_quantity), laminate_completed_quantity(db, step.job_id, step.part_id))
    return _qty(step.completed_quantity)


def _ready_limit(db: Session, step: MesJobPartRouteStep) -> float:
    predecessors = [
        item for item in _predecessor_steps(db, step)
        if item.is_required and float(item.required_quantity) > 0
    ]
    limit = float(step.required_quantity)
    if not predecessors:
        return _qty(limit)
    stock_steps = [item for item in predecessors if item.operation_code in _WAREHOUSE_CODES]
    production_steps = [item for item in predecessors if item.operation_code not in _WAREHOUSE_CODES]
    if step.operation_code == "YIGISH" and stock_steps and production_steps:
        stock_ready = min(effective_completed(db, item) for item in stock_steps)
        production_ready = min(effective_completed(db, item) for item in production_steps)
        return _qty(min(limit, stock_ready + production_ready))
    limit = min(limit, min(effective_completed(db, item) for item in predecessors))
    return _qty(limit)


def set_operation_completed(
    db: Session,
    step_id: int,
    completed_quantity: float,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    if step.execution_source == "laminate_task":
        raise DetailRouteError(
            "laminate_is_independent",
            "Laminat readiness comes from the laminate task, not this route step",
        )
    completed = _qty(completed_quantity)
    if completed < 0:
        raise DetailRouteError("quantity_negative", "Completed quantity cannot be negative", 422)
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    if abs(completed - _qty(step.completed_quantity)) <= 1e-6:
        return step
    if completed + 1e-6 < _qty(step.completed_quantity):
        raise DetailRouteError("quantity_decrease_forbidden", "Completed quantity cannot be reduced")
    if not _within(completed, float(step.required_quantity)):
        raise DetailRouteError("quantity_exceeds_required", "Completed quantity exceeds the detail quantity")
    limit = _ready_limit(db, step)
    if not _within(completed, limit):
        raise DetailRouteError(
            "quantity_exceeds_predecessor",
            "Completed quantity exceeds the ready quantity of previous operations",
        )
    step.completed_quantity = completed
    step.version = int(step.version) + 1
    log_action(
        db,
        username,
        "part_route_progress",
        "mes_job_part_route_step",
        step.id,
        f"completed={completed};snapshot={step.project_line_bom_snapshot_id}",
    )
    db.flush()
    return step


def elapsed_seconds(step: MesJobPartRouteStep, now: datetime | None = None) -> int:
    base = int(step.active_seconds or 0)
    if step.run_status != "in_progress":
        return base
    anchor = step.resumed_at or step.started_at
    if anchor is None:
        return base
    moment = now or datetime.utcnow()
    return base + max(0, int((moment - anchor).total_seconds()))


def _freeze_open_interval(step: MesJobPartRouteStep, now: datetime) -> None:
    if step.run_status != "in_progress":
        return
    anchor = step.resumed_at or step.started_at
    if anchor is None:
        return
    step.active_seconds = int(step.active_seconds or 0) + max(0, int((now - anchor).total_seconds()))


def _assert_terminal_step(step: MesJobPartRouteStep, operation_codes: tuple[str, ...], project_id: int) -> None:
    if step.operation_code not in operation_codes:
        raise DetailRouteError("wrong_terminal", "This detail operation belongs to another terminal", 409)
    if int(step.project_id) != int(project_id):
        raise DetailRouteError("detail_project_mismatch", "Detail belongs to another project", 409)


def start_part_operation(
    db: Session,
    step_id: int,
    operation_codes: tuple[str, ...],
    project_id: int,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    _assert_terminal_step(step, operation_codes, project_id)
    if _qty(step.completed_quantity) + 1e-6 >= float(step.required_quantity):
        raise DetailRouteError("operation_already_finished", "Operation is already finished", 409)
    if step.run_status == "in_progress":
        return step
    if step.run_status == "paused":
        raise DetailRouteError("operation_paused", "Paused operation must be resumed", 409)
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    now = datetime.utcnow()
    step.started_at = step.started_at or now
    step.resumed_at = now
    step.run_status = "in_progress"
    step.version = int(step.version) + 1
    log_action(db, username, "part_route_start", "mes_job_part_route_step", step.id, step.operation_code)
    db.flush()
    return step


def pause_part_operation(
    db: Session,
    step_id: int,
    operation_codes: tuple[str, ...],
    project_id: int,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    _assert_terminal_step(step, operation_codes, project_id)
    if step.run_status == "paused":
        return step
    if step.run_status != "in_progress":
        raise DetailRouteError("operation_not_started", "Operation is not running", 409)
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    now = datetime.utcnow()
    _freeze_open_interval(step, now)
    step.paused_at = now
    step.run_status = "paused"
    step.version = int(step.version) + 1
    log_action(db, username, "part_route_pause", "mes_job_part_route_step", step.id, f"seconds={step.active_seconds}")
    db.flush()
    return step


def resume_part_operation(
    db: Session,
    step_id: int,
    operation_codes: tuple[str, ...],
    project_id: int,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    _assert_terminal_step(step, operation_codes, project_id)
    if step.run_status == "in_progress":
        return step
    if step.run_status != "paused":
        raise DetailRouteError("operation_not_paused", "Only a paused operation can be resumed", 409)
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    step.resumed_at = datetime.utcnow()
    step.run_status = "in_progress"
    step.version = int(step.version) + 1
    log_action(db, username, "part_route_resume", "mes_job_part_route_step", step.id, step.operation_code)
    db.flush()
    return step


def complete_part_operation(
    db: Session,
    step_id: int,
    operation_codes: tuple[str, ...],
    project_id: int,
    completed_quantity: float,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    _assert_terminal_step(step, operation_codes, project_id)
    if abs(_qty(completed_quantity) - _qty(step.completed_quantity)) <= 1e-6:
        return step
    if step.run_status != "in_progress":
        raise DetailRouteError("operation_not_started", "Start the operation before recording quantity", 409)
    step = set_operation_completed(db, step_id, completed_quantity, expected_version, username)
    if _qty(step.completed_quantity) + 1e-6 >= float(step.required_quantity):
        now = datetime.utcnow()
        _freeze_open_interval(step, now)
        step.finished_at = now
        step.run_status = "completed"
        db.flush()
    return step


def set_defect_quantity(
    db: Session,
    step_id: int,
    operation_codes: tuple[str, ...],
    project_id: int,
    defect_quantity: float,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    step = _lock_step(db, step_id)
    _assert_terminal_step(step, operation_codes, project_id)
    amount = _qty(defect_quantity)
    if amount < 0:
        raise DetailRouteError("quantity_negative", "Defect quantity cannot be negative", 422)
    if abs(amount - _qty(step.defect_quantity)) <= 1e-6:
        return step
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    step.defect_quantity = amount
    step.version = int(step.version) + 1
    log_action(db, username, "part_route_defect", "mes_job_part_route_step", step.id, f"defect={amount}")
    db.flush()
    return step


def _policy_query(db: Session, project_id: int, job_id: int | None):
    query = db.query(AssemblyGatePolicy).filter(AssemblyGatePolicy.project_id == project_id)
    if job_id is None:
        return query.filter(AssemblyGatePolicy.job_id.is_(None))
    return query.filter(AssemblyGatePolicy.job_id == job_id)


def get_policy_row(db: Session, project_id: int, job_id: int | None, *, lock: bool = False) -> AssemblyGatePolicy | None:
    query = _policy_query(db, project_id, job_id)
    if lock:
        query = query.with_for_update()
    return query.one_or_none()


def resolve_policy(db: Session, project_id: int, job_id: int | None) -> tuple[AssemblyGatePolicy | None, str]:
    if job_id is not None:
        job_policy = get_policy_row(db, project_id, job_id, lock=True)
        if job_policy is not None:
            return job_policy, "job"
    project_policy = get_policy_row(db, project_id, None, lock=True)
    if project_policy is not None:
        return project_policy, "project"
    return None, "default"


def serialize_policy(policy: AssemblyGatePolicy | None, scope: str, project_id: int, job_id: int | None) -> dict:
    if policy is None:
        return {
            "project_id": project_id,
            "job_id": job_id,
            "mode": DEFAULT_GATE_MODE,
            "minimum_quantity": None,
            "minimum_percent": None,
            "scope": scope,
            "persisted": False,
            "version": None,
        }
    return {
        "project_id": policy.project_id,
        "job_id": policy.job_id,
        "mode": policy.mode,
        "minimum_quantity": policy.minimum_quantity,
        "minimum_percent": policy.minimum_percent,
        "scope": scope,
        "persisted": True,
        "version": policy.version,
        "updated_by": policy.updated_by,
        "updated_at": policy.updated_at,
    }


def set_assembly_gate(
    db: Session,
    *,
    project_id: int,
    job_id: int | None,
    mode: str,
    minimum_quantity: float | None,
    minimum_percent: float | None,
    username: str,
    note: str = "",
) -> AssemblyGatePolicy:
    if mode not in GATE_MODES:
        raise DetailRouteError("invalid_gate_mode", "Unknown assembly gate mode", 422)
    if job_id is not None:
        job = db.get(MesProductionJob, job_id)
        if job is None or job.project_id != project_id:
            raise DetailRouteError("job_project_mismatch", "Job does not belong to this project", 404)
    policy = get_policy_row(db, project_id, job_id, lock=True)
    if policy is not None and policy.mode == mode and _same_number(policy.minimum_quantity, minimum_quantity) and _same_number(policy.minimum_percent, minimum_percent):
        return policy
    old_mode = policy.mode if policy is not None else None
    old_quantity = policy.minimum_quantity if policy is not None else None
    old_percent = policy.minimum_percent if policy is not None else None
    if policy is None:
        policy = AssemblyGatePolicy(
            project_id=project_id,
            job_id=job_id,
            mode=mode,
            minimum_quantity=minimum_quantity,
            minimum_percent=minimum_percent,
            updated_by=username,
        )
        db.add(policy)
        db.flush()
    else:
        policy.mode = mode
        policy.minimum_quantity = minimum_quantity
        policy.minimum_percent = minimum_percent
        policy.updated_by = username
        policy.version = int(policy.version) + 1
        db.flush()
    db.add(
        AssemblyGateAudit(
            policy_id=policy.id,
            project_id=project_id,
            job_id=job_id,
            old_mode=old_mode,
            new_mode=mode,
            old_minimum_quantity=old_quantity,
            new_minimum_quantity=minimum_quantity,
            old_minimum_percent=old_percent,
            new_minimum_percent=minimum_percent,
            changed_by=username,
            note=note or "",
        )
    )
    log_action(
        db,
        username,
        "assembly_gate_update",
        "assembly_gate_policy",
        policy.id,
        f"{old_mode}->{mode};job={job_id}",
    )
    db.flush()
    return policy


def _same_number(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return abs(float(left) - float(right)) <= 1e-6


def _threshold(policy: AssemblyGatePolicy | None, required: float) -> float:
    if policy is None or policy.mode != "PARTIAL_ALLOWED":
        return 0.0
    threshold = 0.0
    if policy.minimum_quantity is not None:
        threshold = max(threshold, float(policy.minimum_quantity))
    if policy.minimum_percent is not None:
        threshold = max(threshold, required * float(policy.minimum_percent) / 100.0)
    return _qty(min(threshold, required))


def transfer_to_assembly(
    db: Session,
    *,
    project_id: int,
    job_id: int,
    project_line_bom_snapshot_id: int,
    quantity: float,
    idempotency_key: str,
    username: str,
) -> tuple[AssemblyGateTransfer, bool]:
    key = (idempotency_key or "").strip()
    if not key:
        raise DetailRouteError("idempotency_key_required", "Idempotency key is required", 422)
    existing = (
        db.query(AssemblyGateTransfer)
        .filter(AssemblyGateTransfer.idempotency_key == key)
        .one_or_none()
    )
    if existing is not None:
        if (
            existing.project_id != project_id
            or existing.job_id != job_id
            or existing.project_line_bom_snapshot_id != project_line_bom_snapshot_id
        ):
            raise DetailRouteError("idempotency_key_conflict", "Idempotency key belongs to another transfer")
        return existing, True

    job = db.get(MesProductionJob, job_id)
    snapshot = db.get(ProjectLineBomSnapshot, project_line_bom_snapshot_id)
    if job is None or snapshot is None:
        raise DetailRouteError("detail_not_found", "Job or BOM snapshot was not found", 404)
    if job.project_id != project_id or snapshot.project_line_id != job.project_line_id:
        raise DetailRouteError("detail_project_mismatch", "Detail belongs to another project or order")
    release_project_id = snapshot.release.project_id if snapshot.release is not None else None
    if release_project_id != project_id:
        raise DetailRouteError("detail_project_mismatch", "BOM snapshot belongs to another project")

    step = (
        db.query(MesJobPartRouteStep)
        .filter(
            MesJobPartRouteStep.job_id == job_id,
            MesJobPartRouteStep.project_line_bom_snapshot_id == project_line_bom_snapshot_id,
            MesJobPartRouteStep.operation_code == "YIGISH",
        )
        .with_for_update()
        .one_or_none()
    )
    if step is None:
        raise DetailRouteError(
            "part_route_missing",
            "This order has no detail assembly route. Legacy orders stay on the previous mechanism.",
        )
    amount = _qty(quantity)
    if amount <= 0:
        raise DetailRouteError("quantity_not_positive", "Transfer quantity must be positive", 422)

    policy, _scope = resolve_policy(db, project_id, job_id)
    mode = policy.mode if policy is not None else DEFAULT_GATE_MODE
    if mode == "BLOCKED":
        raise DetailRouteError("assembly_blocked", "Assembly transfers are blocked for this order")

    ready = _ready_limit(db, step)
    already = _qty(step.transferred_to_assembly_quantity)
    remaining = _qty(max(0.0, ready - already))
    if mode == "FULL_ONLY" and not _within(float(step.required_quantity), ready):
        raise DetailRouteError(
            "assembly_incomplete",
            "Assembly is allowed only after every required operation is fully ready",
        )
    if mode == "PARTIAL_ALLOWED" and already <= 0:
        threshold = _threshold(policy, float(step.required_quantity))
        if not _within(threshold, ready):
            raise DetailRouteError(
                "assembly_below_minimum",
                "Ready quantity is below the administrator minimum",
            )
    if not _within(amount, remaining):
        raise DetailRouteError(
            "assembly_quantity_exceeds_ready",
            "Transfer exceeds the quantity that is ready and not yet sent to assembly",
        )
    step.transferred_to_assembly_quantity = _qty(already + amount)
    step.version = int(step.version) + 1
    transfer = AssemblyGateTransfer(
        project_id=project_id,
        job_id=job_id,
        project_line_bom_snapshot_id=project_line_bom_snapshot_id,
        part_route_step_id=step.id,
        quantity=amount,
        mode_at_transfer=mode,
        idempotency_key=key,
        created_by=username,
    )
    db.add(transfer)
    log_action(
        db,
        username,
        "assembly_transfer",
        "assembly_gate_transfer",
        step.id,
        f"qty={amount};snapshot={project_line_bom_snapshot_id};mode={mode}",
    )
    db.flush()
    return transfer, False


def list_part_routes(db: Session, project_id: int) -> list[dict]:
    steps = (
        db.query(MesJobPartRouteStep)
        .filter(MesJobPartRouteStep.project_id == project_id)
        .order_by(
            MesJobPartRouteStep.project_line_bom_snapshot_id,
            MesJobPartRouteStep.step_order,
            MesJobPartRouteStep.id,
        )
        .all()
    )
    grouped: dict[int, dict] = {}
    for step in steps:
        bucket = grouped.setdefault(
            step.project_line_bom_snapshot_id,
            {
                "project_line_bom_snapshot_id": step.project_line_bom_snapshot_id,
                "project_line_id": step.project_line_id,
                "job_id": step.job_id,
                "part_id": step.part_id,
                "route_family": step.route_family,
                "steps": [],
            },
        )
        predecessors = (
            db.query(MesJobPartRouteDependency.predecessor_step_id)
            .filter(MesJobPartRouteDependency.step_id == step.id)
            .all()
        )
        bucket["steps"].append(
            {
                "id": step.id,
                "operation_code": step.operation_code,
                "stage_name": step.stage_name,
                "stage_id": step.stage_id,
                "step_order": step.step_order,
                "required_quantity": step.required_quantity,
                "completed_quantity": step.completed_quantity,
                "effective_completed_quantity": effective_completed(db, step),
                "transferred_to_assembly_quantity": step.transferred_to_assembly_quantity,
                "execution_source": step.execution_source,
                "predecessor_step_ids": [row[0] for row in predecessors],
                "version": step.version,
                "run_status": step.run_status,
                "standard_minutes": step.standard_minutes,
                "defect_quantity": step.defect_quantity,
                "rework_quantity": step.rework_quantity,
                "elapsed_seconds": elapsed_seconds(step),
                "started_at": step.started_at.isoformat() if step.started_at else None,
                "paused_at": step.paused_at.isoformat() if step.paused_at else None,
                "finished_at": step.finished_at.isoformat() if step.finished_at else None,
            }
        )
    return list(grouped.values())


def list_gate_audit(db: Session, project_id: int) -> list[AssemblyGateAudit]:
    return (
        db.query(AssemblyGateAudit)
        .filter(AssemblyGateAudit.project_id == project_id)
        .order_by(AssemblyGateAudit.id.desc())
        .all()
    )


def ready_details_for_stage(db: Session, stage_name: str, project_id: int | None = None) -> list[dict]:
    """Details whose current required operation is this terminal."""
    target = _norm_stage(stage_name)
    query = db.query(MesJobPartRouteStep)
    if project_id is not None:
        query = query.filter(MesJobPartRouteStep.project_id == project_id)
    rows = []
    for step in query.order_by(MesJobPartRouteStep.id).all():
        stage_key = _norm_stage(step.stage.name if step.stage is not None else step.stage_name)
        if stage_key != target and _norm_stage(step.stage_name) != target:
            continue
        completed = effective_completed(db, step)
        ready = _ready_limit(db, step)
        if completed + 1e-6 < ready:
            rows.append({
                "step_id": step.id,
                "project_id": step.project_id,
                "job_id": step.job_id,
                "part_id": step.part_id,
                "operation_code": step.operation_code,
                "stage_name": step.stage_name,
                "ready_quantity": _qty(ready - completed),
                "completed_quantity": completed,
                "required_quantity": step.required_quantity,
            })
    return rows


def operation_codes_for_stage_name(stage_name: str) -> tuple[str, ...]:
    """Map a terminal stage name onto the detail-route operation codes it performs."""
    normalized = _norm_stage(stage_name)
    codes = []
    for code, candidates in _STAGE_CANDIDATES.items():
        if normalized in {_norm_stage(candidate) for candidate in candidates}:
            codes.append(code)
    return tuple(codes)


def detail_terminal_project_summary(db: Session, stage_name: str) -> dict[int, dict]:
    """Projects with remaining or resumable work on this terminal's own operations.

    A project appears here only when this stage still has quantity to run or an
    in-progress/paused step. A finished operation and another terminal's work
    do not make the project selectable.
    """
    codes = operation_codes_for_stage_name(stage_name)
    if not codes:
        return {}
    steps = (
        db.query(MesJobPartRouteStep)
        .filter(MesJobPartRouteStep.operation_code.in_(codes))
        .all()
    )
    summary: dict[int, dict] = {}
    for step in steps:
        if not step.project_id:
            continue
        completed = effective_completed(db, step)
        ready = _ready_limit(db, step)
        remaining = _qty(max(0.0, ready - completed))
        resumable = step.run_status in {"in_progress", "paused"}
        if remaining <= 0 and not resumable:
            continue
        bucket = summary.setdefault(
            int(step.project_id),
            {"active_detail_ids": set(), "ready_quantity": 0.0, "waiting_operations": 0},
        )
        bucket["active_detail_ids"].add(step.project_line_bom_snapshot_id)
        bucket["ready_quantity"] = _qty(bucket["ready_quantity"] + remaining)
        bucket["waiting_operations"] += 1
    return summary


def terminal_detail_queue(db: Session, project_id: int, operation_codes: tuple[str, ...]) -> list[dict]:
    """Details waiting at one terminal for the selected project."""
    steps = (
        db.query(MesJobPartRouteStep)
        .filter(
            MesJobPartRouteStep.project_id == project_id,
            MesJobPartRouteStep.operation_code.in_(operation_codes),
        )
        .order_by(MesJobPartRouteStep.step_order, MesJobPartRouteStep.id)
        .all()
    )
    cards = []
    for step in steps:
        completed = effective_completed(db, step)
        ready = _ready_limit(db, step)
        if completed + 1e-6 >= ready and step.run_status not in {"in_progress", "paused"}:
            continue
        predecessors = _predecessor_steps(db, step)
        previous = predecessors[-1] if predecessors else None
        following = (
            db.query(MesJobPartRouteStep)
            .filter(
                MesJobPartRouteStep.project_line_bom_snapshot_id == step.project_line_bom_snapshot_id,
                MesJobPartRouteStep.step_order > step.step_order,
            )
            .order_by(MesJobPartRouteStep.step_order, MesJobPartRouteStep.id)
            .first()
        )
        line = (
            db.query(MesJobBomLine)
            .filter(MesJobBomLine.project_line_bom_snapshot_id == step.project_line_bom_snapshot_id)
            .first()
        )
        qrs = []
        if line is not None:
            qrs = [
                {"serial_number": qr.serial_number, "qr_token": qr.qr_token, "source": qr.source}
                for qr in db.query(MesDetailQR).filter(MesDetailQR.bom_line_id == line.id).order_by(MesDetailQR.unit_index).limit(8)
            ]
        operator, acted_at = _latest_step_audit(db, step.id)
        cards.append({
            "step_id": step.id,
            "version": step.version,
            "project_id": step.project_id,
            "job_id": step.job_id,
            "job_number": step.job.job_number if step.job is not None else "",
            "part_code": line.part_number if line is not None else "",
            "part_name": line.part_name if line is not None else "",
            "product_name": line.source_template_name if line is not None else "",
            "operation_code": step.operation_code,
            "stage_name": step.stage_name,
            "run_status": step.run_status,
            "previous_operation": previous.stage_name if previous is not None else None,
            "previous_completed_quantity": effective_completed(db, previous) if previous is not None else None,
            "next_operation": following.stage_name if following is not None else None,
            "required_quantity": step.required_quantity,
            "completed_quantity": completed,
            "ready_quantity": _qty(max(0, ready - completed)),
            "defect_quantity": step.defect_quantity,
            "rework_quantity": step.rework_quantity,
            "standard_minutes": step.standard_minutes,
            "elapsed_seconds": elapsed_seconds(step),
            "operator": operator,
            "acted_at": acted_at,
            "detail_qrs": qrs,
        })
    return cards


def _latest_step_audit(db: Session, step_id: int) -> tuple[str | None, str | None]:
    row = (
        db.query(AuditLog)
        .filter(
            AuditLog.entity_type == "mes_job_part_route_step",
            AuditLog.entity_id == step_id,
            AuditLog.action.in_((
                "part_route_progress",
                "part_route_rework",
                "part_route_start",
                "part_route_pause",
                "part_route_resume",
                "part_route_defect",
            )),
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    if row is None:
        return None, None
    acted_at = row.created_at.isoformat() if getattr(row, "created_at", None) else None
    return row.username, acted_at


def detail_qr_route_history(db: Session, token: str) -> dict:
    qr = db.query(MesDetailQR).filter(MesDetailQR.qr_token == token).one_or_none()
    if qr is None:
        raise DetailRouteError("detail_qr_not_found", "Detail QR was not found", 404)
    line = qr.bom_line
    snapshot_id = line.project_line_bom_snapshot_id if line is not None else None
    steps = []
    if snapshot_id:
        steps = (
            db.query(MesJobPartRouteStep)
            .filter(MesJobPartRouteStep.project_line_bom_snapshot_id == snapshot_id)
            .order_by(MesJobPartRouteStep.step_order, MesJobPartRouteStep.id)
            .all()
        )
    current = next((step for step in steps if step.is_required and effective_completed(db, step) + 1e-6 < float(step.required_quantity)), None)
    following = None
    if current is not None:
        later = [step for step in steps if step.step_order > current.step_order]
        following = later[0] if later else None
    part = qr.part
    job = qr.job
    return {
        "serial_number": qr.serial_number,
        "part_code": getattr(part, "part_number", "") or getattr(line, "part_number", ""),
        "part_name": getattr(part, "name", "") or getattr(line, "part_name", ""),
        "project_id": job.project_id if job is not None else None,
        "job_id": qr.job_id,
        "bom_line_id": qr.bom_line_id,
        "finished_product_hint": getattr(line, "source_template_name", "") or "",
        "current_stage": current.stage_name if current is not None else None,
        "next_stage": following.stage_name if following is not None else None,
        "operations": [
            {
                "operation_code": step.operation_code,
                "stage_name": step.stage_name,
                "is_required": step.is_required,
                "required_quantity": step.required_quantity,
                "completed_quantity": effective_completed(db, step),
                "status": "completed" if effective_completed(db, step) + 1e-6 >= float(step.required_quantity) else step.run_status,
                "run_status": step.run_status,
                "standard_minutes": step.standard_minutes,
                "defect_quantity": step.defect_quantity,
                "rework_quantity": step.rework_quantity,
                "elapsed_seconds": elapsed_seconds(step),
                "operator": _latest_step_audit(db, step.id)[0],
                "acted_at": _latest_step_audit(db, step.id)[1],
            }
            for step in steps
        ],
        "defect_quantity": float(getattr(line, "qc_rejected_quantity", 0) or 0) if line is not None else 0,
        "rework_quantity": float(getattr(line, "qc_rework_quantity", 0) or 0) if line is not None else 0,
    }


def project_route_monitor(db: Session, project_id: int) -> dict:
    """Read-only route cut for one released project."""
    details = list_part_routes(db, project_id)
    families: dict[str, dict] = {}
    for detail in details:
        family = families.setdefault(
            detail["route_family"],
            {
                "route_family": detail["route_family"],
                "details": 0,
                "ready_for_assembly": 0.0,
                "open_quantity": 0.0,
                "defect_quantity": 0.0,
                "rework_quantity": 0.0,
                "longest_elapsed_seconds": 0,
            },
        )
        family["details"] += 1
        for step in detail["steps"]:
            remaining = _qty(float(step["required_quantity"]) - float(step["effective_completed_quantity"]))
            family["defect_quantity"] = _qty(family["defect_quantity"] + float(step["defect_quantity"] or 0))
            family["rework_quantity"] = _qty(family["rework_quantity"] + float(step["rework_quantity"] or 0))
            family["longest_elapsed_seconds"] = max(family["longest_elapsed_seconds"], int(step["elapsed_seconds"] or 0))
            if step["operation_code"] == "YIGISH":
                family["ready_for_assembly"] = _qty(family["ready_for_assembly"] + float(step["effective_completed_quantity"]))
            elif remaining > 0:
                family["open_quantity"] = _qty(family["open_quantity"] + remaining)
    return {"project_id": project_id, "details": details, "families": list(families.values())}


def revise_unstarted_part_route(db: Session, job: MesProductionJob, snapshot_id: int, username: str) -> list[MesJobPartRouteStep]:
    """Replace a released route only while none of its operations have started."""
    steps = (
        db.query(MesJobPartRouteStep)
        .filter(MesJobPartRouteStep.project_line_bom_snapshot_id == snapshot_id)
        .all()
    )
    if any(_qty(step.completed_quantity) > 0 or _qty(step.transferred_to_assembly_quantity) > 0 for step in steps):
        raise DetailRouteError(
            "route_already_started",
            "A started detail route cannot be replaced automatically",
        )
    step_ids = [step.id for step in steps]
    if step_ids:
        db.query(MesJobPartRouteDependency).filter(MesJobPartRouteDependency.step_id.in_(step_ids)).delete(synchronize_session=False)
        db.query(MesJobPartRouteStep).filter(MesJobPartRouteStep.id.in_(step_ids)).delete(synchronize_session=False)
        db.flush()
    created = build_part_routes_for_jobs(db, [job])
    log_action(db, username, "part_route_revise", "project_line_bom_snapshot", snapshot_id, f"steps={len(created)}")
    return created


def reopen_for_rework(
    db: Session,
    step_id: int,
    quantity: float,
    reason: str,
    expected_version: int,
    username: str,
) -> MesJobPartRouteStep:
    if not (reason or "").strip():
        raise DetailRouteError("rework_reason_required", "Rework reason is required", 422)
    step = _lock_step(db, step_id)
    if int(step.version) != int(expected_version):
        raise DetailRouteError("version_conflict", "Detail route step was updated by another transaction")
    amount = _qty(quantity)
    completed = _qty(step.completed_quantity)
    if amount <= 0 or amount > completed + 1e-6:
        raise DetailRouteError("rework_quantity_invalid", "Rework quantity exceeds completed quantity", 422)
    step.completed_quantity = _qty(completed - amount)
    step.rework_quantity = _qty(float(step.rework_quantity or 0) + amount)
    step.finished_at = None
    if step.run_status == "completed":
        step.run_status = "in_progress"
        step.resumed_at = datetime.utcnow()
    step.version = int(step.version) + 1
    log_action(
        db,
        username,
        "part_route_rework",
        "mes_job_part_route_step",
        step.id,
        f"qty={amount};reason={reason.strip()[:240]}",
    )
    db.flush()
    return step
