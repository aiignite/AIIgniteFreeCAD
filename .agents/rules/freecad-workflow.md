---
trigger: always_on
---

# Antigravity + FreeCAD MCP 参数化 3D 建模规范

在本项目中通过 `freecad` MCP 服务器驱动 FreeCAD 建模时，必须严格遵守以下规则：

1. **先出方案，再动手建模（Plan First）**
   - 对于超过 3 个特征的零件，先以文字拆解特征树（坐标系原点、基准面、特征顺序、Boolean 关系与预期关键尺寸），经用户确认后再执行建模工具调用。
   - 复杂零件严禁单条脚本一次性堆砌全部特征；必须按特征分步构建，每完成一个关键特征即执行 `doc.recompute()` 与数值校验。

2. **参数化优先（Spreadsheet + Alias）**
   - 所有关键尺寸（长、宽、高、壁厚、孔径、孔距、倒角/圆角半径等）必须写入文档的 `Spreadsheet::Sheet`（默认命名为 `Params`）并设置英文 `alias`。
   - 几何特征尺寸必须通过 `setExpression(...)` 引用 `Params.<alias>`，禁止在几何特征中写死魔数。
   - 同步维护对应的 `params.json` 以便纳入 Git 版本管理。

3. **改动前自动备份（Backup Before Modify）**
   - 修改已有 `.FCStd` 模型前，先调用 `fc-workflow backup <model.FCStd>`（或 `freecad_workflow.backup.backup_fcstd`）创建时间戳快照。
   - 若建模后数值校验失败或几何破损，立即使用 `fc-workflow restore <model.FCStd>` 回滚。

4. **数值校验优先于截图（Never Trust Screenshots Alone）**
   - 每次建模或关键特征修改完成后，**必须**通过 `execute_code` 运行数值校验，输出以下指标并与目标规格对比：
     - `len(shape.Solids) == 1`（单一实体）
     - `shape.isValid()` 与 `shape.isClosed()` 均为 `True`
     - `shape.BoundBox`（X/Y/Z 误差在容差内）
     - `shape.Volume`（与理论/参考体积的百分比偏差）
     - 关键壁厚/孔径/孔位数值断言（防止"等轴测截图看似正常但内部过切/壁厚不足"）
   - 截图（`get_view`）仅作为辅助目视检查，不能替代数值校验。

5. **参考文件导入规范**
   - 用户提供参考图片（草图、工程图、效果图）时，先提取显式尺寸并列出假设项确认后再建模。
   - 用户提供已有 STEP/STL/尺寸表文件时，在 `execute_code` 中通过 `Part.importStep(...)` / `Mesh.insert(...)` 或读取本地 JSON/CSV 参数表导入。
