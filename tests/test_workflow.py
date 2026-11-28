"""Unit tests for the Antigravity + FreeCAD parametric workflow toolkit."""

from __future__ import annotations

import json
import math
import tempfile
import time
import unittest
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.backup import (  # noqa: E402
    backup_fcstd,
    list_backups,
    prune_backups,
    restore_fcstd,
)
from freecad_workflow.cli import main as cli_main  # noqa: E402
from freecad_workflow.parametric import ParameterEntry, ParameterTable  # noqa: E402
from freecad_workflow.validator import (  # noqa: E402
    GeometryMetrics,
    ValidationSpec,
    evaluate_metrics,
    generate_freecad_validation_code,
)


class TestBackupAndRestore(unittest.TestCase):
    def test_backup_list_restore_and_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "part.FCStd"
            model.write_bytes(b"v1-geometry-bytes")

            b1 = backup_fcstd(model, tag="init")
            self.assertTrue(b1.backup_path.exists())
            self.assertEqual(b1.size_bytes, len(b"v1-geometry-bytes"))

            time.sleep(0.01)
            model.write_bytes(b"v2-broken-geometry")
            b2 = backup_fcstd(model, tag="v2")
            self.assertNotEqual(b1.sha256, b2.sha256)

            records = list_backups(model)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0].backup_path, b2.backup_path)

            # Restore back to v1 explicitly
            restore_fcstd(model, backup_path=b1.backup_path, create_safety_snapshot=True)
            self.assertEqual(model.read_bytes(), b"v1-geometry-bytes")
            # Now we should have 3 backups (v1, v2, pre_restore)
            self.assertEqual(len(list_backups(model)), 3)

            removed = prune_backups(model, keep=2)
            self.assertEqual(len(removed), 1)
            self.assertEqual(len(list_backups(model)), 2)


class TestParametricTable(unittest.TestCase):
    def test_load_benchmark_plate_params_and_generate_snippet(self) -> None:
        table = ParameterTable.load(ROOT / "examples/plate_4holes/params.json")
        self.assertEqual(table.sheet_name, "Params")
        self.assertEqual(len(table.parameters), 5)

        snippet = table.to_freecad_snippet()
        self.assertIn("sheet.setAlias('B2', 'length')", snippet)
        self.assertIn("sheet.set('B2', '60.0 mm')", snippet)
        self.assertIn("doc.recompute()", snippet)

    def test_rejects_duplicate_and_invalid_aliases(self) -> None:
        with self.assertRaises(ValueError):
            ParameterEntry(alias="1bad_name", value=10.0).validate()

        dup = ParameterTable(
            sheet_name="Params",
            parameters=[
                ParameterEntry(alias="width", value=40.0),
                ParameterEntry(alias="width", value=50.0),
            ],
        )
        with self.assertRaises(ValueError):
            dup.validate()


class TestNumericalValidator(unittest.TestCase):
    def test_benchmark_plate_exact_volume_passes(self) -> None:
        spec = ValidationSpec.load(ROOT / "examples/plate_4holes/spec.json")
        exact_vol = 60.0 * 40.0 * 5.0 - 4.0 * math.pi * (2.5**2) * 5.0
        self.assertAlmostEqual(exact_vol, 11607.3009, places=3)

        metrics = GeometryMetrics(
            object_name="PlateWithHoles",
            solid_count=1,
            is_valid=True,
            is_closed=True,
            volume_mm3=exact_vol,
            bbox_mm=(60.0, 40.0, 5.0),
            cylindrical_hole_diameters_mm=[5.0, 5.0, 5.0, 5.0],
        )
        report = evaluate_metrics(metrics, spec)
        self.assertTrue(report.passed, msg=json.dumps(report.to_dict(), indent=2))

    def test_benchmark_remote_holder_catches_backplate_overcut(self) -> None:
        """Simulates the documented -18.4% volume / 1mm thin backplate failure mode."""
        spec = ValidationSpec.load(ROOT / "examples/remote_holder_plan/spec.json")
        bad_metrics = GeometryMetrics(
            object_name="WallRemoteHolder",
            solid_count=1,
            is_valid=True,
            is_closed=True,
            volume_mm3=34589.0 * (1.0 - 0.184),
            bbox_mm=(60.0, 40.0, 95.0),
            min_wall_thickness_mm=1.0,
        )
        report = evaluate_metrics(bad_metrics, spec)
        self.assertFalse(report.passed)
        failed_names = {c.name for c in report.checks if not c.passed}
        self.assertIn("volume_mm3", failed_names)
        self.assertIn("min_wall_thickness_mm", failed_names)

    def test_generate_freecad_validation_code_is_valid_python(self) -> None:
        spec = ValidationSpec.load(ROOT / "examples/plate_4holes/spec.json")
        code = generate_freecad_validation_code("PlateWithHoles", spec)
        compile(code, "<generated_validator>", "exec")
        self.assertIn("VALIDATION_REPORT_JSON:", code)


class TestCLISmoke(unittest.TestCase):
    def test_cli_gen_params_and_validator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            params_out = Path(tmp) / "params_snippet.py"
            val_out = Path(tmp) / "validate_snippet.py"
            rc1 = cli_main(
                [
                    "gen-params",
                    str(ROOT / "examples/plate_4holes/params.json"),
                    "--out",
                    str(params_out),
                ]
            )
            rc2 = cli_main(
                [
                    "gen-validator",
                    str(ROOT / "examples/plate_4holes/spec.json"),
                    "--object-name",
                    "PlateWithHoles",
                    "--out",
                    str(val_out),
                ]
            )
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertTrue(params_out.exists())
            self.assertTrue(val_out.exists())


if __name__ == "__main__":
    unittest.main()
