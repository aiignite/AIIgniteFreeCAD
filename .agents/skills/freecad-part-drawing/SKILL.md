---
name: freecad-part-drawing
description: 为 FreeCAD 3D 装配体或单零件批量生成符合 GB/T 第一视角规范的单部件全尺寸加工图纸（含自动零件分类、标准比例计算、防碰撞排布、孔阵列与开槽自动识别标注、TechDraw 工程页、A3 矢量 PDF 图册及 1:1 激光/CNC 下料 DXF）。当用户要求"生成加工图纸""给每个零件出图""出工程图并标尺寸""导出下料 DXF""制定出图规范"时触发。
---

# FreeCAD 单部件全尺寸加工出图技能

本技能提供一套**可编程、防碰撞、按部件分类标注**的 FreeCAD 工程出图流水线，确保从任意参数化 `.FCStd` 模型出发，为装配体中的**每一个可加工部件**自动产出车间可用的 A3 矢量 PDF 加工图、1:1 下料 DXF 以及可在 FreeCAD 中继续编辑的 `TechDraw::DrawPage`。

## 适用场景
- 为整机装配体生成「1 张总装图 + N 张单部件加工图」的完整工艺图包；
- 为单个机加工件/钣金件（如四孔板、侧板、门板、龙门横梁、调节地脚）输出带完整尺寸链的加工图纸；
- 模型参数变更（更新 `Params` 电子表格）后，一键全量刷新所有图纸和 DXF。

## 标准执行流程（三级成套出图 + 6 步闭环）

整套出图按 **Level 1 整机总装配图（`GA-01`，第 1 页） → Level 2 部件小总成图（`SA-01..SA-0N`） → Level 3 单部件零件加工图（`P-01..P-0M`）** 编排：
- 总装图附一级子装配 BOM 明细，只标总包络与接口尺寸；
- 小总成图按 FreeCAD `App::DocumentObjectGroup` 功能分组出图，附零件清单与装配定位距；
- 零件图先执行 `shape.removeSplitter()` 清理共面缝线，按 5 类工艺类型（详表见 [references/part-classification-matrix.md](references/part-classification-matrix.md)）在统一 `420×297 mm` 物理画布上生成严格同比例三视图（可见粗实线 `0.45mm` + 隐藏细虚线 `0.22mm`）、无重复尺寸链、粗糙度/形位公差与 1:1 DXF。

### 快速命令（三级成套出图）
```bash
PYTHONPATH=src python3 -m freecad_workflow.cli draw-parts output/TRI_TR7007D_3D_SPI.FCStd \
  --out output/drawings_tr7007d_full \
  --include-assembly \
  --subassemblies Chassis,Workstation,Internal_SPI \
  --parts LevelingFoot_1,SideWall_Right,UpperHoodPanel,LowerDoor_Left,XYGantry_Bridge
```

### Step 1：盘点模型部件与自动分类
运行特征扫描（见 `src/freecad_workflow/drawing.py` 的 `classify_part` 与 `extract_part_features`），读取 `.FCStd` 中所有有效实体（过滤 `Spreadsheet` / `Group` / 辅助体），自动归类为 5 种工艺类型（详表见 [references/part-classification-matrix.md](references/part-classification-matrix.md)）：
1. `SHEET_METAL`（钣金件）→ 必出 1:1 DXF + 开槽/孔阵列标注 + 板厚
2. `PLATE_PRISMATIC`（机加工板/块件）→ 三视图 + 孔位 `(X, Y)` + 孔径
3. `STRUCTURAL_BEAM`（导轨/龙门/型材）→ 长向视图 + 截面 + 安装基准/平面度
4. `REVOLVED_SHAFT`（回转体/地脚/立柱）→ 阶梯直径 `ØD` + 阶梯长度 + 中心线
5. `ASSEMBLY`（总装/子装配）→ 外形包络 + 安装接口尺寸（如轨道高 `900 mm`）

### Step 2：自动计算标准比例与第一视角防碰撞布局
调用 `compute_first_angle_layout(bbox_x, bbox_y, bbox_z, sheet_size="A3")`：
- 严格遵循 FreeCAD `TechDraw` 左下角 `(0, 0)` 坐标系；
- 从标准比例 `[1:1, 1:2, 1:2.5, 1:5, 1:8, 1:10, 1:15, 1:20, 1:25, 1:30, 1:50]` 自动挑选最大安全比例；
- 严格满足**长对正**（`Front.X == Top.X`）、**高平齐**（`Front.Y == Side.Y`）；
- 自动执行 `verify_drawing_layout(...)` 数学断言：所有视图外扩 `dim_margin` 后均不越过图框、两两不重叠、绝不进入右下角标题栏禁区。

