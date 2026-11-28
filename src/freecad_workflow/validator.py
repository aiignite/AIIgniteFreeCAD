"""Numerical & geometric validation engine for FreeCAD models.

Addresses the key Antigravity/Gemini failure mode documented in community benchmarks:
visual screenshots can look plausible while geometry has unintended over-cuts,
thin walls, multiple solids, or volume drift.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ValidationSpec:
    """Target geometric assertions for a parametric FreeCAD model."""

    expected_solids: int = 1
    require_valid_shape: bool = True
    require_closed: bool = True
    expected_volume_mm3: float | None = None
    volume_tolerance_pct: float = 0.5
    expected_bbox_mm: tuple[float, float, float] | None = None
    bbox_tolerance_mm: float = 0.05
    min_wall_thickness_mm: float | None = None
    expected_hole_count: int | None = None
    expected_hole_diameter_mm: float | None = None
    hole_diameter_tolerance_mm: float = 0.05

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ValidationSpec":
        bbox = data.get("expected_bbox_mm")
        return cls(
            expected_solids=int(data.get("expected_solids", 1)),
            require_valid_shape=bool(data.get("require_valid_shape", True)),
            require_closed=bool(data.get("require_closed", True)),
            expected_volume_mm3=(
                float(data["expected_volume_mm3"])
                if data.get("expected_volume_mm3") is not None
                else None
            ),
            volume_tolerance_pct=float(data.get("volume_tolerance_pct", 0.5)),
            expected_bbox_mm=(
                (float(bbox[0]), float(bbox[1]), float(bbox[2])) if bbox is not None else None
            ),
            bbox_tolerance_mm=float(data.get("bbox_tolerance_mm", 0.05)),
            min_wall_thickness_mm=(
                float(data["min_wall_thickness_mm"])
                if data.get("min_wall_thickness_mm") is not None
                else None
            ),
            expected_hole_count=(
                int(data["expected_hole_count"])
                if data.get("expected_hole_count") is not None
                else None
            ),
            expected_hole_diameter_mm=(
                float(data["expected_hole_diameter_mm"])
                if data.get("expected_hole_diameter_mm") is not None
                else None
            ),
            hole_diameter_tolerance_mm=float(data.get("hole_diameter_tolerance_mm", 0.05)),
        )

    @classmethod
    def load(cls, path: str | Path) -> "ValidationSpec":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True)
class GeometryMetrics:
    """Measured numerical geometry properties extracted from a FreeCAD shape."""

    object_name: str
    solid_count: int
    is_valid: bool
    is_closed: bool
    volume_mm3: float
    bbox_mm: tuple[float, float, float]
    min_wall_thickness_mm: float | None = None
    cylindrical_hole_diameters_mm: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class CheckResult:
    """Outcome of a single numerical assertion."""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ValidationReport:
    """Structured pass/fail report across all configured geometric checks."""

    object_name: str
    passed: bool
    checks: list[CheckResult]
    metrics: GeometryMetrics

    def to_dict(self) -> dict[str, Any]:
        return {
            "object_name": self.object_name,
            "passed": self.passed,
            "checks": [
                {"name": c.name, "passed": c.passed, "detail": c.detail} for c in self.checks
            ],
            "metrics": {
                "solid_count": self.metrics.solid_count,
                "is_valid": self.metrics.is_valid,
                "is_closed": self.metrics.is_closed,
                "volume_mm3": round(self.metrics.volume_mm3, 4),
                "bbox_mm": [round(v, 4) for v in self.metrics.bbox_mm],
                "min_wall_thickness_mm": self.metrics.min_wall_thickness_mm,
                "cylindrical_hole_diameters_mm": [
                    round(d, 4) for d in self.metrics.cylindrical_hole_diameters_mm
                ],
            },
        }


def evaluate_metrics(metrics: GeometryMetrics, spec: ValidationSpec) -> ValidationReport:
    """Compare measured FreeCAD geometry metrics against a ValidationSpec."""
    checks: list[CheckResult] = []

    checks.append(
        CheckResult(
            name="solid_count",
            passed=metrics.solid_count == spec.expected_solids,
            detail=f"measured={metrics.solid_count}, expected={spec.expected_solids}",
        )
    )

    if spec.require_valid_shape:
        checks.append(
            CheckResult(
                name="shape_valid",
                passed=metrics.is_valid,
                detail=f"isValid={metrics.is_valid}",
            )
        )

    if spec.require_closed:
        checks.append(
            CheckResult(
                name="shape_closed",
                passed=metrics.is_closed,
                detail=f"isClosed={metrics.is_closed}",
            )
        )

    if spec.expected_volume_mm3 is not None:
        if spec.expected_volume_mm3 <= 0:
            raise ValueError("expected_volume_mm3 must be positive")
        diff_pct = (
            abs(metrics.volume_mm3 - spec.expected_volume_mm3) / spec.expected_volume_mm3 * 100.0
        )
        checks.append(
            CheckResult(
                name="volume_mm3",
                passed=diff_pct <= spec.volume_tolerance_pct,
                detail=(
                    f"measured={metrics.volume_mm3:.3f}, expected={spec.expected_volume_mm3:.3f}, "
                    f"diff={diff_pct:.3f}% (tol={spec.volume_tolerance_pct:.3f}%)"
                ),
            )
        )

    if spec.expected_bbox_mm is not None:
        axes = ("X", "Y", "Z")
        deltas = [abs(m - e) for m, e in zip(metrics.bbox_mm, spec.expected_bbox_mm)]
        passed_bbox = all(d <= spec.bbox_tolerance_mm for d in deltas)
        detail = ", ".join(
            f"{axis}: {m:.3f} vs {e:.3f} (err={d:.4f})"
            for axis, m, e, d in zip(axes, metrics.bbox_mm, spec.expected_bbox_mm, deltas)
        )
        checks.append(
            CheckResult(
                name="bbox_mm",
                passed=passed_bbox,
                detail=f"{detail} (tol={spec.bbox_tolerance_mm}mm)",
            )
        )

    if spec.min_wall_thickness_mm is not None:
        if metrics.min_wall_thickness_mm is None:
            checks.append(
                CheckResult(
                    name="min_wall_thickness_mm",
                    passed=False,
                    detail="min_wall_thickness_mm was not measured",
                )
            )
        else:
            checks.append(
                CheckResult(
                    name="min_wall_thickness_mm",
                    passed=metrics.min_wall_thickness_mm >= spec.min_wall_thickness_mm,
                    detail=(
                        f"measured={metrics.min_wall_thickness_mm:.3f}mm, "
                        f"min_required={spec.min_wall_thickness_mm:.3f}mm"
                    ),
                )
            )

    if spec.expected_hole_count is not None:
        measured_count = len(metrics.cylindrical_hole_diameters_mm)
        checks.append(
            CheckResult(
                name="hole_count",
                passed=measured_count == spec.expected_hole_count,
                detail=f"measured={measured_count}, expected={spec.expected_hole_count}",
            )
        )

    if spec.expected_hole_diameter_mm is not None:
        diams = metrics.cylindrical_hole_diameters_mm
        if not diams:
            checks.append(
                CheckResult(
                    name="hole_diameter_mm",
                    passed=False,
                    detail="no cylindrical hole faces detected",
                )
            )
        else:
            max_err = max(abs(d - spec.expected_hole_diameter_mm) for d in diams)
            checks.append(
                CheckResult(
                    name="hole_diameter_mm",
                    passed=max_err <= spec.hole_diameter_tolerance_mm,
                    detail=(
                        f"diameters={[round(d, 3) for d in diams]}, "
                        f"expected={spec.expected_hole_diameter_mm}±{spec.hole_diameter_tolerance_mm}mm"
                    ),
                )
            )

    return ValidationReport(
        object_name=metrics.object_name,
        passed=all(c.passed for c in checks),
        checks=checks,
        metrics=metrics,
    )


def generate_freecad_validation_code(
    object_name: str,
    spec: ValidationSpec,
    doc_name: str | None = None,
) -> str:
    """Return a self-contained FreeCAD Python snippet to run inside freecad-mcp execute_code."""
    spec_json = json.dumps(
        {
            "expected_solids": spec.expected_solids,
            "require_valid_shape": spec.require_valid_shape,
            "require_closed": spec.require_closed,
            "expected_volume_mm3": spec.expected_volume_mm3,
            "volume_tolerance_pct": spec.volume_tolerance_pct,
            "expected_bbox_mm": list(spec.expected_bbox_mm) if spec.expected_bbox_mm else None,
            "bbox_tolerance_mm": spec.bbox_tolerance_mm,
            "expected_hole_count": spec.expected_hole_count,
            "expected_hole_diameter_mm": spec.expected_hole_diameter_mm,
            "hole_diameter_tolerance_mm": spec.hole_diameter_tolerance_mm,
        },
        ensure_ascii=False,
    )
    doc_lookup = (
        f"FreeCAD.getDocument({doc_name!r})" if doc_name else "FreeCAD.ActiveDocument"
    )
    return f"""import json
