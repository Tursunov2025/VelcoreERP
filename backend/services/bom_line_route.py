"""Attach one MesRouteLibrary route to one BOM or assembly line.

The library name is the line identity (`bom-line-{id}` or `yigish-line-{id}`).
Release copies those steps into MesJobPartRouteStep once. Editing the library
later does not rewrite a released snapshot. No second route table is used.
"""

from __future__ import annotations

from sqlalchemy.orm import Session, object_session

from models import MesProductionStage, MesRouteLibrary, MesRouteLibraryStep, MesYigishLine
from services.detail_route_engine import _STAGE_CANDIDATES, _norm_stage

WAREHOUSE_CODES = {"OMBOR", "TRACE", "YIGISH"}


class BomRouteError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def line_library_name(kind: str, line_id: int) -> str:
    if kind not in {"bom", "yigish"}:
        raise BomRouteError("Unknown route owner")
    return f"{kind}-line-{int(line_id)}"


def route_summary(line) -> dict | None:
    session = object_session(line)
    if session is None:
        return None
    kind = "yigish" if isinstance(line, MesYigishLine) else "bom"
    library = (
        session.query(MesRouteLibrary)
        .filter(
            MesRouteLibrary.name == line_library_name(kind, line.id),
            MesRouteLibrary.is_active.is_(True),
        )
        .first()
    )
    if library is None or not library.steps:
        return None
    steps = sorted(library.steps, key=lambda item: (item.step_order, item.id))
    names = [(step.stage.name if step.stage is not None else "") for step in steps]
    return {
        "library_id": library.id,
        "name": _display_name(library),
        "kind": kind,
        "operation_count": len(steps),
        "sequence": " → ".join(name for name in names if name),
        "status": "active" if library.is_active else "inactive",
    }


def assign_catalog_route(db: Session, line, library_id: int, username: str) -> MesRouteLibrary:
    source = _active_library(db, library_id)
    if source.name.startswith("bom-line-") or source.name.startswith("yigish-line-"):
        owner_kind, owner_id = source.name.split("-line-", 1)
        kind = "yigish" if isinstance(line, MesYigishLine) else "bom"
        if owner_kind != kind or int(owner_id) != int(line.id):
            raise BomRouteError("Bu marshrut boshqa detalga biriktirilgan", 409)
        return source
    return _write_line_library(
        db,
        line,
        _display_name(source),
        [
            {
                "stage_id": step.stage_id,
                "is_required": bool(step.is_required),
                "estimated_minutes": step.estimated_minutes,
            }
            for step in sorted(source.steps, key=lambda item: (item.step_order, item.id))
        ],
        username,
    )


def save_line_route(db: Session, line, name: str, steps: list[dict], username: str) -> MesRouteLibrary:
    if not steps:
        raise BomRouteError("Marshrutda kamida bitta operatsiya bo‘lishi kerak")
    return _write_line_library(db, line, name, steps, username)


def _write_line_library(db: Session, line, name: str, steps: list[dict], username: str) -> MesRouteLibrary:
    kind = "yigish" if isinstance(line, MesYigishLine) else "bom"
    if kind == "bom" and line.template_id is None:
        raise BomRouteError("BOM qatori topilmadi", 404)
    prepared = _prepare_steps(db, steps)
    _reject_production_route_for_stock(line, prepared)
    title = (name or "").strip() or _display_fallback(line)
    library_name = line_library_name(kind, line.id)
    library = (
        db.query(MesRouteLibrary)
        .filter(MesRouteLibrary.name == library_name)
        .first()
    )
    if library is None:
        library = MesRouteLibrary(
            name=library_name,
            description=title,
            created_by=username,
            is_active=True,
        )
        db.add(library)
        db.flush()
    else:
        library.description = title
        library.is_active = True
        for step in list(library.steps):
            db.delete(step)
        db.flush()
    for order, item in enumerate(prepared, start=1):
        db.add(MesRouteLibraryStep(
            library_id=library.id,
            stage_id=item["stage_id"],
            step_order=order,
            estimated_minutes=item["estimated_minutes"],
            is_required=item["is_required"],
            required_parts_count=0,
            instructions="",
        ))
    db.flush()
    return library


def _prepare_steps(db: Session, steps: list[dict]) -> list[dict]:
    prepared = []
    seen_stage = set()
    for raw in steps:
        stage = db.get(MesProductionStage, int(raw["stage_id"]))
        if stage is None or not stage.is_active:
            raise BomRouteError("Terminal topilmadi")
        code = _operation_code(stage.name)
        if code is None:
            raise BomRouteError(f"{stage.name} terminali detal marshrutiga bog‘lanmagan")
        if stage.id in seen_stage:
            raise BomRouteError("Bir xil terminal marshrutda ikki marta yozilmaydi")
        seen_stage.add(stage.id)
        minutes = raw.get("estimated_minutes")
        if minutes is not None and int(minutes) < 0:
            raise BomRouteError("estimated_minutes manfiy bo‘lmasin")
        prepared.append({
            "stage_id": stage.id,
            "code": code,
            "is_required": bool(raw.get("is_required", True)),
            "estimated_minutes": None if minutes is None else int(minutes),
        })
    return prepared


def _reject_production_route_for_stock(line, steps: list[dict]) -> None:
    usage = (getattr(line, "usage_type", "") or "").strip().lower()
    stock = usage in {"warehouse", "stock", "ombor"}
    if not stock:
        return
    if any(item["code"] not in WAREHOUSE_CODES for item in steps):
        raise BomRouteError("Ombor detali uchun ishlab chiqarish operatsiyasi qo‘yilmaydi")


def _operation_code(stage_name: str) -> str | None:
    normalized = _norm_stage(stage_name)
    for code, candidates in _STAGE_CANDIDATES.items():
        if normalized in {_norm_stage(candidate) for candidate in candidates}:
            return code
    return None


def _active_library(db: Session, library_id: int) -> MesRouteLibrary:
    library = db.get(MesRouteLibrary, int(library_id))
    if library is None or not library.is_active or not library.steps:
        raise BomRouteError("Marshrut topilmadi", 404)
    return library


def _display_name(library: MesRouteLibrary) -> str:
    text = (library.description or "").strip()
    if text and not text.startswith("bom-line-") and not text.startswith("yigish-line-"):
        return text
    return library.name


def _display_fallback(line) -> str:
    part = getattr(line, "part", None)
    if part is not None and getattr(part, "name", None):
        return part.name
    return "Detal marshruti"
