"""Read-only scan of constructor folders into a BOM import manifest.

The scanner never writes inside the source tree, never deletes or copies
source files, and never contacts the ERP database or API.
"""

from __future__ import annotations

import hashlib
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.bom_folder_import.classify import (
    directory_role,
    excluded_empty_source,
    file_role,
    product_match,
)
from tools.bom_folder_import.filename_parser import (
    detail_key,
    is_generic_kompas_name,
    parse_filename,
)
from tools.bom_folder_import.kompas_meta import KompasReadError, read_m3d_metadata

MANIFEST_VERSION = "1.0"
TASHKENT = timezone(timedelta(hours=5), name="Asia/Tashkent")
HASH_CHUNK = 1024 * 1024
PRIMARY_ORDER = {".m3d": 0, ".dxf": 1}


def readable_details(manifest: dict) -> list[dict]:
    """Details already grouped by scan_tree, plus unassigned files grouped the same way.

    Unassigned files are the ones that sit in a folder the scanner does not
    treat as a product. They still use ``_details_for_product`` so an m3d and
    dxf pair does not become two BOM rows.
    """
    rows: list[dict] = []
    for product in manifest.get("products") or []:
        for detail in product.get("details") or []:
            rows.append({**detail, "product_key": product.get("product_key") or ""})
    unassigned = manifest.get("unassigned_files") or []
    primaries = [_with_detail_key(item) for item in unassigned if item.get("role") == "primary"]
    attachments = [_with_detail_key(item) for item in unassigned if item.get("role") == "attachment"]
    if primaries or attachments:
        synthetic = {
            "product_key": "",
            "relative_path": "",
            "primary_files": primaries,
            "attachment_files": attachments,
        }
        conflicts: list[dict] = []
        synthetic["details"] = _details_for_product(synthetic, conflicts)
        _attach_igs(synthetic, conflicts)
        for detail in synthetic["details"]:
            rows.append({**detail, "product_key": ""})
    return rows


def _with_detail_key(record: dict) -> dict:
    item = dict(record)
    item["detail_key"] = item.get("detail_key") or detail_key(item.get("detail_name") or "")
    return item


def scan_tree(source: Path) -> dict:
    """Walk source and return a versioned manifest. Source is only read."""
    root = Path(source)
    started = _now()
    errors: list[dict] = []
    directories: list[dict] = []
    files: list[dict] = []

    if not root.exists() or not root.is_dir():
        errors.append(
            {
                "path": "",
                "operation": "list",
                "error": "source directory does not exist",
            }
        )
        return _empty_manifest(root, started, errors)

    def onerror(exc: OSError) -> None:
        errors.append(
            {
                "path": _relative(getattr(exc, "filename", "") or "", root),
                "operation": "list",
                "error": f"{type(exc).__name__}: {exc.strerror or exc}",
            }
        )

    for dirpath, dirnames, filenames in os.walk(root, onerror=onerror, followlinks=False):
        dirnames.sort(key=str.casefold)
        filenames.sort(key=str.casefold)
        current = Path(dirpath)
        rel = _relative(current, root)
        directories.append(_directory_record(current, rel))
        for filename in filenames:
            record = _file_record(current / filename, rel, root, errors)
            files.append(record)
            if len(files) % 200 == 0:
                print(f"scanned {len(files)} files", file=sys.stderr)

    manifest = _build(root, directories, files, errors, started)
    manifest["finished_at"] = _now()
    return manifest


