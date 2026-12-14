# Minimum Curvature 三维钻孔轨迹算法说明（Phase 3D）

版本：1.0（2026-12-14）
实现：`src/drillhole_engine/trajectory.py`

## 1. 坐标与角度约定

内部统一坐标系（严禁混用）：

| 轴 | 方向 | 单位 |
|---|---|---|
| X | Easting（东） | m |
| Y | Northing（北） | m |
| Z | Elevation（高程，向上为正） | m |

角度约定：

| 量 | 定义 | 范围 |
|---|---|---|
| MD（Measured Depth） | 沿钻孔轨迹的测深 | >= 0，m |
| Azimuth 方位角 | 自北顺时针 | [0, 360) ° |
| Inclination 倾角 | 按 `inclination_convention`：`down_from_vertical`（0°=垂直向下，90°=水平）；`from_horizontal`（0°=水平，+90°=向下） | 依约定 |

倾角统一转换为自铅垂线向下起算的角度 θ：

- down_from_vertical：θ = inclination
- from_horizontal：θ = 90° − inclination

## 2. 切向量

单位切向量 t 在（E, N, Down）坐标系中：

\[
t = \big(\sin\theta\,\sin A,\ \sin\theta\,\cos A,\ \cos\theta\big)
\]

其中 A 为方位角（弧度）。位置递推中 Z（Elevation）= 起始高程 − TVD 累计。

## 3. 最小曲率递推公式

相邻测点 1、2（MD 差 Δs = s₂ − s₁），狗腿角（两切向量夹角）：

\[
\beta = \arccos\big(\cos\theta_1\cos\theta_2 + \sin\theta_1\sin\theta_2\cos(A_2-A_1)\big)
\]

比例因子（β → 0 时 RF → 1，退化为直线段）：

\[
RF = \frac{2}{\beta}\tan\frac{\beta}{2}
\]

坐标增量（E, N, Down）：

\[
\Delta E = \frac{\Delta s}{2}\big(\sin\theta_1\sin A_1 + \sin\theta_2\sin A_2\big)\,RF
\]
\[
\Delta N = \frac{\Delta s}{2}\big(\sin\theta_1\cos A_1 + \sin\theta_2\cos A_2\big)\,RF
\]
\[
\Delta D = \frac{\Delta s}{2}\big(\cos\theta_1 + \cos\theta_2\big)\,RF
\]

递推：X += ΔE，Y += ΔN，Z -= ΔD。

## 4. 任意 MD 插值

区间内比例 f = (md − s₁)/Δs ∈ [0,1]，切向量球面线性插值（slerp）：

\[
t(f) = \frac{\sin((1-f)\beta)}{\sin\beta}\,t_1 + \frac{\sin(f\beta)}{\sin\beta}\,t_2
\]

位置：

\[
P(f) = P_1 + \frac{\Delta s\cdot f}{2}\big(t_1 + t(f)\big)\,RF(f),\quad
RF(f) = \frac{2}{f\beta}\tan\frac{f\beta}{2}
\]

β≈0 时按直线线性插值。

## 5. 边界与外推规则

- 孔口视为 MD=0；孔口至第一测点按第一测点姿态直线。
- 测斜 MD 必须严格递增，否则报错（由 QA/QC SUR-001 拦截）。
- MD < 第一测点：沿第一测点姿态直线反向外推，**标记 `above_first_survey`**。
- MD > 最后测点：沿最后测点姿态直线外推，**标记 `beyond_last_survey`**。
- 所有外推查询在返回值中带 `is_extrapolated=True`，调用方必须显式处理。

## 6. 样品区间空间定位

`Trajectory.interval_position(from_depth, to_depth)`：
返回 From/To 端点与中点三维坐标，并分别报告两端是否外推。

## 7. 数据与溯源要求

- 原始数据只读；输入文件记录 SHA-256（`data_engine/provenance.py`）。
- 每次处理使用独立 run_id；算法版本与参数写入运行元信息。
- 本算法仅使用方位角、倾角、MD；不涉及磁场校正（方位角基准不一致时由 QA/QC 记录）。

## 8. 独立参考验证

`tests/test_trajectory.py` 中所有算例均与测试内独立实现的公式参考值
（直接按第 3、4 节公式手算）逐一核对。
