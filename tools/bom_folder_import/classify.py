"""Classify constructor directories and files without reading file bodies."""

from __future__ import annotations

import re

PRIMARY_EXTENSIONS = {".m3d", ".dxf"}
ATTACHMENT_EXTENSIONS = {".igs"}
REVIEW_EXTENSIONS = {".frw"}
NON_BOM_EXTENSIONS = {
    ".a3d",
    ".pdf",
    ".dwg",
    ".svg",
    ".eps",
    ".stl",
    ".bak",
    ".m3~",
    ".fr~",
}

# Leading index used by nested folders: "02.S25.Z1W_120+".
INDEX_PREFIX_RE = re.compile(r"^\d+\.")
PRODUCT_CODE_RE = re.compile(
    r"^(?:SS18|S18|S25|SI)[._][A-Za-z0-9].+",
    re.IGNORECASE,
)
EMPTY_IMPORT_EXCLUSIONS = {"si_fsum3"}


def file_role(extension: str) -> str:
    ext = extension.casefold()
    if ext in PRIMARY_EXTENSIONS:
        return "primary"
    if ext in ATTACHMENT_EXTENSIONS:
        return "attachment"
    if ext in REVIEW_EXTENSIONS:
        return "frw_review"
    if ext in NON_BOM_EXTENSIONS:
        return "non_bom"
    return "unknown"


def directory_role(name: str) -> str | None:
    folded = name.casefold()
    if "lazerga" in folded:
        return "lazerga"
    if "punchga" in folded:
        return "punchga"
    if folded == "setka" or folded.endswith(" setka"):
        return "setka"
    if folded == "sim":
        return "sim"
    return None


def product_match(name: str, *, top_level: bool) -> str | None:
    """Return top_level or name_pattern when a directory can own a BOM."""
    if directory_role(name):
        return None
    if top_level:
        return "top_level"
    stripped = INDEX_PREFIX_RE.sub("", name)
    if PRODUCT_CODE_RE.match(stripped):
        return "name_pattern"
    return None


def excluded_empty_source(name: str) -> bool:
    return name.casefold() in EMPTY_IMPORT_EXCLUSIONS
