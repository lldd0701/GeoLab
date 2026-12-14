# 三维普通克里金算法说明（Phase 3F-2）

## 1. 范围与边界

- 本阶段仅实现**三维普通克里金（Ordinary Kriging, OK）点位估值**；
  目标可以是单点、多点、规则网格节点或已知测试点位。
- 组合样为有限长度样品支持，本阶段以**中点坐标作为点支持近似**；
  点位估值结果不是块体平均品位，**不得用于资源量计算**。
- 不开发块体模型、不做简单/普通以外的克里金变体。

## 2. 混合架构与职责

| 组件 | 职责 | 限制 |
|---|---|---|
| GSTools 1.7.0 | CovModel 定义（Spherical/Exponential/Gaussian、nugget/sill/range、各向异性、旋转）、变异函数/协方差值计算、`isometrize` 坐标变换 | 全局 krige 对全部条件样品建矩阵，仅作小样本对照 |
| PyKrige 1.7.3 | `ok3d.OrdinaryKriging3D` 独立实现，验证 GeoLab 求解器正确性（共享同一 GSTools CovModel 桥接） | 原生移动窗口先独立测试，不与 GeoLab 邻域搜索混用 |
| GeoLab Neighborhood Engine | 局部邻域搜索（搜索椭球、域隔离、每孔配额、方向分区、最小样品数阻断） | 生产接口候选 |
| GeoLab OK 求解器 | 局部 OK 系统构建与求解、数值诊断 | 邻域规模 ≤ max_points，不构造全 N×N 矩阵 |

## 3. 各向异性与旋转

- 坐标约定：X=Easting、Y=Northing、Z=Elevation（向上为正）；
  方位角自北（+Y）顺时针 0–360°；倾伏自水平面向下为正 −90–90°。
- 主轴单位向量：`u = (sin az·cos pl, cos az·cos pl, −sin pl)`。
- azplunge → GSTools angles（已数值验证，仅 semi_major==minor 成立）：
  `θz = arcsin(cos az·cos pl)`，`θy = atan2(sin pl, sin az·cos pl)`，
  `θx = 0`。三轴变程不等时必须显式给定 `gstools_angles`
  （rotation_convention=gstools_angles_explicit），禁止猜测。
- 半方差计算使用 GSTools `model.isometrize(pos)`（返回 (3,N)）：
  各向异性等效距离 `h = ‖M·Δpos‖`，与 PyKrige 桥接内部语义一致（实测核对）。
- 搜索椭球与变异函数主方向一致（由同一 azplunge 定义派生，
  详见 `neighborhood_search.md`）。

## 4. OK 求解器数学约定

变差函数形式系统（n 个邻域样品）：

```
[[γ_ij, 1],   [w]     [γ_i0]
 [1ᵀ  , 0]] · [μ]  =  [ 1 ]
```

- **对角 γ_ii = 0**：γ(0)=0，块金体现在非对角项（h→0 极限）与
  k0 向量中。与 PyKrige `_get_kriging_matrix` 对角置零约定一致
  （三方对照差异 ~1e-15）。
- **exact_values=True（默认）**：目标与样品重合（h0 ≤ 1e-12）时
  k0 对应项置 0 → 精确插值（数据点处估计=观测、方差=0）。
- **cond_err > 0（测量误差 σe²）**：K 对角加 σe²；
  方差公式 `σ² = λ·γ₀ + μ + σe²·‖λ‖²`
  （σe²·‖λ‖² 项来自 Var(ΣλᵢZ(xᵢ)−Z(x₀)) 展开，不可省略；
  缺项时方差随 σe² 增大反而减小，与理论不符——已修正并测试）。
- 数值防护：
  - 条件数 >1e12 或非有限 → `np.linalg.pinv` 回退（记录 pseudo_inv_used）；
  - 重复坐标诊断（局部邻域内）；
  - 方差非有限 → FAILED；浮点误差内微小负方差（≤1e-9×总基台）截零并记录；
    明显负方差 → FAILED；
  - **负估值不截断为零**；不足邻域/数值失败保留状态，
    不自动用全域平均替代。

## 5. 输入输出 Schema

- 输入 `KrigingInput`：composite_ids、points(N,3)、grades、hole_ids、
  domain_ids、analyte、unit、run_id。
- 模型 `KrigingModelConfig`：model_type、nugget、sill、major/semi/minor_range、
  major_azimuth_deg、major_plunge_deg、rotation_convention、exact_values、
  cond_err、variogram_model_id（可序列化、可复现）。
- 输出 `KrigingPrediction`：estimated_grade、kriging_variance、kriging_std、
  neighbor_count、distinct_hole_count、search_distance、estimation_status、
  estimation_domain_id、variogram_model_id、neighbor_ids、weights、
  condition_number、pseudo_inv_used、run_id。
- `KrigingRunMetadata`：输入 SHA-256、软件版本、参数快照、状态计数、
  点支持假设声明。

## 6. 估值流程

1. 目标点 → Neighborhood Engine 搜索（只使用同估值域样品）；
2. 不足邻域 → INSUFFICIENT_NEIGHBORS（不估值、不回退全域均值）；
3. 局部 OK 系统求解（GSTools CovModel 计算 γ，参数来自已审核拟合，**禁止自动重拟合**）；
4. 数值诊断（条件数/奇异/方差有限性/负方差容差）；
5. 结果与邻域样品 ID 全量记录（每条结果可追溯使用的邻域）。

## 7. 数学验证方法

- 手算小系统：4 点各向同性球形模型直接解线性系统对照；
- 双独立实现对照：同邻域子集 PyKrige OK3D（exact）估值与方差
  差异 ≤1e-8（测试断言）、~1e-15（实测）；
- 全邻域 GSTools krige 全局对照（小样本）；
- 覆盖：各向同性/各向异性/旋转/高块金/Exponential/Gaussian/负品位场/
  重复坐标/奇异矩阵。

## 8. 性能纪律（本机 i7-1165G7 / 16GB / 无 GPU）

- 不构造全 N×N 距离矩阵（局部邻域 ≤ max_points）；
- 邻域搜索 cKDTree（变换空间球查询）；
- 估值点分批（chunk_size）+ max_targets 上限与取消机制；
- 记录每批耗时与邻域样品数（BatchStats）；
- GSTools 全局估值只用于小样本对照。
