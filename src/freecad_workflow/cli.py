"""Unified CLI for the Antigravity + FreeCAD parametric workflow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backup import backup_fcstd, list_backups, prune_backups, restore_fcstd
from .drawing import generate_part_drawing_package
from .parametric import ParameterTable
from .rpc_client import FreeCADRPCClient
from .validator import ValidationSpec, generate_freecad_validation_code


def _cmd_backup(args: argparse.Namespace) -> int:
    rec = backup_fcstd(args.model, backup_dir=args.backup_dir, tag=args.tag)
    print(f"Backed up {rec.source_name} -> {rec.backup_path} ({rec.size_bytes} bytes)")
    return 0


def _cmd_list_backups(args: argparse.Namespace) -> int:
    records = list_backups(args.model, backup_dir=args.backup_dir)
    if not records:
        print("No backups found.")
        return 0
    for idx, rec in enumerate(records, start=1):
        print(f"{idx}. {rec.timestamp}  {rec.size_bytes:>8} B  {rec.backup_path}")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    chosen = restore_fcstd(
        args.model,
        backup_path=args.snapshot,
        backup_dir=args.backup_dir,
        create_safety_snapshot=not args.no_safety_backup,
    )
    print(f"Restored {args.model} from {chosen}")
    return 0


def _cmd_prune(args: argparse.Namespace) -> int:
    removed = prune_backups(args.model, keep=args.keep, backup_dir=args.backup_dir)
    print(f"Pruned {len(removed)} old backup(s).")
    return 0


def _cmd_gen_params(args: argparse.Namespace) -> int:
    table = ParameterTable.load(args.params)
    snippet = table.to_freecad_snippet(doc_var=args.doc_var)
    if args.out:
        Path(args.out).write_text(snippet + "\n", encoding="utf-8")
        print(f"Wrote FreeCAD spreadsheet snippet to {args.out}")
    else:
        print(snippet)
    return 0


def _cmd_gen_validator(args: argparse.Namespace) -> int:
    spec = ValidationSpec.load(args.spec)
    code = generate_freecad_validation_code(
        object_name=args.object_name,
        spec=spec,
        doc_name=args.doc_name,
    )
    if args.out:
        Path(args.out).write_text(code, encoding="utf-8")
        print(f"Wrote FreeCAD validation snippet to {args.out}")
    else:
        print(code)
    return 0


def _cmd_rpc_probe(args: argparse.Namespace) -> int:
    client = FreeCADRPCClient(host=args.host, port=args.port, timeout=args.timeout)
    status = client.probe()
    print(json.dumps(status.__dict__, indent=2, ensure_ascii=False))
    return 0 if status.reachable else 1


def _cmd_draw_parts(args: argparse.Namespace) -> int:
    part_list = [p.strip() for p in args.parts.split(",") if p.strip()] if args.parts else None
    sa_list = [g.strip() for g in args.subassemblies.split(",") if g.strip()] if args.subassemblies else None
    summary = generate_part_drawing_package(
        fcstd_path=args.model,
        out_dir=args.out,
        part_names=part_list,
        include_assembly=args.include_assembly,
        subassembly_groups=sa_list,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fc-workflow",
        description="Antigravity + FreeCAD MCP parametric workflow CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_bak = sub.add_parser("backup", help="Snapshot a .FCStd file before modification")
    p_bak.add_argument("model", help="Path to .FCStd file")
    p_bak.add_argument("--backup-dir", default=None)
    p_bak.add_argument("--tag", default=None)
    p_bak.set_defaults(func=_cmd_backup)

    p_ls = sub.add_parser("list-backups", help="List available .FCStd snapshots")
    p_ls.add_argument("model", help="Path to .FCStd file")
    p_ls.add_argument("--backup-dir", default=None)
    p_ls.set_defaults(func=_cmd_list_backups)

    p_res = sub.add_parser("restore", help="Rollback a .FCStd file to a previous snapshot")
    p_res.add_argument("model", help="Path to .FCStd file")
    p_res.add_argument("--snapshot", default=None, help="Specific snapshot path (defaults to latest)")
    p_res.add_argument("--backup-dir", default=None)
    p_res.add_argument("--no-safety-backup", action="store_true")
    p_res.set_defaults(func=_cmd_restore)

    p_pr = sub.add_parser("prune-backups", help="Keep only the newest N backups")
    p_pr.add_argument("model", help="Path to .FCStd file")
    p_pr.add_argument("--keep", type=int, default=10)
    p_pr.add_argument("--backup-dir", default=None)
    p_pr.set_defaults(func=_cmd_prune)

    p_par = sub.add_parser("gen-params", help="Generate FreeCAD Spreadsheet code from params.json")
    p_par.add_argument("params", help="Path to params.json")
    p_par.add_argument("--doc-var", default="doc")
    p_par.add_argument("--out", default=None)
    p_par.set_defaults(func=_cmd_gen_params)

    p_val = sub.add_parser("gen-validator", help="Generate FreeCAD numerical validation script")
    p_val.add_argument("spec", help="Path to spec.json")
    p_val.add_argument("--object-name", required=True, help="FreeCAD object Name to inspect")
    p_val.add_argument("--doc-name", default=None)
    p_val.add_argument("--out", default=None)
    p_val.set_defaults(func=_cmd_gen_validator)

    p_rpc = sub.add_parser("rpc-probe", help="Check FreeCADMCP XML-RPC server connectivity")
    p_rpc.add_argument("--host", default="127.0.0.1")
    p_rpc.add_argument("--port", type=int, default=9875)
    p_rpc.add_argument("--timeout", type=float, default=3.0)
    p_rpc.set_defaults(func=_cmd_rpc_probe)

    p_draw = sub.add_parser("draw-parts", help="Generate 3-tier GB/T A3 PDF (GA -> SA -> Parts) & 1:1 DXF drawings")
    p_draw.add_argument("model", help="Path to source .FCStd file")
    p_draw.add_argument("--out", required=True, help="Output directory for drawing package")
    p_draw.add_argument("--parts", default=None, help="Comma-separated Level-3 part names")
    p_draw.add_argument("--include-assembly", action="store_true", help="Include Level-1 General Assembly (GA-01) as Page 1")
    p_draw.add_argument("--subassemblies", default=None, help="Comma-separated Level-2 subassembly group names (SA-01..SA-0N)")
    p_draw.set_defaults(func=_cmd_draw_parts)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
