"""Production photo storage. Disabled until legal retention is explicitly turned on."""

from __future__ import annotations

from pathlib import Path

from attendance.dedup import photo_fingerprint
from attendance.settings import AttendanceSettings


class PhotoPersistDisabled(RuntimeError):
    pass


def store_production_photo(
    settings: AttendanceSettings,
    content: bytes,
    content_type: str,
    *,
    upload_root: Path | None = None,
) -> dict:
    digest = photo_fingerprint(content)
    if not settings.photo_persist_enabled:
        return {
            "stored": False,
            "reason": "photo_persist_disabled",
            "sha256": digest,
            "content_type": content_type,
            "size": len(content),
        }
    if upload_root is None:
        from config.paths import UPLOAD_PATH

        upload_root = UPLOAD_PATH
    folder = Path(upload_root) / "attendance" / "events"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = ".png" if content_type == "image/png" else ".jpg"
    target = folder / f"{digest}{suffix}"
    already_saved = target.exists()
    if not already_saved:
        target.write_bytes(content)
    return {
        "stored": True,
        "reason": "saved",
        "sha256": digest,
        "content_type": content_type,
        "size": len(content),
        "path": str(target),
        "duplicate": already_saved,
    }
