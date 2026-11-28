"""Three-tier GB/T engineering drawing engine (Level 1 GA -> Level 2 Sub-Assemblies -> Level 3 Parts).

Implements:
- GB/T 14692 First-Angle Projection with single unified A3 physical mm scale across all views
- GB/T 14690 standard scale selection + strict mathematical collision checks
- GB/T 4458.4 non-redundant layered CAD dimensions, centerlines, datums, roughness, GD&T
- OCCT B-Rep removeSplitter() refinement + automatic extraction of through-holes, through-cutouts,
  blind pocket depths, corner steps, revolved stepped shafts, and bent sheet-metal profiles
- True visible (0.45mm solid) vs hidden (0.22mm dashed) edge projection + 1:1 DXF cutting profiles
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from .backup import backup_fcstd
from .cad_dimensioner import (
    CenterMark,
    DatumFlag,
    GDTFrame,
    LeaderCallout,
    LinearDim,
    ProjectedViewGeometry,
    RoughnessSymbol,
    SheetTitleBlock,
    SymmetryLine,
    ViewAnnotationSet,
    render_a3_sheet_html,
    render_view_on_a3_mm,
)

FREECADCMD = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DEFAULT_A3_TEMPLATE = (
    "/Applications/FreeCAD.app/Contents/Resources/share/Mod/TechDraw/Templates/ISO/"
    "A3_Landscape_ISO5457_minimal.svg"
)

_FILENAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename_component(name: str) -> str:
    """Sanitize a model-derived name (part_no / object_name) into a safe filename fragment.

    Strips path separators, ".." and any other filesystem-hostile characters so names
    coming from .FCStd documents can never traverse outside the output directory.
    """
    cleaned = _FILENAME_UNSAFE_RE.sub("_", str(name)).strip("._")
    return cleaned or "unnamed"


def ensure_path_within(base: Path, target: Path) -> Path:
    """Resolve target and raise unless it stays inside base (path-traversal guard for writes)."""
    base_r = base.expanduser().resolve()
    target_r = target.expanduser().resolve()
    if target_r != base_r and not target_r.is_relative_to(base_r):
        raise ValueError(f"refusing to write outside output directory: {target_r} (base={base_r})")
    return target_r


# Snippet embedded into generated FreeCAD scripts: containment guard for every write path.
SCRIPT_PATH_GUARD = '''
import os as _os

OUT_BASE = _os.path.realpath({out_base!r})

def _safe_out(p):
    """Path-traversal guard: only allow writes inside the drawing output directory."""
    rp = _os.path.realpath(p)
    if rp != OUT_BASE and not rp.startswith(OUT_BASE + _os.sep):
        raise SystemExit("refusing to write outside output directory: " + str(p))
    return rp

def _safe_component(s):
    """Sanitize a model-derived name into a safe filename fragment."""
    import re as _re
    return _re.sub(r"[^A-Za-z0-9._-]+", "_", str(s)).strip("._") or "unnamed"
'''

# GB/T 14690 standard scales (descending)
STANDARD_SCALES: list[tuple[float, str]] = [
    (2.0, "2:1"),
    (1.0, "1:1"),
    (0.5, "1:2"),
    (0.4, "1:2.5"),
    (0.2, "1:5"),
    (0.125, "1:8"),
    (0.1, "1:10"),
    (1.0 / 15.0, "1:15"),
    (0.05, "1:20"),
    (0.04, "1:25"),
    (1.0 / 30.0, "1:30"),
    (0.02, "1:50"),
]


class PartClass(str, Enum):
    SHEET_METAL = "SHEET_METAL"
    PLATE_PRISMATIC = "PLATE_PRISMATIC"
    STRUCTURAL_BEAM = "STRUCTURAL_BEAM"
    REVOLVED_SHAFT = "REVOLVED_SHAFT"
    ASSEMBLY = "ASSEMBLY"


@dataclass(frozen=True)
class Rect2D:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min

    def expanded(self, margin: float) -> "Rect2D":
        return Rect2D(self.x_min - margin, self.y_min - margin, self.x_max + margin, self.y_max + margin)

    def intersects(self, other: "Rect2D") -> bool:
        return not (
            self.x_max <= other.x_min
            or self.x_min >= other.x_max
            or self.y_max <= other.y_min
            or self.y_min >= other.y_max
        )


@dataclass(frozen=True)
class ViewPlacement:
    name: str
    center_x: float
    center_y: float  # Bottom-left origin (TechDraw mm)
    width_mm: float
    height_mm: float
    scale: float
    direction: tuple[float, float, float]
    x_direction: tuple[float, float, float]
    real_w_mm: float = 0.0
    real_h_mm: float = 0.0

    def rect(self) -> Rect2D:
        hw, hh = 0.5 * self.width_mm, 0.5 * self.height_mm
        return Rect2D(self.center_x - hw, self.center_y - hh, self.center_x + hw, self.center_y + hh)


@dataclass(frozen=True)
class DrawingLayout:
    sheet_width: float
    sheet_height: float
    scale: float
    scale_label: str
    iso_scale: float
    dim_margin: float
    front: ViewPlacement
    top: ViewPlacement
    side: ViewPlacement | None
    iso: ViewPlacement
    drawable_zone: Rect2D
    title_block_zone: Rect2D


@dataclass(frozen=True)
class HoleFeature:
    diameter_mm: float
    axis: str
    cx: float
    cy: float
    cz: float


@dataclass(frozen=True)
class HoleArraySummary:
    diameter_mm: float
    axis: str
    count: int
    rows: int
    cols: int
    pitch_u_mm: float | None
    pitch_v_mm: float | None
    edge_u_mm: float | None
    edge_v_mm: float | None
    callout: str


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def projected_dims_for_basis(
    bbox_mm: tuple[float, float, float],
    direction: tuple[float, float, float],
    x_direction: tuple[float, float, float],
) -> tuple[float, float]:
    """Compute exact (real_w_mm, real_h_mm) for any orthographic (direction, x_direction) basis."""
    d_hat = _norm(direction)
    x_hat = _norm(x_direction)
    y_hat = _norm(_cross(d_hat, x_hat))
    bx, by, bz = bbox_mm
    rw = abs(x_hat[0]) * bx + abs(x_hat[1]) * by + abs(x_hat[2]) * bz
    rh = abs(y_hat[0]) * bx + abs(y_hat[1]) * by + abs(y_hat[2]) * bz
    return round(rw, 3), round(rh, 3)


COTS_KEYWORDS = (
    "ipc_", "servodrive", "pneumatic", "btn_", "mainpowerswitch",
    "emergencystop", "monitor", "keyboard", "mouse", "towerlamp",
    "smt_pcb",
)


def is_cots_part(name: str) -> bool:
    """Identify purchased off-the-shelf (COTS) components that belong in BOM only (no shop drawing)."""
    lname = name.lower()
    return any(k in lname for k in COTS_KEYWORDS)


def canonical_part_key(name: str) -> str:
    """Normalize indexed instance names (e.g., LevelingFoot_1..4, HoodHandle_1..2) for QTY dedup."""
    return re.sub(r"_\d+$", "", name)


def clean_part_prefix(stem: str) -> str:
    """Produce a clean GB/T drawing code prefix with zero trailing underscores."""
    if "TR7007D" in stem.upper():
        return "TR7007D"
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_").upper()
    parts = [p for p in cleaned.split("_") if p]
    prefix = parts[0] if parts else "PART"
    if len(parts) >= 2 and len(prefix) <= 4:
        prefix = f"{parts[0]}_{parts[1]}"
    return prefix[:12].rstrip("_")


def classify_part(
    name: str,
    bbox_mm: tuple[float, float, float],
    cylinder_face_ratio: float = 0.0,
    hole_count: int = 0,
    is_assembly: bool = False,
) -> PartClass:
    if is_assembly:
        return PartClass.ASSEMBLY
    dims = sorted(max(float(v), 1e-3) for v in bbox_mm)
    d_min, d_mid, d_max = dims
    lname = name.lower()

    if any(k in lname for k in ("foot", "pole", "shaft", "lamp", "stop", "cylinder")):
        return PartClass.REVOLVED_SHAFT
    if cylinder_face_ratio >= 0.60 and (d_mid / d_min) < 1.35:
        return PartClass.REVOLVED_SHAFT

    if any(k in lname for k in ("rail", "bridge", "gantry", "beam", "bar")):
        return PartClass.STRUCTURAL_BEAM
    if (d_max / d_mid) >= 3.5 and d_min > 20.0:
        return PartClass.STRUCTURAL_BEAM

    if any(k in lname for k in ("wall", "door", "hood", "panel", "cover", "strip", "tray", "pan", "roof")):
        return PartClass.SHEET_METAL
    if d_min <= 50.0 and (d_max / d_min) >= 6.0 and d_mid >= 150.0:
        return PartClass.SHEET_METAL

    return PartClass.PLATE_PRISMATIC


def infer_material_and_mass(name: str, part_class: PartClass, volume_cm3: float, bbox_mm: tuple[float, float, float]) -> tuple[str, float]:
    """Return realistic engineering material designation and estimated mass in kg."""
    lname = name.lower()
    if "foot" in lname:
        return "Q235镀锌 + NBR橡胶", round(volume_cm3 * 0.0042, 2)
    if "pcb" in lname:
        return "FR-4 覆铜板 t=5", round(volume_cm3 * 0.00185, 2)
    if part_class == PartClass.SHEET_METAL:
        t_nom = min(bbox_mm)
        if t_nom <= 6.0:
            return f"SPCC t={t_nom:g}", round(volume_cm3 * 0.00785, 2)
        # Boxed bent sheet-metal assembly modeled as solid envelope shell (~1.5mm sheet)
        return f"SPCC 折弯钣金 (轮廓厚{t_nom:g})", round(volume_cm3 * 0.0012, 2)
    if part_class == PartClass.STRUCTURAL_BEAM:
        return "AL6061-T6 阳极氧化", round(volume_cm3 * 0.00270, 2)
    if part_class == PartClass.ASSEMBLY:
        return "见明细表 / BOM", round(volume_cm3 * 0.00055, 1)
    return "AL6061-T6", round(volume_cm3 * 0.00270, 2)


def select_primary_orientation(
    bbox_mm: tuple[float, float, float],
    holes: list[HoleFeature],
    part_class: PartClass = PartClass.PLATE_PRISMATIC,
) -> tuple[
    str,
    tuple[float, float, float], tuple[float, float, float],
    tuple[float, float, float], tuple[float, float, float],
    tuple[float, float, float], tuple[float, float, float],
    tuple[float, float, float],
]:
    """Select optimal GB/T First-Angle projection directions.

    Fixes:
    - REVOLVED_SHAFT always uses radial elevation (-Y) as Front (showing axial steps & Ø), never circular plan!
    - Always verifies exact (real_w, real_d, real_h) from the orthogonal projection basis vectors.
    """
    bx, by, bz = bbox_mm

    if part_class in (PartClass.REVOLVED_SHAFT, PartClass.ASSEMBLY):
        primary = "Y"
    elif holes:
        counts = {"X": 0, "Y": 0, "Z": 0}
        for h in holes:
            if h.axis in counts:
                counts[h.axis] += 1
        primary = max(counts.items(), key=lambda kv: kv[1])[0]
    else:
        primary = min([("X", bx), ("Y", by), ("Z", bz)], key=lambda kv: kv[1])[0]

    if primary == "X":
        f_dir, f_x = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        t_dir, t_x = (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)
        s_dir, s_x = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
    elif primary == "Z":
        # Flat plate in XY plane: Front looks from +Z (shows X x Y), Top looks from -Y (shows X x Z), Side looks from +X (shows Z x Y!)
        f_dir, f_x = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        t_dir, t_x = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
        s_dir, s_x = (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)
    else:  # "Y"
        f_dir, f_x = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
        t_dir, t_x = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        s_dir, s_x = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)

    fw, fh = projected_dims_for_basis(bbox_mm, f_dir, f_x)
    _, fd = projected_dims_for_basis(bbox_mm, t_dir, t_x)
    return primary, f_dir, f_x, t_dir, t_x, s_dir, s_x, (fw, fd, fh)


def _unique_sorted(vals: list[float], tol: float = 0.25) -> list[float]:
    if not vals:
        return []
    out = [sorted(vals)[0]]
    for v in sorted(vals)[1:]:
        if abs(v - out[-1]) > tol:
            out.append(v)
    return out


def cluster_holes(
    holes: list[HoleFeature],
    bbox_min: tuple[float, float, float],
    bbox_max: tuple[float, float, float],
) -> list[HoleArraySummary]:
    groups: dict[tuple[float, str], list[HoleFeature]] = {}
    for h in holes:
        groups.setdefault((round(h.diameter_mm, 2), h.axis), []).append(h)

    summaries: list[HoleArraySummary] = []
    for (diam, axis), items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0][0])):
        if axis == "Z":
            us, vs, u_min, v_min = [h.cx for h in items], [h.cy for h in items], bbox_min[0], bbox_min[1]
        elif axis == "Y":
            us, vs, u_min, v_min = [h.cx for h in items], [h.cz for h in items], bbox_min[0], bbox_min[2]
        else:
            us, vs, u_min, v_min = [h.cy for h in items], [h.cz for h in items], bbox_min[1], bbox_min[2]

        uniq_u, uniq_v = _unique_sorted(us), _unique_sorted(vs)
        cols, rows = len(uniq_u), len(uniq_v)
        pitch_u = round(uniq_u[1] - uniq_u[0], 2) if cols >= 2 else None
        pitch_v = round(uniq_v[1] - uniq_v[0], 2) if rows >= 2 else None
        edge_u = round(min(us) - u_min, 2)
        edge_v = round(min(vs) - v_min, 2)

        parts = [f"{len(items)}×Ø{diam:g} THRU"]
        if rows >= 2 or cols >= 2:
            p_desc = []
            if pitch_u is not None:
                p_desc.append(f"列距{pitch_u:g}")
            if pitch_v is not None:
                p_desc.append(f"行距{pitch_v:g}")
            parts.append(f"({rows}×{cols}阵列, {' / '.join(p_desc)})")
        parts.append(f"首孔边距({edge_u:g}, {edge_v:g})")

        summaries.append(
            HoleArraySummary(diam, axis, len(items), rows, cols, pitch_u, pitch_v, edge_u, edge_v, " ".join(parts))
        )
    return summaries


def verify_drawing_layout(layout: DrawingLayout) -> list[str]:
    """Mathematically verify GB/T First-Angle alignment, bounds, and title-block clearance."""
    errors: list[str] = []
    views = [v for v in (layout.front, layout.top, layout.side, layout.iso) if v is not None]
    dz = layout.drawable_zone
    tb = layout.title_block_zone

    if abs(layout.front.center_x - layout.top.center_x) > 0.1:
        errors.append("First-angle alignment violated: Front.X != Top.X (长不对正)")
    if layout.side is not None and abs(layout.front.center_y - layout.side.center_y) > 0.1:
        errors.append("First-angle alignment violated: Front.Y != Side.Y (高不平齐)")

    for vw in views:
        pad = layout.dim_margin if vw.name != "Iso" else 6.0
        r = vw.rect().expanded(pad)
        if r.x_min < dz.x_min - 0.1 or r.x_max > dz.x_max + 0.1 or r.y_min < dz.y_min - 0.1 or r.y_max > dz.y_max + 0.1:
            errors.append(f"View {vw.name} exceeds A3 drawable bounds: {r}")
        if r.intersects(tb):
            errors.append(f"View {vw.name} collides with title block/BOM zone: {r}")

    for i in range(len(views)):
        for j in range(i + 1, len(views)):
            p1 = layout.dim_margin * 0.55 if views[i].name != "Iso" else 4.0
            p2 = layout.dim_margin * 0.55 if views[j].name != "Iso" else 4.0
            if views[i].rect().expanded(p1).intersects(views[j].rect().expanded(p2)):
                errors.append(f"View overlap between {views[i].name} and {views[j].name}")

    return errors


def compute_first_angle_layout(
    view_w: float,
    view_d: float,
    view_h: float,
    front_dir: tuple[float, float, float] = (0.0, -1.0, 0.0),
    front_xdir: tuple[float, float, float] = (1.0, 0.0, 0.0),
    top_dir: tuple[float, float, float] = (0.0, 0.0, 1.0),
    top_xdir: tuple[float, float, float] = (1.0, 0.0, 0.0),
    side_dir: tuple[float, float, float] = (1.0, 0.0, 0.0),
    side_xdir: tuple[float, float, float] = (0.0, 1.0, 0.0),
    dim_margin: float = 18.0,
    include_side: bool = True,
    reserve_bom_height: float = 42.0,
) -> DrawingLayout:
    """Compute a mathematically collision-free A3 First-Angle layout using GB/T standard scales."""
    sheet_w, sheet_h = 420.0, 297.0
    # Drawable frame: X 20..410, Y 10..287; reserve bottom notes band (Y 10..34) & right title+BOM
    drawable = Rect2D(24.0, 34.0, 406.0, 283.0)
    title_block = Rect2D(226.0, 10.0, 410.0, 56.0 + reserve_bom_height)

    iso_span = math.sqrt(view_w**2 + view_d**2 + view_h**2) * 0.72

    for scale, label in STANDARD_SCALES:
        fw, fh = view_w * scale, view_h * scale
        tw, th = view_w * scale, view_d * scale
        sw, sh = view_d * scale, view_h * scale

        # Front top-left, Top strictly aligned below Front, Side strictly aligned right of Front
        front_cx = drawable.x_min + dim_margin + fw * 0.5
        front_cy = drawable.y_max - dim_margin - fh * 0.5

        top_cx = front_cx
        top_cy = front_cy - fh * 0.5 - (dim_margin * 1.9) - th * 0.5

        side_vp: ViewPlacement | None = None
        right_edge_of_ortho = front_cx + fw * 0.5 + dim_margin
        if include_side:
            side_cx = front_cx + fw * 0.5 + (dim_margin * 1.95) + sw * 0.5
            side_cy = front_cy
            side_vp = ViewPlacement("Side", round(side_cx, 2), round(side_cy, 2), sw, sh, scale, side_dir, side_xdir, view_d, view_h)
            right_edge_of_ortho = side_cx + sw * 0.5 + dim_margin

        # Place Iso in the upper-right free space well above title block + BOM
        avail_iso_w = max(drawable.x_max - right_edge_of_ortho - 10.0, 40.0)
        avail_iso_h = max(drawable.y_max - title_block.y_max - 16.0, 40.0)
        iso_s = min(scale * 0.78, avail_iso_w / max(iso_span, 1.0), avail_iso_h / max(iso_span, 1.0))
        iso_box = min(iso_span * iso_s, avail_iso_w, avail_iso_h)
        iso_cx = drawable.x_max - 8.0 - iso_box * 0.5
        iso_cy = drawable.y_max - 12.0 - iso_box * 0.5

        candidate = DrawingLayout(
            sheet_width=sheet_w,
            sheet_height=sheet_h,
            scale=scale,
            scale_label=label,
            iso_scale=round(iso_s, 5),
            dim_margin=dim_margin,
            front=ViewPlacement("Front", round(front_cx, 2), round(front_cy, 2), fw, fh, scale, front_dir, front_xdir, view_w, view_h),
            top=ViewPlacement("Top", round(top_cx, 2), round(top_cy, 2), tw, th, scale, top_dir, top_xdir, view_w, view_d),
            side=side_vp,
            iso=ViewPlacement("Iso", round(iso_cx, 2), round(iso_cy, 2), iso_box, iso_box, iso_s, (1.0, -1.0, 0.8), (1.0, 1.0, 0.0), iso_span, iso_span),
            drawable_zone=drawable,
            title_block_zone=title_block,
        )
        if not verify_drawing_layout(candidate):
            return candidate

    # Safe fallback
    s = 0.02
    return DrawingLayout(
        sheet_w, sheet_h, s, "1:50", 0.015, 14.0,
        ViewPlacement("Front", 95.0, 215.0, view_w * s, view_h * s, s, front_dir, front_xdir, view_w, view_h),
        ViewPlacement("Top", 95.0, 115.0, view_w * s, view_d * s, s, top_dir, top_xdir, view_w, view_d),
        ViewPlacement("Side", 215.0, 215.0, view_d * s, view_h * s, s, side_dir, side_xdir, view_d, view_h) if include_side else None,
        ViewPlacement("Iso", 345.0, 205.0, 60.0, 60.0, 0.015, (1.0, -1.0, 0.8), (1.0, 1.0, 0.0), iso_span, iso_span),
        drawable, title_block,
    )


def _build_annotations_for_part(
    part_class: PartClass,
    primary_axis: str,
    vw: float,
    vd: float,
    vh: float,
    holes_2d: list[tuple[float, float, float]],
    cutouts_2d: list[dict[str, Any]],
    steps_revolved: list[dict[str, Any]],
    corner_steps: list[dict[str, Any]],
    profile_bevel: dict[str, Any] | None,
) -> tuple[ViewAnnotationSet, ViewAnnotationSet, ViewAnnotationSet]:
    """Build non-redundant, part-class-specific CAD annotations for (Front, Top, Side)."""
    f_ann = ViewAnnotationSet()
    t_ann = ViewAnnotationSet()
    s_ann = ViewAnnotationSet()

    # 1. REVOLVED_SHAFT (e.g. LevelingFoot_1: axial Front elevation with Ø + step heights)
    if part_class == PartClass.REVOLVED_SHAFT:
        # Central vertical symmetry axis
        f_ann.symmetry_lines.append(SymmetryLine(vw * 0.5, -4.0, vw * 0.5, vh + 4.0))
        # Top view circular crosshairs
        t_ann.center_marks.append(CenterMark(vw * 0.5, vd * 0.5, vw * 0.5))

        if steps_revolved:
            # Sort steps bottom -> top along Z
            steps = sorted(steps_revolved, key=lambda s: s["z0"])
            # Right side: axial step lengths (Tier 1) + total height (Tier 2)
            for idx, st in enumerate(steps):
                h_seg = round(st["z1"] - st["z0"], 1)
                if h_seg >= 5.0:
                    x_edge = vw * 0.5 + 0.5 * max(st["d0"], st["d1"])
                    f_ann.linear_dims.append(
                        LinearDim(x_edge, st["z0"], x_edge, st["z1"], "V", "right", 1, f"{h_seg:g}")
                    )
            f_ann.linear_dims.append(LinearDim(vw, 0.0, vw, vh, "V", "right", 2, f"{vh:g}"))

            # Bottom: max base diameter Ø120 (with Ø symbol!)
            f_ann.linear_dims.append(LinearDim(0.0, 0.0, vw, 0.0, "H", "bottom", 1, f"Ø{vw:g}"))

            # Top: smallest top shaft diameter Ø22
            top_st = steps[-1]
            d_top = round(top_st["d1"], 1)
            r_top = 0.5 * d_top
            f_ann.linear_dims.append(
                LinearDim(vw * 0.5 - r_top, vh, vw * 0.5 + r_top, vh, "H", "top", 1, f"Ø{d_top:g}")
            )

            # Left: leader callouts for intermediate stepped diameters (Ø36 nut, Ø56 cone top, Ø110 dish)
            seen_d = {round(vw, 1), d_top}
            leader_idx = 0
            for st in reversed(steps):
                for d_cand, z_ref in [(round(st["d1"], 1), st["z1"]), (round(st["d0"], 1), st["z0"])]:
                    if d_cand in seen_d or d_cand < 5.0:
                        continue
                    seen_d.add(d_cand)
                    x_left = vw * 0.5 - 0.5 * d_cand
                    # Place elbow cleanly outside left edge of base pad without hitting A3 left border
                    dx_out = -(x_left * 0.5 + 8.0)
                    f_ann.leaders.append(
                        LeaderCallout(x_left, z_ref, dx_out, -3.5 + leader_idx * 1.5, -11.0, f"Ø{d_cand:g}")
                    )
                    leader_idx += 1
                    if leader_idx >= 3:
                        break
                if leader_idx >= 3:
                    break
        else:
            f_ann.linear_dims.append(LinearDim(0.0, 0.0, vw, 0.0, "H", "bottom", 1, f"Ø{vw:g}"))
            f_ann.linear_dims.append(LinearDim(vw, 0.0, vw, vh, "V", "right", 1, f"{vh:g}"))

        f_ann.datums.append(DatumFlag(vw * 0.85, 0.0, 6.0, 5.5, "A"))
        return f_ann, t_ann, s_ann

    # 2. General / Sheet Metal / Prismatic / Structural Beam
    f_ann.symmetry_lines.append(SymmetryLine(vw * 0.5, -vh * 0.04, vw * 0.5, vh * 1.04))
    f_ann.symmetry_lines.append(SymmetryLine(-vw * 0.04, vh * 0.5, vw * 1.04, vh * 0.5))

    bottom_tier = 1
    left_tier = 1

    # 2a. Circular hole arrays on Front view
    for hx, hy, hd in holes_2d:
        f_ann.center_marks.append(CenterMark(hx, hy, 0.5 * hd))

    if holes_2d:
        uniq_x = _unique_sorted([h[0] for h in holes_2d])
        uniq_y = _unique_sorted([h[1] for h in holes_2d])
        by0, lx0 = uniq_y[0], uniq_x[0]

        if lx0 > 0.5:
            f_ann.linear_dims.append(LinearDim(0.0, 0.0, lx0, by0, "H", "bottom", 1, f"{lx0:g}", force_out_dir=-1))
        if len(uniq_x) == 2:
            px = round(uniq_x[1] - uniq_x[0], 2)
            f_ann.linear_dims.append(LinearDim(uniq_x[0], by0, uniq_x[1], by0, "H", "bottom", 1, f"{px:g}"))
            bottom_tier = 2
        elif len(uniq_x) >= 3:
            px = round(uniq_x[1] - uniq_x[0], 2)
            sx = round(uniq_x[-1] - uniq_x[0], 2)
            f_ann.linear_dims.append(LinearDim(uniq_x[0], by0, uniq_x[1], by0, "H", "bottom", 1, f"{px:g}", force_out_dir=1))
            f_ann.linear_dims.append(LinearDim(uniq_x[0], by0, uniq_x[-1], by0, "H", "bottom", 2, f"{len(uniq_x)-1}×{px:g}={sx:g}"))
            bottom_tier = 3

        if by0 > 0.5:
            f_ann.linear_dims.append(LinearDim(0.0, 0.0, lx0, by0, "V", "left", 1, f"{by0:g}", force_out_dir=1))
        if len(uniq_y) == 2:
            py = round(uniq_y[1] - uniq_y[0], 2)
            f_ann.linear_dims.append(LinearDim(lx0, uniq_y[0], lx0, uniq_y[1], "V", "left", 1, f"{py:g}"))
            left_tier = 2
        elif len(uniq_y) >= 3:
            py = round(uniq_y[1] - uniq_y[0], 2)
            sy = round(uniq_y[-1] - uniq_y[0], 2)
            f_ann.linear_dims.append(LinearDim(lx0, uniq_y[0], lx0, uniq_y[1], "V", "left", 1, f"{py:g}", force_out_dir=-1))
            f_ann.linear_dims.append(LinearDim(lx0, uniq_y[0], lx0, uniq_y[-1], "V", "left", 2, f"{len(uniq_y)-1}×{py:g}={sy:g}", force_out_dir=-1))
            left_tier = 3

        tr = max(holes_2d, key=lambda h: h[0] + h[1])
        r = 0.5 * tr[2]
        ang = math.radians(45.0)
        cnt = sum(1 for h in holes_2d if abs(h[2] - tr[2]) < 0.1)
        # Ensure leader elbow clears the right vertical edge of Front view cleanly
        rem_right_mm = max(vw - (tr[0] + r * math.cos(ang)), 0.0)
        f_ann.leaders.append(
            LeaderCallout(
                tr[0] + r * math.cos(ang),
                tr[1] + r * math.sin(ang),
                max(14.0, rem_right_mm * 0.22 + 8.0),
                -10.0,
                22.0,
                f"{cnt}×Ø{tr[2]:g} THRU",
            )
        )

    # 2b. Through-cutouts & Blind Pocket Arrays (e.g. SideWall_Right SMEMA 560x200 + 3x 26x101 blind pockets)
    thru_cutouts = [c for c in cutouts_2d if c["is_through"]]
    blind_cutouts = [c for c in cutouts_2d if not c["is_through"]]

    if thru_cutouts:
        c = thru_cutouts[0]
        u0, v0, u1, v1 = c["u0"], c["v0"], c["u1"], c["v1"]
        cw, ch = round(u1 - u0, 1), round(v1 - v0, 1)
        if u0 > 1.0:
            f_ann.linear_dims.append(LinearDim(0.0, 0.0, u0, v0, "H", "bottom", bottom_tier, f"{u0:g}"))
        f_ann.linear_dims.append(LinearDim(u0, v0, u1, v0, "H", "bottom", bottom_tier, f"{cw:g}"))
        bottom_tier += 1

        if v0 > 1.0:
            f_ann.linear_dims.append(LinearDim(vw, 0.0, u1, v0, "V", "right", 1, f"{v0:g}"))
        f_ann.linear_dims.append(LinearDim(u1, v0, u1, v1, "V", "right", 1, f"{ch:g}"))

    if blind_cutouts:
        blind_sorted = sorted(blind_cutouts, key=lambda c: c["u0"])
        first = blind_sorted[0]
        bw = round(first["u1"] - first["u0"], 1)
        bh = round(first["v1"] - first["v0"], 1)
        depth = first.get("depth_mm")
        n_b = len(blind_sorted)
        pitch_str = ""
        if n_b >= 2:
            pitch = round(blind_sorted[1]["u0"] - blind_sorted[0]["u0"], 1)
            pitch_str = f", 间距{pitch:g}"
        depth_str = f" 盲槽深{depth:g}" if depth else ""
        # Angled leader pointing to rightmost blind slot
        last_b = blind_sorted[-1]
        f_ann.leaders.append(
            LeaderCallout(
                last_b["u1"], 0.5 * (last_b["v0"] + last_b["v1"]),
                14.0, -7.0, 32.0,
                f"{n_b}×{bw:g}×{bh:g}{depth_str}",
                subtext=f"R{bw/2:g}{pitch_str}" if bw < bh else pitch_str.lstrip(", "),
            )
        )

    # 2c. Boundary corner steps (e.g. SideWall_Right 135x120 top-front step)
    if corner_steps:
        cs = corner_steps[0]
        f_ann.linear_dims.append(LinearDim(0.0, vh, cs["step_u"], vh, "H", "top", 1, f"{cs['step_u']:g}", force_out_dir=-1))
        f_ann.linear_dims.append(LinearDim(0.0, vh - cs["step_v"], 0.0, vh, "V", "left", left_tier, f"{cs['step_v']:g}", force_out_dir=-1))
        left_tier += 1

    # 2d. Overall Front Width & Height (always outermost tier, NEVER duplicated on Top/Side!)
    f_ann.linear_dims.append(LinearDim(0.0, 0.0, vw, 0.0, "H", "bottom", bottom_tier, f"{vw:g}"))
    f_ann.linear_dims.append(LinearDim(0.0, 0.0, 0.0, vh, "V", "left", left_tier, f"{vh:g}"))
    f_ann.datums.append(DatumFlag(vw * 0.86, 0.0, 5.5, 4.5, "A"))
    f_ann.datums.append(DatumFlag(0.0, vh * 0.86, -6.5, -3.5, "B"))

    # 2e. Structural Beam GD&T + Surface Finish (e.g. XYGantry_Bridge Ra1.6 + □ 0.05 A)
    if part_class == PartClass.STRUCTURAL_BEAM:
        f_ann.roughness.append(RoughnessSymbol(vw * 0.35, vh, "Ra1.6", side="top"))
        f_ann.gdt_frames.append(GDTFrame(vw * 0.65, vh, 8.0, -9.5, "□", "0.05", "A"))

    # 2f. Side view: ONLY thickness/depth + profile bevel (NO duplicate height!)
    s_ann.linear_dims.append(LinearDim(0.0, 0.0, vd, 0.0, "H", "bottom", 1, f"{vd:g}", force_out_dir=1))
    if profile_bevel:
        # e.g. UpperHoodPanel: front vertical height 675, bevel 135x115 (40.4°), wall thickness 40
        fh_b = profile_bevel.get("front_height_mm")
        bw_b = profile_bevel.get("bevel_x_mm")
        bh_b = profile_bevel.get("bevel_z_mm")
        wt_b = profile_bevel.get("wall_thickness_mm")
        ang_b = profile_bevel.get("angle_deg")
        if fh_b:
            s_ann.linear_dims.append(LinearDim(0.0, 0.0, 0.0, fh_b, "V", "left", 1, f"{fh_b:g}"))
        if bh_b and fh_b:
            s_ann.linear_dims.append(LinearDim(0.0, fh_b, bw_b or vd, vh, "V", "left", 1, f"{bh_b:g}", force_out_dir=-1))
        if bw_b:
            s_ann.linear_dims.append(LinearDim(0.0, vh, bw_b, vh, "H", "top", 1, f"{bw_b:g}"))
        if wt_b:
            s_ann.leaders.append(
                LeaderCallout(vd * 0.25, vh * 0.45, 10.0, -5.0, 20.0, f"壁厚 t={wt_b:g}", subtext=f"斜面 {ang_b:g}°" if ang_b else None)
            )

    # 2g. Top view: ONLY depth if no Side view, otherwise kept clean (no redundant width/depth duplication!)
    if not s_ann.linear_dims:
        t_ann.linear_dims.append(LinearDim(0.0, 0.0, 0.0, vd, "V", "left", 1, f"{vd:g}"))

    return f_ann, t_ann, s_ann


def _default_notes(part_class: PartClass, bbox_mm: tuple[float, float, float], volume_cm3: float, has_dxf: bool, qty: int = 1) -> list[str]:
    bx, by, bz = bbox_mm
    notes = [
        f"1. 未注轮廓与非标特征尺寸以随附 3D STEP 数模为准；未注尺寸公差按 GB/T 1804-m、未注形位公差按 GB/T 1184-K 执行（包络 {bx:g}×{by:g}×{bz:g} mm，单件体积 {volume_cm3:.1f} cm³，整机数量 {qty} 件）。"
    ]
    if part_class == PartClass.SHEET_METAL:
        notes.append("2. 冲裁与激光切割后全部孔口及切边去毛刺 R0.5；表面除油磷化后工业烤漆（暖白 #EAE7DF）。")
        if has_dxf:
            notes.append("3. 1:1 下料轮廓 DXF 已同步归档至 dxf/ 目录。")
    elif part_class == PartClass.REVOLVED_SHAFT:
        notes.append("2. 金属螺杆与螺母表面镀白锌防锈，底部防震垫采用邵氏 70A 丁腈橡胶硫化粘接。")
        notes.append("3. 回转各阶梯外圆相对主轴线同轴度 ≤ 0.05 mm，未注圆角 R1.0。")
    elif part_class == PartClass.STRUCTURAL_BEAM:
        notes.append("2. 导轨及直线电机安装基准面（基准 A 相对面）精铣 Ra1.6，全长平面度 ≤ 0.05 mm。")
        notes.append("3. 铝合金表面本色阳极氧化 10–15 µm，棱边倒钝 C0.5。")
    elif part_class == PartClass.ASSEMBLY:
        notes.append("2. 总装完成后校验 SMEMA 轨道标高（900 ± 20 mm）及四地脚水平度 ≤ 0.2 mm/m。")
        notes.append("3. 外购标准件（COTS）及重复件数量详见明细表，不单独重复出零件加工图。")
    else:
        notes.append("2. 锐边倒钝 C0.5，通孔口倒角 0.5×45°；安装基准面平面度 ≤ 0.05 mm。")
    return notes


def generate_part_drawing_package(
    fcstd_path: str | Path,
    out_dir: str | Path,
    part_names: list[str] | None = None,
    include_assembly: bool = False,
    subassembly_groups: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a full 3-tier GB/T drawing package (GA -> Sub-Assemblies -> Parts) on unified A3 mm canvas."""
    src = Path(fcstd_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"FCStd model not found: {src}")

    out = Path(out_dir).expanduser().resolve()
    sheets_dir, dxf_dir, previews_dir = out / "sheets", out / "dxf", out / "previews"
    for d in (out, sheets_dir, dxf_dir, previews_dir):
        d.mkdir(parents=True, exist_ok=True)

    backup_fcstd(src, tag="pre_part_drawings")
    prefix = clean_part_prefix(src.stem)

    # =========================================================================
    # STEP 1: Headless FreeCAD B-Rep Scan (with removeSplitter() refinement)
    # =========================================================================
    meta_json = ensure_path_within(out, out / "_parts_meta.json")
    scan_script = out / "_scan_parts.py"
    scan_script.write_text(
        f"""
import json, math, FreeCAD, Part
from pathlib import Path

{SCRIPT_PATH_GUARD.format(out_base=str(out))}

doc = FreeCAD.openDocument({str(src)!r})
wanted_parts = list({part_names!r}) if {part_names is not None!r} else None
wanted_sa = list({subassembly_groups!r}) if {subassembly_groups is not None!r} else []

def refine_shape(sh):
    try:
        r = sh.removeSplitter()
        return r if r.isValid() and len(r.Solids) >= 1 else sh
    except Exception:
        return sh

def scan_part(obj):
    sh = refine_shape(obj.Shape)
    bb = sh.BoundBox
    cyl_faces = 0
    holes = []
    seen_holes = set()
    revolved_steps = []

    for f in sh.Faces:
        surf = getattr(f, "Surface", None)
        cname = surf.__class__.__name__ if surf is not None else ""
        if cname in ("Cylinder", "Cone"):
            cyl_faces += 1
            # Track outer coaxial Z steps for revolved parts
            ax = surf.Axis
            if abs(ax.z) > 0.95:
                fbb = f.BoundBox
                if cname == "Cylinder":
                    d = round(2.0 * float(surf.Radius), 2)
                    revolved_steps.append({{"z0": round(fbb.ZMin - bb.ZMin, 2), "z1": round(fbb.ZMax - bb.ZMin, 2), "d0": d, "d1": d}})
                else:
                    # Cone: compute bottom/top circle radii from edges
                    rads = []
                    for e in f.Edges:
                        if getattr(e.Curve, "__class__", None).__name__ == "Circle":
                            rads.append((round(e.BoundBox.ZMin - bb.ZMin, 2), round(2.0 * float(e.Curve.Radius), 2)))
                    if len(rads) >= 2:
                        rads.sort()
                        revolved_steps.append({{"z0": rads[0][0], "z1": rads[-1][0], "d0": rads[0][1], "d1": rads[-1][1]}})

        if cname == "Cylinder":
            u0, u1, v0, v1 = f.ParameterRange
            if abs(u1 - u0) < 5.5:
                continue
            um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
            pt = f.valueAt(um, vm)
            axis = surf.Axis
            radial = (pt - surf.Center) - axis.multiply((pt - surf.Center).dot(axis))
            if f.normalAt(um, vm).dot(radial) < 0:
                ax_name = max([(abs(axis.x), "X"), (abs(axis.y), "Y"), (abs(axis.z), "Z")], key=lambda t: t[0])[1]
                diam = round(2.0 * float(surf.Radius), 4)
                key = (ax_name, round(diam, 2), round(float(surf.Center.x), 1), round(float(surf.Center.y), 1), round(float(surf.Center.z), 1))
                if key not in seen_holes:
                    seen_holes.add(key)
                    holes.append({{"diameter_mm": diam, "axis": ax_name, "cx": round(float(surf.Center.x), 3), "cy": round(float(surf.Center.y), 3), "cz": round(float(surf.Center.z), 3)}})

    # Extract inner-wire cutouts & detect through vs blind pocket depth!
    planar_by_axis = {{"X": [], "Y": [], "Z": []}}
    for f in sh.Faces:
        surf = getattr(f, "Surface", None)
        if surf is not None and surf.__class__.__name__ == "Plane":
            n = surf.Axis
            ax_name = max([(abs(n.x), "X"), (abs(n.y), "Y"), (abs(n.z), "Z")], key=lambda t: t[0])[1]
            coord = getattr(f.BoundBox, f"{{ax_name}}Min")
            planar_by_axis[ax_name].append((coord, f))

    cutouts = []
    seen_cut = set()
    for ax_name, flist in planar_by_axis.items():
        if not flist:
            continue
        c_min = min(c for c, _ in flist)
        c_max = max(c for c, _ in flist)
        # Collect all inner wires per face coord
        wire_map = {{}}
        for coord, f in flist:
            if len(f.Wires) <= 1:
                continue
            for w in f.Wires[1:]:
                if len(w.Edges) == 1 and getattr(w.Edges[0].Curve, "__class__", None).__name__ == "Circle":
                    continue
                wbb = w.BoundBox
                if ax_name == "X":
                    sig = (round(wbb.YMin - bb.YMin, 1), round(wbb.ZMin - bb.ZMin, 1), round(wbb.YMax - bb.YMin, 1), round(wbb.ZMax - bb.ZMin, 1))
                elif ax_name == "Y":
                    sig = (round(wbb.XMin - bb.XMin, 1), round(wbb.ZMin - bb.ZMin, 1), round(wbb.XMax - bb.XMin, 1), round(wbb.ZMax - bb.ZMin, 1))
                else:
                    sig = (round(wbb.XMin - bb.XMin, 1), round(wbb.YMin - bb.YMin, 1), round(wbb.XMax - bb.XMin, 1), round(wbb.YMax - bb.YMin, 1))
                wire_map.setdefault(sig, set()).add(round(coord, 2))

        for sig, coords in wire_map.items():
            key = (ax_name, sig)
            if key in seen_cut:
                continue
            seen_cut.add(key)
            is_thru = (any(abs(c - c_min) < 0.5 for c in coords) and any(abs(c - c_max) < 0.5 for c in coords))
            depth_mm = None
            if not is_thru:
                # Find internal parallel bottom plane inside sig bounds
                face_c = next(iter(coords))
                for p_coord, pf in flist:
                    if abs(p_coord - face_c) < 0.5:
                        continue
                    pbb = pf.BoundBox
                    if ax_name == "X":
                        pu0, pv0, pu1, pv1 = pbb.YMin - bb.YMin, pbb.ZMin - bb.ZMin, pbb.YMax - bb.YMin, pbb.ZMax - bb.ZMin
                    elif ax_name == "Y":
                        pu0, pv0, pu1, pv1 = pbb.XMin - bb.XMin, pbb.ZMin - bb.ZMin, pbb.XMax - bb.XMin, pbb.ZMax - bb.ZMin
                    else:
                        pu0, pv0, pu1, pv1 = pbb.XMin - bb.XMin, pbb.YMin - bb.YMin, pbb.XMax - bb.XMin, pbb.YMax - bb.YMin
                    if pu0 >= sig[0] - 1.0 and pu1 <= sig[2] + 1.0 and pv0 >= sig[1] - 1.0 and pv1 <= sig[3] + 1.0:
                        depth_mm = round(abs(face_c - p_coord), 1)
                        break
            cutouts.append({{
                "axis": ax_name,
                "u0": sig[0], "v0": sig[1], "u1": sig[2], "v1": sig[3],
                "is_through": is_thru, "depth_mm": depth_mm,
            }})

    # Detect top-front corner steps (e.g. SideWall_Right 135x120) & profile bevels (UpperHoodPanel)
    corner_steps = []
    profile_bevel = None
    for ax_name, flist in planar_by_axis.items():
        if not flist:
            continue
        largest = max(flist, key=lambda t: t[1].Area)[1]
        if ax_name == "X":
            pts = [(round(v.Point.y - bb.YMin, 1), round(v.Point.z - bb.ZMin, 1)) for v in largest.Wires[0].Vertexes]
            umax, vmax = round(bb.YLength, 1), round(bb.ZLength, 1)
            # Check if top-left corner (0, vmax) is stepped
            if (0.0, vmax) not in pts:
                top_us = [p[0] for p in pts if abs(p[1] - vmax) < 1.0 and p[0] > 1.0]
                left_vs = [p[1] for p in pts if abs(p[0]) < 1.0 and p[1] < vmax - 1.0 and p[1] > 1.0]
                if top_us and left_vs:
                    su = min(top_us)
                    sv = round(vmax - max(left_vs), 1)
                    if 10.0 < su < umax * 0.4 and 10.0 < sv < vmax * 0.4:
                        corner_steps.append({{"axis": ax_name, "step_u": su, "step_v": sv}})
            # Check for bent profile (like UpperHoodPanel extruded along X)
            if abs(bb.XLength) > 300 and abs(bb.YLength) < 300 and len(pts) >= 5:
                left_vs = [p[1] for p in pts if abs(p[0]) < 1.0 and p[1] > 1.0]
                top_us = [p[0] for p in pts if abs(p[1] - vmax) < 1.0]
                if left_vs and top_us:
                    fh = max(left_vs)
                    bx_b = min(top_us)
                    bz_b = round(vmax - fh, 1)
                    if bx_b > 10 and bz_b > 10:
                        # Estimate wall thickness from bottom horizontal edge
                        bot_us = sorted(p[0] for p in pts if abs(p[1]) < 1.0)
                        wt = round(bot_us[-1] - bot_us[0], 1) if len(bot_us) >= 2 else None
                        profile_bevel = {{
                            "front_height_mm": fh,
                            "bevel_x_mm": bx_b,
                            "bevel_z_mm": bz_b,
                            "angle_deg": round(math.degrees(math.atan2(bz_b, bx_b)), 1),
                            "wall_thickness_mm": wt,
                        }}

    # Deduplicate revolved steps
    uniq_steps = []
    seen_st = set()
    for st in sorted(revolved_steps, key=lambda s: (s["z0"], -s["d0"])):
        k = (st["z0"], st["z1"], st["d0"], st["d1"])
        if k not in seen_st and st["z1"] > st["z0"] + 0.5:
            seen_st.add(k)
            uniq_steps.append(st)

    return {{
        "name": obj.Name,
        "bbox_mm": [round(float(bb.XLength), 3), round(float(bb.YLength), 3), round(float(bb.ZLength), 3)],
        "bbox_min": [round(float(bb.XMin), 3), round(float(bb.YMin), 3), round(float(bb.ZMin), 3)],
        "bbox_max": [round(float(bb.XMax), 3), round(float(bb.YMax), 3), round(float(bb.ZMax), 3)],
        "volume_cm3": round(float(sh.Volume) / 1000.0, 3),
        "cylinder_face_ratio": round(cyl_faces / max(len(sh.Faces), 1), 3),
        "holes": holes,
        "cutouts": cutouts,
        "corner_steps": corner_steps,
        "revolved_steps": uniq_steps,
        "profile_bevel": profile_bevel,
    }}

# Gather groups for Level 1 GA and Level 2 SA
groups_info = []
for obj in doc.Objects:
    if obj.TypeId == "App::DocumentObjectGroup":
        children = [c for c in obj.Group if hasattr(c, "Shape") and not c.Shape.isNull() and c.Shape.Solids]
        if not children:
            continue
        comp = Part.makeCompound([c.Shape for c in children])
        gbb = comp.BoundBox
        groups_info.append({{
            "name": obj.Name,
            "member_names": [c.Name for c in children],
            "bbox_mm": [round(gbb.XLength, 2), round(gbb.YLength, 2), round(gbb.ZLength, 2)],
            "volume_cm3": round(sum(float(c.Shape.Volume) for c in children) / 1000.0, 1),
        }})

# Gather full assembly envelope
all_solids = [
    o for o in doc.Objects
    if hasattr(o, "Shape") and not o.Shape.isNull() and o.Shape.Solids
    and not o.TypeId.startswith("TechDraw::")
    and o.TypeId != "App::DocumentObjectGroup"
]
ga_info = None
if all_solids:
    comp_all = Part.makeCompound([o.Shape for o in all_solids])
    abb = comp_all.BoundBox
    ga_info = {{
        "name": doc.Name,
        "member_names": [o.Name for o in all_solids],
        "bbox_mm": [round(abb.XLength, 2), round(abb.YLength, 2), round(abb.ZLength, 2)],
        "volume_cm3": round(sum(float(o.Shape.Volume) for o in all_solids) / 1000.0, 1),
    }}

# Gather requested parts:
# - If wanted_parts is given explicitly, scan those exact names (qty=1 each)
# - If omitted (full package mode), auto-filter COTS & deduplicate indexed instances (e.g. LevelingFoot_1..4 -> qty=4)
parts_scanned = []
if wanted_parts is not None:
    for pname in wanted_parts:
        o = doc.getObject(pname)
        if o is not None and hasattr(o, "Shape") and o.Shape.Solids:
            rec = scan_part(o)
            rec["qty"] = 1
            parts_scanned.append(rec)
else:
    import re as _re
    grouped_candidates = []
    seen_canon = {{}}
    # Scan grouped solids in assembly order (LevelingFeet -> Chassis -> ... -> Internal_SPI)
    ordered_solids = []
    seen_obj_names = set()
    for grp in [g for g in doc.Objects if g.TypeId == "App::DocumentObjectGroup"]:
        for c in grp.Group:
            if hasattr(c, "Shape") and not c.Shape.isNull() and c.Shape.Solids and c.Name not in seen_obj_names:
                ordered_solids.append(c)
                seen_obj_names.add(c.Name)
    for o in all_solids:
        if o.Name not in seen_obj_names:
            ordered_solids.append(o)
            seen_obj_names.add(o.Name)

    cots_kw = ("ipc_", "servodrive", "pneumatic", "btn_", "mainpowerswitch", "emergencystop", "monitor", "keyboard", "mouse", "towerlamp", "smt_pcb")
    for o in ordered_solids:
        if any(k in o.Name.lower() for k in cots_kw):
            continue
        canon = _re.sub(r"_\\d+$", "", o.Name)
        if canon in seen_canon:
            seen_canon[canon]["qty"] += 1
        else:
            rec = scan_part(o)
            rec["qty"] = 1
            seen_canon[canon] = rec
            grouped_candidates.append(rec)
    parts_scanned = grouped_candidates

Path(_safe_out({str(meta_json)!r})).write_text(json.dumps({{"ga": ga_info, "groups": groups_info, "parts": parts_scanned}}, ensure_ascii=False, indent=2), encoding="utf-8")
""",
        encoding="utf-8",
    )
    subprocess.run([FREECADCMD, str(scan_script)], check=True)
    scan_script.unlink(missing_ok=True)
    meta = json.loads(meta_json.read_text(encoding="utf-8"))
    meta_json.unlink(missing_ok=True)

    # =========================================================================
    # STEP 2: Plan 3-Tier Sheets (GA -> SA -> Parts) with unified A3 scales
    # =========================================================================
    sheet_jobs: list[dict[str, Any]] = []
    CN_TITLES = {
        "TRI_TR7007D_3D_SPI": "TRI TR7007D 3D SPI 整机总装配图",
        "Chassis": "主机箱壳体小总成图",
        "Workstation": "右侧外挂人机工作站小总成图",
        "Internal_SPI": "内部 3D SPI 光机与传送小总成图",
        "LevelingFoot_1": "防震调节地脚零件图",
        "SideWall_Right": "右侧板钣金零件图",
        "UpperHoodPanel": "前部上翻检修盖零件图",
        "LowerDoor_Left": "左前下柜门钣金零件图",
        "XYGantry_Bridge": "XY 精密龙门横梁零件图",
        "PlateWithHoles": "四孔安装板加工零件图",
    }

    # Level 1: General Assembly (Page 1)
    if include_assembly and meta.get("ga"):
        ga = meta["ga"]
        bbox = tuple(ga["bbox_mm"])
        _, f_dir, f_x, t_dir, t_x, s_dir, s_x, (vw, vd, vh) = select_primary_orientation(bbox, [], PartClass.ASSEMBLY)
        layout = compute_first_angle_layout(vw, vd, vh, f_dir, f_x, t_dir, t_x, s_dir, s_x, include_side=True, reserve_bom_height=52.0)
        # Prefer exterior + workstation groups for clean GA line rendering
        ext_members = []
        for g in meta["groups"]:
            if g["name"] != "Internal_SPI":
                ext_members.extend(g["member_names"])
        if not ext_members:
            ext_members = ga["member_names"]

        f_ann = ViewAnnotationSet(
            linear_dims=[
                LinearDim(0, 0, vw, 0, "H", "bottom", 1, f"{vw:g}"),
                LinearDim(0, 0, 0, vh, "V", "left", 1, f"{vh:g}"),
            ],
            datums=[DatumFlag(vw * 0.85, 0, 5.5, 4.5, "A")],
        )
        s_ann = ViewAnnotationSet(linear_dims=[LinearDim(0, 0, vd, 0, "H", "bottom", 1, f"{vd:g}")])
        t_ann = ViewAnnotationSet()

        bom_rows = [
            [str(i), f"{prefix}-SA-{i:02d}", g["name"], str(len(g["member_names"])), f"{g['bbox_mm'][0]:g}×{g['bbox_mm'][1]:g}×{g['bbox_mm'][2]:g}"]
            for i, g in enumerate(meta["groups"], start=1)
        ]
        mat, mass = infer_material_and_mass(ga["name"], PartClass.ASSEMBLY, ga["volume_cm3"], bbox)
        sheet_jobs.append({
            "level": "GA",
            "part_no": f"{prefix}-GA-01",
            "object_name": ga["name"],
            "title_cn": CN_TITLES.get(ga["name"], f"{ga['name']} 整机总装配图"),
            "subtitle": f"General Assembly · {len(ga['member_names'])} Components",
            "part_class": PartClass.ASSEMBLY,
            "member_names": ext_members,
            "bbox_mm": bbox,
            "volume_cm3": ga["volume_cm3"],
            "material": mat,
            "mass_kg": mass,
            "layout": layout,
            "annotations": (f_ann, t_ann, s_ann),
            "needs_dxf": False,
            "show_hidden": False,
            "hole_arrays": [],
            "notes": _default_notes(PartClass.ASSEMBLY, bbox, ga["volume_cm3"], False),
            "table_title": "一级子装配明细表 / Sub-Assembly BOM",
            "table_headers": ["序号", "子总成图号", "部件名称", "件数", "包络尺寸 (mm)"],
            "table_rows": bom_rows[:8],
        })

    # Level 2: Sub-Assemblies (if subassembly_groups is None and include_assembly is True, auto-include all groups!)
    sa_list = subassembly_groups
    if sa_list is None and include_assembly:
        sa_list = [g["name"] for g in meta["groups"]]
    if sa_list:
        gmap = {g["name"]: g for g in meta["groups"]}
        for idx, gname in enumerate(sa_list, start=1):
            g = gmap.get(gname)
            if not g:
                continue
            bbox = tuple(g["bbox_mm"])
            _, f_dir, f_x, t_dir, t_x, s_dir, s_x, (vw, vd, vh) = select_primary_orientation(bbox, [], PartClass.ASSEMBLY)
            layout = compute_first_angle_layout(vw, vd, vh, f_dir, f_x, t_dir, t_x, s_dir, s_x, include_side=True, reserve_bom_height=46.0)
            f_ann = ViewAnnotationSet(
                linear_dims=[
                    LinearDim(0, 0, vw, 0, "H", "bottom", 1, f"{vw:g}"),
                    LinearDim(0, 0, 0, vh, "V", "left", 1, f"{vh:g}"),
                ],
                datums=[DatumFlag(vw * 0.94, 0, 7.0, 3.0, "A")],
            )
            s_ann = ViewAnnotationSet(linear_dims=[LinearDim(0, 0, vd, 0, "H", "bottom", 1, f"{vd:g}")])
            mat, mass = infer_material_and_mass(gname, PartClass.ASSEMBLY, g["volume_cm3"], bbox)
            rows = [
                [str(j), m, "1", "外购标准件 (COTS)" if is_cots_part(m) else "自制加工件"]
                for j, m in enumerate(g["member_names"], start=1)
            ]
            sheet_jobs.append({
                "level": "SA",
                "part_no": f"{prefix}-SA-{idx:02d}",
                "object_name": gname,
                "title_cn": CN_TITLES.get(gname, f"{gname} 部件小总成图"),
                "subtitle": f"Sub-Assembly · {len(g['member_names'])} Parts",
                "part_class": PartClass.ASSEMBLY,
                "member_names": g["member_names"],
                "bbox_mm": bbox,
                "volume_cm3": g["volume_cm3"],
                "material": mat,
                "mass_kg": mass,
                "layout": layout,
                "annotations": (f_ann, ViewAnnotationSet(), s_ann),
                "needs_dxf": False,
                "show_hidden": False,
                "hole_arrays": [],
                "notes": [
                    f"1. 本小总成共含 {len(g['member_names'])} 个组件，总包络 {bbox[0]:g} × {bbox[1]:g} × {bbox[2]:g} mm。",
                    "2. 装配基准按基准 A 校平，紧固件按扭矩标准锁紧并做防松标记。",
                ],
                "table_title": f"{gname} 组成零件明细 / Parts List",
                "table_headers": ["序号", "零件名称", "数量", "工艺属性"],
                "table_rows": rows,
            })

    # Level 3: Individual Part Manufacturing Drawings
    for idx, rec in enumerate(meta["parts"], start=1):
        holes = [HoleFeature(**h) for h in rec["holes"]]
        bbox = tuple(rec["bbox_mm"])
        pclass = classify_part(rec["name"], bbox, rec["cylinder_face_ratio"], len(holes))
        primary_axis, f_dir, f_x, t_dir, t_x, s_dir, s_x, (vw, vd, vh) = select_primary_orientation(bbox, holes, pclass)
        include_side = (pclass != PartClass.REVOLVED_SHAFT)
        hole_arrays = cluster_holes(holes, tuple(rec["bbox_min"]), tuple(rec["bbox_max"]))
        cutouts_primary = [c for c in rec.get("cutouts", []) if c["axis"] == primary_axis]
        corner_steps = [c for c in rec.get("corner_steps", []) if c["axis"] == primary_axis]
        has_table = bool(hole_arrays or cutouts_primary or rec.get("revolved_steps"))

        need_wide_left = bool(hole_arrays or pclass == PartClass.REVOLVED_SHAFT)
        layout = compute_first_angle_layout(
            vw, vd, vh, f_dir, f_x, t_dir, t_x, s_dir, s_x,
            dim_margin=26.0 if need_wide_left else 18.0,
            include_side=include_side,
            reserve_bom_height=42.0 if has_table else 16.0,
        )

        # Map 3D holes to 2D Front view coordinates
        holes_2d = []
        bmin = rec["bbox_min"]
        for h in holes:
            if h.axis != primary_axis:
                continue
            if primary_axis == "Z":
                holes_2d.append((round(h.cx - bmin[0], 3), round(h.cy - bmin[1], 3), h.diameter_mm))
            elif primary_axis == "Y":
                holes_2d.append((round(h.cx - bmin[0], 3), round(h.cz - bmin[2], 3), h.diameter_mm))
            else:
                holes_2d.append((round(h.cy - bmin[1], 3), round(h.cz - bmin[2], 3), h.diameter_mm))

        f_ann, t_ann, s_ann = _build_annotations_for_part(
            pclass, primary_axis, vw, vd, vh,
            holes_2d, cutouts_primary,
            rec.get("revolved_steps", []),
            corner_steps,
            rec.get("profile_bevel"),
        )

        needs_dxf = pclass in (PartClass.SHEET_METAL, PartClass.PLATE_PRISMATIC)
        mat, mass = infer_material_and_mass(rec["name"], pclass, rec["volume_cm3"], bbox)

        # Build concise Feature Callouts table
        feat_rows: list[list[str]] = []
        for hi, ha in enumerate(hole_arrays, start=1):
            feat_rows.append([f"H{hi}", ha.callout, f"贯穿 {ha.axis}"])
        thru_c = [c for c in cutouts_primary if c["is_through"]]
        blind_c = sorted([c for c in cutouts_primary if not c["is_through"]], key=lambda c: c["u0"])
        for ci, c in enumerate(thru_c, start=1):
            feat_rows.append([f"C{ci}", f"通槽 {c['u1']-c['u0']:g}×{c['v1']-c['v0']:g}，左下({c['u0']:g}, {c['v0']:g})", f"贯穿 {primary_axis}"])
        if blind_c:
            b0 = blind_c[0]
            pitch = round(blind_c[1]["u0"] - b0["u0"], 1) if len(blind_c) >= 2 else 0
            p_txt = f"，间距 {pitch:g}" if pitch else ""
            d_txt = f"深 {b0['depth_mm']:g}" if b0.get("depth_mm") else "盲槽"
            feat_rows.append(["S1", f"{len(blind_c)}×腰圆槽 {b0['u1']-b0['u0']:g}×{b0['v1']-b0['v0']:g} (R{(b0['u1']-b0['u0'])/2:g}{p_txt})，首槽({b0['u0']:g}, {b0['v0']:g})", d_txt])
        if pclass == PartClass.REVOLVED_SHAFT and rec.get("revolved_steps"):
            for si, st in enumerate(rec["revolved_steps"][:5], start=1):
                d_txt = f"Ø{st['d0']:g}" if abs(st["d0"] - st["d1"]) < 0.1 else f"锥 Ø{st['d0']:g}→Ø{st['d1']:g}"
                feat_rows.append([f"R{si}", f"{d_txt}，轴向 Z={st['z0']:g}..{st['z1']:g} (长 {st['z1']-st['z0']:g})", "同轴 Z"])

        qty = int(rec.get("qty", 1))
        sheet_jobs.append({
            "level": "PART",
            "part_no": f"{prefix}-P{idx:02d}",
            "object_name": rec["name"],
            "title_cn": CN_TITLES.get(rec["name"], f"{rec['name']} 零件加工图"),
            "subtitle": f"{rec['name']} · {pclass.value}",
            "part_class": pclass,
            "member_names": [rec["name"]],
            "bbox_mm": bbox,
            "volume_cm3": rec["volume_cm3"],
            "material": mat,
            "mass_kg": mass,
            "qty": qty,
            "layout": layout,
            "annotations": (f_ann, t_ann, s_ann),
            "needs_dxf": needs_dxf,
            "show_hidden": True,
            "hole_arrays": [asdict(ha) for ha in hole_arrays],
            "notes": _default_notes(pclass, bbox, rec["volume_cm3"], needs_dxf, qty=qty),
            "table_title": "加工特征与孔槽明细表 / Feature Callouts" if feat_rows else None,
            "table_headers": ["代号", "标准加工尺寸 (GB/T)", "类型/深度"] if feat_rows else None,
            "table_rows": feat_rows if feat_rows else None,
        })

    # =========================================================================
    # STEP 3: Headless FreeCAD Projection (exact visible & hidden edges + DXF + TechDraw FCStd)
    # =========================================================================
    proj_payload = []
    for job in sheet_jobs:
        lay: DrawingLayout = job["layout"]
        views_spec = {"front": asdict(lay.front), "top": asdict(lay.top), "iso": asdict(lay.iso)}
        if lay.side is not None:
            views_spec["side"] = asdict(lay.side)
        proj_payload.append({
            "part_no": safe_filename_component(job["part_no"]),
            "object_name": safe_filename_component(job["object_name"]),
            "title_cn": job["title_cn"],
            "scale_label": lay.scale_label,
            "member_names": job["member_names"],
            "needs_dxf": job["needs_dxf"],
            "show_hidden": job["show_hidden"],
            "views": views_spec,
        })

    proj_json = ensure_path_within(out, out / "_proj_edges.json")
    with_drawings_fcstd = out / f"{src.stem}_PartDrawings.FCStd"
    proj_script = out / "_project_3tier.py"
    proj_script.write_text(
        f"""
import json, os, FreeCAD, Part, TechDraw
from pathlib import Path

{SCRIPT_PATH_GUARD.format(out_base=str(out))}

doc = FreeCAD.openDocument({str(src)!r})
jobs = json.loads({json.dumps(proj_payload, ensure_ascii=False)!r})
tpl_path = {DEFAULT_A3_TEMPLATE!r}
dxf_dir = {str(dxf_dir)!r}

# Cache refined single-part features so coplanar CSG seams never show up in HLR projections!
refined_cache = {{}}
def get_refined_obj(name):
    if name in refined_cache:
        return refined_cache[name]
    o = doc.getObject(name)
    if o is None or not hasattr(o, "Shape") or o.Shape.isNull():
        return None
    try:
        rsh = o.Shape.removeSplitter()
        if rsh.isValid() and rsh.Solids:
            ro = doc.addObject("Part::Feature", f"_Ref_{{name}}")
            ro.Shape = rsh
            refined_cache[name] = ro
            return ro
    except Exception:
        pass
    refined_cache[name] = o
    return o

def edges_to_paths(edges):
    paths = []
    xs, ys = [], []
    for e in edges:
        try:
            cname = e.Curve.__class__.__name__
            if cname == "Line":
                pts = [e.Vertexes[0].Point, e.Vertexes[-1].Point]
            else:
                pts = e.discretize(Deflection=0.12)
            if len(pts) < 2:
                continue
            segs = [f"M {{pts[0].x:.2f}} {{pts[0].y:.2f}}"]
            xs.append(pts[0].x); ys.append(pts[0].y)
            for pt in pts[1:]:
                segs.append(f"L {{pt.x:.2f}} {{pt.y:.2f}}")
                xs.append(pt.x); ys.append(pt.y)
            paths.append(" ".join(segs))
        except Exception:
            continue
    return paths, xs, ys

results = {{}}
for j in jobs:
    sources = [get_refined_obj(m) for m in j["member_names"]]
    sources = [s for s in sources if s is not None]
    if not sources:
        continue

    safe_id = j["part_no"].replace("-", "_")
    page = doc.addObject("TechDraw::DrawPage", f"Page_{{safe_id}}")
    tpl = doc.addObject("TechDraw::DrawSVGTemplate", f"Tpl_{{safe_id}}")
    tpl.Template = tpl_path
    texts = tpl.EditableTexts
    texts["title"] = j["title_cn"]
    texts["drawing_number"] = j["part_no"]
    texts["scale"] = j["scale_label"]
    texts["creator"] = "AIIgniteFreeCAD"
    texts["general_tolerances"] = "GB/T 1804-m"
    tpl.EditableTexts = texts
    page.Template = tpl

    views_out = {{}}
    front_view_obj = None
    for vkey, vspec in j["views"].items():
        v = doc.addObject("TechDraw::DrawViewPart", f"{{safe_id}}_{{vkey}}")
        page.addView(v)
        v.Source = sources
        v.Direction = FreeCAD.Vector(*vspec["direction"])
        v.XDirection = FreeCAD.Vector(*vspec["x_direction"])
        v.Scale = vspec["scale"]
        v.X = vspec["center_x"]
        v.Y = vspec["center_y"]
        v.HardHidden = (j["show_hidden"] and vkey in ("front", "side", "top"))
        v.SmoothVisible = False
        v.SeamVisible = False
        if vkey == "front":
            front_view_obj = v
        views_out[vkey] = v

    doc.recompute()

    geom_data = {{}}
    for vkey, vobj in views_out.items():
        v_paths, vxs, vys = edges_to_paths(vobj.getVisibleEdges())
        h_paths, hxs, hys = ([], [], [])
        if j["show_hidden"] and vkey in ("front", "side", "top"):
            h_paths, hxs, hys = edges_to_paths(vobj.getHiddenEdges())
        all_x = vxs + hxs or [-10.0, 10.0]
        all_y = vys + hys or [-10.0, 10.0]
        geom_data[vkey] = {{
            "visible_paths": v_paths,
            "hidden_paths": h_paths,
            "min_x": round(min(all_x), 3),
            "max_x": round(max(all_x), 3),
            "min_y": round(min(all_y), 3),
            "max_y": round(max(all_y), 3),
        }}

    dxf_path = None
    if j["needs_dxf"] and front_view_obj is not None:
        orig_s = front_view_obj.Scale
        front_view_obj.Scale = 1.0
        doc.recompute()
        dxf_path = _safe_out(os.path.join(dxf_dir, _safe_component(j['part_no']) + "_" + _safe_component(j['object_name']) + "_1to1.dxf"))
        Path(dxf_path).write_text(TechDraw.viewPartAsDxf(front_view_obj), encoding="utf-8")
        front_view_obj.Scale = orig_s
        doc.recompute()

    results[j["part_no"]] = {{"views": geom_data, "dxf": dxf_path}}

doc.saveAs({str(with_drawings_fcstd)!r})
Path(_safe_out({str(proj_json)!r})).write_text(json.dumps(results), encoding="utf-8")
""",
        encoding="utf-8",
    )
    subprocess.run([FREECADCMD, str(proj_script)], check=True)
    proj_script.unlink(missing_ok=True)
    proj_results = json.loads(proj_json.read_text(encoding="utf-8"))
    proj_json.unlink(missing_ok=True)

    # =========================================================================
    # STEP 4: Compose Unified 420x297mm A3 Vector Sheets -> PDF -> Previews
    # =========================================================================
    total_sheets = len(sheet_jobs)
    pdf_files: list[Path] = []
    bom_entries: list[dict[str, Any]] = []

    for s_idx, job in enumerate(sheet_jobs, start=1):
        res = proj_results.get(safe_filename_component(job["part_no"]))
        if not res:
            continue
        lay: DrawingLayout = job["layout"]
        f_ann, t_ann, s_ann = job["annotations"]
        vdata = res["views"]

        views_svg_parts: list[str] = []
        view_configs = [
            ("front", "Front", "主视图 (Front)", lay.front, f_ann),
            ("top", "Top", "俯视图 (Top)", lay.top, t_ann),
        ]
        if lay.side is not None and "side" in vdata:
            view_configs.append(("side", "Side", "侧视图 (Side)", lay.side, s_ann))
        if "iso" in vdata:
            view_configs.append(("iso", "Iso", "等轴测参考图 (Iso)", lay.iso, None))

        for vkey, vname, vlabel, vp, ann in view_configs:
            gd = vdata[vkey]
            # For Iso, derive real_w/real_h directly from its projected aspect ratio so Iso is never squashed
            if vkey == "iso":
                iw = max(gd["max_x"] - gd["min_x"], 1.0)
                ih = max(gd["max_y"] - gd["min_y"], 1.0)
                iso_scale_fit = min(vp.width_mm / iw, vp.height_mm / ih)
                pgeom = ProjectedViewGeometry(
                    gd["visible_paths"], [], gd["min_x"], gd["min_y"], gd["max_x"], gd["max_y"],
                    scale=iso_scale_fit, real_w_mm=iw, real_h_mm=ih,
                )
            else:
                pgeom = ProjectedViewGeometry(
                    gd["visible_paths"], gd["hidden_paths"],
                    gd["min_x"], gd["min_y"], gd["max_x"], gd["max_y"],
                    scale=vp.scale, real_w_mm=vp.real_w_mm, real_h_mm=vp.real_h_mm,
                )
            views_svg_parts.append(
                render_view_on_a3_mm(vname, vlabel, pgeom, vp.center_x, vp.center_y, ann)
            )

        tb = SheetTitleBlock(
            title_cn=job["title_cn"],
            subtitle=job["subtitle"],
            part_no=job["part_no"],
            scale_label=lay.scale_label,
            sheet_index=s_idx,
            total_sheets=total_sheets,
            material=job["material"],
            mass_kg=job["mass_kg"],
            drawing_level=job["level"],
            qty=int(job.get("qty", 1)),
        )
        html = render_a3_sheet_html(
            "".join(views_svg_parts),
            tb,
            job["notes"],
            table_title=job["table_title"],
            table_headers=job["table_headers"],
            table_rows=job["table_rows"],
        )

        # Save HTML alongside sheets for P2 automated SVG scale/alignment verification!
        html_path = sheets_dir / f"{s_idx:02d}_{safe_filename_component(job['part_no'])}_{safe_filename_component(job['object_name'])}.html"
        pdf_path = sheets_dir / f"{s_idx:02d}_{safe_filename_component(job['part_no'])}_{safe_filename_component(job['object_name'])}.pdf"
        html_path.write_text(html, encoding="utf-8")
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", f"file://{html_path}"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pdf_files.append(pdf_path)
        subprocess.run(
            ["pdftoppm", "-png", "-r", "150", "-singlefile", str(pdf_path), str(previews_dir / pdf_path.stem)],
            check=True,
        )

        bom_entries.append({
            "sheet_index": s_idx,
            "level": job["level"],
            "part_no": job["part_no"],
            "object_name": job["object_name"],
            "title_cn": job["title_cn"],
            "part_class": job["part_class"].value,
            "bbox_mm": list(job["bbox_mm"]),
            "volume_cm3": job["volume_cm3"],
            "material": job["material"],
            "mass_kg": job["mass_kg"],
            "scale": lay.scale_label,
            "hole_arrays": job["hole_arrays"],
            "pdf": str(pdf_path),
            "html": str(html_path),
            "dxf": res["dxf"],
        })

    merged_pdf = out / f"{src.stem}_Full_Part_Drawings.pdf"
    if len(pdf_files) == 1:
        merged_pdf.write_bytes(pdf_files[0].read_bytes())
    elif len(pdf_files) > 1:
        subprocess.run(["pdfunite", *map(str, pdf_files), str(merged_pdf)], check=True)

    summary = {
        "source_fcstd": str(src),
        "fcstd_with_drawings": str(with_drawings_fcstd),
        "merged_pdf": str(merged_pdf),
        "sheet_count": len(pdf_files),
        "parts": bom_entries,
    }
    (out / "BOM_and_Drawing_Index.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary
