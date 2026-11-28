# Antigravity + FreeCAD MCP 对话模板（方案二）

以下模板可直接复制到 Antigravity 聊天框中使用（配合本项目 `.agents/rules/freecad-workflow.md` 规则效果最佳）。

---

## 模板 A：简单零件直接建模 + 数值校验

```text
请使用 @mcp:freecad 创建一个参数化 3D 模型：
- 模型名称：Plate4Holes
- 尺寸要求：60×40×5mm 平板，四角各有一个直径 5mm 通孔，孔心距各边 6mm
- 建模要求：
  1. 所有尺寸写入 Spreadsheet（命名为 Params）并设置 alias，用表达式驱动几何；
  2. 建模完成后执行 Python 数值校验，输出：实体数、isValid、isClosed、包围盒 X/Y/Z、精确体积（预期 11607.3 mm³，容差 0.05%）以及 4 个孔的直径；
  3. 再调用 get_view 截取等轴测图做辅助确认。
```

---

## 模板 B：复杂零件分步建模（先 Plan 再分步执行）

```text
我需要设计一个复杂零件：[填写零件描述，可同时拖拽/粘贴参考草图或标注图]

请先不要调用建模工具，先给出：
1. 参数清单（alias、默认值、单位、含义）
2. 分步特征拆解（每一步的几何操作与该步完成后的数值校验指标，特别是最小壁厚与体积区间）

等我确认方案后，再按步骤逐个特征调用 freecad MCP 建模，每步完成后输出数值校验报告。
```

---

## 模板 C：基于已有 STEP/STL 或 .FCStd 二次修改

```text
请先对 `models/my_part.FCStd` 执行备份（`fc-workflow backup models/my_part.FCStd`），然后在 FreeCAD 中打开该模型并完成以下修改：
- [描述修改内容，如：将 Params.wall_thickness 从 2.5mm 调整为 3.0mm 并重算]
- 修改后输出更新前后的体积、包围盒和最小壁厚对比；若校验不通过则回滚。
```
