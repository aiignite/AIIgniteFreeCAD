# AIIgniteFreeCAD — Antigravity + FreeCAD 参数化 3D 设计工作流

基于 **Antigravity IDE + `freecad-mcp` 原生对接（方案二）** 的参数化 3D 建模工程套件。提供一键环境安装、连通性诊断、`.FCStd` 自动快照备份与回滚、Git 可追踪的 Spreadsheet 参数表管理、以及防止“截图看似正常但内部几何过切”的 Python 数值校验引擎。

## 总体架构

```text
需求描述 + 参考图片 / STEP / 参数表
        │
        ▼
Antigravity IDE（Gemini 多模态 Agent + 项目级 Rule）
        │  MCP 协议（uvx freecad-mcp）
        ▼
FreeCAD 1.1+（MCP Addon / XML-RPC 127.0.0.1:9875）
        │
        ▼
参数化 .FCStd 模型（Spreadsheet Params）+ 数值校验报告 + 自动备份快照
```

## 目录结构

```text
.
├── .agents/
│   ├── rules/
│   │   ├── freecad-workflow.md         # Antigravity 3D 建模规范（先方案、参数化、备份、数值校验）
│   │   └── freecad-drawing-spec.md     # GB/T 第一视角单部件出图与尺寸标注规范
│   └── skills/
│       └── freecad-part-drawing/       # 可复用单部件全尺寸加工出图技能（含矩阵与避坑手册）
├── config/mcp_config.example.json      # Antigravity IDE MCP 配置模板
├── scripts/
│   ├── setup_macos.sh                  # macOS 一键安装 FreeCADMCP 插件 + 写入 MCP 配置
│   └── doctor.py                       # 本机环境与 FreeCAD XML-RPC (9875) 健康检查
├── src/freecad_workflow/
│   ├── backup.py                       # .FCStd 自动快照备份、列表、回滚、清理
│   ├── parametric.py                   # 参数表 JSON <-> FreeCAD Spreadsheet 代码生成
│   ├── validator.py                    # 几何与数值校验引擎（单实体/有效性/包围盒/体积/孔径/壁厚）
│   ├── drawing.py                      # 单部件自动分类、标准比例防碰撞排布、孔阵列标注与 PDF/DXF 引擎
│   ├── rpc_client.py                   # FreeCADMCP XML-RPC 探测与脚本执行客户端
│   └── cli.py                          # 统一命令行工具 `fc-workflow`
├── examples/
│   ├── plate_4holes/                   # 基准测试一：60×40×5mm 四孔板（精确体积 11607.3 mm³）
│   └── remote_holder_plan/             # 基准测试二：壁挂遥控器收纳盒分步建模方案与防过切规格
├── prompts/design_workflow_prompt.md   # 可直接复用的 Antigravity 对话模板
└── tests/test_workflow.py              # 自动化单元测试
```

## 快速开始（macOS）

### 1. 安装/更新环境（首次或换机时运行）

```bash
bash scripts/setup_macos.sh
```

脚本会自动：
1. 安装 `neka-nat/freecad-mcp` 的 `addon/FreeCADMCP` 到 `~/Library/Application Support/FreeCAD/v1-1/Mod/FreeCADMCP`；
2. 将 `freecad` (`uvx freecad-mcp`) 合并写入 `~/.gemini/config/mcp_config.json`。

### 2. 启动 FreeCAD MCP 服务并刷新 Antigravity

1. 打开（或重启）**FreeCAD** → 顶部工作台切换到 **MCP Addon** → 开启 **Auto-Start Server**（或点击 **Start RPC Server**）。
2. 在 **Antigravity IDE** 中打开：`...` → `MCP Servers` → `Manage MCP Servers` → 点击右上角 **Refresh**，确认列表中出现 `freecad`。
3. 运行健康检查确认全部通过：

```bash
python3 scripts/doctor.py
```

### 3. 在 Antigravity 中开始建模

直接参考 [prompts/design_workflow_prompt.md](prompts/design_workflow_prompt.md)，例如验证基准测试一（60×40×5mm 四孔板）：
- 让 Antigravity 通过 `freecad` MCP 的 `execute_code` 运行 `examples/plate_4holes/build_plate_4holes.py`，检查输出中的 `VALIDATION_REPORT_JSON` 是否满足 `passed: true`、`volume_mm3: 11607.3009`、`solid_count: 1`。

## 常用 CLI 命令

```bash
# 查看所有子命令
PYTHONPATH=src python3 -m freecad_workflow.cli --help

# 修改 .FCStd 前创建快照备份
PYTHONPATH=src python3 -m freecad_workflow.cli backup path/to/model.FCStd --tag before_fillet

# 校验失败时一键回滚到最近一次快照
PYTHONPATH=src python3 -m freecad_workflow.cli restore path/to/model.FCStd

# 从 Git 管理的 params.json 生成 FreeCAD Spreadsheet 脚本
PYTHONPATH=src python3 -m freecad_workflow.cli gen-params examples/plate_4holes/params.json

# 从 spec.json 生成可在 freecad-mcp execute_code 中运行的数值校验脚本
PYTHONPATH=src python3 -m freecad_workflow.cli gen-validator examples/plate_4holes/spec.json --object-name PlateWithHoles

# 探测 FreeCAD XML-RPC (127.0.0.1:9875) 是否在线
PYTHONPATH=src python3 -m freecad_workflow.cli rpc-probe

# 自动为 .FCStd 中每个部件生成带完整尺寸标注的 A3 PDF、1:1 DXF 与 TechDraw 工程页
PYTHONPATH=src python3 -m freecad_workflow.cli draw-parts output/Plate4Holes.FCStd --out output/drawings_plate4holes --parts PlateWithHoles
```

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