def _build(
    root: Path,
    directories: list[dict],
    files: list[dict],
    errors: list[dict],
    started: str,
) -> dict:
    dir_by_path = {item["relative_path"]: item for item in directories}
    product_dirs = [item for item in directories if item["product_match"]]
    products: dict[str, dict] = {}
    for item in product_dirs:
        products[item["relative_path"]] = _new_product(item)

    for item in directories:
        owner = _owner_product(item["relative_path"], dir_by_path)
        item["product_key"] = owner
        if item["role"] and owner in products:
            products[owner]["role_folders"].append(
                {
                    "relative_path": item["relative_path"],
                    "role": item["role"],
                }
            )

    unassigned: list[dict] = []
    for record in files:
        owner = _owner_product(record["relative_directory"], dir_by_path)
        record["product_key"] = owner
        if owner not in products:
            unassigned.append(record)
            continue
        role = record["role"]
        if role == "primary":
            products[owner]["primary_files"].append(record)
        elif role == "attachment":
            products[owner]["attachment_files"].append(record)
        elif role == "frw_review":
            products[owner]["frw_review"].append(_frw_row(record))
        else:
            products[owner]["ignored_files"].append(_ignored_row(record))

    conflicts: list[dict] = []
    shared_input: dict[str, list[dict]] = defaultdict(list)
    for product in products.values():
        details = _details_for_product(product, conflicts)
        product["details"] = details
        for detail in details:
            shared_input[detail["detail_key"].split("~", 1)[0]].append(
                {"product_key": product["product_key"], "detail": detail}
            )
        _attach_igs(product, conflicts)
        _mark_import_flag(product)
        _sort_product(product)

    shared_groups = _shared_groups(shared_input, conflicts)
    empty_directories = [
        {
            "relative_path": item["relative_path"],
            "product_key": item["product_key"],
            "role": item["role"],
            "excluded_from_import": excluded_empty_source(Path(item["relative_path"]).name)
            if item["relative_path"]
            else False,
        }
        for item in directories
        if item["empty"]
    ]

    product_list = sorted(products.values(), key=lambda item: item["relative_path"].casefold())
    for product in product_list:
        product.pop("primary_files", None)
        product.pop("attachment_files", None)

    conflicts.sort(key=lambda item: (item["conflict_type"], item["detail_key"], item["conflict_id"]))
    return {
        "manifest_version": MANIFEST_VERSION,
        "generated_at": started,
        "finished_at": None,
        "time_zone": "Asia/Tashkent",
        "source_root": str(root),
        "erp_contacted": False,
        "source_written": False,
        "directories": directories,
        "products": product_list,
        "unassigned_files": [_public_file(item) for item in unassigned],
        "shared_detail_groups": shared_groups,
        "conflicts": conflicts,
        "empty_directories": empty_directories,
        "errors": errors,
    }


