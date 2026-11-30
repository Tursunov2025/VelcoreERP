"""Check DPAPI scope without printing the probe value."""

from __future__ import annotations

import sys
from pathlib import Path

import credentials

FOLDER = Path(__file__).resolve().parent / "data" / "dpapi-probe"


def main() -> None:
    mode = (FOLDER / "mode.txt").read_text(encoding="utf-8").strip()
    if mode == "write":
        credentials.write_probe(FOLDER)
        return
    if mode == "read":
        credentials.read_probe(FOLDER, FOLDER.parent / "dpapi-scope.json")
        return
    raise SystemExit("mode.txt must be write or read")


if __name__ == "__main__":
    main()
