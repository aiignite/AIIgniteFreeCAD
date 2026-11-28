"""Step-by-step parametric FreeCAD builder for TRI TR7007D 3D SPI.

Coordinate system (FreeCAD Z-up, mm):
  - Origin (0, 0, 0): Floor center directly beneath machine chassis
  - +X: Right (workstation arm & signal tower side)
  - -Y: Front (operator side, directly visible in FreeCAD Front View)
  - +Y: Rear
  - +Z: Up

Run via:
  PYTHONPATH=src python3 models/tri_tr7007d/build_tr7007d.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.backup import backup_fcstd  # noqa: E402
from freecad_workflow.parametric import ParameterTable  # noqa: E402
from freecad_workflow.rpc_client import FreeCADRPCClient  # noqa: E402

MODEL_DIR = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output"
DOC_NAME = "TRI_TR7007D_3D_SPI"


def _run_step(client: FreeCADRPCClient, title: str, code: str) -> dict:
    print(f"\n==> {title}")
    res = client.execute_code(code)
    if not res.get("success"):
        raise RuntimeError(f"Step failed ({title}): {res}")
    msg = res.get("message", "").strip()
    print(msg)
    for line in msg.splitlines():
        if "STEP_REPORT_JSON:" in line:
            payload = line.split("STEP_REPORT_JSON:", 1)[1].strip()
            data = json.loads(payload)
            if not data.get("passed", False):
                raise RuntimeError(f"Validation failed in {title}: {data}")
            return data
    return {}


def build_step1_params_and_feet() -> str:
    table = ParameterTable.load(MODEL_DIR / "params.json")
    sheet_code = table.to_freecad_snippet(doc_var="doc")
    return f"""
import json, FreeCAD, Part

DOC_NAME = {DOC_NAME!r}
if DOC_NAME in FreeCAD.listDocuments():
    FreeCAD.closeDocument(DOC_NAME)
doc = FreeCAD.newDocument(DOC_NAME)

{sheet_code}

# Helper palette (RGB 0..1)
def set_color(obj, rgb, transparency=0):
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.Transparency = transparency

# Step 1: Four heavy-duty leveling feet (Z = 0..90mm)
feet_grp = doc.addObject("App::DocumentObjectGroup", "LevelingFeet")
foot_coords = [(-455.0, -640.0), (455.0, -640.0), (-455.0, 640.0), (455.0, 640.0)]
shapes = []
for idx, (fx, fy) in enumerate(foot_coords, start=1):
    pad = Part.makeCylinder(60.0, 15.0, FreeCAD.Vector(fx, fy, 0.0))
    dish = Part.makeCone(55.0, 28.0, 26.0, FreeCAD.Vector(fx, fy, 15.0))
    nut = Part.makeCylinder(18.0, 14.0, FreeCAD.Vector(fx, fy, 51.0))
    bolt = Part.makeCylinder(11.0, 55.0, FreeCAD.Vector(fx, fy, 41.0))
    foot_solid = pad.fuse(dish).fuse(bolt).fuse(nut)
    obj = doc.addObject("Part::Feature", f"LevelingFoot_{{idx}}")
    obj.Shape = foot_solid
    set_color(obj, (0.20, 0.22, 0.25))
    feet_grp.addObject(obj)
    shapes.append(foot_solid)

