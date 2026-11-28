"""Antigravity + FreeCAD parametric 3D design workflow toolkit."""

from .backup import BackupRecord, backup_fcstd, list_backups, prune_backups, restore_fcstd
from .parametric import ParameterEntry, ParameterTable
from .rpc_client import FreeCADRPCClient, RPCStatus
from .validator import GeometryMetrics, ValidationReport, ValidationSpec, evaluate_metrics

__all__ = [
    "BackupRecord",
    "FreeCADRPCClient",
    "GeometryMetrics",
    "ParameterEntry",
    "ParameterTable",
    "RPCStatus",
    "ValidationReport",
    "ValidationSpec",
    "backup_fcstd",
    "evaluate_metrics",
    "list_backups",
    "prune_backups",
    "restore_fcstd",
]
