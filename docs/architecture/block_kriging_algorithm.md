# GeoLab — 块体克里金算法（Phase 3G-2）

> 状态：实现完成，合成数据验证通过。本阶段不开发正式资源量分类。
> 全部演示基于合成数据（tests/fixtures 与管线内合成场），非真实矿床。

## 1. 目标与边界

在 Phase 3G-1 的块体几何（父块/子块、域占比）基础上实现**离散化块体普通克里金**
（Discretized Block Ordinary Kriging）：

- 块体内部生成可配置离散点（2/4/8/16 每维，测试分辨率）；
- 计算**样品点到块体的平均协方差/半变差** γ̄(p,V) 与**块体内部平均协方差/半变差** γ̄(V,V)；
- 建立并求解普通克里金方程组，输出块平均品位与块克里金方差；
- 多地质域分别估值；混合域块体按各域有效体积分数合成，保留各域独立结果；
- 多元素（Mo/Cu/Re/Au/Ag）支持（引擎按元素独立运行）。

本阶段**不**做：正式资源量分类、吨位/金属量计算、块体条件的模拟/序贯方法、
变差函数自动重拟合。

## 2. 先决审计（3G-1 产物修正）

- Block Schema 补 `is_leaf` / `is_active`：未细分父块 = active leaf；
  已细分父块 = inactive（非 leaf）；子块 = active leaf。
  `mark_leaf_activity` / `active_leaf_blocks` / `leaf_volume_audit` 落地。
  **估值只处理 active leaf，禁止父块与子块重复估值。**
- 修复 3G-1 子块质心：`subdivide_block` 原实现把局部偏移直接加在
  世界坐标上，仅在 az=90 轴对齐时正确；已改为经 `local_to_global`
  正交变换计算（旋转网格下正确）。体积守恒由 `validate_subblocks`
  （子块体积和=父块体积、无重叠/越界/零负体积）+ `leaf_volume_audit`
  （活跃末级体积和守恒）双重覆盖。

## 3. 块体离散化（block_support.py）

- `regular_unit_points(n)`：单元中心 (i+0.5)/n，i∈[0,n)；支持 n∈{2,4,8,16}。
- `block_discretization_points(block, rot, origin, n)`：局部框架单元中心
  → 世界坐标 `origin + Rᵀ·u`（旋转网格正确）。
- `BlockDiscretizer`：带缓存；同块同分辨率重复估值不重复生成点集。
- 边界/截断块按真实尺寸采样（父块 50 m 与边界子块不同尺寸均适用）。

## 4. 块协方差（block_covariance.py）

符号：γ(h) 半变差（模型），C(h)=sill−γ(h) 协方差；块体 V 的离散点集 {u₁..u_N}。

- 单点协方差 `C(h) = sill − γ(h)`，**d≤1e-12 时 γ 置 0**（C(0)=sill）。
  GSTools 的 `variogram(0)=nugget`（非 0），直接复用会破坏块金纪律，
  已显式处理。
- 样品-块平均半变差：γ̄(pᵢ,V) = (1/N)·Σⱼ γ(pᵢ,uⱼ)；样品点与离散点
  **重合时 γ=0**（该点块金效应不重复计入）。
- 块内平均协方差/半变差：C̄(V,V) = (1/N²)·ΣᵢΣⱼ C(uᵢ,uⱼ)，
  γ̄(V,V) = (1/N²)·ΣᵢΣⱼ γ(uᵢ,uⱼ)，**对角 γ(uᵢ,uᵢ)=0**。
- 块金收敛纪律（纯块金模型解析验证）：
  - C̄(V,V) = nugget/N（N 个离散点：8 点=0.025×nugget…按 nugget/N 收敛）；
  - γ̄(V,V) = nugget·(1 − 1/N)；
  - 点-块重合 γ̄(p,V) = nugget/N；块外点 ≈ 0。
  以上均在单元测试中精确断言（6 项块金纪律），**禁止把离散点矩阵的
  对角项重复计入连续块体协方差**。
- 结构化性质测试：平移不变、对称、正定性抽查、各向异性方向排序
  （主轴方向协方差 ≥ 短轴方向）、距离矩阵对照（isometrize）、
  离散分辨率单调收敛（structured 部分随 N 单调逼近积分值）。

## 5. 块体普通克里金（block_kriging.py）

每个 块体×域×元素：

