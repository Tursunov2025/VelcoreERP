"""Read the HR roster markdown without changing names or inventing missing fields."""

from __future__ import annotations

from pathlib import Path


HEADER_MARKERS = ("id", "ид", "xodim", "тартиб", "фиш", "ф.и.ш")


def parse_roster_markdown(text: str) -> list[dict]:
    rows = []
    seen_codes: dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 5 or all(set(cell) <= set("-: ") for cell in cells):
            continue
        joined = " ".join(cells).casefold()
        if any(marker in joined for marker in HEADER_MARKERS) and not cells[1].isdigit():
            continue
        code = cells[1]
        item = {
            "order_no": cells[0],
            "employee_code": code,
            "full_name": cells[2],
            "department_name": cells[3],
            "position_name": cells[4],
        }
        seen_codes[code] = seen_codes.get(code, 0) + 1
        rows.append(item)
    for item in rows:
        item["source_duplicate"] = seen_codes[item["employee_code"]] > 1
    return rows


def load_roster(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return parse_roster_markdown(path.read_text(encoding="utf-8"))
