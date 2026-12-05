"""Parse constructor filenames into a detail name, quantity, and size markers.

The original filename is never rewritten. Quantity and size are extracted
from a copy of the stem.
"""

from __future__ import annotations

import re

QUANTITY_RE = re.compile(r"\(\s*(\d+)\s*ta\s*\)", re.IGNORECASE)
PAIR_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*[xх×]\s*(\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
LENGTH_RE = re.compile(r"L\s*=\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
DIAMETER_RE = re.compile(
    r"(?:^|[\s_\-])D\s*=?\s*(\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
WHITESPACE_RE = re.compile(r"\s+")

GENERIC_KOMPAS_NAMES = {"деталь"}


def parse_filename(filename: str) -> dict:
    """Return name, quantity, and dimension markers found in a file name."""
    stem = filename
    dot = filename.rfind(".")
    if dot > 0:
        stem = filename[:dot]
    quantity_tokens = list(QUANTITY_RE.finditer(stem))
    quantities = [int(match.group(1)) for match in quantity_tokens]
    name = QUANTITY_RE.sub(" ", stem)
    name = WHITESPACE_RE.sub(" ", name).strip(" -_")
    dimensions = _dimensions(stem)
    unique_quantities = sorted(set(quantities))
    quantity = unique_quantities[0] if len(unique_quantities) == 1 else None
    return {
        "detail_name": name,
        "detail_key": detail_key(name),
        "quantity": quantity,
        "quantity_values": quantities,
        "quantity_conflict": len(unique_quantities) > 1,
        "dimensions": dimensions,
    }


def detail_key(detail_name: str) -> str:
    """Stable identity. Size text stays in the name so different sizes do not merge."""
    text = detail_name.casefold().replace("ё", "е")
    text = text.replace("×", "x").replace("х", "x")
    text = WHITESPACE_RE.sub(" ", text).strip()
    return text


def is_generic_kompas_name(value: str | None) -> bool:
    if value is None:
        return False
    return value.casefold().strip() in GENERIC_KOMPAS_NAMES


def _dimensions(stem: str) -> list[dict]:
    found: list[dict] = []
    for match in PAIR_RE.finditer(stem):
        found.append(
            {
                "kind": "pair",
                "raw": match.group(0).strip(),
                "a": match.group(1),
                "b": match.group(2),
            }
        )
    for match in LENGTH_RE.finditer(stem):
        found.append(
            {
                "kind": "length",
                "raw": match.group(0).strip(),
                "value": match.group(1),
            }
        )
    for match in DIAMETER_RE.finditer(stem):
        found.append(
            {
                "kind": "diameter",
                "raw": match.group(0).strip(),
                "value": match.group(1),
            }
        )
    return found
