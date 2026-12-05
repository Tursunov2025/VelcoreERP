"""Command line entry for the read-only constructor BOM scanner.

Example:
    python tools/bom_folder_import/scan.py --source \\\\WINSERVER\\Konstruktor papka\\Furniture 17.06.2026\\Osnovaniya --output tools/bom_folder_import/output
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.bom_folder_import.reports import write_reports
from tools.bom_folder_import.scanner import scan_tree


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only constructor BOM folder scanner")
    parser.add_argument("--source", required=True, help="Constructor folder to read")
    parser.add_argument("--output", required=True, help="Local directory for the manifest and reports")
    args = parser.parse_args(argv)
    source = Path(args.source)
    output = Path(args.output)
    if _inside(output, source):
        print("Refusing to write the report inside the constructor source.", file=sys.stderr)
        return 2
    manifest = scan_tree(source)
    summary = write_reports(manifest, output)
    print(
        f"products={summary['product_count']} details={summary['detail_count']} "
        f"conflicts={summary['conflict_count']} errors={summary['error_count']}"
    )
    print(output.resolve())
    return 1 if summary["error_count"] else 0


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except (OSError, ValueError):
        return False
    return True


if __name__ == "__main__":
    raise SystemExit(main())
