"""Read the HR roster markdown without changing names or inventing missing fields.

The source file has no column headings. The first line is employee 1, then a
markdown separator, then the remaining people. Department text such as
«АУП (админ упр перс)» is kept in full. A login user id is not an employee code.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _separator(cells: list[str]) -> bool:
    return bool(cells) and all(set(cell) <= set("-: ") for cell in cells)


def _header(cells: list[str]) -> bool:
    if len(cells) < 5 or cells[1].isdigit():
        return False
    token = " ".join(cells).casefold()
    return any(marker in token for marker in ("id", "ид", "xodim", "тартиб", "фиш", "ф.и.ш"))


def parse_roster_markdown(text: str) -> list[dict]:
    rows = []
    seen_codes: dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 5 or _separator(cells) or _header(cells):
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


def summarize_roster(rows: list[dict]) -> dict:
    """Count source departments, brigades, and professions. Nothing is written."""
    departments = Counter(row["department_name"] for row in rows)
    brigades = {name: count for name, count in departments.items() if name.casefold().startswith("бригада")}
    professions = Counter(row["position_name"] for row in rows)
    brigade_people = sum(brigades.values())
    return {
        "total": len(rows),
        "departments": dict(sorted(departments.items())),
        "brigades": dict(sorted(brigades.items())),
        "professions": dict(sorted(professions.items())),
        "department_people": sum(departments.values()) - brigade_people,
        "brigade_people": brigade_people,
    }


PREVIEW_STATUSES = (
    "MATCHED",
    "DEVICE_MATCHED",
    "POSSIBLE_MATCH",
    "NOT_FOUND_IN_LOCAL_DB",
    "DUPLICATE_SOURCE",
    "ID_CONFLICT",
    "UNVERIFIED",
)

# Preview display only. Source text stays on the row and is not written to a catalog.
DEPARTMENT_SOURCE_MAP = {
    "АУП": "АУП (админ упр перс)",
    "АХП": "АХП (админ хоз персонал)",
    "Бригада-1": "Бригада-1",
    "Бригада-2": "Бригада-2",
    "Бригада-3 (день)": "Бригада-3 (день)",
    "Бригада-4 (ночь)": "Бригада-4 (ночь)",
    "ИТР": "ИТР (инженерно тех перс)",
    "ОТК": "ОТК (отд тех контроль)",
    "Сборка корпуса": "Сборка корпуса",
    "Сбыт": "Сбыт",
    "Снабжение": "Снабжение",
    "Установка": "Установка",
}

PROFESSION_PREVIEW_KEYS = {
    "сварщик": "welder",
    "сварщик (контакт)": "welder",
    "сварщик (обварщик)": "welder",
    "сварщик (сборщик)": "welder",
    "сварщик (лазер)": "welder",
    "шлифовщик": "grinder",
    "оператор чпу": "cnc",
    "оператор чпу (лазер)": "cnc",
    "оператор чпу (пробивка)": "cnc",
    "оператор чпу (гибка)": "cnc",
    "упаковщик": "packer",
    "кладовщик": "warehouse",
    "зав.склад (готов продукт)": "warehouse",
    "зав.склад (сырьё)": "warehouse",
    "водитель": "driver",
    "резчик": "cutter",
    "резчик (металл)": "cutter",
}

_DIGRAPHS = (
    ("sh", "ш"),
    ("ch", "ч"),
    ("kh", "х"),
    ("yo", "ё"),
    ("ya", "я"),
    ("yu", "ю"),
    ("o'", "ў"),
    ("g'", "ғ"),
    ("o‘", "ў"),
    ("g‘", "ғ"),
)
_LETTERS = {
    "a": "а", "b": "б", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х",
    "i": "и", "j": "ж", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о",
    "p": "п", "q": "қ", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в",
    "x": "х", "y": "й", "z": "з",
}


def norm_text(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


def norm_id(value: str) -> str:
    text = str(value or "").strip()
    if text.isdigit():
        return str(int(text))
    return text.casefold()


def fold_name(value: str) -> str:
    """Fold Latin and Cyrillic spellings for a possible-match hint. This never merges rows."""
    text = norm_text(value).replace("’", "'").replace("`", "'")
    if not text:
        return ""
    if any("а" <= char <= "я" or char in "ёғқўҳ" for char in text):
        return text
    folded = []
    index = 0
    while index < len(text):
        for latin, cyrillic in _DIGRAPHS:
            if text.startswith(latin, index):
                folded.append(cyrillic)
                index += len(latin)
                break
        else:
            folded.append(_LETTERS.get(text[index], text[index]))
            index += 1
    return "".join(folded)


def catalog_key_for(department_name: str) -> str:
    token = norm_text(department_name)
    for short, full in DEPARTMENT_SOURCE_MAP.items():
        if token == norm_text(short) or token == norm_text(full):
            return short
    return ""


def profession_preview_key(position_name: str) -> str:
    return PROFESSION_PREVIEW_KEYS.get(norm_text(position_name), "")


def _candidate(record: dict, roster_code: str) -> dict:
    return {
        "local_id": str(record.get("code") or ""),
        "roster_id": roster_code,
        "id_difference": f"{roster_code} != {record.get('code') or ''}",
        "normalized_roster_id": norm_id(roster_code),
        "normalized_local_id": norm_id(record.get("code") or ""),
        "local_name": record.get("full_name") or "",
        "local_position": record.get("position") or "",
        "source": record.get("kind") or "",
        "auto_merge": False,
    }


def classify_roster(rows: list[dict], records: list[dict] | None = None) -> list[dict]:
    """Assign one preview status per source row. No database access."""
    records = list(records or [])
    by_norm_id: dict[str, list[dict]] = {}
    by_name: dict[str, list[dict]] = {}
    for record in records:
        code = str(record.get("code") or "").strip()
        if not code:
            continue
        item = dict(record)
        item["code"] = code
        by_norm_id.setdefault(norm_id(code), []).append(item)
        folded = fold_name(item.get("full_name") or "")
        if folded:
            by_name.setdefault(folded, []).append(item)
    roster_by_name: dict[str, list[dict]] = {}
    for row in rows:
        folded = fold_name(row.get("full_name") or "")
        if folded:
            roster_by_name.setdefault(folded, []).append(row)

    classified = []
    for row in rows:
        code = str(row.get("employee_code") or "").strip()
        folded = fold_name(row.get("full_name") or "")
        same_id = by_norm_id.get(norm_id(code), []) if code else []
        distinct_names = {fold_name(item.get("full_name") or "") for item in same_id if fold_name(item.get("full_name") or "")}
        status = "NOT_FOUND_IN_LOCAL_DB"
        matches = []
        if not code:
            status = "UNVERIFIED"
        elif row.get("source_duplicate"):
            status = "DUPLICATE_SOURCE"
        elif len(distinct_names) > 1:
            status = "ID_CONFLICT"
            matches = [_candidate(item, code) for item in same_id]
        elif same_id and distinct_names and folded and folded not in distinct_names:
            status = "ID_CONFLICT"
            matches = [_candidate(item, code) for item in same_id]
        elif same_id:
            kinds = {item.get("kind") for item in same_id}
            status = "MATCHED" if "employee" in kinds or "identity" in kinds else "DEVICE_MATCHED"
            matches = [_candidate(item, code) for item in same_id]
        else:
            possible = []
            for item in by_name.get(folded, []) if folded else []:
                if norm_id(item.get("code") or "") != norm_id(code):
                    possible.append(_candidate(item, code))
            for other in roster_by_name.get(folded, []) if folded else []:
                other_code = str(other.get("employee_code") or "")
                if other_code != code and norm_id(other_code) != norm_id(code):
                    possible.append({
                        "local_id": other_code,
                        "roster_id": code,
                        "id_difference": f"{code} != {other_code}",
                        "normalized_roster_id": norm_id(code),
                        "normalized_local_id": norm_id(other_code),
                        "local_name": other.get("full_name") or "",
                        "local_position": other.get("position_name") or "",
                        "source": "roster",
                        "auto_merge": False,
                    })
            if possible:
                status = "POSSIBLE_MATCH"
                matches = possible
        department_name = row.get("department_name") or ""
        position_name = row.get("position_name") or ""
        classified.append({
            **row,
            "employee_code": code,
            "department_name": department_name,
            "position_name": position_name,
            "status": status,
            "matches": matches,
            "auto_merge": False,
            "catalog_key": catalog_key_for(department_name),
            "catalog_source_label": DEPARTMENT_SOURCE_MAP.get(catalog_key_for(department_name), ""),
            "profession_key": profession_preview_key(position_name),
            "mapping_written": False,
        })
    counts = {status: 0 for status in PREVIEW_STATUSES}
    for item in classified:
        counts[item["status"]] += 1
    if sum(counts.values()) != len(classified):
        raise RuntimeError("preview status count does not equal the source row count")
    return classified


def load_roster(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return parse_roster_markdown(path.read_text(encoding="utf-8"))
