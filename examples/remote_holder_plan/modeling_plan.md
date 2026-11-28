# 复杂零件分步建模方案：壁挂遥控器收纳盒

本模板对应工作流方案第 5 节“测试二”（60×40×95mm，参考体积 `34589 mm³`）。针对 Antigravity 在单次复杂建模中容易出现的“凹腔误切入背板 2mm 导致背板仅剩 1mm”问题，采用**分步特征 + 每步数值校验**策略。

## 分步特征清单

1. **Step 1：建立参数表 `Params`**
   - 载入 `examples/remote_holder_plan/params.json` 中的全部参数并绑定 `alias`。
   - 校验：`Params` 中所有 `alias` 可正常求值。
2. **Step 2：创建圆角背板（Backplate）**
   - 范围 `X ∈ [0, outer_width]`、`Y ∈ [0, backplate_thickness]`、`Z ∈ [0, total_height]`，顶部倒圆角。
   - 校验：`YLength == backplate_thickness (3.0 mm)`，单一实体。
3. **Step 3：创建收纳篮外壳并布尔融合（Basket Shell）**
   - 范围 `Y ∈ [backplate_thickness, outer_depth]`、`Z ∈ [0, basket_height]`，与背板 `Fuse`。
   - 校验：`BoundBox == [60, 40, 95]`，单一实体。
4. **Step 4：切削收纳篮内腔（Cavity Cut — 关键防过切检查点）**
   - **硬约束**：内腔起始面必须满足 `Y_min = backplate_thickness`（绝不能从 `Y = 0` 或 `Y = 1` 开始切）。
   - 校验：在 `Y ∈ [0, backplate_thickness]` 区间做截面/采样断言，确认背板实测厚度 `>= 2.95 mm`，绝不低于 `min_wall_thickness_mm`。
5. **Step 5：前壁 U 形圆角开口 + 曲面侧撑**
   - 全部由 `Params.u_cutout_width` / `Params.u_cutout_depth` 驱动。
   - 校验：单一实体、`isValid() == True`。
6. **Step 6：背板沉头螺丝孔 + 蜂窝通风孔 + 刻字**
   - 校验：运行 `fc-workflow gen-validator examples/remote_holder_plan/spec.json --object-name FinalHolder`，确认总体积与 `34589 mm³` 偏差在 `±1.0%` 以内且 `min_wall_thickness_mm >= 2.4 mm`。
