"""Read KOMPAS-3D .m3d stamp fields from the ZIP metadata member only.

Geometry members such as Contents and Preview are not opened.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SOURCE = "kompas_metaproductinfo"
METADATA_MEMBER = "MetaProductInfo"


class KompasReadError(Exception):
    pass


def read_m3d_metadata(source: Path | object) -> dict:
    """Return marking, name, material, mass, and count with their source.

    ``source`` is a filesystem path or an already opened binary stream.
    Only the small MetaProductInfo member is read.
    """
    try:
        archive = zipfile.ZipFile(source)
        try:
            names = set(archive.namelist())
            if METADATA_MEMBER not in names:
                raise KompasReadError("MetaProductInfo member is missing")
            payload = archive.read(METADATA_MEMBER)
        finally:
            archive.close()
    except zipfile.BadZipFile as exc:
        raise KompasReadError("file is not a readable ZIP container") from exc
    except OSError as exc:
        raise KompasReadError(str(exc)) from exc

    root = ET.fromstring(_decode_xml(payload))
    extracted = _extract(root)
    return {
        "marking": _field(extracted["marking"]),
        "name": _field(extracted["name"]),
        "material": {
            **_field(extracted["material"]),
            "erp_material_assigned": False,
            "needs_review": True,
        },
        "mass": _field(extracted["mass"]),
        "count": _field(extracted["count"]),
    }


def _field(value: str | None) -> dict:
    text = value.strip() if isinstance(value, str) else None
    if text == "":
        text = None
    return {"value": text, "source": SOURCE if text is not None else None}


def _decode_xml(payload: bytes) -> str:
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        return payload.decode("utf-16")
    if b"\x00" in payload[:80]:
        return payload.decode("utf-16")
    return payload.decode("utf-8")


def _extract(root: ET.Element) -> dict[str, str | None]:
    scope = _embodiment(root) or root
    result: dict[str, str | None] = {
        "name": None,
        "marking": None,
        "material": None,
        "mass": None,
        "count": None,
    }
    for prop in list(scope):
        if _local(prop.tag) != "property":
            continue
        pid = prop.attrib.get("id")
        if pid == "name" and result["name"] is None:
            result["name"] = prop.attrib.get("value")
        elif pid == "marking" and result["marking"] is None:
            result["marking"] = _child_value(prop, "base")
        elif pid == "mass" and result["mass"] is None:
            result["mass"] = prop.attrib.get("value")
        elif pid == "count" and result["count"] is None:
            result["count"] = prop.attrib.get("value")
        elif pid == "material" and result["material"] is None:
            result["material"] = _child_value(prop, "name")
    return result


def _embodiment(root: ET.Element) -> ET.Element | None:
    for element in root.iter():
        if _local(element.tag) == "infObject" and element.attrib.get("type") == "embodiment":
            return element
    return None


def _child_value(element: ET.Element, child_id: str) -> str | None:
    for child in element.iter():
        if child is element:
            continue
        if _local(child.tag) == "property" and child.attrib.get("id") == child_id:
            return child.attrib.get("value")
    return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
