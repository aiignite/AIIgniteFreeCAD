# FreeCAD TechDraw 自动化出图高频避坑清单

以下均为在本机 FreeCAD 1.1.4 + macOS 实测踩过并验证修复的工程坑：

1. **TechDraw 原点在左下角，不是左上角**
   - A3 横向 `420 × 297 mm`：主视图放在 `Y ≈ 205–215 mm`（上方），俯视图放在 `Y ≈ 80–95 mm`（主视图正下方），右视图与主视图保持相同 `Y` 值。
2. **headless `freecadcmd` 中必须显式设置 `XDirection`**
   - 仅设 `v.Direction` 不设 `v.XDirection` 会触发 `DVP - failed to create projection CS`。
   - 推荐正交组合：
     - Front (`-Y`): `Direction=(0,-1,0), XDirection=(1,0,0)`
     - Top (`+Z`): `Direction=(0,0,1), XDirection=(1,0,0)`
     - Right (`+X`): `Direction=(1,0,0), XDirection=(0,1,0)`
     - Isometric: `Direction=(1,-1,0.8), XDirection=(1,1,0)`
3. **禁止对包含 `TechDraw::DrawSVGTemplate` 的 `.FCStd` 重复用 `freecadcmd` 打开**
   - FreeCAD 1.1.4 无头模式下打开已保存 `DrawSVGTemplate` 的文档可能触发 `SIGBUS`。
   - **规范做法**：原始纯 3D 模型保持干净（如 `Model.FCStd`），批处理出图后另存为 `Model_WithDrawings.FCStd`。
4. **`TechDraw.viewPartAsDxf` 传参是 `DrawViewPart`，不是 `Part::Feature`**
   - 必须先将零件加入 `TechDraw::DrawViewPart` 并 `doc.recompute()`，再调用 `TechDraw.viewPartAsDxf(view)` 导出 DXF；导出 1:1 下料图时先临时将 `view.Scale = 1.0` 并 `recompute()`，导出完再恢复图纸比例！
5. **内孔识别绝不能用 `face.Orientation == "Reversed"`**
   - FreeCAD 1.1.4 中 `Part::Cut` 生成的圆柱孔面 `Orientation` 常为 `Forward`。
   - **正确算法**：在面参数中点 `(um, vm)` 计算 `radial = (pt - surf.Center) - axis * ((pt - surf.Center).dot(axis))`，当 `face.normalAt(um, vm).dot(radial) < 0` 时必为内孔。
6. **避免 `A3_Landscape_CN_NO_CLIP.svg` 模糊匹配填标题栏**
   - 该模板含多个重复占位文本，模糊匹配会叠字；优先使用 `A3_Landscape_ISO5457_minimal.svg` 并按精确键名赋值。
7. **HTML 转 PDF 竖向中文标注禁止使用 `writing-mode: vertical-rl`**
   - Chrome `--print-to-pdf` 对混排 CJK + ASCII 的 `vertical-rl` 会叠字；统一改为 `white-space: nowrap; transform: rotate(-90deg);`。
