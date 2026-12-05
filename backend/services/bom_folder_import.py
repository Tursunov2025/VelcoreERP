"""Read constructor folders and append selected details to existing product BOMs.

The constructor tree is only read. Cache files live under the ERP data
directory. Detail names and quantities come from the existing folder scanner.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sqlalchemy import text
from sqlalchemy.orm import Session

from models import (
    BomFolderImportBatch,
    BomFolderImportBatchRow,
    BomFolderImportProject,
    BomFolderImportSource,
    MesBomLine,
    MesProductPart,
    MesProductTemplate,
    User,
)
from services.audit import log_action
from services.mes_bom import next_sort_order, validate_required_quantity
from tools.bom_folder_import.filename_parser import is_generic_kompas_name
from tools.bom_folder_import.scanner import readable_details, scan_tree

DEFAULT_ROOT_ID = "osnovaniya"
DEFAULT_ROOT_PATH = r"\\WINSERVER\Konstruktor papka\Furniture 17.06.2026\Osnovaniya"
BLOCKING_REASONS = {
    "quantity_missing",
    "quantity_missing_on_some_sources",
    "quantity_mismatch",
    "content_conflict",
    "source_unreadable",
}


class BomFolderImportError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def allowed_roots() -> list[dict]:
    raw = (os.getenv("BOM_FOLDER_IMPORT_ROOTS") or "").strip()
    if raw:
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            raise BomFolderImportError("BOM_FOLDER_IMPORT_ROOTS must be a list")
        return parsed
    return [
        {
            "id": DEFAULT_ROOT_ID,
            "label": "Osnovaniya",
            "path": DEFAULT_ROOT_PATH,
        }
    ]


def root_record(root_id: str) -> dict:
    for item in allowed_roots():
        if item.get("id") == root_id:
            return item
    raise BomFolderImportError("Constructor root is not allowed", 404)


def describe_root(item: dict) -> dict:
    path = Path(item["path"])
    message = ""
    available = False
    try:
        if path.is_symlink():
            message = "Constructor root is a symlink and is not opened"
        elif path.is_dir():
            available = True
        else:
            message = "Constructor folder was not found or this Windows user cannot read it"
    except OSError as exc:
        message = f"Constructor folder cannot be read: {exc.strerror or exc}"
    return {
        "id": item["id"],
        "label": item.get("label") or item["id"],
        "available": available,
        "message": message,
    }


def jail(root: Path, relative: str) -> Path:
    """Resolve a relative path that cannot leave the allowed root."""
    raw = (relative or "").strip().replace("\\", "/").strip("/")
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise BomFolderImportError("Path is outside the allowed constructor root")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise BomFolderImportError("Path is outside the allowed constructor root")
    if root.is_symlink():
        raise BomFolderImportError("Constructor root is a symlink and is not opened")
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise BomFolderImportError("A symlink would leave the allowed constructor root")
    try:
        current.relative_to(root)
    except ValueError as exc:
        raise BomFolderImportError("Path is outside the allowed constructor root") from exc
    return current


def list_tree(root_id: str, relative: str = "") -> dict:
    root = _existing_root(root_id)
    current = jail(root, relative)
    if not current.is_dir():
        raise BomFolderImportError("Folder was not found", 404)
    folders = []
    file_count = 0
    try:
        entries = list(current.iterdir())
    except OSError as exc:
        raise BomFolderImportError(
            f"Folder cannot be read: {exc.strerror or exc}"
        ) from exc
    for entry in sorted(entries, key=lambda item: item.name.casefold()):
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                child_files = _immediate_file_count(entry)
                folders.append(
                    {
                        "name": entry.name,
                        "relative_path": _relative(root, entry),
                        "file_count": child_files,
                    }
                )
            elif entry.is_file():
                file_count += 1
        except OSError:
            continue
    return {
        "root_id": root_id,
        "relative_path": relative.replace("\\", "/").strip("/"),
        "file_count": file_count,
        "folders": folders,
    }


def search_folders(root_id: str, query: str, limit: int = 200) -> dict:
    needle = (query or "").strip().casefold()
    if len(needle) < 2:
        return {"matches": []}
    root = _existing_root(root_id)
    matches = []
    for dirpath, dirnames, _filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        kept = []
        for name in dirnames:
            child = current / name
            if child.is_symlink():
                continue
            kept.append(name)
            if needle in name.casefold():
                matches.append(
                    {
                        "name": name,
                        "relative_path": _relative(root, child),
                    }
                )
                if len(matches) >= limit:
                    return {"matches": matches}
        dirnames[:] = kept
    return {"matches": matches}


def folder_details(root_id: str, relative: str, offset: int = 0, limit: int = 40) -> dict:
    root = _existing_root(root_id)
    current = jail(root, relative)
    if not current.is_dir():
        raise BomFolderImportError("Folder was not found", 404)
    manifest = _cached_scan(root_id, current)
    details = [
        _public_detail(_refresh_hashes(current, item), relative)
        for item in readable_details(manifest)
    ]
    details.sort(key=lambda item: (item["detail_name"].casefold(), item["fingerprint"]))
    start = max(0, offset)
    page = details[start:start + max(1, min(limit, 200))]
    blocked = sum(1 for item in details if item["blocked_reason"])
    return {
        "root_id": root_id,
        "relative_path": relative.replace("\\", "/").strip("/"),
        "total": len(details),
        "blocked": blocked,
        "offset": start,
        "details": page,
        "scanned_at": manifest.get("finished_at") or manifest.get("generated_at"),
        "source_written": False,
    }


def search_templates(db: Session, query: str, folder_name: str = "") -> dict:
    term = (query or "").strip()
    rows = (
        db.query(MesProductTemplate)
        .filter(
            MesProductTemplate.is_active.is_(True),
            MesProductTemplate.deleted_at.is_(None),
        )
        .order_by(MesProductTemplate.code)
    )
    if term:
        like = f"%{term}%"
        rows = rows.filter(
            MesProductTemplate.code.ilike(like) | MesProductTemplate.name.ilike(like)
        )
    templates = [
        {"id": row.id, "code": row.code, "name": row.name, "auto_confirmed": False}
        for row in rows.limit(30).all()
    ]
    hint = _name_hint(folder_name)
    suggestions = []
    if hint:
        for row in (
            db.query(MesProductTemplate)
            .filter(
                MesProductTemplate.is_active.is_(True),
                MesProductTemplate.deleted_at.is_(None),
            )
            .all()
        ):
            if hint.casefold() == (row.name or "").casefold() or hint.casefold() == (row.code or "").casefold():
                suggestions.append(
                    {
                        "id": row.id,
                        "code": row.code,
                        "name": row.name,
                        "auto_confirmed": False,
                    }
                )
    return {"templates": templates, "suggestions": suggestions}


def create_project(db: Session, user: User, root_id: str) -> dict:
    root_record(root_id)
    project = BomFolderImportProject(username=user.username, root_id=root_id, selections_json="[]")
    db.add(project)
    db.commit()
    db.refresh(project)
    return _project_payload(project)


def save_project(db: Session, user: User, project_id: int, selections: list[dict]) -> dict:
    project = _own_project(db, user, project_id)
    clean = [_selection(item) for item in selections]
    project.selections_json = json.dumps(clean, ensure_ascii=False)
    project.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(project)
    return _project_payload(project)


def list_projects(db: Session, user: User) -> dict:
    rows = (
        db.query(BomFolderImportProject)
        .filter(BomFolderImportProject.username == user.username)
        .order_by(BomFolderImportProject.updated_at.desc(), BomFolderImportProject.id.desc())
        .limit(20)
        .all()
    )
    return {"projects": [_project_payload(row) for row in rows]}


def preview_project(db: Session, user: User, project_id: int) -> dict:
    project = _own_project(db, user, project_id)
    plan = _plan(db, project, write=False)
    return plan


def import_project(db: Session, user: User, project_id: int) -> dict:
    project = _own_project(db, user, project_id)
    try:
        plan = _plan(db, project, write=True)
        _write_plan(db, user, project, plan)
        db.commit()
    except BomFolderImportError as exc:
        db.rollback()
        _record_failure(db, user, project, exc.message)
        raise
    except Exception as exc:
        db.rollback()
        _record_failure(db, user, project, "Import was rolled back")
        raise BomFolderImportError("Import was rolled back") from exc
    batch = (
        db.query(BomFolderImportBatch)
        .filter(BomFolderImportBatch.project_id == project.id)
        .order_by(BomFolderImportBatch.id.desc())
        .first()
    )
    return json.loads(batch.summary_json)


def list_history(db: Session, limit: int = 30) -> dict:
    rows = (
        db.query(BomFolderImportBatch)
        .order_by(BomFolderImportBatch.id.desc())
        .limit(limit)
        .all()
    )
    return {"batches": [_batch_summary(row) for row in rows]}


def get_history(db: Session, batch_id: int) -> dict:
    batch = db.query(BomFolderImportBatch).filter(BomFolderImportBatch.id == batch_id).first()
    if not batch:
        raise BomFolderImportError("Import history was not found", 404)
    payload = _batch_summary(batch)
    payload["rows"] = [
        {
            "template_id": row.template_id,
            "fingerprint": row.fingerprint,
            "detail_name": row.detail_name,
            "status": row.status,
            "message": row.message,
            "bom_line_id": row.bom_line_id,
            "part_id": row.part_id,
        }
        for row in db.query(BomFolderImportBatchRow)
        .filter(BomFolderImportBatchRow.batch_id == batch.id)
        .order_by(BomFolderImportBatchRow.id)
        .all()
    ]
    return payload


def blocking_reason(detail: dict) -> str | None:
    name = detail.get("detail_name") or ""
    if is_generic_kompas_name(name):
        return "generic_name"
    if detail.get("quantity") is None:
        return "quantity_missing"
    reasons = set(detail.get("review_reasons") or [])
    if "content_conflict" in reasons:
        return "content_conflict"
    hit = sorted(BLOCKING_REASONS & reasons)
    return hit[0] if hit else None


def detail_fingerprint(folder: str, detail_key: str, primary_relative_path: str) -> str:
    """Stable source identity. File bytes are not part of it."""
    folder_text = (folder or "").replace("\\", "/").strip("/")
    key_text = detail_key or ""
    path_text = (primary_relative_path or "").replace("\\", "/")
    raw = f"{folder_text}\n{key_text}\n{path_text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def content_sha256(detail: dict) -> str:
    """Hash of the related source files. This changes when their bytes change."""
    files = []
    for key in ("source_files", "attachments"):
        files.extend(detail.get(key) or [])
    files = sorted(files, key=lambda item: (item.get("relative_path") or "").casefold())
    raw = "\n".join(
        f"{item.get('relative_path')}|{item.get('sha256')}" for item in files
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _plan(db: Session, project: BomFolderImportProject, *, write: bool) -> dict:
    selections = json.loads(project.selections_json or "[]")
    root = _existing_root(project.root_id)
    prepared = []
    for selection in selections:
        folder = selection["folder_path"]
        current = jail(root, folder)
        manifest = _cached_scan(project.root_id, current)
        detail = _find_detail(readable_details(manifest), selection)
        if detail is None:
            raise BomFolderImportError(
                f"Detail was not found in {folder}: {selection.get('detail_name') or selection.get('detail_key')}"
            )
        detail = _refresh_hashes(current, detail)
        fingerprint = detail_fingerprint(
            folder,
            selection["detail_key"],
            selection["primary_relative_path"],
        )
        reason = blocking_reason(detail)
        template_id = int(selection["template_id"])
        template = (
            db.query(MesProductTemplate)
            .filter(
                MesProductTemplate.id == template_id,
                MesProductTemplate.is_active.is_(True),
                MesProductTemplate.deleted_at.is_(None),
            )
            .first()
        )
        if template is None:
            raise BomFolderImportError(f"Active product template {template_id} was not found")
        current_hash = content_sha256(detail)
        previous = (
            db.query(BomFolderImportSource)
            .filter(
                BomFolderImportSource.template_id == template.id,
                BomFolderImportSource.fingerprint == fingerprint,
            )
            .first()
        )
        status = "ready"
        message = ""
        if reason:
            status = "skipped"
            message = reason
        elif previous and previous.content_sha256 != current_hash:
            status = "changed"
            message = "Source file content changed. Existing BOM row was kept."
        elif previous:
            status = "duplicate"
            message = "This source file is already on the product BOM"
        prepared.append(
            {
                "folder_path": folder,
                "template_id": template.id,
                "template_code": template.code,
                "template_name": template.name,
                "detail_name": detail["detail_name"],
                "detail_key": detail["detail_key"],
                "quantity": detail.get("quantity"),
                "fingerprint": fingerprint,
                "content_sha256": current_hash,
                "source_files": detail.get("source_files") or [],
                "attachments": detail.get("attachments") or [],
                "status": status,
                "message": message,
                "kompas_present": bool(detail.get("kompas")),
            }
        )
    if write:
        ready_templates = {item["template_id"] for item in prepared if item["status"] == "ready"}
        found = {
            row.id
            for row in db.query(MesProductTemplate.id)
            .filter(MesProductTemplate.id.in_(ready_templates or [-1]))
            .all()
        }
        missing = sorted(ready_templates - found)
        if missing:
            raise BomFolderImportError(f"Active product template {missing[0]} was not found")
    return {
        "project_id": project.id,
        "root_id": project.root_id,
        "products": len({item["template_id"] for item in prepared if item["status"] == "ready"}),
        "selected": len(prepared),
        "ready": sum(1 for item in prepared if item["status"] == "ready"),
        "skipped": sum(1 for item in prepared if item["status"] == "skipped"),
        "duplicates": sum(1 for item in prepared if item["status"] == "duplicate"),
        "changed": sum(1 for item in prepared if item["status"] == "changed"),
        "rows": prepared,
    }


def _write_plan(db: Session, user: User, project: BomFolderImportProject, plan: dict) -> None:
    created = []
    for item in plan["rows"]:
        if item["status"] != "ready":
            continue
        quantity = float(item["quantity"])
        validate_required_quantity(quantity)
        part = MesProductPart(
            part_number=_allocate_part_number(db),
            name=item["detail_name"],
            unit="dona",
            description=_description(item),
            template_id=item["template_id"],
            created_by=user.username,
        )
        db.add(part)
        db.flush()
        line = MesBomLine(
            template_id=item["template_id"],
            part_id=part.id,
            required_quantity=quantity,
            produced_quantity=0,
            accepted_quantity=0,
            rejected_quantity=0,
            unit=part.unit,
            notes=f"bom-folder-import:{item['fingerprint']}",
            sort_order=next_sort_order(db, item["template_id"]),
        )
        db.add(line)
        db.flush()
        db.add(
            BomFolderImportSource(
                template_id=item["template_id"],
                fingerprint=item["fingerprint"],
                content_sha256=item["content_sha256"],
                relative_path=item["source_files"][0]["relative_path"] if item["source_files"] else "",
                bom_line_id=line.id,
                part_id=part.id,
            )
        )
        created.append((item, part, line))
    for item, part, line in created:
        checked = (
            db.query(MesBomLine)
            .filter(
                MesBomLine.id == line.id,
                MesBomLine.template_id == item["template_id"],
                MesBomLine.part_id == part.id,
                MesBomLine.deleted_at.is_(None),
            )
            .first()
        )
        if checked is None or float(checked.required_quantity) != float(item["quantity"]):
            raise BomFolderImportError(
                f"BOM check failed for template {item['template_id']} detail {item['detail_name']}"
            )
    summary = {
        "project_id": project.id,
        "root_id": project.root_id,
        "products": len({item["template_id"] for item, _part, _line in created}),
        "imported": len(created),
        "skipped": plan["skipped"],
        "duplicates": plan["duplicates"],
        "changed": plan["changed"],
        "rows": [
            {
                "template_id": item["template_id"],
                "template_code": item["template_code"],
                "template_name": item["template_name"],
                "detail_name": item["detail_name"],
                "quantity": item["quantity"],
                "status": "imported" if item["status"] == "ready" else item["status"],
                "message": item["message"],
                "fingerprint": item["fingerprint"],
            }
            for item in plan["rows"]
        ],
    }
    for item, part, line in created:
        for row in summary["rows"]:
            if row["fingerprint"] == item["fingerprint"] and row["template_id"] == item["template_id"] and row["status"] == "imported":
                row["part_id"] = part.id
                row["bom_line_id"] = line.id
                row["part_number"] = part.part_number
                break
    batch = BomFolderImportBatch(
        project_id=project.id,
        username=user.username,
        root_id=project.root_id,
        status="imported",
        summary_json=json.dumps(summary, ensure_ascii=False),
    )
    db.add(batch)
    db.flush()
    for item, part, line in created:
        db.add(
            BomFolderImportBatchRow(
                batch_id=batch.id,
                template_id=item["template_id"],
                fingerprint=item["fingerprint"],
                detail_name=item["detail_name"],
                status="imported",
                message="",
                bom_line_id=line.id,
                part_id=part.id,
            )
        )
    for item in plan["rows"]:
        if item["status"] == "ready":
            continue
        db.add(
            BomFolderImportBatchRow(
                batch_id=batch.id,
                template_id=item["template_id"],
                fingerprint=item["fingerprint"],
                detail_name=item["detail_name"],
                status=item["status"],
                message=item["message"],
            )
        )
    for source in db.query(BomFolderImportSource).filter(BomFolderImportSource.batch_id.is_(None)).all():
        if source.batch_id is None and any(part.id == source.part_id for _item, part, _line in created):
            source.batch_id = batch.id
    log_action(
        db,
        user.username,
        "create",
        "bom_folder_import",
        batch.id,
        f"imported={len(created)}; skipped={plan['skipped']}; duplicates={plan['duplicates']}",
    )
    summary["batch_id"] = batch.id
    batch.summary_json = json.dumps(summary, ensure_ascii=False)


def _record_failure(db: Session, user: User, project: BomFolderImportProject, message: str) -> None:
    batch = BomFolderImportBatch(
        project_id=project.id,
        username=user.username,
        root_id=project.root_id,
        status="failed",
        summary_json=json.dumps({"imported": 0, "error": message}, ensure_ascii=False),
        error_message=message,
    )
    db.add(batch)
    log_action(db, user.username, "create", "bom_folder_import", None, f"rolled back: {message}"[:500])
    db.commit()


def _find_detail(details: list[dict], selection: dict) -> dict | None:
    wanted_key = selection.get("detail_key")
    wanted_path = selection.get("primary_relative_path")
    for detail in details:
        if wanted_key and detail.get("detail_key") != wanted_key:
            continue
        paths = [item.get("relative_path") for item in detail.get("source_files") or []]
        if wanted_path and wanted_path not in paths:
            continue
        return detail
    return None


def _public_detail(detail: dict, folder: str) -> dict:
    reason = blocking_reason(detail)
    files = detail.get("source_files") or []
    primary = next((item for item in files if item.get("extension") == ".m3d"), files[0] if files else {})
    return {
        "detail_key": detail.get("detail_key"),
        "detail_name": detail.get("detail_name"),
        "quantity": detail.get("quantity"),
        "blocked_reason": reason,
        "review_reasons": detail.get("review_reasons") or [],
        "original_filename": primary.get("original_filename"),
        "extension": primary.get("extension"),
        "relative_path": primary.get("relative_path"),
        "source_files": [
            {
                "original_filename": item.get("original_filename"),
                "extension": item.get("extension"),
                "relative_path": item.get("relative_path"),
                "sha256": item.get("sha256"),
            }
            for item in files
        ],
        "attachments": [
            {
                "original_filename": item.get("original_filename"),
                "extension": item.get("extension"),
                "relative_path": item.get("relative_path"),
            }
            for item in detail.get("attachments") or []
        ],
        "kompas_present": bool(detail.get("kompas")),
        "fingerprint": detail_fingerprint(
            folder,
            detail.get("detail_key") or "",
            primary.get("relative_path") or "",
        ),
        "content_sha256": content_sha256(detail),
        "folder_path": folder.replace("\\", "/").strip("/"),
    }


def _selection(item: dict) -> dict:
    required = ("folder_path", "detail_key", "primary_relative_path", "template_id", "detail_name")
    if any(not item.get(key) and item.get(key) != 0 for key in required):
        raise BomFolderImportError("Each selection needs a folder, detail, and product template")
    return {
        "folder_path": str(item["folder_path"]).replace("\\", "/").strip("/"),
        "detail_key": str(item["detail_key"]),
        "primary_relative_path": str(item["primary_relative_path"]),
        "template_id": int(item["template_id"]),
        "detail_name": str(item["detail_name"]),
        "content_sha256": str(item.get("content_sha256") or ""),
    }


def _project_payload(project: BomFolderImportProject) -> dict:
    return {
        "id": project.id,
        "root_id": project.root_id,
        "selections": json.loads(project.selections_json or "[]"),
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


def _batch_summary(batch: BomFolderImportBatch) -> dict:
    summary = json.loads(batch.summary_json or "{}")
    summary.update(
        {
            "id": batch.id,
            "project_id": batch.project_id,
            "username": batch.username,
            "root_id": batch.root_id,
            "status": batch.status,
            "error_message": batch.error_message or "",
            "created_at": batch.created_at,
        }
    )
    return summary


def _own_project(db: Session, user: User, project_id: int) -> BomFolderImportProject:
    project = db.query(BomFolderImportProject).filter(BomFolderImportProject.id == project_id).first()
    if not project or project.username != user.username:
        raise BomFolderImportError("Import project was not found", 404)
    return project


def _existing_root(root_id: str) -> Path:
    item = root_record(root_id)
    described = describe_root(item)
    if not described["available"]:
        raise BomFolderImportError(described["message"] or "Constructor folder is not available", 404)
    return Path(item["path"])


def _cached_scan(root_id: str, folder: Path) -> dict:
    stamp = _stamp(folder)
    cache = _cache_path(root_id, folder)
    if cache.is_file():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = None
        if cached and cached.get("stamp") == stamp and cached.get("manifest"):
            return cached["manifest"]
    manifest = scan_tree(folder)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps({"stamp": stamp, "manifest": manifest}, ensure_ascii=False),
        encoding="utf-8",
    )
    return manifest


def _stamp(folder: Path) -> str:
    """Content stamp. Same size and the same mtime second still miss the cache."""
    digest = hashlib.sha256()
    count = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = [name for name in dirnames if not (current / name).is_symlink()]
        for name in sorted(filenames, key=str.casefold):
            path = current / name
            if path.is_symlink():
                continue
            relative = path.relative_to(folder).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            try:
                digest.update(_file_sha256(path).encode("ascii"))
            except OSError:
                digest.update(b"unreadable")
            digest.update(b"\n")
            count += 1
    digest.update(str(count).encode("ascii"))
    return digest.hexdigest()


def _refresh_hashes(scan_root: Path, detail: dict) -> dict:
    """Replace cached file hashes with the bytes currently on disk."""
    refreshed = {**detail}
    for key in ("source_files", "attachments"):
        refreshed[key] = [_refresh_file(scan_root, item) for item in detail.get(key) or []]
    return refreshed


def _refresh_file(scan_root: Path, item: dict) -> dict:
    relative = (item.get("relative_path") or "").replace("\\", "/").strip("/")
    if not relative or ".." in Path(relative).parts:
        return {**item, "sha256": None}
    path = scan_root.joinpath(*relative.split("/"))
    try:
        path.relative_to(scan_root)
    except ValueError:
        return {**item, "sha256": None}
    if path.is_symlink() or not path.is_file():
        return {**item, "sha256": None}
    try:
        return {**item, "sha256": _file_sha256(path)}
    except OSError:
        return {**item, "sha256": None}


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _cache_path(root_id: str, folder: Path) -> Path:
    raw = (os.getenv("BOM_FOLDER_IMPORT_CACHE") or "").strip()
    base = Path(raw) if raw else _default_cache()
    digest = hashlib.sha256(str(folder).encode("utf-8")).hexdigest()
    return base / root_id / f"{digest}.json"


def _default_cache() -> Path:
    from config.paths import DATA_ROOT

    return Path(DATA_ROOT) / "bom_folder_import_cache"


def _immediate_file_count(folder: Path) -> int:
    count = 0
    try:
        for entry in folder.iterdir():
            if entry.is_symlink():
                continue
            if entry.is_file():
                count += 1
    except OSError:
        return 0
    return count


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _name_hint(folder_name: str) -> str:
    name = Path(folder_name.replace("\\", "/")).name if folder_name else ""
    if not name:
        return ""
    parts = name.split(".", 1)
    if len(parts) == 2 and parts[0].isdigit():
        name = parts[1]
    return name.strip(" +")


def _description(item: dict) -> str:
    lines = ["Constructor source. Files were not copied."]
    lines.append(f"Folder: {item['folder_path']}")
    for source in item["source_files"]:
        lines.append(f"File: {source.get('relative_path')} ({source.get('extension')})")
    for source in item["attachments"]:
        lines.append(f"Attachment: {source.get('relative_path')}")
    lines.append(f"Fingerprint: {item['fingerprint']}")
    return "\n".join(lines)


def _allocate_part_number(db: Session) -> str:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        for _ in range(100):
            number = db.execute(text("SELECT nextval('mes_product_part_number_seq')")).scalar()
            candidate = f"K{int(number):05d}"
            exists = (
                db.query(MesProductPart.id)
                .filter(MesProductPart.part_number == candidate)
                .first()
            )
            if not exists:
                return candidate
        raise BomFolderImportError("Could not generate a unique part code", 500)
    highest = 0
    for (number,) in db.query(MesProductPart.part_number).all():
        if number and str(number).startswith("K") and str(number)[1:].isdigit():
            highest = max(highest, int(str(number)[1:]))
    return f"K{highest + 1:05d}"
