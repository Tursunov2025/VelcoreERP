"""Excel and PDF exports for one inventory document. Stock is never written."""

from __future__ import annotations

from io import BytesIO

from services.material_inventory import get_inventory


def _rows(payload: dict) -> list[list]:
    header = ["Kod", "Nomi", "Turi", "Birlik", "Joylashuv", "Tizim", "Sanalgan", "Farq", "Sabab", "Xodim"]
    body = [header]
    for line in payload.get("lines") or []:
        body.append([
            line.get("material_code") or "",
            line.get("material_name") or "",
            line.get("material_type") or "",
            line.get("unit") or "",
            line.get("location_code") or "",
            "" if line.get("system_quantity") is None else line.get("system_quantity"),
            "" if line.get("counted_quantity") is None else line.get("counted_quantity"),
            "" if line.get("difference") is None else line.get("difference"),
            line.get("reason_code") or "",
            line.get("counted_by") or "",
        ])
    return body


def render_xlsx(db, inventory_id: int) -> bytes:
    from openpyxl import Workbook

    payload = get_inventory(db, inventory_id)
    if not payload:
        raise ValueError("missing")
    book = Workbook()
    sheet = book.active
    sheet.title = "Inventarizatsiya"
    sheet.append([payload["document_number"], payload["warehouse_name"], payload["status"]])
    for row in _rows(payload):
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def render_pdf(db, inventory_id: int) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table

    payload = get_inventory(db, inventory_id)
    if not payload:
        raise ValueError("missing")
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm)
    document.build([Table(_rows(payload), repeatRows=1)])
    return buffer.getvalue()
