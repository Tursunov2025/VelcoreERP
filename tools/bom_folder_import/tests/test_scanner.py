"""Scanner tests use a temporary tree. They do not touch the constructor share."""

from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tools.bom_folder_import.filename_parser import parse_filename
from tools.bom_folder_import.reports import write_reports
from tools.bom_folder_import.scan import main
from tools.bom_folder_import.scanner import open_binary as scanner_open
from tools.bom_folder_import.scanner import scan_tree


def _m3d(path: Path, body: bytes, marking: str = "LPP") -> None:
    xml = f"""<?xml version="1.0"?>
<document>
  <product>
    <infObject type="embodiment">
      <property id="name" value="Деталь" type="string" />
      <property id="marking">
        <property id="base" value="{marking}" type="string" />
      </property>
      <property id="mass" value="0.5" type="double" />
      <property id="material" format="{{$name}}">
        <property id="name" value="Сталь 10 ГОСТ 1050-2013" type="string" />
      </property>
      <property id="count" value="1" type="string" />
    </infObject>
  </product>
</document>
"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("MetaProductInfo", xml.encode("utf-16"))
        archive.writestr("Contents", body)


class FilenameTests(unittest.TestCase):
    def test_quantity_and_sizes_stay_separate_from_the_original_name(self) -> None:
        parsed = parse_filename("List-0.8 nerjaveyka 952x39 (2ta).m3d")
        self.assertEqual(parsed["quantity"], 2)
        self.assertIn("952x39", parsed["detail_name"])
        self.assertNotIn("2ta", parsed["detail_name"])
        self.assertEqual(parsed["dimensions"][0]["kind"], "pair")

    def test_length_and_diameter(self) -> None:
        parsed = parse_filename("Triuba D25 L=20 (4TA).m3d")
        kinds = {item["kind"] for item in parsed["dimensions"]}
        self.assertEqual(parsed["quantity"], 4)
        self.assertEqual(kinds, {"diameter", "length"})

    def test_missing_quantity(self) -> None:
        parsed = parse_filename("Plain detail.dxf")
        self.assertIsNone(parsed["quantity"])


class ScanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Osnovaniya"
        self.root.mkdir()
        self._build()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _build(self) -> None:
        (self.root / "SI_FSUM3").mkdir()
        (self.root / "S18.A+" / "lazerga").mkdir(parents=True)
        (self.root / "S18.A+" / "Setka").mkdir()
        (self.root / "S18.A+" / "empty_child").mkdir()
        _m3d(self.root / "S18.A+" / "List 10x20 (2ta).m3d", b"same-body")
        (self.root / "S18.A+" / "lazerga" / "List 10x20 (2ta).dxf").write_bytes(b"dxf")
        (self.root / "S18.A+" / "lazerga" / "List 10x20 (2ta).igs").write_bytes(b"igs")
        (self.root / "S18.A+" / "NoQty.dxf").write_text("0\nSECTION\n", encoding="ascii")
        (self.root / "S18.A+" / "Note.frw").write_bytes(b"frw")
        (self.root / "S18.A+" / "Picture.pdf").write_bytes(b"pdf")
        (self.root / "S18.A+" / "Weird.xyz").write_bytes(b"xyz")
        _m3d(self.root / "S18.A+" / "Locked item (1ta).m3d", b"locked")
        (self.root / "S18.B+").mkdir()
        _m3d(self.root / "S18.B+" / "List 10x20 (2ta).m3d", b"same-body")
        (self.root / "S25.C+" / "one").mkdir(parents=True)
        (self.root / "S25.C+" / "two").mkdir()
        _m3d(self.root / "S25.C+" / "one" / "Part L=5 (1ta).m3d", b"left")
        _m3d(self.root / "S25.C+" / "two" / "Part L=5 (1ta).m3d", b"right")
        (self.root / "S25.D+").mkdir()
        _m3d(self.root / "S25.D+" / "Part L=5 (1ta).m3d", b"other")

    def test_scan_groups_formats_and_keeps_product_links(self) -> None:
        manifest = self._scan()
        products = {item["product_key"]: item for item in manifest["products"]}
        self.assertFalse(products["SI_FSUM3"]["included_in_import"])
        self.assertIn("SI_FSUM3", {item["relative_path"] for item in manifest["empty_directories"]})

        alpha = products["S18.A+"]
        roles = {item["role"] for item in alpha["role_folders"]}
        self.assertIn("lazerga", roles)
        self.assertIn("setka", roles)
        paired = next(item for item in alpha["details"] if item["detail_name"] == "List 10x20")
        self.assertEqual(paired["quantity"], 2)
        self.assertEqual(
            [item["extension"] for item in paired["source_files"]],
            [".m3d", ".dxf"],
        )
        self.assertEqual(paired["attachments"][0]["extension"], ".igs")
        self.assertEqual(paired["kompas"]["name"]["value"], "Деталь")
        self.assertFalse(paired["kompas"]["name"]["used_as_detail_name"])
        self.assertNotEqual(paired["detail_name"], "Деталь")
        self.assertEqual(paired["kompas"]["marking"]["value"], "LPP")
        self.assertEqual(paired["kompas"]["material"]["value"], "Сталь 10 ГОСТ 1050-2013")
        self.assertTrue(paired["kompas"]["material"]["needs_review"])
        self.assertFalse(paired["kompas"]["material"]["erp_material_assigned"])
        self.assertIn("material_needs_review", paired["review_reasons"])

        missing = next(item for item in alpha["details"] if item["detail_name"] == "NoQty")
        self.assertIsNone(missing["quantity"])
        self.assertTrue(missing["needs_review"])
        self.assertEqual([item["original_filename"] for item in alpha["frw_review"]], ["Note.frw"])
        ignored = {item["original_filename"]: item["category"] for item in alpha["ignored_files"]}
        self.assertEqual(ignored["Picture.pdf"], "non_bom")
        self.assertEqual(ignored["Weird.xyz"], "unknown")

        shared = {
            item["detail_key"]: item for item in manifest["shared_detail_groups"]
        }
        self.assertTrue(shared["list 10x20"]["merge_allowed"])
        self.assertEqual(shared["list 10x20"]["product_keys"], ["S18.A+", "S18.B+"])
        self.assertFalse(shared["part l=5"]["merge_allowed"])
        conflict_types = {item["conflict_type"] for item in manifest["conflicts"]}
        self.assertIn("same_product_same_name_different_content", conflict_types)
        self.assertIn("cross_product_not_merged", conflict_types)
        charlie = products["S25.C+"]
        self.assertEqual(len(charlie["details"]), 2)
        self.assertTrue(all(item["needs_review"] for item in charlie["details"]))

        locked = next(item for item in alpha["details"] if "Locked" in item["detail_name"])
        self.assertIn("source_unreadable", locked["review_reasons"])
        self.assertIsNone(locked["source_files"][0]["sha256"])
        self.assertTrue(any(item["operation"] == "read" for item in manifest["errors"]))
        self.assertFalse(manifest["erp_contacted"])
        self.assertFalse(manifest["source_written"])

    def test_repeat_scan_has_the_same_structure(self) -> None:
        first = self._scan()
        second = self._scan()
        for key in ("products", "conflicts", "shared_detail_groups", "empty_directories", "errors"):
            self.assertEqual(first[key], second[key])

    def test_reports_are_written_outside_the_source(self) -> None:
        output = Path(self.temp.name) / "reports"
        manifest = self._scan()
        summary = write_reports(manifest, output)
        self.assertTrue((output / "bom_import_manifest.json").is_file())
        self.assertTrue((output / "products_report.csv").is_file())
        self.assertTrue((output / "details_report.csv").is_file())
        self.assertTrue((output / "duplicate_conflicts.csv").is_file())
        self.assertTrue((output / "scan_summary.json").is_file())
        self.assertGreater(summary["detail_count"], 0)
        self.assertEqual(list(self.root.rglob("bom_import_manifest.json")), [])

    def test_cli_refuses_to_write_inside_the_source(self) -> None:
        code = main(["--source", str(self.root), "--output", str(self.root / "out")])
        self.assertEqual(code, 2)

    def _scan(self) -> dict:
        real_open = scanner_open

        def guarded(path):
            if str(path).endswith("Locked item (1ta).m3d"):
                raise PermissionError(13, "Access is denied", str(path))
            return real_open(path)

        with mock.patch("tools.bom_folder_import.scanner.open_binary", guarded):
            return scan_tree(self.root)


class ReportStreamTests(unittest.TestCase):
    def test_hash_reads_in_chunks(self) -> None:
        from tools.bom_folder_import import scanner as scanner_module

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "part.m3d"
            path.write_bytes(b"abcdefghij")
            reads: list[int] = []
            real_open = scanner_module.open_binary

            def tracking(target):
                handle = real_open(target)
                original = handle.read

                def read(size=-1):
                    reads.append(size)
                    return original(size)

                handle.read = read
                return handle

            with mock.patch.object(scanner_module, "HASH_CHUNK", 4):
                with mock.patch.object(scanner_module, "open_binary", tracking):
                    digest = scanner_module._sha256(path)
            self.assertEqual(digest, __import__("hashlib").sha256(b"abcdefghij").hexdigest())
            self.assertGreater(len(reads), 1)
            self.assertTrue(all(size == 4 for size in reads[:-1]))


if __name__ == "__main__":
    unittest.main()