def _details_for_product(product: dict, conflicts: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for record in product["primary_files"]:
        grouped[record["detail_key"]].append(record)

    details: list[dict] = []
    for key, records in sorted(grouped.items(), key=lambda item: item[0]):
        by_ext: dict[str, list[dict]] = defaultdict(list)
        for record in records:
            by_ext[record["extension"]].append(record)
        conflicted = False
        for ext, same in sorted(by_ext.items()):
            hashes = {item["sha256"] for item in same if item["sha256"]}
            if len(same) > 1 and len(hashes) > 1:
                conflicted = True
                conflict_id = f"content:{product['product_key']}:{key}:{ext}"
                conflicts.append(
                    {
                        "conflict_id": conflict_id,
                        "conflict_type": "same_product_same_name_different_content",
                        "detail_key": key,
                        "detail_name": records[0]["detail_name"],
                        "product_keys": [product["product_key"]],
                        "relative_paths": [item["relative_path"] for item in same],
                        "extensions": [ext],
                        "sha256_list": [item["sha256"] for item in same],
                        "quantities": [item["quantity"] for item in same],
                        "message": "Same detail name and format in one product have different file contents",
                    }
                )
        if conflicted:
            for index, record in enumerate(
                sorted(records, key=lambda item: item["relative_path"].casefold()),
                start=1,
            ):
                details.append(_detail_from_files(f"{key}~{index}", [record], split=True))
            continue
        details.append(_detail_from_files(key, records, split=False))
    return details


def _detail_from_files(key: str, records: list[dict], *, split: bool) -> dict:
    ordered = sorted(
        records,
        key=lambda item: (PRIMARY_ORDER.get(item["extension"], 9), item["relative_path"].casefold()),
    )
    display = next((item for item in ordered if item["extension"] == ".m3d"), ordered[0])
    quantities = [item["quantity"] for item in ordered]
    present = [value for value in quantities if value is not None]
    unique = sorted(set(present))
    reasons: list[str] = []
    if any(value is None for value in quantities):
        reasons.append("quantity_missing_on_some_sources")
    if len(unique) > 1:
        reasons.append("quantity_mismatch")
    if split:
        reasons.append("content_conflict")
    if any(item["sha256"] is None for item in ordered):
        reasons.append("source_unreadable")
    quantity = None if len(unique) != 1 or any(value is None for value in quantities) else unique[0]
    if quantity is None and "quantity_missing_on_some_sources" not in reasons and not unique:
        reasons.append("quantity_missing")
    kompas_reasons, kompas = _merge_kompas(ordered)
    reasons.extend(kompas_reasons)
    return {
        "detail_key": key,
        "base_detail_key": key.split("~", 1)[0],
        "detail_name": display["detail_name"],
        "quantity": quantity,
        "needs_review": bool(reasons),
        "review_reasons": sorted(set(reasons)),
        "dimensions": display["dimensions"],
        "source_files": [_public_file(item) for item in ordered],
        "attachments": [],
        "kompas": kompas,
    }


def _merge_kompas(records: list[dict]) -> tuple[list[str], dict | None]:
    metas = [item["kompas"] for item in records if item.get("kompas")]
    if not metas:
        return [], None
    merged = metas[0]
    reasons: list[str] = []
    name = merged["name"]["value"]
    if is_generic_kompas_name(name):
        reasons.append("kompas_generic_name_ignored")
        merged = {
            **merged,
            "name": {**merged["name"], "used_as_detail_name": False},
        }
    elif name:
        merged = {
            **merged,
            "name": {**merged["name"], "used_as_detail_name": False},
        }
        reasons.append("kompas_name_not_used_as_detail_name")
    if merged["material"]["value"]:
        reasons.append("material_needs_review")
    return reasons, merged


def _attach_igs(product: dict, conflicts: list[dict]) -> None:
    by_key: dict[str, list[dict]] = defaultdict(list)
    for detail in product["details"]:
        by_key[detail["base_detail_key"]].append(detail)
    unmatched: list[dict] = []
    for record in sorted(product["attachment_files"], key=lambda item: item["relative_path"].casefold()):
        targets = by_key.get(record["detail_key"], [])
        if len(targets) == 1 and "content_conflict" not in targets[0]["review_reasons"]:
            targets[0]["attachments"].append(_public_file(record))
            continue
        unmatched.append(_public_file(record))
        if len(targets) > 1:
            conflicts.append(
                {
                    "conflict_id": f"igs:{product['product_key']}:{record['relative_path']}",
                    "conflict_type": "attachment_matches_conflicted_detail",
                    "detail_key": record["detail_key"],
                    "detail_name": record["detail_name"],
                    "product_keys": [product["product_key"]],
                    "relative_paths": [record["relative_path"]],
                    "extensions": [".igs"],
                    "sha256_list": [record["sha256"]],
                    "quantities": [record["quantity"]],
                    "message": "IGS matches more than one unresolved detail and was not attached",
                }
            )
    product["unmatched_attachments"] = unmatched


def _shared_groups(grouped: dict[str, list[dict]], conflicts: list[dict]) -> list[dict]:
    groups = []
    for key, entries in sorted(grouped.items()):
        products = sorted({item["product_key"] for item in entries})
        if len(products) < 2:
            continue
        hashes: dict[str, set[str]] = defaultdict(set)
        quantities: set[int | None] = set()
        paths: list[str] = []
        names = sorted({item["detail"]["detail_name"] for item in entries})
        for item in entries:
            quantities.add(item["detail"]["quantity"])
            for source in item["detail"]["source_files"]:
                paths.append(source["relative_path"])
                if source["sha256"]:
                    hashes[source["extension"]].add(source["sha256"])
        reasons = []
        if any(len(values) > 1 for values in hashes.values()):
            reasons.append("cross_product_content_mismatch")
        if len(quantities) > 1:
            reasons.append("cross_product_quantity_mismatch")
        merge_allowed = not reasons
        if reasons:
            conflicts.append(
                {
                    "conflict_id": f"shared:{key}",
                    "conflict_type": "cross_product_not_merged",
                    "detail_key": key,
                    "detail_name": names[0],
                    "product_keys": products,
                    "relative_paths": sorted(paths),
                    "extensions": sorted(hashes),
                    "sha256_list": sorted({value for values in hashes.values() for value in values}),
                    "quantities": [value for value in sorted(quantities, key=lambda item: (item is None, item))],
                    "message": "Same detail name is linked to each product but was not merged into one part",
                }
            )
        groups.append(
            {
                "detail_key": key,
                "detail_name": names[0],
                "product_keys": products,
                "merge_allowed": merge_allowed,
                "reasons": reasons,
            }
        )
    return groups


def _file_record(path: Path, directory: str, root: Path, errors: list[dict]) -> dict:
    extension = path.suffix.casefold()
    parsed = parse_filename(path.name)
    stat = None
    try:
        stat = path.stat()
    except OSError as exc:
        errors.append(
            {
                "path": _join(directory, path.name),
                "operation": "stat",
                "error": f"{type(exc).__name__}: {exc.strerror or exc}",
            }
        )
    role = file_role(extension)
    sha = None
    kompas = None
    if stat is not None and (role in {"primary", "attachment", "frw_review"} or extension == ".m3d"):
        try:
            with open_binary(path) as handle:
                if role in {"primary", "attachment", "frw_review"}:
                    sha = _sha256_handle(handle)
                    handle.seek(0)
                if extension == ".m3d":
                    kompas = read_m3d_metadata(handle)
        except OSError as exc:
            errors.append(
                {
                    "path": _join(directory, path.name),
                    "operation": "read",
                    "error": f"{type(exc).__name__}: {exc.strerror or exc}",
                }
            )
        except (KompasReadError, ET.ParseError) as exc:
            errors.append(
                {
                    "path": _join(directory, path.name),
                    "operation": "kompas",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    return {
        "original_filename": path.name,
        "extension": extension,
        "role": role,
        "relative_directory": directory,
        "relative_path": _join(directory, path.name),
        "size_bytes": stat.st_size if stat else None,
        "modified_at": _timestamp(stat.st_mtime) if stat else None,
        "sha256": sha,
        "detail_name": parsed["detail_name"],
        "detail_key": parsed["detail_key"] or detail_key(path.name),
        "quantity": parsed["quantity"],
        "dimensions": parsed["dimensions"],
        "kompas": kompas,
    }


def _directory_record(path: Path, relative: str) -> dict:
    try:
        children = list(path.iterdir())
    except OSError:
        children = []
    name = path.name if relative else path.name
    top_level = bool(relative) and "/" not in relative
    return {
        "relative_path": relative,
        "name": name,
        "empty": len(children) == 0,
        "role": directory_role(name) if relative else None,
        "product_match": product_match(name, top_level=top_level) if relative else None,
        "product_key": None,
    }


def _new_product(directory: dict) -> dict:
    return {
        "product_key": directory["relative_path"],
        "relative_path": directory["relative_path"],
        "name": directory["name"],
        "match_confidence": directory["product_match"],
        "included_in_import": True,
        "exclusion_reason": None,
        "empty": directory["empty"],
        "role_folders": [],
        "primary_files": [],
        "attachment_files": [],
        "details": [],
        "unmatched_attachments": [],
        "frw_review": [],
        "ignored_files": [],
    }


def _mark_import_flag(product: dict) -> None:
    owned = (
        product["primary_files"]
        or product["attachment_files"]
        or product["frw_review"]
        or product["ignored_files"]
    )
    if excluded_empty_source(product["name"]):
        product["included_in_import"] = False
        product["exclusion_reason"] = "empty_source_excluded"
    elif not owned:
        product["included_in_import"] = False
        product["exclusion_reason"] = "no_owned_files"


def _owner_product(relative_directory: str, directories: dict[str, dict]) -> str | None:
    current = relative_directory
    while True:
        item = directories.get(current)
        if item and item["product_match"] and not item["role"]:
            return current
        if not current:
            return None
        parent = current.rsplit("/", 1)[0] if "/" in current else ""
        if parent == current:
            return None
        current = parent


def _public_file(record: dict) -> dict:
    kompas = record.get("kompas")
    if kompas and kompas.get("name"):
        kompas = {
            **kompas,
            "name": {
                **kompas["name"],
                "used_as_detail_name": False,
            },
        }
    return {
        "role": record["role"],
        "extension": record["extension"],
        "original_filename": record["original_filename"],
        "relative_directory": record["relative_directory"],
        "relative_path": record["relative_path"],
        "size_bytes": record["size_bytes"],
        "modified_at": record["modified_at"],
        "sha256": record["sha256"],
        "detail_name": record["detail_name"],
        "quantity": record["quantity"],
        "dimensions": record["dimensions"],
        "kompas": kompas,
    }


def _ignored_row(record: dict) -> dict:
    row = _public_file(record)
    row["category"] = "non_bom" if record["role"] == "non_bom" else "unknown"
    return row


def _frw_row(record: dict) -> dict:
    row = _public_file(record)
    row["category"] = "frw_review"
    return row


def _sort_product(product: dict) -> None:
    product["role_folders"].sort(key=lambda item: item["relative_path"].casefold())
    product["details"].sort(key=lambda item: item["detail_key"])
    product["frw_review"].sort(key=lambda item: item["relative_path"].casefold())
    product["ignored_files"].sort(key=lambda item: item["relative_path"].casefold())
    product["unmatched_attachments"].sort(key=lambda item: item["relative_path"].casefold())


def open_binary(path: Path):
    """Open a source file for reading. Tests replace this to simulate denial."""
    return path.open("rb")


def _sha256(path: Path) -> str:
    with open_binary(path) as handle:
        return _sha256_handle(handle)


def _sha256_handle(handle) -> str:
    digest = hashlib.sha256()
    while True:
        chunk = handle.read(HASH_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def _relative(path: Path | str, root: Path) -> str:
    text = str(path)
    root_text = str(root)
    if text.casefold().startswith(root_text.casefold()):
        text = text[len(root_text) :]
    return text.replace("\\", "/").strip("/")


def _join(directory: str, filename: str) -> str:
    if not directory:
        return filename
    return f"{directory}/{filename}"


def _timestamp(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, TASHKENT).isoformat(timespec="seconds")


def _now() -> str:
    return datetime.now(TASHKENT).isoformat(timespec="seconds")


def _empty_manifest(root: Path, started: str, errors: list[dict]) -> dict:
    return {
        "manifest_version": MANIFEST_VERSION,
        "generated_at": started,
        "finished_at": _now(),
        "time_zone": "Asia/Tashkent",
        "source_root": str(root),
        "erp_contacted": False,
        "source_written": False,
        "directories": [],
        "products": [],
        "unassigned_files": [],
        "shared_detail_groups": [],
        "conflicts": [],
        "empty_directories": [],
        "errors": errors,
    }
