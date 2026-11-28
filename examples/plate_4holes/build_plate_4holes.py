"""Benchmark 1: Parametric 60x40x5mm plate with four 5mm corner holes (6mm from edges).

Run directly inside FreeCAD (via freecad-mcp `execute_code`) to verify:
- Spreadsheet-driven parametric dimensions (Params sheet + aliases)
- Single valid closed solid
- Exact volume: 12000 - 4 * pi * 2.5^2 * 5 = 11607.3009 mm^3
- 4 cylindrical holes of diameter 5.0 mm
"""

import json
import math
import FreeCAD
import Part

DOC_NAME = "Plate4Holes"
if DOC_NAME in FreeCAD.listDocuments():
    FreeCAD.closeDocument(DOC_NAME)

doc = FreeCAD.newDocument(DOC_NAME)

# 1. Create Spreadsheet with aliases (Parametric-first)
sheet = doc.addObject("Spreadsheet::Sheet", "Params")
params = [
    ("length", "60 mm", "板材总长度"),
    ("width", "40 mm", "板材总宽度"),
    ("thickness", "5 mm", "板材厚度"),
    ("hole_diameter", "5 mm", "四角通孔直径"),
    ("edge_offset", "6 mm", "孔心距边距离"),
]
sheet.set("A1", "Alias")
sheet.set("B1", "Value")
sheet.set("C1", "Description")
for idx, (alias, expr, desc) in enumerate(params, start=2):
    sheet.set(f"A{idx}", alias)
    sheet.set(f"B{idx}", expr)
    sheet.setAlias(f"B{idx}", alias)
    sheet.set(f"C{idx}", desc)

doc.recompute()

# 2. Base plate driven by Spreadsheet expressions
plate = doc.addObject("Part::Box", "BasePlate")
plate.setExpression("Length", "Params.length")
plate.setExpression("Width", "Params.width")
plate.setExpression("Height", "Params.thickness")

# 3. Four corner through-holes driven by Spreadsheet expressions
hole_specs = [
    ("Hole_FL", "Params.edge_offset", "Params.edge_offset"),
    ("Hole_FR", "Params.length - Params.edge_offset", "Params.edge_offset"),
    ("Hole_RL", "Params.edge_offset", "Params.width - Params.edge_offset"),
    ("Hole_RR", "Params.length - Params.edge_offset", "Params.width - Params.edge_offset"),
]

holes = []
for name, x_expr, y_expr in hole_specs:
    cyl = doc.addObject("Part::Cylinder", name)
    cyl.setExpression("Radius", "Params.hole_diameter / 2")
    cyl.setExpression("Height", "Params.thickness + 2 mm")
    cyl.setExpression("Placement.Base.x", x_expr)
    cyl.setExpression("Placement.Base.y", y_expr)
    cyl.Placement.Base.z = -1.0
    holes.append(cyl)

holes_union = doc.addObject("Part::MultiFuse", "CornerHoles")
holes_union.Shapes = holes

final_part = doc.addObject("Part::Cut", "PlateWithHoles")
final_part.Base = plate
final_part.Tool = holes_union

doc.recompute()

# 4. Numerical verification (never rely on screenshots alone)
shape = final_part.Shape
bb = shape.BoundBox
expected_volume = 60.0 * 40.0 * 5.0 - 4.0 * math.pi * (2.5**2) * 5.0
volume_diff_pct = abs(shape.Volume - expected_volume) / expected_volume * 100.0

hole_diams = []
for f in shape.Faces:
    surf = getattr(f, "Surface", None)
    if surf is not None and surf.__class__.__name__ == "Cylinder":
        u0, u1, v0, v1 = f.ParameterRange
        um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
        pt = f.valueAt(um, vm)
        axis = surf.Axis
        radial = (pt - surf.Center) - axis.multiply((pt - surf.Center).dot(axis))
        if f.normalAt(um, vm).dot(radial) < 0:
            hole_diams.append(round(2.0 * float(surf.Radius), 4))
hole_diams.sort()

report = {
    "passed": (
        len(shape.Solids) == 1
        and bool(shape.isValid())
        and bool(shape.isClosed())
        and volume_diff_pct <= 0.05
        and len(hole_diams) == 4
        and all(abs(d - 5.0) <= 0.02 for d in hole_diams)
    ),
    "solid_count": len(shape.Solids),
    "is_valid": bool(shape.isValid()),
    "is_closed": bool(shape.isClosed()),
    "volume_mm3": round(float(shape.Volume), 4),
    "expected_volume_mm3": round(expected_volume, 4),
    "volume_diff_pct": round(volume_diff_pct, 5),
    "bbox_mm": [round(bb.XLength, 4), round(bb.YLength, 4), round(bb.ZLength, 4)],
    "hole_diameters_mm": hole_diams,
}
print("VALIDATION_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
