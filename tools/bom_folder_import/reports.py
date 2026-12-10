"""Write the scan manifest and the flat review tables."""

from __future__ import annotations

import csv
import json
from pathlib import Path

MANIFEST_NAME = "bom_import_manifest.json"
PRODUCTS_NAME = "products_report.csv"
DETAILS_NAME = "details_report.csv"
CONFLICTS_NAME = "duplicate_conflicts.csv"
SUMMARY_NAME = "scan_summary.json"


def write_reports(manifest: dict, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    _write_json(output / MANIFEST_NAME, manifest)
    _write_products(output / PRODUCTS_NAME, manifest)
    _write_details(output / DETAILS_NAME, manifest)
    _write_conflicts(output / CONFLICTS_NAME, manifest)
    summary = build_summary(manifest)
    _write_json(output / SUMMARY_NAME, summary)
    return summary


def build_summary(manifest: dict) -> dict:
    products = manifest["products"]
    details = [detail for product in products for detail in product["details"]]
    return {
        "manifest_version": manifest["manifest_version"],
        "time_zone": manifest["time_zone"],
        "source_root": manifest["source_root"],
        "generated_at": manifest["generated_at"],
        "finished_at": manifest["finished_at"],
        "erp_contacted": False,
        "source_written": False,
        "directory_count": len(manifest["directories"]),
        "empty_directory_count": len(manifest["empty_directories"]),
        "product_count": len(products),
        "included_product_count": sum(1 for product in products if product["included_in_import"]),
        "excluded_product_count": sum(1 for product in products if not product["included_in_import"]),
        "detail_count": len(details),
        "details_needing_review": sum(1 for detail in details if detail["needs_review"]),
        "attachment_count": sum(len(detail["attachments"]) for detail in details),
        "unmatched_attachment_count": sum(
            len(product["unmatched_attachments"]) for product in products
        ),
        "frw_count": sum(len(product["frw_review"]) for product in products),
        "ignored_file_count": sum(len(product["ignored_files"]) for product in products),
        "shared_group_count": len(manifest["shared_detail_groups"]),
        "shared_group_blocked_count": sum(
            1 for group in manifest["shared_detail_groups"] if not group["merge_allowed"]
        ),
        "conflict_count": len(manifest["conflicts"]),
        "error_count": len(manifest["errors"]),
        "unassigned_file_count": len(manifest["unassigned_files"]),
    }


def _write_products(path: Path, manifest: dict) -> None:
    rows = []
    for product in manifest["products"]:
        rows.append(
            {
                "product_key": product["product_key"],
                "relative_path": product["relative_path"],
                "match_confidence": product["match_confidence"],
                "included_in_import": product["included_in_import"],
                "exclusion_reason": product["exclusion_reason"] or "",
                "empty": product["empty"],
                "detail_count": len(product["details"]),
                "attachment_count": sum(len(detail["attachments"]) for detail in product["details"]),
                "unmatched_attachment_count": len(product["unmatched_attachments"]),
                "frw_count": len(product["frw_review"]),
                "ignored_file_count": len(product["ignored_files"]),
                "role_folders": ";".join(
                    f"{item['role']}:{item['relative_path']}" for item in product["role_folders"]
                ),
            }
        )
    _write_csv(path, rows)


def _write_details(path: Path, manifest: dict) -> None:
    rows = []
    for product in manifest["products"]:
        for detail in product["details"]:
            kompas = detail.get("kompas") or {}
            rows.append(
                {
                    "product_key": product["product_key"],
                    "detail_key": detail["detail_key"],
                    "detail_name": detail["detail_name"],
                    "quantity": "" if detail["quantity"] is None else detail["quantity"],
                    "needs_review": detail["needs_review"],
                    "review_reasons": ";".join(detail["review_reasons"]),
                    "dimensions": ";".join(item["raw"] for item in detail["dimensions"]),
                    "original_filenames": ";".join(
                        item["original_filename"] for item in detail["source_files"]
                    ),
                    "relative_paths": ";".join(
                        item["relative_path"] for item in detail["source_files"]
                    ),
                    "extensions": ";".join(item["extension"] for item in detail["source_files"]),
                    "sha256_list": ";".join(item["sha256"] or "" for item in detail["source_files"]),
                    "kompas_name": _value(kompas, "name"),
                    "kompas_name_used_as_detail_name": _used(kompas),
                    "kompas_marking": _value(kompas, "marking"),
                    "kompas_material": _value(kompas, "material"),
                    "kompas_material_needs_review": _material_review(kompas),
                    "kompas_mass": _value(kompas, "mass"),
                    "kompas_count": _value(kompas, "count"),
                    "attachment_paths": ";".join(
                        item["relative_path"] for item in detail["attachments"]
                    ),
                }
            )
    _write_csv(path, rows)


def _write_conflicts(path: Path, manifest: dict) -> None:
    rows = []
    for conflict in manifest["conflicts"]:
        rows.append(
            {
                "conflict_id": conflict["conflict_id"],
                "conflict_type": conflict["conflict_type"],
                "detail_key": conflict["detail_key"],
                "detail_name": conflict["detail_name"],
                "product_keys": ";".join(conflict["product_keys"]),
                "relative_paths": ";".join(conflict["relative_paths"]),
                "extensions": ";".join(conflict["extensions"]),
                "sha256_list": ";".join(value or "" for value in conflict["sha256_list"]),
                "quantities": ";".join("" if value is None else str(value) for value in conflict["quantities"]),
                "message": conflict["message"],
            }
        )
    _write_csv(path, rows)


def _value(kompas: dict, key: str) -> str:
    field = kompas.get(key) or {}
    value = field.get("value")
    return "" if value is None else str(value)


def _used(kompas: dict) -> str:
    field = kompas.get("name") or {}
    if "used_as_detail_name" not in field:
        return ""
    return "true" if field["used_as_detail_name"] else "false"


def _material_review(kompas: dict) -> str:
    field = kompas.get("material") or {}
    if "needs_review" not in field:
        return ""
    return "true" if field["needs_review"] else "false"


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_csv(path: Path, rows: list[dict]) -> None:
    fieldnames = list(rows[0]) if rows else ["empty"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
