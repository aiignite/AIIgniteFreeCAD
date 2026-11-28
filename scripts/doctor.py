#!/usr/bin/env python3
"""Health check for Antigravity IDE + freecad-mcp (方案二) on macOS/Linux."""

from __future__ import annotations

import json
import plistlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from freecad_workflow.rpc_client import FreeCADRPCClient  # noqa: E402


def check_freecad_app() -> tuple[bool, str]:
    app = Path("/Applications/FreeCAD.app")
    if not app.exists():
        return False, "/Applications/FreeCAD.app not found"
    info = app / "Contents/Info.plist"
    version = "unknown"
    if info.exists():
        try:
            data = plistlib.loads(info.read_bytes())
            version = data.get("CFBundleVersion") or data.get("CFBundleShortVersionString") or "unknown"
        except Exception:  # noqa: BLE001
            pass
    return True, f"Found FreeCAD.app (version {version})"


def check_freecad_addon() -> tuple[bool, str]:
    base = Path.home() / "Library/Application Support/FreeCAD"
    candidates = [
        base / "v1-1/Mod/FreeCADMCP",
        base / "v1-0/Mod/FreeCADMCP",
        base / "Mod/FreeCADMCP",
    ]
    for path in candidates:
        if (path / "InitGui.py").exists():
            return True, f"Addon installed at {path}"
    return False, f"FreeCADMCP addon not found under {base}"


def check_uvx() -> tuple[bool, str]:
    uvx = shutil.which("uvx")
    if not uvx:
        return False, "uvx not found in PATH (install via `brew install uv`)"
    return True, f"uvx available at {uvx}"


def check_mcp_config() -> tuple[bool, str]:
    cfg_path = Path.home() / ".gemini/config/mcp_config.json"
    if not cfg_path.exists():
        return False, f"MCP config missing: {cfg_path}"
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, f"Invalid JSON in {cfg_path}: {exc}"
    server = data.get("mcpServers", {}).get("freecad")
    if not server:
        return False, f"'freecad' entry not found in {cfg_path}"
    if server.get("disabled") is True:
        return False, f"'freecad' MCP server is disabled in {cfg_path}"
    return True, f"Configured in {cfg_path} ({server.get('command')} {server.get('args')})"


def check_rpc_server() -> tuple[bool, str]:
    status = FreeCADRPCClient().probe()
    return status.reachable, status.detail


def main() -> int:
    checks = [
        ("FreeCAD.app", check_freecad_app, True),
        ("FreeCADMCP Addon", check_freecad_addon, True),
        ("uvx", check_uvx, True),
        ("Antigravity MCP Config", check_mcp_config, True),
        ("FreeCAD XML-RPC (127.0.0.1:9875)", check_rpc_server, False),
    ]

    required_ok = True
    print("=== Antigravity + FreeCAD MCP Doctor ===")
    for name, fn, required in checks:
        ok, detail = fn()
        tag = "PASS" if ok else ("FAIL" if required else "WARN")
        print(f"[{tag}] {name}: {detail}")
        if required and not ok:
            required_ok = False

    if not required_ok:
        print("\nSome required checks failed. Run `bash scripts/setup_macos.sh` to fix.")
        return 1

    print("\nCore installation looks healthy!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