1. 邻域搜索：复用 Phase 3F-2 `NeighborhoodSearch`（单一全量索引 +
   按域 cKDTree 域隔离；椭球 + 每孔配额 + 八分区；不足 min_points
   → `INSUFFICIENT_NEIGHBORS`）。返回索引为全量数组索引。
2. OK 系统：K·λ = k₀，K 为邻域样品间半变差矩阵（**对角 0**，γ(0)=0
   约定与 3F-2 一致），k₀=[γ̄(pᵢ,V), 1]（pᵢ 为邻域样品）。
3. 求解：复用 3F-2 求解逻辑——条件数诊断（>1e12 伪逆回退）、
   cond_err 可选测量误差项、负方差容差（明显为负 → SINGULAR/FAILED）。
4. 块平均品位 ẑ = λ·g。
5. **块克里金方差**：σ² = λ·k₀ + μ − γ̄(V,V)（+ σe²‖λ‖² 若含测量误差）。
   γ̄(V,V) 项使块体方差小于点方差（支撑效应），已与同邻域下 64 离散点
   点克里金均值机器精度一致核对（共享 K 矩阵），且块方差 < 点方差均值。
6. 混合域块体：各域独立估值（体积分数 f_d）→ 合成品位
   ẑ = Σ w_d·ẑ_d（w_d 为有效占比归一权重）→ 合成方差
   σ² = Σ w_d²·σ²_d（各域估值误差相互独立近似，报告注明）；
   estimation_domain_id="COMPOSITE"；保留各域 BlockDomainEstimate 记录。
7. 状态：域层 OK / INSUFFICIENT_NEIGHBORS / SINGULAR / FAILED；
   块层 OK / PARTIAL_DOMAINS / NO_VALID_DOMAIN / UNASSIGNED_BLOCK /
   NO_MODEL。未估值属性保持 NULL，不预填 0。

**明确禁止**：把点位克里金平均冒充块体克里金——本引擎必须计算
点-块与块-块平均协方差（上述 γ̄(p,V)、γ̄(V,V)）。

## 6. 输出字段（BlockRecord 新增，默认 NULL）

estimated_grade / kriging_variance / kriging_std / neighbor_count /
distinct_hole_count / estimation_status / variogram_model_id /
estimation_domain_id / analyte / run_id（run_id 已有）。
独立记录：BlockDomainEstimate（块×域×元素）与 BlockEstimate（块×元素合成）。

## 7. 合成验证（block_validation.py）

- `SyntheticGradeField`：平面界面 z=b+a·x（b=−100，a=−0.3，与 3G-1
  GemPy 模型一致）+ 可分离正弦平滑分量；块平均品位有**解析解**
  （反导数 + Sutherland–Hodgman 精确界面占比），与离散化估值独立。
- `numerical_block_average`：中点规则 n³ 数值参考（独立交叉校验）。
- 指标：RMSE/MAE/Bias/corr/slope（`regression_metrics`）、
  平均方差 vs MSE（`variance_metrics`）、分辨率收敛
  （`convergence_summary`）、块尺寸效应（`block_size_comparison`）。
- 验证项：独立数值参考对照、离散分辨率 2/4/8/16 收敛、块尺寸变化、
  各向异性方向（协方差层确定性断言）、地质域隔离（删样品不变性）、
  估值方差有效性、域占比合成。

## 8. 已知限制（报告必须注明）

- 体积占比沿用 3G-1 确定性采样数值近似（4×4×4），未做精确几何求交；
- 离散化块协方差为数值近似，收敛性随分辨率验证；
- 混合域合成方差为误差独立近似 Σw²σ²_d；
- 合成场为平滑确定性场，比变异函数模型更光滑 → 克里金方差相对 MSE
  偏保守（var/MSE>1），属演示场景已知行为；
- 估值层各向异性方向信号弱（16 邻域八分区配额稀释方向性），
  方向性在协方差层确定性断言 + 场级方向变差函数图中体现。

## 9. 性能与内存

- 单块单域估值复杂度：O(M²+M·N+N²)（M 邻域样品 ≤16，N 离散点 ≤4096），
  成对项按 chunk 分块向量化，不构造无上限三维数组；
- 邻域搜索复用 3F-2 按域 cKDTree（一次性构建）；
- 本机（i7-1165G7/16GB RAM/无 GPU）演示：6800 active leaf × 5 元素
  全量估值 + 收敛性 + 各向异性对照，实测耗时记录在元数据
  `elapsed_sec`/`est_sec`；超出 `max_blocks_warn` 输出资源预警。