doc.recompute()
comp = Part.makeCompound(shapes)
bb = comp.BoundBox
report = {{
    "passed": all(s.isValid() and s.isClosed() for s in shapes) and abs(bb.ZMin) < 0.1 and abs(bb.ZMax - 96.0) < 1.0,
    "count": len(shapes),
    "bbox_mm": [round(bb.XLength, 2), round(bb.YLength, 2), round(bb.ZLength, 2)],
    "z_range": [round(bb.ZMin, 2), round(bb.ZMax, 2)],
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def build_step2_chassis() -> str:
    return f"""
import json, FreeCAD, Part

doc = FreeCAD.getDocument({DOC_NAME!r})
def set_color(obj, rgb, transparency=0):
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.Transparency = transparency

def add_box(parent, name, l, w, h, x, y, z, color):
    obj = doc.addObject("Part::Box", name)
    obj.Length = l
    obj.Width = w
    obj.Height = h
    obj.Placement.Base = FreeCAD.Vector(x, y, z)
    set_color(obj, color)
    parent.addObject(obj)
    return obj

chassis_grp = doc.addObject("App::DocumentObjectGroup", "Chassis")
BODY_COLOR = (0.92, 0.91, 0.87)   # Warm off-white #eae7df
DARK_COLOR = (0.11, 0.12, 0.13)   # Matte black #1b1d21

# Parametric base structural pan, rear wall, and top roof (expressions bound to Params)
floor_pan = add_box(chassis_grp, "ChassisFloorPan", 1100, 1540, 40, -550, -770, 90, BODY_COLOR)
floor_pan.setExpression("Length", "Params.body_width")
floor_pan.setExpression("Width", "Params.body_depth")
floor_pan.setExpression("Placement.Base.x", "-Params.body_width / 2")
floor_pan.setExpression("Placement.Base.y", "-Params.body_depth / 2")
floor_pan.setExpression("Placement.Base.z", "Params.foot_height")

rear_wall = add_box(chassis_grp, "ChassisRearWall", 1100, 45, 1510, -550, 725, 130, BODY_COLOR)
rear_wall.setExpression("Length", "Params.body_width")
rear_wall.setExpression("Width", "Params.wall_thickness")
rear_wall.setExpression("Placement.Base.x", "-Params.body_width / 2")
rear_wall.setExpression("Placement.Base.y", "Params.body_depth / 2 - Params.wall_thickness")

top_roof = add_box(chassis_grp, "ChassisTopRoof", 1100, 1405, 42, -550, -635, 1598, BODY_COLOR)
top_roof.setExpression("Length", "Params.body_width")
top_roof.setExpression("Width", "Params.body_depth - Params.front_chamfer_y")
top_roof.setExpression("Placement.Base.x", "-Params.body_width / 2")

# Left & Right side walls with genuine SMEMA PCB conveyor slots (Y: -340..+220, Z: 830..1030)
for side_name, side in [("Left", -1), ("Right", 1)]:
    x0 = -550.0 if side < 0 else 505.0
    low = Part.makeBox(45.0, 1540.0, 700.0, FreeCAD.Vector(x0, -770.0, 130.0))
    up_rear = Part.makeBox(45.0, 1405.0, 610.0, FreeCAD.Vector(x0, -635.0, 1030.0))
    up_front = Part.makeBox(45.0, 135.0, 490.0, FreeCAD.Vector(x0, -770.0, 1030.0))
    rear_p = Part.makeBox(45.0, 550.0, 200.0, FreeCAD.Vector(x0, 220.0, 830.0))
    front_p = Part.makeBox(45.0, 430.0, 200.0, FreeCAD.Vector(x0, -770.0, 830.0))
    wall_shape = low.fuse(up_rear).fuse(up_front).fuse(rear_p).fuse(front_p)

    # Cut 3 vertical oval ventilation slots on the upper-right side panel
    if side > 0:
        for i in range(3):
            yc = -450.0 + i * 90.0
            slot_box = Part.makeBox(16.0, 26.0, 75.0, FreeCAD.Vector(540.0, yc - 13.0, 1402.5))
            top_c = Part.makeCylinder(13.0, 16.0, FreeCAD.Vector(540.0, yc, 1477.5), FreeCAD.Vector(1, 0, 0))
            bot_c = Part.makeCylinder(13.0, 16.0, FreeCAD.Vector(540.0, yc, 1402.5), FreeCAD.Vector(1, 0, 0))
            wall_shape = wall_shape.cut(slot_box.fuse(top_c).fuse(bot_c))

    wall_obj = doc.addObject("Part::Feature", f"SideWall_{{side_name}}")
    wall_obj.Shape = wall_shape
    set_color(wall_obj, BODY_COLOR)
    chassis_grp.addObject(wall_obj)

    # Conveyor slot dark bezel frame + SMEMA port
    bx = -556.0 if side < 0 else 546.0
    b_top = Part.makeBox(10.0, 590.0, 16.0, FreeCAD.Vector(bx, -355.0, 1027.0))
    b_bot = Part.makeBox(10.0, 590.0, 16.0, FreeCAD.Vector(bx, -355.0, 817.0))
    b_frt = Part.makeBox(10.0, 16.0, 226.0, FreeCAD.Vector(bx, -355.0, 817.0))
    b_rer = Part.makeBox(10.0, 16.0, 226.0, FreeCAD.Vector(bx, 219.0, 817.0))
    smema = Part.makeBox(18.0, 90.0, 55.0, FreeCAD.Vector(-562.0 if side < 0 else 544.0, 75.0, 712.5))
    bezel_obj = doc.addObject("Part::Feature", f"ConveyorSlotBezel_{{side_name}}")
    bezel_obj.Shape = b_top.fuse(b_bot).fuse(b_frt).fuse(b_rer).fuse(smema)
    set_color(bezel_obj, DARK_COLOR)
    chassis_grp.addObject(bezel_obj)

# Front left & right beveled vertical frame columns
def make_front_pillar(x_start):
    pts = [
        FreeCAD.Vector(x_start, -635.0, 90.0),
        FreeCAD.Vector(x_start, -770.0, 90.0),
        FreeCAD.Vector(x_start, -770.0, 1520.0),
        FreeCAD.Vector(x_start, -635.0, 1640.0),
        FreeCAD.Vector(x_start, -635.0, 90.0),
    ]
    wire = Part.makePolygon(pts)
    face = Part.Face(wire)
    return face.extrude(FreeCAD.Vector(74.0, 0.0, 0.0))

for name, xs in [("FrontPillar_Left", -550.0), ("FrontPillar_Right", 476.0)]:
    p_obj = doc.addObject("Part::Feature", name)
    p_obj.Shape = make_front_pillar(xs)
    set_color(p_obj, BODY_COLOR)
    chassis_grp.addObject(p_obj)

doc.recompute()
all_shapes = [o.Shape for o in chassis_grp.Group if hasattr(o, "Shape")]
comp = Part.makeCompound(all_shapes)
bb = comp.BoundBox
report = {{
    "passed": all(s.isValid() for s in all_shapes) and abs(bb.XLength - 1124.0) < 20.0 and abs(bb.YLength - 1540.0) < 5.0 and abs(bb.ZLength - 1550.0) < 5.0,
    "part_count": len(all_shapes),
    "bbox_mm": [round(bb.XLength, 2), round(bb.YLength, 2), round(bb.ZLength, 2)],
    "z_range": [round(bb.ZMin, 2), round(bb.ZMax, 2)],
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def build_step3_front_panels() -> str:
    return f"""
import json, FreeCAD, Part

doc = FreeCAD.getDocument({DOC_NAME!r})
def set_color(obj, rgb, transparency=0):
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.Transparency = transparency

DOOR_COLOR = (0.90, 0.89, 0.85)
DARK_COLOR = (0.11, 0.12, 0.13)
SILVER_COLOR = (0.76, 0.79, 0.82)
RED_COLOR = (0.86, 0.15, 0.15)
GREEN_COLOR = (0.13, 0.77, 0.37)
WHITE_COLOR = (0.95, 0.96, 0.98)

# 1. Front Upper Flip-Up Hood
hood_grp = doc.addObject("App::DocumentObjectGroup", "FrontHood")
hood_pts = [
    FreeCAD.Vector(-471.0, -635.0, 1635.0),
    FreeCAD.Vector(-471.0, -770.0, 1520.0),
    FreeCAD.Vector(-471.0, -770.0, 845.0),
    FreeCAD.Vector(-471.0, -730.0, 845.0),
    FreeCAD.Vector(-471.0, -730.0, 1505.0),
    FreeCAD.Vector(-471.0, -625.0, 1595.0),
    FreeCAD.Vector(-471.0, -635.0, 1635.0),
]
hood_solid = Part.Face(Part.makePolygon(hood_pts)).extrude(FreeCAD.Vector(942.0, 0.0, 0.0))
hood_obj = doc.addObject("Part::Feature", "UpperHoodPanel")
hood_obj.Shape = hood_solid
set_color(hood_obj, DOOR_COLOR)
hood_grp.addObject(hood_obj)

# Upper-right brushed silver TRI badge
badge = doc.addObject("Part::Box", "TRI_LogoBadge")
badge.Length, badge.Width, badge.Height = 145.0, 6.0, 108.0
badge.Placement.Base = FreeCAD.Vector(267.5, -776.0, 1376.0)
set_color(badge, SILVER_COLOR)
hood_grp.addObject(badge)

# Dual recessed black pull handles + centered silver clasp
for idx, hx in enumerate([-250.0, 250.0], start=1):
    h = doc.addObject("Part::Box", f"HoodHandle_{{idx}}")
    h.Length, h.Width, h.Height = 125.0, 14.0, 44.0
    h.Placement.Base = FreeCAD.Vector(hx - 62.5, -778.0, 878.0)
    set_color(h, DARK_COLOR)
    hood_grp.addObject(h)

clasp = doc.addObject("Part::Box", "HoodCenterClasp")
clasp.Length, clasp.Width, clasp.Height = 88.0, 12.0, 28.0
clasp.Placement.Base = FreeCAD.Vector(-44.0, -778.0, 833.0)
set_color(clasp, SILVER_COLOR)
hood_grp.addObject(clasp)

# 2. Front Mid Control Panel (Matte Black Strip)
ctrl_grp = doc.addObject("App::DocumentObjectGroup", "ControlPanel")
strip = doc.addObject("Part::Box", "ControlStrip")
strip.Length, strip.Width, strip.Height = 946.0, 32.0, 172.0
strip.Placement.Base = FreeCAD.Vector(-473.0, -770.0, 670.0)
set_color(strip, DARK_COLOR)
ctrl_grp.addObject(strip)

# Rotary main power switch (left)
sw_base = Part.makeCylinder(34.0, 16.0, FreeCAD.Vector(-320.0, -786.0, 756.0), FreeCAD.Vector(0, 1, 0))
sw_knob = Part.makeBox(14.0, 24.0, 44.0, FreeCAD.Vector(-327.0, -802.0, 734.0))
sw_obj = doc.addObject("Part::Feature", "MainPowerSwitch")
sw_obj.Shape = sw_base.fuse(sw_knob)
set_color(sw_obj, (0.20, 0.22, 0.25))
ctrl_grp.addObject(sw_obj)

# 3 backlit pushbuttons on white plate (center-left)
bp = doc.addObject("Part::Box", "PushButtonPlate")
bp.Length, bp.Width, bp.Height = 155.0, 12.0, 72.0
bp.Placement.Base = FreeCAD.Vector(-152.5, -780.0, 720.0)
set_color(bp, WHITE_COLOR)
ctrl_grp.addObject(bp)

for bname, bx, bcol in [
    ("Btn_Stop", -120.0, RED_COLOR),
    ("Btn_Start", -75.0, GREEN_COLOR),
    ("Btn_Reset", -30.0, WHITE_COLOR),
]:
    b = doc.addObject("Part::Box", bname)
    b.Length, b.Width, b.Height = 22.0, 14.0, 22.0
    b.Placement.Base = FreeCAD.Vector(bx - 11.0, -792.0, 751.0)
    set_color(b, bcol)
    ctrl_grp.addObject(b)

# Red mushroom-head Emergency Stop (E-Stop, center-right)
collar = Part.makeCylinder(50.0, 14.0, FreeCAD.Vector(200.0, -784.0, 756.0), FreeCAD.Vector(0, 1, 0))
stem = Part.makeCylinder(15.0, 26.0, FreeCAD.Vector(200.0, -806.0, 756.0), FreeCAD.Vector(0, 1, 0))
head = Part.makeCylinder(33.0, 18.0, FreeCAD.Vector(200.0, -820.0, 756.0), FreeCAD.Vector(0, 1, 0))
estop_obj = doc.addObject("Part::Feature", "EmergencyStop")
estop_obj.Shape = collar.fuse(stem).fuse(head)
set_color(estop_obj, RED_COLOR)
ctrl_grp.addObject(estop_obj)

# 3. Front Lower Double Cabinet Doors with real 3x5 circular ventilation holes
doors_grp = doc.addObject("App::DocumentObjectGroup", "LowerDoors")
for dname, x0, x_center in [("LowerDoor_Left", -471.0, -237.0), ("LowerDoor_Right", 3.0, 237.0)]:
    panel = Part.makeBox(468.0, 24.0, 542.0, FreeCAD.Vector(x0, -770.0, 121.0))
    holes = []
    for r in range(3):
        for c in range(5):
            hx = x_center + (c - 2) * 56.0
            hz = 212.0 + r * 44.0
            holes.append(Part.makeCylinder(11.0, 30.0, FreeCAD.Vector(hx, -773.0, hz), FreeCAD.Vector(0, 1, 0)))
    hole_union = holes[0].multiFuse(holes[1:])
    door_solid = panel.cut(hole_union)
    d_obj = doc.addObject("Part::Feature", dname)
    d_obj.Shape = door_solid
    set_color(d_obj, DOOR_COLOR)
    doors_grp.addObject(d_obj)

# TR7007D black nameplate on left door + silver flush latch on right door
np_obj = doc.addObject("Part::Box", "TR7007D_Nameplate")
np_obj.Length, np_obj.Width, np_obj.Height = 225.0, 6.0, 36.0
np_obj.Placement.Base = FreeCAD.Vector(-418.5, -776.0, 589.0)
set_color(np_obj, DARK_COLOR)
doors_grp.addObject(np_obj)

latch = doc.addObject("Part::Box", "RightDoorLatch")
latch.Length, latch.Width, latch.Height = 36.0, 16.0, 115.0
latch.Placement.Base = FreeCAD.Vector(31.0, -782.0, 344.5)
set_color(latch, SILVER_COLOR)
doors_grp.addObject(latch)

doc.recompute()
shapes = [o.Shape for grp in (hood_grp, ctrl_grp, doors_grp) for o in grp.Group if hasattr(o, "Shape")]
report = {{
    "passed": all(s.isValid() for s in shapes),
    "part_count": len(shapes),
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def build_step4_tower_and_workstation() -> str:
    return f"""
import json, math, FreeCAD, Part

doc = FreeCAD.getDocument({DOC_NAME!r})
def set_color(obj, rgb, transparency=0):
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.Transparency = transparency

DARK_COLOR = (0.11, 0.12, 0.13)
WHITE_POLE = (0.93, 0.94, 0.95)
SILVER_COLOR = (0.76, 0.79, 0.82)
SCREEN_BLUE = (0.15, 0.36, 0.65)
MOUSE_WHITE = (0.92, 0.92, 0.90)

# 1. Top 3-Color Signal Tower (520mm tall at X=+420, Y=-340, Z=1640)
tower_grp = doc.addObject("App::DocumentObjectGroup", "SignalTower")
tx, ty, tz = 420.0, -340.0, 1640.0

base_flange = Part.makeCone(38.0, 32.0, 22.0, FreeCAD.Vector(tx, ty, tz))
pole = Part.makeCylinder(11.0, 300.0, FreeCAD.Vector(tx, ty, tz + 10.0))
collar = Part.makeCone(24.0, 27.0, 26.0, FreeCAD.Vector(tx, ty, tz + 297.0))
cap = Part.makeCylinder(27.0, 28.0, FreeCAD.Vector(tx, ty, tz + 512.0))

pole_obj = doc.addObject("Part::Feature", "SignalTowerPole")
pole_obj.Shape = base_flange.fuse(pole).fuse(collar)
set_color(pole_obj, WHITE_POLE)
tower_grp.addObject(pole_obj)

for lname, z_off, col in [
    ("TowerLamp_Green", 324.0, (0.09, 0.64, 0.29)),
    ("TowerLamp_Yellow", 387.0, (0.92, 0.70, 0.03)),
    ("TowerLamp_Red", 450.0, (0.86, 0.15, 0.15)),
]:
    lamp = doc.addObject("Part::Feature", lname)
    lamp.Shape = Part.makeCylinder(27.0, 62.0, FreeCAD.Vector(tx, ty, tz + z_off))
    set_color(lamp, col, transparency=20)
    tower_grp.addObject(lamp)

cap_obj = doc.addObject("Part::Feature", "SignalTowerCap")
cap_obj.Shape = cap
set_color(cap_obj, WHITE_POLE)
tower_grp.addObject(cap_obj)

# 2. Right-Side Articulated Operator Workstation (Monitor + Keyboard/Mouse Tray)
ws_grp = doc.addObject("App::DocumentObjectGroup", "Workstation")

# Wall mount bracket + articulated arm + vertical joint
bracket = Part.makeBox(32.0, 120.0, 160.0, FreeCAD.Vector(546.0, -580.0, 980.0))
arm_seg = Part.makeBox(220.0, 45.0, 45.0, FreeCAD.Vector(555.0, -542.5, 1037.5))
arm_seg.rotate(FreeCAD.Vector(555.0, -520.0, 1060.0), FreeCAD.Vector(0, 0, 1), -42.0)
joint = Part.makeCylinder(26.0, 240.0, FreeCAD.Vector(710.0, -740.0, 1000.0))
vesa = Part.makeBox(90.0, 90.0, 90.0, FreeCAD.Vector(675.0, -830.0, 1155.0))
tray_post = Part.makeCylinder(20.0, 230.0, FreeCAD.Vector(710.0, -810.0, 940.0))

arm_obj = doc.addObject("Part::Feature", "WorkstationArm")
arm_obj.Shape = bracket.fuse(arm_seg).fuse(joint).fuse(vesa).fuse(tray_post)
set_color(arm_obj, DARK_COLOR)
ws_grp.addObject(arm_obj)

# Monitor housing + active display screen (center X=720, Y=-840, Z=1220)
mon = doc.addObject("Part::Box", "MonitorHousing")
mon.Length, mon.Width, mon.Height = 565.0, 28.0, 335.0
mon.Placement.Base = FreeCAD.Vector(720.0 - 282.5, -854.0, 1220.0 - 167.5)
set_color(mon, DARK_COLOR)
ws_grp.addObject(mon)

scr = doc.addObject("Part::Box", "MonitorScreen")
scr.Length, scr.Width, scr.Height = 532.0, 4.0, 299.0
scr.Placement.Base = FreeCAD.Vector(720.0 - 266.0, -856.0, 1225.0 - 149.5)
set_color(scr, SCREEN_BLUE)
ws_grp.addObject(scr)

# Keyboard & mouse tray (center X=780, Y=-920, Z=940)
tray = Part.makeBox(650.0, 230.0, 14.0, FreeCAD.Vector(780.0 - 325.0, -1035.0, 933.0))
lip = Part.makeBox(650.0, 12.0, 22.0, FreeCAD.Vector(780.0 - 325.0, -1041.0, 933.0))
tray_obj = doc.addObject("Part::Feature", "KeyboardTray")
tray_obj.Shape = tray.fuse(lip)
set_color(tray_obj, DARK_COLOR)
ws_grp.addObject(tray_obj)

kb = doc.addObject("Part::Box", "Keyboard")
kb.Length, kb.Width, kb.Height = 430.0, 145.0, 18.0
kb.Placement.Base = FreeCAD.Vector(705.0 - 215.0, -987.5, 947.0)
set_color(kb, (0.16, 0.18, 0.21))
ws_grp.addObject(kb)

mouse = doc.addObject("Part::Feature", "Mouse")
mouse_box = Part.makeBox(64.0, 106.0, 32.0, FreeCAD.Vector(973.0, -983.0, 947.0))
mouse.Shape = mouse_box.makeFillet(10.0, mouse_box.Edges)
set_color(mouse, MOUSE_WHITE)
ws_grp.addObject(mouse)

doc.recompute()
shapes = [o.Shape for grp in (tower_grp, ws_grp) for o in grp.Group if hasattr(o, "Shape")]
comp = Part.makeCompound(shapes)
bb = comp.BoundBox
report = {{
    "passed": all(s.isValid() for s in shapes) and abs(bb.ZMax - 2180.0) < 25.0,
    "part_count": len(shapes),
    "tower_top_z_mm": round(bb.ZMax, 2),
    "workstation_max_x_mm": round(bb.XMax, 2),
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def build_step5_internal_spi() -> str:
    return f"""
import json, FreeCAD, Part

doc = FreeCAD.getDocument({DOC_NAME!r})
def set_color(obj, rgb, transparency=0):
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.Transparency = transparency

DARK_FRAME = (0.20, 0.22, 0.26)
GRANITE = (0.16, 0.18, 0.21)
ALU_SILVER = (0.75, 0.78, 0.81)
CHROME = (0.85, 0.87, 0.90)
DARK_COLOR = (0.11, 0.12, 0.13)
PCB_GREEN = (0.07, 0.36, 0.21)
OPTICS_BLUE = (0.15, 0.39, 0.92)

int_grp = doc.addObject("App::DocumentObjectGroup", "Internal_SPI")

# 1. Lower Bay: Dividing Deck, 4U IPC Rack, 3 Servo Drives, Air Regulator
deck = doc.addObject("Part::Box", "ElectronicsDeck")
deck.Length, deck.Width, deck.Height = 1010.0, 1440.0, 35.0
deck.Placement.Base = FreeCAD.Vector(-505.0, -720.0, 662.5)
set_color(deck, DARK_FRAME)
int_grp.addObject(deck)

ipc = doc.addObject("Part::Box", "IPC_4U_Rack")
ipc.Length, ipc.Width, ipc.Height = 420.0, 540.0, 190.0
ipc.Placement.Base = FreeCAD.Vector(-430.0, -550.0, 145.0)
set_color(ipc, DARK_COLOR)
int_grp.addObject(ipc)

for i in range(3):
    sv = doc.addObject("Part::Box", f"ServoDrive_{{i+1}}")
    sv.Length, sv.Width, sv.Height = 88.0, 260.0, 280.0
    sv.Placement.Base = FreeCAD.Vector(76.0 + i * 115.0, -550.0, 280.0)
    set_color(sv, ALU_SILVER)
    int_grp.addObject(sv)

frl = doc.addObject("Part::Feature", "PneumaticFRL")
frl.Shape = Part.makeCylinder(28.0, 130.0, FreeCAD.Vector(-320.0, -520.0, 415.0))
set_color(frl, DARK_FRAME)
int_grp.addObject(frl)

# 2. Upper Optical Chamber: Granite Base + SMEMA Conveyor + PCB
granite = doc.addObject("Part::Box", "GraniteOpticalBase")
granite.Length, granite.Width, granite.Height = 960.0, 1240.0, 55.0
granite.Placement.Base = FreeCAD.Vector(-480.0, -640.0, 697.5)
set_color(granite, GRANITE)
int_grp.addObject(granite)

# Twin SMEMA Conveyor Rails (Y = -215mm and Y = +135mm, Z = 895mm)
rail_shapes = []
for ry in (-215.0, 135.0):
    rail_shapes.append(Part.makeBox(1160.0, 26.0, 42.0, FreeCAD.Vector(-580.0, ry - 13.0, 874.0)))
    rail_shapes.append(Part.makeBox(35.0, 35.0, 140.0, FreeCAD.Vector(-377.5, ry - 17.5, 740.0)))
    rail_shapes.append(Part.makeBox(35.0, 35.0, 140.0, FreeCAD.Vector(342.5, ry - 17.5, 740.0)))
conv_obj = doc.addObject("Part::Feature", "SMEMA_ConveyorRails")
conv_obj.Shape = rail_shapes[0].multiFuse(rail_shapes[1:])
set_color(conv_obj, ALU_SILVER)
int_grp.addObject(conv_obj)

# Parametric SMT PCB Board on conveyor
pcb = doc.addObject("Part::Box", "SMT_PCB_Board")
pcb.setExpression("Length", "Params.pcb_w")
pcb.setExpression("Width", "Params.pcb_d")
pcb.setExpression("Height", "Params.pcb_t")
pcb.setExpression("Placement.Base.x", "-Params.pcb_w / 2")
pcb.setExpression("Placement.Base.y", "-40 mm - Params.pcb_d / 2")
pcb.Placement.Base.z = 920.0
set_color(pcb, PCB_GREEN)
int_grp.addObject(pcb)

# 3. XY Gantry Platform (Y side rails + moving X bridge)
gantry_parts = []
for gx in (-430.0, 430.0):
    gantry_parts.append(Part.makeBox(55.0, 920.0, 420.0, FreeCAD.Vector(gx - 27.5, -480.0, 750.0)))
    gantry_parts.append(Part.makeBox(22.0, 880.0, 22.0, FreeCAD.Vector(gx - 11.0, -460.0, 1170.0)))
y_rails = doc.addObject("Part::Feature", "XYGantry_SideRails")
y_rails.Shape = gantry_parts[0].multiFuse(gantry_parts[1:])
set_color(y_rails, DARK_FRAME)
int_grp.addObject(y_rails)

bridge = doc.addObject("Part::Box", "XYGantry_Bridge")
bridge.Length, bridge.Width, bridge.Height = 920.0, 95.0, 105.0
bridge.Placement.Base = FreeCAD.Vector(-460.0, -87.5, 1197.5)
set_color(bridge, ALU_SILVER)
int_grp.addObject(bridge)

# 4. 3D Shadow-Free Optical Inspection Head (Camera + Telecentric Lens + Dual 28-deg Projectors)
ox, oy, oz = 0.0, -135.0, 1190.0
carriage = Part.makeBox(160.0, 35.0, 220.0, FreeCAD.Vector(ox - 80.0, oy + 5.0, oz - 60.0))
housing = Part.makeBox(145.0, 115.0, 160.0, FreeCAD.Vector(ox - 72.5, oy - 97.5, oz - 60.0))
camera = Part.makeBox(75.0, 75.0, 85.0, FreeCAD.Vector(ox - 37.5, oy - 77.5, oz + 100.0))
lens = Part.makeCylinder(24.0, 105.0, FreeCAD.Vector(ox, oy - 40.0, oz - 150.0))
ring = Part.makeTorus(38.0, 10.0, FreeCAD.Vector(ox, oy - 40.0, oz - 145.0))
head_solid = carriage.fuse(housing).fuse(camera).fuse(lens).fuse(ring)

for direction in (-1, 1):
    proj = Part.makeBox(44.0, 52.0, 72.0, FreeCAD.Vector(ox + direction * 88.0 - 22.0, oy - 66.0, oz - 91.0))
    proj.rotate(FreeCAD.Vector(ox + direction * 88.0, oy - 40.0, oz - 55.0), FreeCAD.Vector(0, 1, 0), -direction * 27.5)
    head_solid = head_solid.fuse(proj)

optics_obj = doc.addObject("Part::Feature", "OpticalHead_3DSPI")
optics_obj.Shape = head_solid
set_color(optics_obj, OPTICS_BLUE)
int_grp.addObject(optics_obj)

doc.recompute()
shapes = [o.Shape for o in int_grp.Group if hasattr(o, "Shape")]
report = {{
    "passed": all(s.isValid() for s in shapes),
    "part_count": len(shapes),
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def build_step6_validate_and_export(fcstd_path: Path, step_path: Path) -> str:
    return f"""
import json, FreeCAD, Part

doc = FreeCAD.getDocument({DOC_NAME!r})
doc.recompute()

shape_objs = [o for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]
invalid_objs = [o.Name for o in shape_objs if not o.Shape.isValid()]
all_shapes = [o.Shape for o in shape_objs]
total_comp = Part.makeCompound(all_shapes)
bb = total_comp.BoundBox
total_vol_cm3 = sum(float(s.Volume) for s in all_shapes) / 1000.0

# Export STEP & save FCStd
Part.export(shape_objs, {str(step_path)!r})
doc.saveAs({str(fcstd_path)!r})

# Fit isometric view if GUI is active
try:
    import FreeCADGui
    if FreeCADGui.ActiveDocument is not None:
        v = FreeCADGui.ActiveDocument.ActiveView
        v.viewIsometric()
        v.fitAll()
except Exception:
    pass

report = {{
    "passed": len(invalid_objs) == 0 and abs(bb.ZMin) < 1.0 and abs(bb.ZMax - 2180.0) < 30.0,
    "object_count": len(shape_objs),
    "invalid_objects": invalid_objs,
    "overall_bbox_mm": [round(bb.XLength, 2), round(bb.YLength, 2), round(bb.ZLength, 2)],
    "x_range_mm": [round(bb.XMin, 2), round(bb.XMax, 2)],
    "y_range_mm": [round(bb.YMin, 2), round(bb.YMax, 2)],
    "z_range_mm": [round(bb.ZMin, 2), round(bb.ZMax, 2)],
    "total_solid_volume_cm3": round(total_vol_cm3, 1),
    "fcstd_path": {str(fcstd_path)!r},
    "step_path": {str(step_path)!r},
}}
print("STEP_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fcstd_path = (OUT_DIR / f"{DOC_NAME}.FCStd").resolve()
    step_path = (OUT_DIR / f"{DOC_NAME}.step").resolve()

    if fcstd_path.exists():
        rec = backup_fcstd(fcstd_path, tag="pre_rebuild")
        print(f"Backed up existing model -> {rec.backup_path}")

    client = FreeCADRPCClient(timeout=30.0)
    status = client.probe()
    if not status.reachable:
        raise RuntimeError(status.detail)

    _run_step(client, "Step 1: Params Spreadsheet + 4 Leveling Feet", build_step1_params_and_feet())
    _run_step(client, "Step 2: Main Chassis Enclosure + SMEMA Slots", build_step2_chassis())
    _run_step(client, "Step 3: Front Upper Hood, Control Panel & Lower Doors", build_step3_front_panels())
    _run_step(client, "Step 4: Top 3-Color Signal Tower & Operator Workstation", build_step4_tower_and_workstation())
    _run_step(client, "Step 5: Internal 3D SPI (IPC, Conveyor, XY Gantry, Optics)", build_step5_internal_spi())
    final_report = _run_step(
        client,
        "Step 6: Full Numerical Validation + Export FCStd & STEP",
        build_step6_validate_and_export(fcstd_path, step_path),
    )

    print("\n=== TRI TR7007D BUILD COMPLETE ===")
    print(json.dumps(final_report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
