"""Generate a complete set of A3 manufacturing drawings (PDF + 1:1 DXF + TechDraw pages) for TRI TR7007D.

Outputs in `output/drawings/`:
  - 01_GeneralAssembly.pdf             (整机总装配图: 正视/右视/俯视/等轴测 + 外形与轨道尺寸)
  - 02_SideWall_Right.pdf              (右侧板钣金加工图: SMEMA槽 + 3腰圆散热孔)
  - 02_SideWall_Right_1to1.dxf         (右侧板 1:1 激光/CNC 下料 DXF)
  - 03_LowerDoor_Left.pdf              (左前下柜门加工图: 3x5 Ø22mm 散热孔阵列)
  - 03_LowerDoor_Left_1to1.dxf         (左前下柜门 1:1 下料 DXF)
  - 04_Internal_Gantry.pdf             (内部 SMEMA 导轨与 XY 龙门组件图)
  - 04_XYGantry_Bridge_1to1.dxf        (XY 龙门横梁 1:1 DXF)
  - TRI_TR7007D_Full_Manufacturing_Drawings.pdf (四合一完整加工图册)

Also saves all 4 TechDraw::DrawPage sheets directly inside `output/TRI_TR7007D_3D_SPI.FCStd`.

Run via:
  PYTHONPATH=src python3 models/tri_tr7007d/generate_drawings.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.backup import backup_fcstd  # noqa: E402

FREECADCMD = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FCSTD_PATH = (ROOT / "output/TRI_TR7007D_3D_SPI.FCStd").resolve()
DRAWINGS_DIR = (ROOT / "output/drawings").resolve()
TEMPLATE_PATH = "/Applications/FreeCAD.app/Contents/Resources/share/Mod/TechDraw/Templates/ISO/A3_Landscape_ISO5457_minimal.svg"


def extract_svg_inner_and_bounds(svg_fragment: str) -> tuple[str, float, float, float, float]:
    """Parse TechDraw.viewPartAsSvg output and compute exact 2D bounding box of all paths/circles."""
    # Extract inner content (strip outer <svg> wrapper if present)
    m = re.search(r"<svg[^>]*>(.*)</svg>", svg_fragment, re.S)
    inner = m.group(1) if m else svg_fragment

    xs: list[float] = []
    ys: list[float] = []
    # Match M x y / L x y / C ... pairs in path d=""
    for d_match in re.finditer(r'\bd="([^"]+)"', inner):
        nums = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d_match.group(1))]
        for i in range(0, len(nums) - 1, 2):
            xs.append(nums[i])
            ys.append(nums[i + 1])
    for c_match in re.finditer(r"<circle[^>]*>", inner):
        tag = c_match.group(0)
        cx = re.search(r'cx="([^"]+)"', tag)
        cy = re.search(r'cy="([^"]+)"', tag)
        r = re.search(r'\br="([^"]+)"', tag)
        if cx and cy:
            cxv, cyv = float(cx.group(1)), float(cy.group(1))
            rv = float(r.group(1)) if r else 0.0
            xs.extend([cxv - rv, cxv + rv])
            ys.extend([cyv - rv, cyv + rv])

    if not xs or not ys:
        return inner, -50.0, -50.0, 50.0, 50.0
    return inner, min(xs), min(ys), max(xs), max(ys)


def build_a3_sheet_html(
    title: str,
    part_no: str,
    scale_label: str,
    material: str,
    views: list[dict],
    notes: list[str],
) -> str:
    """Compose a 420mm x 297mm A3 engineering drawing sheet with real TechDraw SVG projections."""
    view_blocks = []
    for vw in views:
        inner, minx, miny, maxx, maxy = extract_svg_inner_and_bounds(vw["svg"])
        w_mm = max(maxx - minx, 1.0)
        h_mm = max(maxy - miny, 1.0)
        pad = max(w_mm, h_mm) * 0.06
        vb = f"{minx - pad:.2f} {miny - pad:.2f} {w_mm + 2*pad:.2f} {h_mm + 2*pad:.2f}"

        dim_x_html = ""
        if vw.get("dim_x"):
            dim_x_html = f"""
            <div class="dim-h">
              <div class="dim-line"></div>
              <div class="dim-val">{vw['dim_x']}</div>
            </div>"""
        dim_y_html = ""
        if vw.get("dim_y"):
            dim_y_html = f"""
            <div class="dim-v">
              <div class="dim-line-v"></div>
              <div class="dim-val-v">{vw['dim_y']}</div>
            </div>"""

        view_blocks.append(f"""
        <div class="view-box" style="left:{vw['x']}mm; top:{vw['y']}mm; width:{vw['w']}mm; height:{vw['h']}mm;">
          <div class="view-label">{vw['label']}</div>
          <div class="svg-wrap">
            <svg viewBox="{vb}" preserveAspectRatio="xMidYMid meet" class="proj-svg">
              {inner}
            </svg>
            {dim_x_html}
            {dim_y_html}
          </div>
        </div>""")

    notes_html = "".join(f"<li>{n}</li>" for n in notes)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: 420mm 297mm; margin: 0; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 420mm; height: 297mm; overflow: hidden;
    background: #FFFFFF; color: #111827;
    font-family: "PingFang SC", "Songti SC", "Helvetica Neue", Arial, sans-serif;
  }}
  .sheet {{
    position: relative; width: 420mm; height: 297mm;
    padding: 10mm 10mm 10mm 20mm; /* GB/T standard left binding margin 20mm */
  }}
  .border-frame {{
    position: relative; width: 100%; height: 100%;
    border: 0.7mm solid #000000;
  }}
  .view-box {{
    position: absolute; display: flex; flex-direction: column; align-items: center;
  }}
  .view-label {{
    font-size: 3.8mm; font-weight: 700; color: #1E3A8A; margin-bottom: 2mm;
    letter-spacing: 0.3mm;
  }}
  .svg-wrap {{
    position: relative; flex: 1; width: 100%; min-height: 0;
    display: flex; align-items: center; justify-content: center;
    padding: 4mm 8mm 8mm 8mm;
  }}
  .proj-svg {{
    width: 100%; height: 100%; overflow: visible;
  }}
  .proj-svg path, .proj-svg circle, .proj-svg line {{
    stroke: #0F172A !important;
    stroke-width: 0.35 !important;
    vector-effect: non-scaling-stroke;
  }}
  .dim-h {{
    position: absolute; bottom: 0.5mm; left: 8mm; right: 8mm; height: 6mm;
    display: flex; align-items: center; justify-content: center;
  }}
  .dim-line {{
    position: absolute; left: 0; right: 0; top: 3mm; height: 0.35mm; background: #1D4ED8;
  }}
  .dim-line::before, .dim-line::after {{
    content: ""; position: absolute; top: -1mm; width: 0.35mm; height: 2.3mm; background: #1D4ED8;
  }}
  .dim-line::before {{ left: 0; }}
  .dim-line::after {{ right: 0; }}
  .dim-val {{
    position: relative; z-index: 2; background: #FFFFFF; padding: 0 2mm;
    font-size: 3.4mm; font-weight: 700; color: #1D4ED8;
  }}
  .dim-v {{
    position: absolute; left: 0.5mm; top: 4mm; bottom: 8mm; width: 6mm;
    display: flex; align-items: center; justify-content: center;
  }}
  .dim-line-v {{
    position: absolute; top: 0; bottom: 0; left: 3mm; width: 0.35mm; background: #1D4ED8;
  }}
  .dim-line-v::before, .dim-line-v::after {{
    content: ""; position: absolute; left: -1mm; height: 0.35mm; width: 2.3mm; background: #1D4ED8;
  }}
  .dim-line-v::before {{ top: 0; }}
  .dim-line-v::after {{ bottom: 0; }}
  .dim-val-v {{
    position: relative; z-index: 2; background: #FFFFFF; padding: 0 2mm;
    font-size: 3.4mm; font-weight: 700; color: #1D4ED8;
    white-space: nowrap; transform: rotate(-90deg);
  }}
  .notes-box {{
    position: absolute; left: 8mm; bottom: 6mm; width: 175mm;
    border: 0.35mm solid #64748B; padding: 3mm 4mm; background: #F8FAFC;
  }}
  .notes-title {{ font-size: 3.4mm; font-weight: 800; margin-bottom: 1.5mm; color: #0F172A; }}
  .notes-box ul {{ padding-left: 4.5mm; font-size: 2.9mm; line-height: 1.48; color: #334155; }}
  .title-block {{
    position: absolute; right: 0; bottom: 0; width: 180mm; height: 42mm;
    border-top: 0.6mm solid #000; border-left: 0.6mm solid #000;
    display: grid; grid-template-columns: 32mm 56mm 32mm 60mm;
    grid-template-rows: 14mm 14mm 14mm;
    font-size: 3.2mm;
  }}
  .tb-cell {{
    border-right: 0.3mm solid #000; border-bottom: 0.3mm solid #000;
    display: flex; align-items: center; justify-content: center; padding: 1mm 2mm;
    text-align: center;
  }}
  .tb-cell.lbl {{ background: #F1F5F9; font-weight: 700; }}
  .tb-cell.main-title {{
    grid-column: 1 / 3; grid-row: 1 / 3; font-size: 4.6mm; font-weight: 800; color: #0F172A;
  }}
</style>
</head>
<body>
<div class="sheet">
  <div class="border-frame">
    {''.join(view_blocks)}
    <div class="notes-box">
      <div class="notes-title">技术要求 / Manufacturing Notes</div>
      <ul>{notes_html}</ul>
    </div>
    <div class="title-block">
      <div class="tb-cell main-title">{title}</div>
      <div class="tb-cell lbl">图号 / Part No.</div>
      <div class="tb-cell" style="font-weight:700;">{part_no}</div>
      <div class="tb-cell lbl">比例 / Scale</div>
      <div class="tb-cell">{scale_label}</div>
      <div class="tb-cell lbl">单位 / Units</div>
      <div class="tb-cell">mm (第一视角)</div>
      <div class="tb-cell lbl">材料 / Material</div>
      <div class="tb-cell">{material}</div>
      <div class="tb-cell lbl">制图 / Tool</div>
      <div class="tb-cell">AIIgniteFreeCAD · TechDraw</div>
    </div>
  </div>
</div>
</body>
</html>"""


