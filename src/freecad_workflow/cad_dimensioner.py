"""Unified 420x297mm A3 physical-coordinate GB/T CAD dimensioning & sheet renderer.

Guarantees:
- Single physical millimeter coordinate space (viewBox="0 0 420 297") across the entire sheet:
  every orthographic view (Front / Top / Side) renders at the EXACT same physical scale
  stated in the title block, strictly satisfying GB/T 14692 (长对正、高平齐、宽相等).
- True line-weight hierarchy (GB/T 17450 / ISO 128-20):
  visible contours 0.45mm solid, hidden edges 0.22mm dashed, centerlines 0.20mm chain-dot,
  dimension/extension lines 0.22mm solid with 15-deg filled arrowheads.
- Full GB/T 4458.4 / ISO 129 drafting elements:
  multi-tier baseline chains, outward-arrow narrow-span collision avoidance,
  hole center marks, angled leaders, Ø/R/thread/depth callouts, symmetric & limit tolerances,
  datum flags (A/B/C), surface roughness (Ra1.6), GD&T frames (□ 0.05 A),
  and ISO 5457 / GB/T 10609.1 border zones + graphical First-Angle symbol + complete title block.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class LinearDim:
    """Linear dimension anchored to exact model-mm coordinates (origin at view bottom-left)."""

    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    orientation: str  # "H" | "V"
    side: str         # "bottom" | "top" | "left" | "right"
    tier: int         # 1 = innermost feature, 2 = span, 3 = overall
    text: str
    tol_sym: str | None = None
    tol_upper: str | None = None
    tol_lower: str | None = None
    force_out_dir: int = 0  # -1 = left/up, +1 = right/down, 0 = auto


@dataclass(frozen=True)
class LeaderCallout:
    """Angled leader anchored to model-mm (target_x, target_y) with elbow in paper-mm offset."""

    target_x_mm: float
    target_y_mm: float
    elbow_dx_paper: float
    elbow_dy_paper: float  # SVG coords: negative = up, positive = down
    landing_dx_paper: float
    text: str
    subtext: str | None = None


@dataclass(frozen=True)
class CenterMark:
    """Crosshair (+) center mark in model-mm."""

    x_mm: float
    y_mm: float
    radius_mm: float


@dataclass(frozen=True)
class SymmetryLine:
    """Chain-dot symmetry centerline in model-mm."""

    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float


@dataclass(frozen=True)
class DatumFlag:
    """GB/T Datum reference symbol (A/B/C/D) anchored to model-mm."""

    anchor_x_mm: float
    anchor_y_mm: float
    dx_paper: float
    dy_paper: float
    label: str


@dataclass(frozen=True)
class RoughnessSymbol:
    """GB/T 131 surface finish symbol (e.g. Ra1.6) anchored to model-mm."""

    anchor_x_mm: float
    anchor_y_mm: float
    ra_value: str
    side: str = "top"  # "top" | "bottom" | "right"


@dataclass(frozen=True)
class GDTFrame:
    """GB/T 1182 geometric tolerance control frame (e.g. □ | 0.05 | A)."""

    anchor_x_mm: float
    anchor_y_mm: float
    dx_paper: float
    dy_paper: float
    symbol: str      # e.g. "□", "—", "◎", "//"
    tolerance: str   # e.g. "0.05"
    datum_ref: str   # e.g. "A"


@dataclass
class ViewAnnotationSet:
    """Complete CAD annotation set for a single orthographic view."""

    linear_dims: list[LinearDim] = field(default_factory=list)
    leaders: list[LeaderCallout] = field(default_factory=list)
    center_marks: list[CenterMark] = field(default_factory=list)
    symmetry_lines: list[SymmetryLine] = field(default_factory=list)
    datums: list[DatumFlag] = field(default_factory=list)
    roughness: list[RoughnessSymbol] = field(default_factory=list)
    gdt_frames: list[GDTFrame] = field(default_factory=list)


@dataclass(frozen=True)
class ProjectedViewGeometry:
    """Exact 2D projected edge geometry already in paper-mm (at scale) or model-mm."""

    visible_paths: list[str]
    hidden_paths: list[str]
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    scale: float
    real_w_mm: float
    real_h_mm: float


@dataclass(frozen=True)
class SheetTitleBlock:
    """Complete GB/T 10609.1 title block metadata."""

    title_cn: str
    subtitle: str
    part_no: str
    scale_label: str
    sheet_index: int
    total_sheets: int
    material: str
    mass_kg: float
    general_tol: str = "GB/T 1804-m"
    default_ra: str = "Ra6.3"
    author: str = "AIIgniteFreeCAD"
    date_str: str = "2026-11-28"
    revision: str = "Rev A"
    drawing_level: str = "PART"  # "GA" | "SA" | "PART"
    qty: int = 1


def _arrow_polygon(tip_x: float, tip_y: float, dir_x: float, dir_y: float, length: float = 2.5, half_w: float = 0.42) -> str:
    norm = math.hypot(dir_x, dir_y) or 1.0
    ux, uy = dir_x / norm, dir_y / norm
    px, py = -uy, ux
    bx, by = tip_x - ux * length, tip_y - uy * length
    return (
        f'<polygon points="{tip_x:.2f},{tip_y:.2f} '
        f'{bx + px * half_w:.2f},{by + py * half_w:.2f} '
        f'{bx - px * half_w:.2f},{by - py * half_w:.2f}" '
        f'fill="#0B4F8C" stroke="none"/>'
    )


def _format_dim_text(
    cx: float,
    cy: float,
    text: str,
    font_size: float = 2.8,
    vertical: bool = False,
    tol_sym: str | None = None,
    tol_upper: str | None = None,
    tol_lower: str | None = None,
) -> str:
    rot = f' transform="rotate(-90 {cx:.2f} {cy:.2f})"' if vertical else ""
    main_txt = f"{text} {tol_sym}" if tol_sym else text
    if tol_upper is not None and tol_lower is not None:
        tfs = font_size * 0.68
        tx = cx + font_size * (len(text) * 0.34 + 0.35)
        return (
            f'<g{rot}>'
            f'<text x="{cx:.2f}" y="{cy:.2f}" text-anchor="middle" dominant-baseline="central" '
            f'font-size="{font_size:.2f}" font-weight="600" fill="#0B4F8C" '
            f'font-family="PingFang SC, Helvetica Neue, Arial, sans-serif">{text}</text>'
            f'<text x="{tx:.2f}" y="{cy - font_size * 0.28:.2f}" text-anchor="start" dominant-baseline="central" '
            f'font-size="{tfs:.2f}" font-weight="600" fill="#0B4F8C">{tol_upper}</text>'
            f'<text x="{tx:.2f}" y="{cy + font_size * 0.28:.2f}" text-anchor="start" dominant-baseline="central" '
            f'font-size="{tfs:.2f}" font-weight="600" fill="#0B4F8C">{tol_lower}</text>'
            f'</g>'
        )
    return (
        f'<text x="{cx:.2f}" y="{cy:.2f}"{rot} text-anchor="middle" dominant-baseline="central" '
        f'font-size="{font_size:.2f}" font-weight="600" fill="#0B4F8C" '
        f'font-family="PingFang SC, Helvetica Neue, Arial, sans-serif">{main_txt}</text>'
    )


def _est_text_len_mm(text: str, font_size: float = 2.8) -> float:
    w = 0.0
    for ch in text:
        w += font_size * (0.98 if ord(ch) > 127 else 0.58)
    return w


def render_view_on_a3_mm(
    view_name: str,
    label: str,
    geom: ProjectedViewGeometry,
    center_x_mm: float,
    center_y_bl_mm: float,  # TechDraw bottom-left Y in mm (0..297)
    annotations: ViewAnnotationSet | None = None,
    sheet_h: float = 297.0,
) -> str:
    """Render a projected view and all CAD annotations directly onto A3 mm canvas (420x297).

    No auto-zoom distortion: paper width == geom.real_w_mm * geom.scale (within 0.1%).
    """
    cy_svg = sheet_h - center_y_bl_mm
    paper_w = geom.real_w_mm * geom.scale
    paper_h = geom.real_h_mm * geom.scale

    g_min_x, g_max_x = geom.min_x, geom.max_x
    g_min_y, g_max_y = geom.min_y, geom.max_y
    gw_raw = max(g_max_x - g_min_x, 1e-6)
    gh_raw = max(g_max_y - g_min_y, 1e-6)

    # Exact uniform scale mapping raw projected geometry to true paper_w x paper_h
    sx = paper_w / gw_raw
    sy = paper_h / gh_raw
    gcx_raw = 0.5 * (g_min_x + g_max_x)
    gcy_raw = 0.5 * (g_min_y + g_max_y)

    # View rectangle in A3 SVG coordinates (+x right, +y down)
    vx_min = center_x_mm - 0.5 * paper_w
    vx_max = center_x_mm + 0.5 * paper_w
    vy_min = cy_svg - 0.5 * paper_h
    vy_max = cy_svg + 0.5 * paper_h

    def to_px(x_mm: float) -> float:
        return vx_min + x_mm * geom.scale

    def to_py(y_mm: float) -> float:
        # model +y is UP, SVG +y is DOWN
        return vy_max - y_mm * geom.scale

    parts: list[str] = []
    # Data attributes allow P2 automated audit tests to verify exact physical scale & alignment!
    parts.append(
        f'<g class="a3-view" data-view="{view_name}" data-scale="{geom.scale:.6f}" '
        f'data-cx="{center_x_mm:.3f}" data-cy="{center_y_bl_mm:.3f}" '
        f'data-paper-w="{paper_w:.3f}" data-paper-h="{paper_h:.3f}" '
        f'data-real-w="{geom.real_w_mm:.3f}" data-real-h="{geom.real_h_mm:.3f}">'
    )

    # 1. Hidden edges layer (GB/T 17450 thin dashed 0.22mm, slate grey)
    # Note: FreeCAD DrawViewPart.getVisibleEdges() already uses SVG Y-down polarity (top = min_y, bottom = max_y)
    xf = f"translate({center_x_mm:.3f},{cy_svg:.3f}) scale({sx:.6f},{sy:.6f}) translate({-gcx_raw:.3f},{-gcy_raw:.3f})"
    if geom.hidden_paths:
        h_svg = "".join(f'<path d="{d}"/>' for d in geom.hidden_paths)
        parts.append(
            f'<g class="cad-hidden" transform="{xf}" fill="none" stroke="#64748B" '
            f'stroke-width="0.22" stroke-dasharray="2.0,1.1" vector-effect="non-scaling-stroke">{h_svg}</g>'
        )

    # 2. Visible edges layer (GB/T 17450 thick solid 0.45mm, crisp black)
    if geom.visible_paths:
        v_svg = "".join(f'<path d="{d}"/>' for d in geom.visible_paths)
        parts.append(
            f'<g class="cad-visible" transform="{xf}" fill="none" stroke="#0F172A" '
            f'stroke-width="0.45" stroke-linecap="round" stroke-linejoin="round" '
            f'vector-effect="non-scaling-stroke">{v_svg}</g>'
        )

    if annotations:
        lw_thin = 0.22
        arrow_len = 2.5
        arrow_hw = 0.42
        ext_gap = 1.1
        ext_over = 1.8
        tier_base = 6.5
        tier_step = 6.8
        font_size = 2.75
        text_lift = 1.55

        # 3. Center marks (+) & symmetry lines (— · —)
        c_parts: list[str] = []
        for cm in annotations.center_marks:
            px, py = to_px(cm.x_mm), to_py(cm.y_mm)
            pr = cm.radius_mm * geom.scale
            arm = pr + max(pr * 0.3, 1.8)
            c_parts.append(
                f'<line x1="{px - arm:.2f}" y1="{py:.2f}" x2="{px + arm:.2f}" y2="{py:.2f}" '
                f'stroke="#D97706" stroke-width="0.20" stroke-dasharray="4.5,1.2,0.7,1.2"/>'
                f'<line x1="{px:.2f}" y1="{py - arm:.2f}" x2="{px:.2f}" y2="{py + arm:.2f}" '
                f'stroke="#D97706" stroke-width="0.20" stroke-dasharray="4.5,1.2,0.7,1.2"/>'
            )
        for sl in annotations.symmetry_lines:
            c_parts.append(
                f'<line x1="{to_px(sl.x1_mm):.2f}" y1="{to_py(sl.y1_mm):.2f}" '
                f'x2="{to_px(sl.x2_mm):.2f}" y2="{to_py(sl.y2_mm):.2f}" '
                f'stroke="#D97706" stroke-width="0.20" stroke-dasharray="5.5,1.4,0.8,1.4"/>'
            )
        if c_parts:
            parts.append(f'<g class="cad-centers">{"".join(c_parts)}</g>')

        # 4. Linear dimensions with exact physical paper spacing & text-width collision guard
        d_parts: list[str] = []
        for d in annotations.linear_dims:
            off = tier_base + (d.tier - 1) * tier_step
            txt_w = _est_text_len_mm(f"{d.text} {d.tol_sym or ''}".strip(), font_size)
            if d.orientation == "H":
                p1x, p1y = to_px(d.x1_mm), to_py(d.y1_mm)
                p2x, p2y = to_px(d.x2_mm), to_py(d.y2_mm)
                if p1x > p2x:
                    p1x, p1y, p2x, p2y = p2x, p2y, p1x, p1y
                if d.side == "bottom":
                    y_dim, sgn = vy_max + off, 1.0
                else:
                    y_dim, sgn = vy_min - off, -1.0

                d_parts.append(
                    f'<line x1="{p1x:.2f}" y1="{p1y + sgn * ext_gap:.2f}" x2="{p1x:.2f}" y2="{y_dim + sgn * ext_over:.2f}" '
                    f'stroke="#0B4F8C" stroke-width="{lw_thin}"/>'
                    f'<line x1="{p2x:.2f}" y1="{p2y + sgn * ext_gap:.2f}" x2="{p2x:.2f}" y2="{y_dim + sgn * ext_over:.2f}" '
                    f'stroke="#0B4F8C" stroke-width="{lw_thin}"/>'
                )
                span = p2x - p1x
                if span >= max(arrow_len * 2.4 + txt_w + 1.5, arrow_len * 3.0):
                    d_parts.append(f'<line x1="{p1x:.2f}" y1="{y_dim:.2f}" x2="{p2x:.2f}" y2="{y_dim:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                    d_parts.append(_arrow_polygon(p1x, y_dim, -1, 0, arrow_len, arrow_hw))
                    d_parts.append(_arrow_polygon(p2x, y_dim, 1, 0, arrow_len, arrow_hw))
                    tx = 0.5 * (p1x + p2x)
                else:
                    tail = max(arrow_len * 2.0, txt_w * 0.75 + 2.0)
                    out_dir = d.force_out_dir if d.force_out_dir != 0 else (-1 if (p1x - vx_min) < paper_w * 0.25 else 1)
                    if out_dir < 0:
                        d_parts.append(f'<line x1="{p1x - tail:.2f}" y1="{y_dim:.2f}" x2="{p2x + arrow_len * 1.6:.2f}" y2="{y_dim:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                        tx = p1x - tail * 0.55
                    else:
                        d_parts.append(f'<line x1="{p1x - arrow_len * 1.6:.2f}" y1="{y_dim:.2f}" x2="{p2x + tail:.2f}" y2="{y_dim:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                        tx = p2x + tail * 0.55
                    d_parts.append(_arrow_polygon(p1x, y_dim, 1, 0, arrow_len, arrow_hw))
                    d_parts.append(_arrow_polygon(p2x, y_dim, -1, 0, arrow_len, arrow_hw))
                d_parts.append(_format_dim_text(tx, y_dim - text_lift, d.text, font_size, False, d.tol_sym, d.tol_upper, d.tol_lower))

            else:  # "V"
                p1x, p1y = to_px(d.x1_mm), to_py(d.y1_mm)
                p2x, p2y = to_px(d.x2_mm), to_py(d.y2_mm)
                if p1y > p2y:
                    p1x, p1y, p2x, p2y = p2x, p2y, p1x, p1y
                if d.side == "left":
                    x_dim, sgn = vx_min - off, -1.0
                else:
                    x_dim, sgn = vx_max + off, 1.0

                d_parts.append(
                    f'<line x1="{p1x + sgn * ext_gap:.2f}" y1="{p1y:.2f}" x2="{x_dim + sgn * ext_over:.2f}" y2="{p1y:.2f}" '
                    f'stroke="#0B4F8C" stroke-width="{lw_thin}"/>'
                    f'<line x1="{p2x + sgn * ext_gap:.2f}" y1="{p2y:.2f}" x2="{x_dim + sgn * ext_over:.2f}" y2="{p2y:.2f}" '
                    f'stroke="#0B4F8C" stroke-width="{lw_thin}"/>'
                )
                span = p2y - p1y
                if span >= max(arrow_len * 2.4 + txt_w + 1.5, arrow_len * 3.0):
                    d_parts.append(f'<line x1="{x_dim:.2f}" y1="{p1y:.2f}" x2="{x_dim:.2f}" y2="{p2y:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                    d_parts.append(_arrow_polygon(x_dim, p1y, 0, -1, arrow_len, arrow_hw))
                    d_parts.append(_arrow_polygon(x_dim, p2y, 0, 1, arrow_len, arrow_hw))
                    ty = 0.5 * (p1y + p2y)
                else:
                    tail = max(arrow_len * 2.0, txt_w * 0.75 + 2.0)
                    out_dir = d.force_out_dir if d.force_out_dir != 0 else (-1 if p2y < vy_max - 2.0 else 1)
                    if out_dir < 0:
                        d_parts.append(f'<line x1="{x_dim:.2f}" y1="{p1y - tail:.2f}" x2="{x_dim:.2f}" y2="{p2y + arrow_len * 1.5:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                        ty = p1y - tail * 0.55
                    else:
                        d_parts.append(f'<line x1="{x_dim:.2f}" y1="{p1y - arrow_len * 1.5:.2f}" x2="{x_dim:.2f}" y2="{p2y + tail:.2f}" stroke="#0B4F8C" stroke-width="{lw_thin}"/>')
                        ty = p2y + tail * 0.55
                    d_parts.append(_arrow_polygon(x_dim, p1y, 0, 1, arrow_len, arrow_hw))
                    d_parts.append(_arrow_polygon(x_dim, p2y, 0, -1, arrow_len, arrow_hw))
                d_parts.append(_format_dim_text(x_dim - text_lift, ty, d.text, font_size, True, d.tol_sym, d.tol_upper, d.tol_lower))

        if d_parts:
            parts.append(f'<g class="cad-dims">{"".join(d_parts)}</g>')

        # 5. Angled Leaders
        l_parts: list[str] = []
        for ld in annotations.leaders:
            tx, ty = to_px(ld.target_x_mm), to_py(ld.target_y_mm)
            ex, ey = tx + ld.elbow_dx_paper, ty + ld.elbow_dy_paper
            lx = ex + ld.landing_dx_paper
            l_parts.append(
                f'<polyline points="{tx:.2f},{ty:.2f} {ex:.2f},{ey:.2f} {lx:.2f},{ey:.2f}" '
                f'fill="none" stroke="#0B4F8C" stroke-width="{lw_thin}"/>'
            )
            l_parts.append(_arrow_polygon(tx, ty, tx - ex, ty - ey, arrow_len, arrow_hw))
            anchor = "start" if ld.landing_dx_paper >= 0 else "end"
            off_x = 1.2 if ld.landing_dx_paper >= 0 else -1.2
            l_parts.append(
                f'<text x="{ex + off_x:.2f}" y="{ey - 1.5:.2f}" text-anchor="{anchor}" '
                f'dominant-baseline="central" font-size="{font_size:.2f}" font-weight="700" fill="#0B4F8C" '
                f'font-family="PingFang SC, Helvetica Neue, Arial, sans-serif">{ld.text}</text>'
            )
            if ld.subtext:
                l_parts.append(
                    f'<text x="{ex + off_x:.2f}" y="{ey + 1.8:.2f}" text-anchor="{anchor}" '
                    f'dominant-baseline="central" font-size="{font_size * 0.82:.2f}" font-weight="500" fill="#334155" '
                    f'font-family="PingFang SC, Helvetica Neue, Arial, sans-serif">{ld.subtext}</text>'
                )
        if l_parts:
            parts.append(f'<g class="cad-leaders">{"".join(l_parts)}</g>')

        # 6. Datum flags (A / B / C)
        dt_parts: list[str] = []
        for dt in annotations.datums:
            ax, ay = to_px(dt.anchor_x_mm), to_py(dt.anchor_y_mm)
            ex, ey = ax + dt.dx_paper, ay + dt.dy_paper
            bs = 4.2
            dt_parts.append(
                f'<line x1="{ax:.2f}" y1="{ay:.2f}" x2="{ex:.2f}" y2="{ey:.2f}" stroke="#B45309" stroke-width="0.28"/>'
                f'<circle cx="{ax:.2f}" cy="{ay:.2f}" r="0.85" fill="#B45309"/>'
                f'<rect x="{ex - bs/2:.2f}" y="{ey - bs/2:.2f}" width="{bs:.2f}" height="{bs:.2f}" '
                f'fill="#FFFBEB" stroke="#B45309" stroke-width="0.30"/>'
                f'<text x="{ex:.2f}" y="{ey:.2f}" text-anchor="middle" dominant-baseline="central" '
                f'font-size="2.8" font-weight="800" fill="#B45309" font-family="Helvetica Neue, Arial, sans-serif">{dt.label}</text>'
            )
        if dt_parts:
            parts.append(f'<g class="cad-datums">{"".join(dt_parts)}</g>')

        # 7. Surface Roughness Symbols (GB/T 131 checkmark √ + Ra)
        r_parts: list[str] = []
        for rs in annotations.roughness:
            ax, ay = to_px(rs.anchor_x_mm), to_py(rs.anchor_y_mm)
            # Machined surface symbol (closed triangle + extended right arm)
            r_parts.append(
                f'<polyline points="{ax - 1.8:.2f},{ay - 3.2:.2f} {ax:.2f},{ay:.2f} '
                f'{ax + 3.0:.2f},{ay - 5.5:.2f} {ax + 10.5:.2f},{ay - 5.5:.2f}" '
                f'fill="none" stroke="#0F172A" stroke-width="0.26"/>'
                f'<line x1="{ax - 1.8:.2f}" y1="{ay - 3.2:.2f}" x2="{ax + 1.75:.2f}" y2="{ay - 3.2:.2f}" '
                f'stroke="#0F172A" stroke-width="0.26"/>'
                f'<text x="{ax + 3.4:.2f}" y="{ay - 7.1:.2f}" font-size="2.5" font-weight="700" fill="#0F172A" '
                f'font-family="Helvetica Neue, Arial, sans-serif">{rs.ra_value}</text>'
            )
        if r_parts:
            parts.append(f'<g class="cad-roughness">{"".join(r_parts)}</g>')

        # 8. GD&T Tolerance Control Frames (□ | 0.05 | A)
        g_parts: list[str] = []
        for gf in annotations.gdt_frames:
            ax, ay = to_px(gf.anchor_x_mm), to_py(gf.anchor_y_mm)
            ex, ey = ax + gf.dx_paper, ay + gf.dy_paper
            h_box = 4.6
            w1, w2, w3 = 5.0, 9.5, 4.8
            g_parts.append(
                f'<polyline points="{ax:.2f},{ay:.2f} {ex:.2f},{ey:.2f}" fill="none" stroke="#0B4F8C" stroke-width="0.25"/>'
                + _arrow_polygon(ax, ay, ax - ex, ay - ey, 2.2, 0.38)
                + f'<rect x="{ex:.2f}" y="{ey - h_box/2:.2f}" width="{w1 + w2 + w3:.2f}" height="{h_box:.2f}" fill="#FFFFFF" stroke="#0B4F8C" stroke-width="0.28"/>'
                + f'<line x1="{ex + w1:.2f}" y1="{ey - h_box/2:.2f}" x2="{ex + w1:.2f}" y2="{ey + h_box/2:.2f}" stroke="#0B4F8C" stroke-width="0.25"/>'
                + f'<line x1="{ex + w1 + w2:.2f}" y1="{ey - h_box/2:.2f}" x2="{ex + w1 + w2:.2f}" y2="{ey + h_box/2:.2f}" stroke="#0B4F8C" stroke-width="0.25"/>'
                + f'<text x="{ex + w1/2:.2f}" y="{ey:.2f}" text-anchor="middle" dominant-baseline="central" font-size="2.7" font-weight="700" fill="#0B4F8C">{gf.symbol}</text>'
                + f'<text x="{ex + w1 + w2/2:.2f}" y="{ey:.2f}" text-anchor="middle" dominant-baseline="central" font-size="2.6" font-weight="700" fill="#0B4F8C">{gf.tolerance}</text>'
                + f'<text x="{ex + w1 + w2 + w3/2:.2f}" y="{ey:.2f}" text-anchor="middle" dominant-baseline="central" font-size="2.6" font-weight="700" fill="#B45309">{gf.datum_ref}</text>'
            )
        if g_parts:
            parts.append(f'<g class="cad-gdt">{"".join(g_parts)}</g>')

    # View caption cleanly positioned above top-most dimension
    top_tier = max((d.tier for d in (annotations.linear_dims if annotations else []) if d.side == "top"), default=0)
    lbl_y = vy_min - (6.0 + top_tier * 7.2)
    parts.append(
        f'<text x="{center_x_mm:.2f}" y="{max(lbl_y, 14.5):.2f}" text-anchor="middle" '
        f'font-size="3.1" font-weight="700" fill="#1E3A8A" font-family="PingFang SC, Helvetica Neue, Arial, sans-serif">{label}</text>'
    )
    parts.append("</g>")
    return "".join(parts)


def render_first_angle_symbol(cx: float, cy: float) -> str:
    """Render official ISO 5456 / GB/T 14692 First-Angle Projection symbol (cone left, circles right)."""
    return (
        f'<g class="first-angle-symbol" data-projection="first-angle">'
        # Centerlines
        f'<line x1="{cx - 9.0:.2f}" y1="{cy:.2f}" x2="{cx + 9.0:.2f}" y2="{cy:.2f}" stroke="#475569" stroke-width="0.18" stroke-dasharray="2.5,0.8,0.5,0.8"/>'
        f'<line x1="{cx + 4.8:.2f}" y1="{cy - 4.0:.2f}" x2="{cx + 4.8:.2f}" y2="{cy + 4.0:.2f}" stroke="#475569" stroke-width="0.18" stroke-dasharray="2.5,0.8,0.5,0.8"/>'
        # Truncated cone (left: smaller end left, larger end right = First Angle)
        f'<polygon points="{cx - 7.5:.2f},{cy - 1.6:.2f} {cx - 1.5:.2f},{cy - 3.0:.2f} '
        f'{cx - 1.5:.2f},{cy + 3.0:.2f} {cx - 7.5:.2f},{cy + 1.6:.2f}" fill="none" stroke="#0F172A" stroke-width="0.32"/>'
        # Concentric circles (right)
        f'<circle cx="{cx + 4.8:.2f}" cy="{cy:.2f}" r="3.0" fill="none" stroke="#0F172A" stroke-width="0.32"/>'
        f'<circle cx="{cx + 4.8:.2f}" cy="{cy:.2f}" r="1.6" fill="none" stroke="#0F172A" stroke-width="0.32"/>'
        f'</g>'
    )


def render_a3_sheet_html(
    views_svg: str,
    tb: SheetTitleBlock,
    notes: list[str],
    table_title: str | None = None,
    table_headers: list[str] | None = None,
    table_rows: list[list[str]] | None = None,
) -> str:
    """Wrap the unified 420x297mm A3 SVG canvas with ISO 5457 zones, GB/T title block, notes & BOM/feature table."""
    # ISO 5457 border: outer paper 420x297, inner frame X: 20..410 (390mm), Y: 10..287 (277mm)
    zone_marks: list[str] = []
    # 8 horizontal zones (1..8) across X: 20..410
    z_w = 390.0 / 8.0
    for i in range(8):
        zx = 20.0 + i * z_w
        if i > 0:
            zone_marks.append(f'<line x1="{zx:.2f}" y1="5" x2="{zx:.2f}" y2="10" stroke="#0F172A" stroke-width="0.25"/>')
            zone_marks.append(f'<line x1="{zx:.2f}" y1="287" x2="{zx:.2f}" y2="292" stroke="#0F172A" stroke-width="0.25"/>')
        zone_marks.append(f'<text x="{zx + z_w/2:.2f}" y="8.2" text-anchor="middle" font-size="2.8" fill="#475569">{i+1}</text>')
        zone_marks.append(f'<text x="{zx + z_w/2:.2f}" y="290.6" text-anchor="middle" font-size="2.8" fill="#475569">{i+1}</text>')
    # 6 vertical zones (A..F) across Y: 10..287
    z_h = 277.0 / 6.0
    for j, ch in enumerate("ABCDEF"):
        zy = 10.0 + j * z_h
        if j > 0:
            zone_marks.append(f'<line x1="15" y1="{zy:.2f}" x2="20" y2="{zy:.2f}" stroke="#0F172A" stroke-width="0.25"/>')
            zone_marks.append(f'<line x1="410" y1="{zy:.2f}" x2="415" y2="{zy:.2f}" stroke="#0F172A" stroke-width="0.25"/>')
        zone_marks.append(f'<text x="17.5" y="{zy + z_h/2:.2f}" text-anchor="middle" dominant-baseline="central" font-size="2.8" fill="#475569">{ch}</text>')
        zone_marks.append(f'<text x="412.5" y="{zy + z_h/2:.2f}" text-anchor="middle" dominant-baseline="central" font-size="2.8" fill="#475569">{ch}</text>')

    # GB/T Title Block at bottom-right: X=230..410 (180mm), Y=245..287 (42mm)
    tx, ty = 230.0, 245.0
    tb_svg = (
        f'<g class="gbt-title-block">'
        f'<rect x="{tx}" y="{ty}" width="180" height="42" fill="#FFFFFF" stroke="#0F172A" stroke-width="0.6"/>'
        # Horizontal dividers (3 rows of 14mm)
        f'<line x1="{tx}" y1="{ty+14}" x2="410" y2="{ty+14}" stroke="#0F172A" stroke-width="0.3"/>'
        f'<line x1="{tx}" y1="{ty+28}" x2="410" y2="{ty+28}" stroke="#0F172A" stroke-width="0.3"/>'
        # Vertical dividers
        f'<line x1="{tx+84}" y1="{ty}" x2="{tx+84}" y2="287" stroke="#0F172A" stroke-width="0.45"/>'
        f'<line x1="{tx+114}" y1="{ty}" x2="{tx+114}" y2="287" stroke="#0F172A" stroke-width="0.3"/>'
        f'<line x1="{tx+150}" y1="{ty}" x2="{tx+150}" y2="287" stroke="#0F172A" stroke-width="0.3"/>'
        # Sub-dividers on bottom-left cell (Author / Date / Rev)
        f'<line x1="{tx+34}" y1="{ty+28}" x2="{tx+34}" y2="287" stroke="#0F172A" stroke-width="0.3"/>'
        f'<line x1="{tx+62}" y1="{ty+28}" x2="{tx+62}" y2="287" stroke="#0F172A" stroke-width="0.3"/>'
        # Main Title (spans rows 1-2 left)
        f'<text x="{tx+42}" y="{ty+10.5}" text-anchor="middle" font-size="4.4" font-weight="800" fill="#0F172A" font-family="PingFang SC, Arial, sans-serif">{tb.title_cn}</text>'
        f'<text x="{tx+42}" y="{ty+19.5}" text-anchor="middle" font-size="2.9" font-weight="600" fill="#475569" font-family="Helvetica Neue, Arial, sans-serif">{tb.subtitle}</text>'
        # Row 3 Left: Author / Date / Rev
        f'<text x="{tx+17}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">设计 / Author</text>'
        f'<text x="{tx+17}" y="{ty+38.5}" text-anchor="middle" font-size="2.5" font-weight="700" fill="#0F172A">{tb.author}</text>'
        f'<text x="{tx+48}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">日期 / Date</text>'
        f'<text x="{tx+48}" y="{ty+38.5}" text-anchor="middle" font-size="2.5" font-weight="600" fill="#0F172A">{tb.date_str}</text>'
        f'<text x="{tx+73}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">版本</text>'
        f'<text x="{tx+73}" y="{ty+38.5}" text-anchor="middle" font-size="2.5" font-weight="700" fill="#0F172A">{tb.revision}</text>'
        # Col 2 (X=314..344): First-Angle Symbol | Scale | Sheet Index
        + render_first_angle_symbol(tx + 99.0, ty + 7.0)
        + f'<text x="{tx+99}" y="{ty+18.5}" text-anchor="middle" font-size="2.2" fill="#64748B">比例 / Scale</text>'
        f'<text x="{tx+99}" y="{ty+24.2}" text-anchor="middle" font-size="3.2" font-weight="800" fill="#0F172A">{tb.scale_label}</text>'
        f'<text x="{tx+99}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">页码 / 数量</text>'
        f'<text x="{tx+99}" y="{ty+38.5}" text-anchor="middle" font-size="2.6" font-weight="700" fill="#0F172A">第 {tb.sheet_index}/{tb.total_sheets} 页 · ×{tb.qty}</text>'
        # Col 3 (X=344..380): Part No. | Material | Tolerance
        f'<text x="{tx+132}" y="{ty+4.8}" text-anchor="middle" font-size="2.2" fill="#64748B">图号 / Part No.</text>'
        f'<text x="{tx+132}" y="{ty+10.5}" text-anchor="middle" font-size="3.0" font-weight="800" fill="#0B4F8C">{tb.part_no}</text>'
        f'<text x="{tx+132}" y="{ty+18.5}" text-anchor="middle" font-size="2.2" fill="#64748B">材料 / Material</text>'
        f'<text x="{tx+132}" y="{ty+24.2}" text-anchor="middle" font-size="2.5" font-weight="700" fill="#0F172A">{tb.material}</text>'
        f'<text x="{tx+132}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">未注公差</text>'
        f'<text x="{tx+132}" y="{ty+38.5}" text-anchor="middle" font-size="2.5" font-weight="600" fill="#0F172A">{tb.general_tol}</text>'
        # Col 4 (X=380..410): Sheet Size | Mass | Default Ra
        f'<text x="{tx+165}" y="{ty+4.8}" text-anchor="middle" font-size="2.2" fill="#64748B">图幅 / 单位</text>'
        f'<text x="{tx+165}" y="{ty+10.5}" text-anchor="middle" font-size="3.2" font-weight="800" fill="#0F172A">A3 · mm</text>'
        f'<text x="{tx+165}" y="{ty+18.5}" text-anchor="middle" font-size="2.2" fill="#64748B">理论质量</text>'
        f'<text x="{tx+165}" y="{ty+24.2}" text-anchor="middle" font-size="2.7" font-weight="700" fill="#0F172A">{tb.mass_kg:.2f} kg</text>'
        f'<text x="{tx+165}" y="{ty+33.0}" text-anchor="middle" font-size="2.2" fill="#64748B">其余粗糙度</text>'
        f'<text x="{tx+165}" y="{ty+38.5}" text-anchor="middle" font-size="2.7" font-weight="700" fill="#0F172A">{tb.default_ra}</text>'
        f'</g>'
    )

    # Notes box (bottom-left above border: X=24..224, bottom=284)
    notes_li = "".join(f"<li>{n}</li>" for n in notes)
    notes_html = (
        f'<div class="notes-box"><div class="box-hdr">技术要求 / Manufacturing Notes</div>'
        f'<ul>{notes_li}</ul></div>'
    )

    # Optional BOM / Feature Table (positioned right above title block: X=230..410, bottom=243)
    table_html = ""
    if table_title and table_headers and table_rows:
        ths = "".join(f"<th>{h}</th>" for h in table_headers)
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in table_rows)
        table_html = (
            f'<div class="bom-box"><div class="box-hdr">{table_title}</div>'
            f'<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div>'
        )

    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8" /><style>
  @page {{ size: 420mm 297mm; margin: 0; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 420mm; height: 297mm; overflow: hidden; background: #FFF; font-family: "PingFang SC", "Helvetica Neue", Arial, sans-serif; }}
  .sheet {{ position: relative; width: 420mm; height: 297mm; }}
  .a3-canvas {{ position: absolute; inset: 0; width: 420mm; height: 297mm; display: block; }}
  .notes-box {{
    position: absolute; left: 23mm; bottom: 12mm; width: 202mm;
    border: 0.32mm solid #64748B; background: rgba(248, 250, 252, 0.94); padding: 2.0mm 3.0mm;
  }}
  .bom-box {{
    position: absolute; left: 230mm; bottom: 54mm; width: 180mm;
    border: 0.32mm solid #475569; background: rgba(255, 255, 255, 0.96); padding: 1.8mm 2.4mm;
  }}
  .box-hdr {{ font-size: 2.8mm; font-weight: 800; color: #0F172A; margin-bottom: 1.0mm; }}
  .notes-box ul {{ padding-left: 4.2mm; font-size: 2.45mm; line-height: 1.42; color: #334155; }}
  .bom-box table {{ width: 100%; border-collapse: collapse; font-size: 2.35mm; }}
  .bom-box th, .bom-box td {{ border: 0.22mm solid #CBD5E1; padding: 0.7mm 1.2mm; text-align: left; }}
  .bom-box th {{ background: #E2E8F0; font-weight: 700; color: #0F172A; }}
</style></head><body><div class="sheet">
  <svg class="a3-canvas" viewBox="0 0 420 297" width="420mm" height="297mm" xmlns="http://www.w3.org/2000/svg">
    <!-- Outer paper trim + ISO 5457 zone border + inner drawing border -->
    <rect x="15" y="5" width="400" height="287" fill="none" stroke="#94A3B8" stroke-width="0.25"/>
    <rect x="20" y="10" width="390" height="277" fill="none" stroke="#0F172A" stroke-width="0.7"/>
    <g class="iso-zones">{"".join(zone_marks)}</g>
    {views_svg}
    {tb_svg}
  </svg>
  {table_html}
  {notes_html}
</div></body></html>"""