import FreeCAD

doc = {doc_lookup}
assert doc is not None, "No active FreeCAD document"
obj = doc.getObject({object_name!r})
assert obj is not None, f"Object {object_name!r} not found"
shape = obj.Shape
bb = shape.BoundBox

# Detect internal cylindrical faces (holes) via outward normal pointing toward cylinder axis
hole_diameters = []
for face in shape.Faces:
    surf = getattr(face, "Surface", None)
    if surf is not None and surf.__class__.__name__ == "Cylinder":
        u0, u1, v0, v1 = face.ParameterRange
        um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
        pt = face.valueAt(um, vm)
        axis = surf.Axis
        radial = (pt - surf.Center) - axis.multiply((pt - surf.Center).dot(axis))
        if face.normalAt(um, vm).dot(radial) < 0:
            hole_diameters.append(round(2.0 * float(surf.Radius), 4))

spec = json.loads({spec_json!r})
metrics = {{
    "object_name": obj.Name,
    "solid_count": len(shape.Solids),
    "is_valid": bool(shape.isValid()),
    "is_closed": bool(shape.isClosed()),
    "volume_mm3": round(float(shape.Volume), 4),
    "bbox_mm": [round(float(bb.XLength), 4), round(float(bb.YLength), 4), round(float(bb.ZLength), 4)],
    "cylindrical_hole_diameters_mm": sorted(hole_diameters),
}}

