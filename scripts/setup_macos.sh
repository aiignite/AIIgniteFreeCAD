#!/usr/bin/env bash
set -euo pipefail

# One-click macOS setup for Antigravity IDE + freecad-mcp (方案二)
# 1. Installs/updates neka-nat/freecad-mcp addon into FreeCAD Mod directory
# 2. Merges freecad MCP server into ~/.gemini/config/mcp_config.json

FREECAD_SUPPORT_DIR="${HOME}/Library/Application Support/FreeCAD"
MCP_CONFIG_PATH="${HOME}/.gemini/config/mcp_config.json"
TMP_CLONE="/tmp/freecad-mcp-install-$$"

cleanup() {
  rm -rf "${TMP_CLONE}"
}
trap cleanup EXIT

echo "==> Checking prerequisites..."
if [[ ! -d "/Applications/FreeCAD.app" ]]; then
  echo "ERROR: /Applications/FreeCAD.app not found. Please install FreeCAD 1.0+ first."
  exit 1
fi

if ! command -v uvx >/dev/null 2>&1; then
  echo "ERROR: uvx not found. Install uv first: brew install uv"
  exit 1
fi

# Detect versioned FreeCAD support directory (e.g., v1-1) or fallback to base Mod/
if [[ -d "${FREECAD_SUPPORT_DIR}/v1-1" ]]; then
  MOD_DIR="${FREECAD_SUPPORT_DIR}/v1-1/Mod"
elif [[ -d "${FREECAD_SUPPORT_DIR}/v1-0" ]]; then
  MOD_DIR="${FREECAD_SUPPORT_DIR}/v1-0/Mod"
else
  MOD_DIR="${FREECAD_SUPPORT_DIR}/Mod"
fi

echo "==> Installing neka-nat/freecad-mcp addon to: ${MOD_DIR}/FreeCADMCP"
git clone --depth 1 https://github.com/neka-nat/freecad-mcp.git "${TMP_CLONE}"
mkdir -p "${MOD_DIR}"
rm -rf "${MOD_DIR}/FreeCADMCP"
cp -R "${TMP_CLONE}/addon/FreeCADMCP" "${MOD_DIR}/FreeCADMCP"

echo "==> Updating Antigravity MCP config: ${MCP_CONFIG_PATH}"
mkdir -p "$(dirname "${MCP_CONFIG_PATH}")"
python3 - "${MCP_CONFIG_PATH}" <<'PY'
import json
import pathlib
import sys

config_path = pathlib.Path(sys.argv[1])
raw = config_path.read_text(encoding="utf-8").strip() if config_path.exists() else ""
data = json.loads(raw) if raw else {}
servers = data.setdefault("mcpServers", {})
servers["freecad"] = {
    "command": "uvx",
    "args": ["freecad-mcp"],
    "disabled": False,
}
config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

echo ""
echo "Done! Next manual steps:"
echo "  1. Open/restart FreeCAD -> switch to 'MCP Addon' workbench -> enable 'Auto-Start Server' (or click Start RPC Server)."
echo "  2. In Antigravity IDE: '...' -> MCP Servers -> Manage MCP Servers -> click 'Refresh'."
echo "  3. Run: python3 scripts/doctor.py"