### Step 3：提取每个部件的完整可加工尺寸链
针对每个部件从 OCCT B-Rep 实体自动提取真实几何特征（非手写估算）：
- **外形总尺寸**：`L × W × H`（来自 `shape.BoundBox`）
- **内圆柱通孔聚类**：利用 `face.normalAt(um, vm).dot(radial) < 0` 准确识别内孔，按 `(直径, 轴向)` 分组，自动计算：
  - 孔数量与直径（如 `4×Ø5.0`、`15×Ø22.0`）
  - 规则阵列的行数 × 列数、行距 `pitch_y`、列距 `pitch_x`
  - 首孔相对零件左下基准边的定位边距 `(edge_x, edge_y)`
- **内部贯通槽 / 凹腔识别**：通过平面内环 `face.Wires[1:]` 自动提取内部槽口（如 `560×200 mm` SMEMA 槽、腰圆散热孔）的精确 2D 坐标 `(u0, v0, u1, v1)`。
- **真几何锚点 CAD 标注（`cad_dimensioner.py`）**：
  - 在与 OCCT 矢量轮廓完全同源的 SVG 坐标系中绘制**真实尺寸界线 + 15° 实心箭头 + 基准式 1~3 级阶梯尺寸链**（第 1 层边距/孔距/槽宽 → 第 2 层阵列跨距 → 第 3 层总长总宽）；
  - 为全部圆孔绘制 `+` 十字中心线、为主视图绘制对称点画线（`— · —`）；
  - 以斜向箭头 + 水平引出线直接指向孔圆周标注 `N×Ød THRU` / `M8×0.75` / 极限偏差（`+0.027/0`）；
  - 在主安装底面与左基准边自动标注 `A` / `B` 基准符号。

### Step 4：在 FreeCAD 无头模式（`freecadcmd`）批量投影与出图
使用 `fc-workflow draw-parts` 或 `freecad_workflow.drawing.generate_part_drawing_package(...)`：
1. 自动调用 `backup_fcstd` 备份原 `.FCStd`；
2. 通过 `freecadcmd`（安全无 GUI 崩溃风险，避坑要点见 [references/techdraw-api-pitfalls.md](references/techdraw-api-pitfalls.md)）为每个选定部件创建：
   - `TechDraw::DrawPage` + `A3_Landscape_ISO5457_minimal.svg` 干净标准图框；
   - 带显式 `Direction` & `XDirection` 的正交三视图 + 等轴测参考图（含隐藏线 `HardHidden=True`）；
   - 绑定 `getVisibleVertexes()` 的真实 `TechDraw::DrawViewDimension`；
   - 1:1 真实比例 DXF（通过 `TechDraw.viewPartAsDxf` 导出）；
   - 另存为 `*_WithDrawings.FCStd` 保护原始纯 3D 文件。
3. 使用 OCCT HLR 真实矢量投影 SVG + 精确分层尺寸标注渲染 A3 矢量 PDF（每个部件 1 页 + 首页总装图 + 工艺清单目录），并用 `pdfunite` 合并为完整图册。

### Step 5：渲染 PNG 预览与视觉质检（必做）
1. 用 `pdftoppm -png -r 150` 将全部 PDF 页面转为预览图；
2. 逐页检查（或委派只读子代理检查）：
   - 无空白视图框；
   - 所有水平与竖向旋转标注（必须使用 `transform: rotate(-90deg); white-space: nowrap;`，禁用 `writing-mode: vertical-rl` 防止中文叠字）清晰无重叠；
   - 尺寸文字不压轮廓线、不压视图标题、不压标题栏；
   - 每个孔阵列标注均包含孔数、孔径、间距与边距。

### Step 6：交付标准化目录
输出结构统一为：
```text
output/drawings_<model>/
├── <Model>_Full_Part_Drawings.pdf   # 合并完整加工图册（总装 + 全单件）
├── BOM_and_Drawing_Index.json       # 部件清单、分类、尺寸摘要与校验报告
├── sheets/                          # 每部件独立 A3 矢量 PDF
├── dxf/                             # 钣金与板件 1:1 切割 DXF
└── previews/                        # 150 DPI 验收 PNG
```

## 快速命令
```bash
# 为指定 .FCStd 生成全套单部件加工图纸（自动分类 + 全尺寸标注 + 1:1 DXF + 合并图册）
PYTHONPATH=src python3 -m freecad_workflow.cli draw-parts output/Plate4Holes.FCStd --out output/drawings_plate4holes

# 为复杂装配体按指定部件列表（或全自动）批量出图
PYTHONPATH=src python3 -m freecad_workflow.cli draw-parts output/TRI_TR7007D_3D_SPI.FCStd \
  --out output/drawings_tr7007d \
  --parts SideWall_Right,LowerDoor_Left,UpperHoodPanel,ControlStrip,XYGantry_Bridge,SMT_PCB_Board \
  --include-assembly
```