errors = []
if metrics["solid_count"] != spec["expected_solids"]:
    errors.append(f"solid_count={{metrics['solid_count']}} != {{spec['expected_solids']}}")
if spec["require_valid_shape"] and not metrics["is_valid"]:
    errors.append("shape.isValid() is False")
if spec["require_closed"] and not metrics["is_closed"]:
    errors.append("shape.isClosed() is False")
if spec["expected_volume_mm3"] is not None:
    diff_pct = abs(metrics["volume_mm3"] - spec["expected_volume_mm3"]) / spec["expected_volume_mm3"] * 100.0
    if diff_pct > spec["volume_tolerance_pct"]:
        errors.append(f"volume={{metrics['volume_mm3']}} diff={{diff_pct:.3f}}% > {{spec['volume_tolerance_pct']}}%")
if spec["expected_bbox_mm"] is not None:
    for axis, m, e in zip(("X", "Y", "Z"), metrics["bbox_mm"], spec["expected_bbox_mm"]):
        if abs(m - e) > spec["bbox_tolerance_mm"]:
            errors.append(f"bbox_{{axis}}={{m}} vs {{e}} (tol={{spec['bbox_tolerance_mm']}})")
if spec["expected_hole_count"] is not None and len(hole_diameters) != spec["expected_hole_count"]:
    errors.append(f"hole_count={{len(hole_diameters)}} != {{spec['expected_hole_count']}}")
if spec["expected_hole_diameter_mm"] is not None:
    if not hole_diameters:
        errors.append("no cylindrical holes detected")
    else:
        for d in hole_diameters:
            if abs(d - spec["expected_hole_diameter_mm"]) > spec["hole_diameter_tolerance_mm"]:
                errors.append(f"hole_diameter={{d}} vs {{spec['expected_hole_diameter_mm']}}")

report = {{"passed": len(errors) == 0, "errors": errors, "metrics": metrics}}
print("VALIDATION_REPORT_JSON:" + json.dumps(report, ensure_ascii=False))
"""
