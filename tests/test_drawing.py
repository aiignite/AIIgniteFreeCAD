"""Unit tests for the per-part GB/T engineering drawing & auto-dimensioning engine."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.drawing import (  # noqa: E402
    HoleFeature,
    PartClass,
    classify_part,
    cluster_holes,
    compute_first_angle_layout,
    select_primary_orientation,
    verify_drawing_layout,
)


class TestPartClassification(unittest.TestCase):
    def test_classifies_all_five_categories(self) -> None:
        self.assertEqual(classify_part("SideWall_Right", (45, 1540, 1510)), PartClass.SHEET_METAL)
        self.assertEqual(classify_part("LowerDoor_Left", (468, 24, 542), hole_count=15), PartClass.SHEET_METAL)
        self.assertEqual(classify_part("PlateWithHoles", (60, 40, 5), hole_count=4), PartClass.PLATE_PRISMATIC)
        self.assertEqual(classify_part("XYGantry_Bridge", (920, 95, 105)), PartClass.STRUCTURAL_BEAM)
        self.assertEqual(classify_part("LevelingFoot_1", (120, 120, 96), cylinder_face_ratio=0.8), PartClass.REVOLVED_SHAFT)
        self.assertEqual(classify_part("FullMachine", (1685, 1811, 2180), is_assembly=True), PartClass.ASSEMBLY)


class TestFirstAngleLayoutAndCollisionCheck(unittest.TestCase):
    def test_layouts_are_collision_free_across_part_sizes(self) -> None:
        test_parts = [
            ("Plate4Holes", 60.0, 5.0, 40.0),
            ("LowerDoor_Left", 468.0, 24.0, 542.0),
            ("SideWall_Right", 1540.0, 45.0, 1510.0),
            ("XYGantry_Bridge", 920.0, 95.0, 105.0),
            ("TRI_TR7007D_Assembly", 1685.0, 1811.0, 2180.0),
        ]
        for name, vw, vd, vh in test_parts:
            with self.subTest(part=name):
                layout = compute_first_angle_layout(vw, vd, vh)
                errors = verify_drawing_layout(layout)
                self.assertEqual(errors, [], msg=f"{name} layout errors: {errors}")
                # Strict GB/T First-Angle alignment
                self.assertAlmostEqual(layout.front.center_x, layout.top.center_x, places=2)
                self.assertAlmostEqual(layout.front.center_y, layout.side.center_y, places=2)
                # Top sits strictly below Front in TechDraw bottom-left coordinates
                self.assertLess(layout.top.center_y, layout.front.center_y)
                # Side sits strictly right of Front
                self.assertGreater(layout.side.center_x, layout.front.center_x)


class TestHoleClusteringAndOrientation(unittest.TestCase):
    def test_plate_4holes_clustering(self) -> None:
        holes = [
            HoleFeature(5.0, "Z", 6.0, 6.0, 0.0),
            HoleFeature(5.0, "Z", 54.0, 6.0, 0.0),
            HoleFeature(5.0, "Z", 6.0, 34.0, 0.0),
            HoleFeature(5.0, "Z", 54.0, 34.0, 0.0),
        ]
        primary, *_ = select_primary_orientation((60.0, 40.0, 5.0), holes)
        self.assertEqual(primary, "Z")

        arrays = cluster_holes(holes, (0.0, 0.0, 0.0), (60.0, 40.0, 5.0))
        self.assertEqual(len(arrays), 1)
        a = arrays[0]
        self.assertEqual(a.count, 4)
        self.assertEqual((a.rows, a.cols), (2, 2))
        self.assertAlmostEqual(a.pitch_u_mm or 0.0, 48.0, places=2)
        self.assertAlmostEqual(a.pitch_v_mm or 0.0, 28.0, places=2)
        self.assertAlmostEqual(a.edge_u_mm or 0.0, 6.0, places=2)
        self.assertAlmostEqual(a.edge_v_mm or 0.0, 6.0, places=2)
        self.assertIn("4×Ø5 THRU", a.callout)

    def test_lower_door_3x5_hole_array(self) -> None:
        holes = []
        for r in range(3):
            for c in range(5):
                holes.append(HoleFeature(22.0, "Y", -237.0 + (c - 2) * 56.0, -770.0, 212.0 + r * 44.0))
        arrays = cluster_holes(holes, (-471.0, -770.0, 121.0), (-3.0, -746.0, 663.0))
        self.assertEqual(len(arrays), 1)
        a = arrays[0]
        self.assertEqual(a.count, 15)
        self.assertEqual((a.rows, a.cols), (3, 5))
        self.assertAlmostEqual(a.pitch_u_mm or 0.0, 56.0, places=2)
        self.assertAlmostEqual(a.pitch_v_mm or 0.0, 44.0, places=2)


if __name__ == "__main__":
    unittest.main()
