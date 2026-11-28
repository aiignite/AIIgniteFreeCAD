"""Antigravity + FreeCAD parametric 3D design workflow toolkit."""

from .backup import BackupRecord, backup_fcstd, list_backups, prune_backups, restore_fcstd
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
from .drawing import (
    DrawingLayout,
    HoleArraySummary,
    HoleFeature,
    PartClass,
    classify_part,
    cluster_holes,
    compute_first_angle_layout,
    generate_part_drawing_package,
    verify_drawing_layout,
)
from .parametric import ParameterEntry, ParameterTable
from .rpc_client import FreeCADRPCClient, RPCStatus
from .validator import GeometryMetrics, ValidationReport, ValidationSpec, evaluate_metrics

__all__ = [
    "BackupRecord",
    "DrawingLayout",
    "FreeCADRPCClient",
    "GeometryMetrics",
    "HoleArraySummary",
    "HoleFeature",
    "ParameterEntry",
    "ParameterTable",
    "PartClass",
    "RPCStatus",
    "ValidationReport",
    "ValidationSpec",
    "backup_fcstd",
    "classify_part",
    "cluster_holes",
    "compute_first_angle_layout",
    "evaluate_metrics",
    "generate_part_drawing_package",
    "list_backups",
    "prune_backups",
    "restore_fcstd",
    "verify_drawing_layout",
]