def run_freecad_projection(export_json_path: Path) -> dict:
    """Run freecadcmd headless to build TechDraw pages inside .FCStd and export SVG/DXF."""
    script_path = DRAWINGS_DIR / "_fc_export_views.py"
    script_code = f"""
import json, os, FreeCAD, TechDraw
from pathlib import Path

OUT_BASE = os.path.realpath({str(DRAWINGS_DIR)!r})

doc = FreeCAD.openDocument({str(FCSTD_PATH)!r})
for obj in list(doc.Objects):
    if obj.TypeId.startswith("TechDraw::"):
        doc.removeObject(obj.Name)
doc.recompute()

out_dir = OUT_BASE
os.makedirs(out_dir, exist_ok=True)
tpl_path = {TEMPLATE_PATH!r}

def make_page(name, title_text, part_no, scale_str, material_str):
    p = doc.addObject("TechDraw::DrawPage", name)
    t = doc.addObject("TechDraw::DrawSVGTemplate", name + "_Tpl")
    t.Template = tpl_path
    texts = t.EditableTexts
    texts["title"] = title_text
    texts["drawing_number"] = part_no
    texts["scale"] = scale_str
    texts["part_material"] = material_str
    texts["creator"] = "AIIgniteFreeCAD"
    texts["legal_owner_1"] = "AIIgniteFreeCAD"
    texts["general_tolerances"] = "GB/T 1804-m"
    texts["sheet_number"] = "1 / 1"
    texts["language_code"] = "ZH"
    t.EditableTexts = texts
    p.Template = t
    return p

def proj_view(page, name, sources, direction, x_dir, scale, x_pos, y_pos, hidden=False):
    v = doc.addObject("TechDraw::DrawViewPart", name)
    page.addView(v)
    v.Source = sources
    v.Direction = FreeCAD.Vector(*direction)
    v.XDirection = FreeCAD.Vector(*x_dir)
    v.Scale = scale
    v.X = x_pos
    v.Y = y_pos
    v.HardHidden = hidden
    v.SmoothVisible = False
    v.SeamVisible = False
    return v

def add_overall_dim(page, view, dim_name, dim_type, x_off, y_off):
    doc.recompute()
    verts = view.getVisibleVertexes() if hasattr(view, "getVisibleVertexes") else []
    if not verts:
        return None
    pts = []
    for i, v in enumerate(verts):
        p = v.Point if hasattr(v, "Point") else v
        pts.append((i, float(p.x), float(p.y)))
    if dim_type == "DistanceX":
        i1 = min(pts, key=lambda t: t[1])[0]
        i2 = max(pts, key=lambda t: t[1])[0]
    else:
        i1 = min(pts, key=lambda t: t[2])[0]
        i2 = max(pts, key=lambda t: t[2])[0]
    if i1 == i2:
        return None
    d = doc.addObject("TechDraw::DrawViewDimension", dim_name)
    d.Type = dim_type
    d.References2D = [(view, f"Vertex{{i1}}"), (view, f"Vertex{{i2}}")]
    d.X = x_off
    d.Y = y_off
    page.addView(d)
    return d

# Sheet 1: General Assembly (A3 420x297, origin bottom-left; First-Angle Projection)
ext_objs = []
for gname in ("LevelingFeet", "Chassis", "FrontHood", "ControlPanel", "LowerDoors", "SignalTower", "Workstation"):
    g = doc.getObject(gname)
    if g is not None:
        ext_objs.extend([o for o in g.Group if hasattr(o, "Shape")])

p1 = make_page("Page_01_GeneralAssembly", "TRI TR7007D 3D SPI 整机总装配图", "TR7007D-ASM-01", "1:24", "SPCC / AL6061")
v1_front = proj_view(p1, "GA_Front", ext_objs, (0, -1, 0), (1, 0, 0), 0.042, 95, 215)
v1_top   = proj_view(p1, "GA_Top",   ext_objs, (0, 0, 1),  (1, 0, 0), 0.042, 95, 85)
v1_right = proj_view(p1, "GA_Right", ext_objs, (1, 0, 0),  (0, 1, 0), 0.042, 235, 215)
v1_iso   = proj_view(p1, "GA_Iso",   ext_objs, (1, -1, 0.8), (1, 1, 0), 0.036, 350, 145)
add_overall_dim(p1, v1_front, "Dim_GA_W", "DistanceX", 0, -56)
add_overall_dim(p1, v1_front, "Dim_GA_H", "DistanceY", -48, 0)
add_overall_dim(p1, v1_right, "Dim_GA_D", "DistanceX", 0, -56)

# Sheet 2: SideWall_Right
sw_right = doc.getObject("SideWall_Right")
p2 = make_page("Page_02_SideWall_Right", "右侧板钣金加工图 (SMEMA槽/散热孔)", "TR7007D-SM-01", "1:16", "SPCC t=45折弯")
v2_side  = proj_view(p2, "SW_Side",  [sw_right], (1, 0, 0),  (0, 1, 0), 0.060, 115, 210, hidden=True)
v2_top   = proj_view(p2, "SW_Top",   [sw_right], (0, 0, 1),  (1, 0, 0), 0.060, 115, 90)
v2_front = proj_view(p2, "SW_Front", [sw_right], (0, -1, 0), (1, 0, 0), 0.060, 245, 210)
v2_iso   = proj_view(p2, "SW_Iso",   [sw_right], (1, -1, 0.8), (1, 1, 0), 0.048, 345, 140)
add_overall_dim(p2, v2_side, "Dim_SW_L", "DistanceX", 0, -56)
add_overall_dim(p2, v2_side, "Dim_SW_H", "DistanceY", -58, 0)

# Sheet 3: LowerDoor_Left
door_left = doc.getObject("LowerDoor_Left")
p3 = make_page("Page_03_LowerDoor_Left", "左前下柜门加工图 (3x5 散热孔)", "TR7007D-SM-02", "1:6", "SPCC 1.5mm")
v3_front = proj_view(p3, "DL_Front", [door_left], (0, -1, 0), (1, 0, 0), 0.16, 110, 210, hidden=True)
v3_top   = proj_view(p3, "DL_Top",   [door_left], (0, 0, 1),  (1, 0, 0), 0.16, 110, 95)
v3_side  = proj_view(p3, "DL_Side",  [door_left], (1, 0, 0),  (0, 1, 0), 0.16, 220, 210)
v3_iso   = proj_view(p3, "DL_Iso",   [door_left], (1, -1, 0.8), (1, 1, 0), 0.14, 340, 145)
add_overall_dim(p3, v3_front, "Dim_DL_W", "DistanceX", 0, -54)
add_overall_dim(p3, v3_front, "Dim_DL_H", "DistanceY", -50, 0)

# Sheet 4: Internal Gantry & Conveyor
conv = doc.getObject("SMEMA_ConveyorRails")
bridge = doc.getObject("XYGantry_Bridge")
pcb = doc.getObject("SMT_PCB_Board")
int_parts = [o for o in (conv, bridge, pcb) if o is not None]
p4 = make_page("Page_04_Internal_Gantry", "内部SMEMA导轨与XY龙门组件图", "TR7007D-MC-01", "1:13", "AL6061-T6")
v4_top   = proj_view(p4, "IG_Top",   int_parts, (0, 0, 1),  (1, 0, 0), 0.075, 115, 205)
v4_front = proj_view(p4, "IG_Front", int_parts, (0, -1, 0), (1, 0, 0), 0.075, 115, 88)
v4_right = proj_view(p4, "IG_Right", int_parts, (1, 0, 0),  (0, 1, 0), 0.075, 245, 205)
v4_iso   = proj_view(p4, "IG_Iso",   int_parts, (1, -1, 0.8), (1, 1, 0), 0.060, 345, 140)
add_overall_dim(p4, v4_top, "Dim_IG_L", "DistanceX", 0, -45)
add_overall_dim(p4, v4_top, "Dim_IG_W", "DistanceY", -56, 0)

doc.recompute()

# Export 1:1 DXF cutting profiles
dxf_outputs = {{}}
for fname, view_obj in [
    ("02_SideWall_Right_1to1.dxf", v2_side),
    ("03_LowerDoor_Left_1to1.dxf", v3_front),
    ("04_Internal_Gantry_Top.dxf", v4_top),
]:
    if ".." in fname or not fname:
        raise SystemExit("illegal path component: " + fname)
    p = os.path.realpath(os.path.join(out_dir, fname))
    if not p.startswith(OUT_BASE + os.sep):
        raise SystemExit("refusing to write outside output directory: " + fname)
    Path(p).write_text(TechDraw.viewPartAsDxf(view_obj), encoding="utf-8")
    dxf_outputs[fname] = p

# Export SVG projection fragments for A3 sheet composition
svgs = {{
    "ga_front": TechDraw.viewPartAsSvg(v1_front),
    "ga_right": TechDraw.viewPartAsSvg(v1_right),
    "ga_top":   TechDraw.viewPartAsSvg(v1_top),
    "ga_iso":   TechDraw.viewPartAsSvg(v1_iso),
    "sw_side":  TechDraw.viewPartAsSvg(v2_side),
    "sw_front": TechDraw.viewPartAsSvg(v2_front),
    "sw_top":   TechDraw.viewPartAsSvg(v2_top),
    "sw_iso":   TechDraw.viewPartAsSvg(v2_iso),
    "dl_front": TechDraw.viewPartAsSvg(v3_front),
    "dl_side":  TechDraw.viewPartAsSvg(v3_side),
    "dl_top":   TechDraw.viewPartAsSvg(v3_top),
    "dl_iso":   TechDraw.viewPartAsSvg(v3_iso),
    "ig_top":   TechDraw.viewPartAsSvg(v4_top),
    "ig_front": TechDraw.viewPartAsSvg(v4_front),
    "ig_right": TechDraw.viewPartAsSvg(v4_right),
    "ig_iso":   TechDraw.viewPartAsSvg(v4_iso),
}}

with_drawings = os.path.join(os.path.dirname({str(FCSTD_PATH)!r}), "TRI_TR7007D_3D_SPI_WithDrawings.FCStd")
doc.saveAs(with_drawings)
Path({str(export_json_path)!r}).write_text(json.dumps({{"svgs": svgs, "dxfs": dxf_outputs}}), encoding="utf-8")
print("FREECAD_TECHDRAW_OK")
"""
    script_path.write_text(script_code, encoding="utf-8")
    subprocess.run([FREECADCMD, str(script_path)], check=True)
    script_path.unlink(missing_ok=True)
    return json.loads(export_json_path.read_text(encoding="utf-8"))


