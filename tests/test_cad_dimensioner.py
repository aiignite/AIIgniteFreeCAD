"""P2 automated audit tests for unified A3 physical scale, GB/T alignment, hidden lines & CAD annotations."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.cad_dimensioner import (  # noqa: E402
    DatumFlag,
    GDTFrame,
    LeaderCallout,
    LinearDim,
    ProjectedViewGeometry,
    RoughnessSymbol,
    SheetTitleBlock,
    ViewAnnotationSet,
    render_a3_sheet_html,
    render_view_on_a3_mm,
)
from freecad_workflow.drawing import (  # noqa: E402
    PartClass,
    clean_part_prefix,
    compute_first_angle_layout,
    projected_dims_for_basis,
    select_primary_orientation,
    verify_drawing_layout,
)


def parse_rendered_views(html: str) -> dict[str, dict[str, float]]:
    """Extract machine-verifiable physical coordinates and scales from rendered A3 SVG HTML."""
    views: dict[str, dict[str, float]] = {}
    pat = re.compile(
        r'data-view="([^"]+)"\s+data-scale="([^"]+)"\s+data-cx="([^"]+)"\s+data-cy="([^"]+)"\s+'
        r'data-paper-w="([^"]+)"\s+data-paper-h="([^"]+)"\s+data-real-w="([^"]+)"\s+data-real-h="([^"]+)"'
    )
    for m in pat.finditer(html):
        views[m.group(1)] = {
            "scale": float(m.group(2)),
            "cx": float(m.group(3)),
            "cy": float(m.group(4)),
            "paper_w": float(m.group(5)),
            "paper_h": float(m.group(6)),
            "real_w": float(m.group(7)),
            "real_h": float(m.group(8)),
        }
    return views


class TestCadDimensionerAndP2Audit(unittest.TestCase):
    def test_clean_part_prefix_never_has_trailing_underscore(self) -> None:
        self.assertEqual(clean_part_prefix("TRI_TR7007D_3D_SPI"), "TR7007D")
        self.assertEqual(clean_part_prefix("Plate4Holes"), "PLATE4HOLES")
        self.assertFalse(clean_part_prefix("LONG_MODEL_NAME_TEST_123").endswith("_"))

    def test_revolved_shaft_selects_axial_elevation_and_never_swaps_axes(self) -> None:
        primary, f_dir, f_x, t_dir, t_x, s_dir, s_x, (vw, vd, vh) = select_primary_orientation(
            (120.0, 120.0, 96.0), [], PartClass.REVOLVED_SHAFT
        )
        self.assertEqual(primary, "Y")
        self.assertEqual((vw, vd, vh), (120.0, 120.0, 96.0))
        fw, fh = projected_dims_for_basis((120.0, 120.0, 96.0), f_dir, f_x)
        self.assertEqual((fw, fh), (120.0, 96.0))

    def test_unified_a3_canvas_preserves_exact_scale_alignment_and_hidden_lines(self) -> None:
        lay = compute_first_angle_layout(468.0, 24.0, 542.0, include_side=True)
        self.assertEqual(verify_drawing_layout(lay), [])

        f_geom = ProjectedViewGeometry(["M 0 0 L 10 0 L 10 10 L 0 10 Z"], [], 0, 0, 10, 10, lay.scale, 468.0, 542.0)
        t_geom = ProjectedViewGeometry(["M 0 0 L 10 0 L 10 2 L 0 2 Z"], [], 0, 0, 10, 2, lay.scale, 468.0, 24.0)
        s_geom = ProjectedViewGeometry(["M 0 0 L 2 0 L 2 10 L 0 10 Z"], ["M 0 3 L 2 3"], 0, 0, 2, 10, lay.scale, 24.0, 542.0)

        f_ann = ViewAnnotationSet(
            linear_dims=[LinearDim(0, 0, 468, 0, "H", "bottom", 1, "468", tol_sym="±0.05")],
            leaders=[LeaderCallout(400, 400, 12, -8, 18, "15×Ø22 THRU")],
            datums=[DatumFlag(400, 0, 5, 4, "A")],
            roughness=[RoughnessSymbol(200, 542, "Ra1.6")],
            gdt_frames=[GDTFrame(300, 542, 8, -9, "□", "0.05", "A")],
        )
        views_svg = (
            render_view_on_a3_mm("Front", "主视图", f_geom, lay.front.center_x, lay.front.center_y, f_ann)
            + render_view_on_a3_mm("Top", "俯视图", t_geom, lay.top.center_x, lay.top.center_y, ViewAnnotationSet())
            + render_view_on_a3_mm("Side", "侧视图", s_geom, lay.side.center_x, lay.side.center_y, ViewAnnotationSet())
        )
        tb = SheetTitleBlock("左前下柜门零件图", "LowerDoor_Left", "TR7007D-P04", lay.scale_label, 4, 9, "SPCC", 7.1)
        html = render_a3_sheet_html(views_svg, tb, ["1. GB/T 1804-m"])

        # P2 Assertions: exact scale match, alignment, hidden dashes, first-angle symbol, sheet index
        parsed = parse_rendered_views(html)
        for vname in ("Front", "Top", "Side"):
            v = parsed[vname]
            self.assertAlmostEqual(v["paper_w"] / v["real_w"], lay.scale, delta=lay.scale * 0.005)
            self.assertAlmostEqual(v["paper_h"] / v["real_h"], lay.scale, delta=lay.scale * 0.005)
        self.assertAlmostEqual(parsed["Front"]["cx"], parsed["Top"]["cx"], places=2)
        self.assertAlmostEqual(parsed["Front"]["cy"], parsed["Side"]["cy"], places=2)
        self.assertIn('class="cad-hidden"', html)
        self.assertIn('stroke-dasharray="2.0,1.1"', html)
        self.assertIn('data-projection="first-angle"', html)
        self.assertIn("第 4/9 页 · ×1", html)
        self.assertIn("Ra1.6", html)
        self.assertIn("0.05", html)

    def test_cots_filter_and_instance_dedup(self) -> None:
        from freecad_workflow.drawing import canonical_part_key, is_cots_part

        self.assertTrue(is_cots_part("IPC_4U_Rack"))
        self.assertTrue(is_cots_part("ServoDrive_2"))
        self.assertTrue(is_cots_part("EmergencyStop"))
        self.assertFalse(is_cots_part("SideWall_Right"))
        self.assertFalse(is_cots_part("LevelingFoot_1"))
        self.assertEqual(canonical_part_key("LevelingFoot_4"), "LevelingFoot")
        self.assertEqual(canonical_part_key("HoodHandle_2"), "HoodHandle")


if __name__ == "__main__":
    unittest.main()