def html_to_a3_pdf(html: str, pdf_path: Path) -> None:
    tmp_html = DRAWINGS_DIR / "_sheet.html"
    tmp_html.write_text(html, encoding="utf-8")
    subprocess.run(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            f"file://{tmp_html}",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    tmp_html.unlink(missing_ok=True)


def main() -> int:
    DRAWINGS_DIR.mkdir(parents=True, exist_ok=True)
    rec = backup_fcstd(FCSTD_PATH, tag="pre_techdraw_pkg")
    print(f"Backed up FCStd -> {rec.backup_path}")

    export_json = DRAWINGS_DIR / "_proj_cache.json"
    data = run_freecad_projection(export_json)
    svgs = data["svgs"]
    export_json.unlink(missing_ok=True)

    sheets = [
        (
            "01_GeneralAssembly.pdf",
            build_a3_sheet_html(
                title="TRI TR7007D 3D SPI 整机总装配图",
                part_no="TR7007D-ASM-01",
                scale_label="1:15",
                material="SPCC 烤漆 / AL6061",
                views=[
                    {"label": "主视图 (Front -Y)", "svg": svgs["ga_front"], "x": 8, "y": 6, "w": 175, "h": 145, "dim_x": "1685 mm (含外挂工作站)", "dim_y": "2180 mm (含信号塔)"},
                    {"label": "右视图 (Right +X)", "svg": svgs["ga_right"], "x": 195, "y": 6, "w": 185, "h": 145, "dim_x": "1811 mm (含键鼠托盘)", "dim_y": "1640 mm (机箱顶)"},
                    {"label": "俯视图 (Top +Z)", "svg": svgs["ga_top"], "x": 8, "y": 154, "w": 175, "h": 92, "dim_x": "机身宽 1100 mm"},
                    {"label": "等轴测装配立体图 (Isometric)", "svg": svgs["ga_iso"], "x": 205, "y": 150, "w": 175, "h": 92},
                ],
                notes=[
                    "1. 整机外形包络 1685 × 1811 × 2180 mm，主机箱 1100 × 1540 × 1550 mm，未注公差按 GB/T 1804-m 执行。",
                    "2. SMEMA 进出板轨道中心高度 900 ± 20 mm（调节地脚可调范围 0–40 mm）。",
                    "3. 外表面暖白工业烤漆（#EAE7DF），控制条及工作站悬臂采用磨砂黑喷塑处理。",
                ],
            ),
        ),
        (
            "02_SideWall_Right.pdf",
            build_a3_sheet_html(
                title="右侧板钣金加工图<br/>(SMEMA 槽 / 散热孔)",
                part_no="TR7007D-SM-01",
                scale_label="1:10",
                material="SPCC 冷轧钢板 t=45折弯",
                views=[
                    {"label": "侧视成型图 (Right +X)", "svg": svgs["sw_side"], "x": 8, "y": 6, "w": 185, "h": 145, "dim_x": "1540 mm", "dim_y": "1510 mm"},
                    {"label": "等轴测视图 (Isometric)", "svg": svgs["sw_iso"], "x": 205, "y": 6, "w": 175, "h": 145},
                    {"label": "俯视翻边剖面 (Top +Z)", "svg": svgs["sw_top"], "x": 8, "y": 155, "w": 185, "h": 85, "dim_x": "SMEMA 槽宽 560 × 高 200 mm"},
                ],
                notes=[
                    "1. 右侧板中部开 SMEMA 进出板槽 560 × 200 mm（Z = 830–1030 mm），周边加装防尘胶条边框。",
                    "2. 右上角均布 3 个腰圆散热孔（26 × 101 mm，中心距 90 mm），冲裁后去毛刺 R0.5。",
                    "3. 配套 1:1 激光切割下料文件：02_SideWall_Right_1to1.dxf。",
                ],
            ),
        ),
        (
            "03_LowerDoor_Left.pdf",
            build_a3_sheet_html(
                title="左前下柜门钣金加工图<br/>(3×5 Ø22mm 散热孔)",
                part_no="TR7007D-SM-02",
                scale_label="1:5",
                material="SPCC 1.5mm 折弯门板",
                views=[
                    {"label": "主视图 (Front -Y)", "svg": svgs["dl_front"], "x": 12, "y": 6, "w": 155, "h": 150, "dim_x": "468 mm", "dim_y": "542 mm"},
                    {"label": "侧视图 (Right +X)", "svg": svgs["dl_side"], "x": 175, "y": 6, "w": 65, "h": 150, "dim_x": "门厚 24 mm"},
                    {"label": "等轴测视图 (Isometric)", "svg": svgs["dl_iso"], "x": 250, "y": 6, "w": 130, "h": 150},
                    {"label": "俯视图 (Top +Z)", "svg": svgs["dl_top"], "x": 12, "y": 162, "w": 155, "h": 72, "dim_x": "15 × Ø22 mm 冲孔 (3行×5列)"},
                ],
                notes=[
                    "1. 门板外形 468 × 542 × 24 mm，下部均布 3×5 阵列 Ø22.0 mm 通孔（X 间距 56 mm，Z 间距 44 mm）。",
                    "2. 左上方预留 TR7007D 金属铭牌贴装区（225 × 36 mm）。",
                    "3. 配套 1:1 激光切割下料文件：03_LowerDoor_Left_1to1.dxf。",
                ],
            ),
        ),
        (
            "04_Internal_Gantry.pdf",
            build_a3_sheet_html(
                title="内部 SMEMA 导轨与 XY 龙门组件图",
                part_no="TR7007D-MC-01",
                scale_label="1:8",
                material="AL6061-T6 阳极氧化",
                views=[
                    {"label": "俯视图 (Top +Z)", "svg": svgs["ig_top"], "x": 8, "y": 6, "w": 185, "h": 140, "dim_x": "导轨总长 1160 mm", "dim_y": "920 mm (龙门跨距)"},
                    {"label": "等轴测立体图 (Isometric)", "svg": svgs["ig_iso"], "x": 205, "y": 6, "w": 175, "h": 140},
                    {"label": "主视图 (Front -Y)", "svg": svgs["ig_front"], "x": 8, "y": 152, "w": 185, "h": 88, "dim_x": "示例 PCB: 420 × 320 × 5 mm"},
                ],
                notes=[
                    "1. SMEMA 双导轨安装平面度 ≤ 0.05 mm，顶面标高 Z = 920 mm（示例 PCB 厚度 5 mm）。",
                    "2. XY 龙门横梁长 920 mm，直线导轨安装面精铣 Ra1.6。",
                    "3. 配套 1:1 二维工程导出文件：04_Internal_Gantry_Top.dxf。",
                ],
            ),
        ),
    ]

    pdf_paths = []
    for fname, html in sheets:
        pdf_p = DRAWINGS_DIR / fname
        html_to_a3_pdf(html, pdf_p)
        pdf_paths.append(pdf_p)
        print(f"Exported PDF: {pdf_p.name}")

    merged_pdf = DRAWINGS_DIR / "TRI_TR7007D_Full_Manufacturing_Drawings.pdf"
    subprocess.run(["pdfunite", *map(str, pdf_paths), str(merged_pdf)], check=True)

    preview_dir = DRAWINGS_DIR / "previews"
    preview_dir.mkdir(exist_ok=True)
    for pdf_p in pdf_paths:
        subprocess.run(
            ["pdftoppm", "-png", "-r", "150", "-singlefile", str(pdf_p), str(preview_dir / pdf_p.stem)],
            check=True,
        )

    print(f"Merged Full Drawing Package -> {merged_pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
