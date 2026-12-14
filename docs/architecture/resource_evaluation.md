# GeoLab — 资源评价算法（Phase 3H）

> 状态：实现完成，合成数据验证通过。本阶段不计算储量、不生成经济可采结论。
> 全部演示基于合成数据（3G-2 合成估值 + 合成密度样品），非真实矿床。

## 1. 目标与边界

将 Phase 3G-2 的块体模型（几何 + 域占比 + 多元素块体克里金）转化为
吨位、品位、金属量与品位-吨位曲线，形成资源估算工作流：

- 密度赋值（Phase 3D 密度数据 + 域平均密度参数）；
- 吨位与金属量（块级 × 域级，混合域按体积占比分域）；
- 多边界品位分析（吨位-品位曲线、金属量曲线）；
- 资源分类证据（记录证据 + 人工确认，不自动分类）。

**不**做：克里金算法/通用统计/三维渲染引擎的重新开发（全部复用）；
储量计算；自动资源分类；经济可采结论。

## 2. 模块（src/resource_engine/，ADR-001 规划的 resource_engine 目录）

- `schemas.py`：密度配置/统计/赋值记录、块×域资源记录、金属量记录、
  域汇总、CutoffResult、ClassificationEvidence/ClassificationRecord、
  ResourceEvaluationMetadata；常量（密度口径/赋值方法/品位单位/状态）。
- `density.py`：按域密度统计、异常检查（物理范围 + 域内 k·σ，只标记
  不删除）、域密度赋值（AUDITED 显式参数 / FROM_SAMPLES 统计均值）、
  density_map（None 不入 map → NULL 纪律）。
- `tonnage.py`：`compute_domain_resources`（只计 is_active & is_leaf；
  Domain Volume = Block Volume × Fraction；Domain Tonnage = Volume ×
  Density；UNASSIGNED/无密度域 → tonnage=None；体积守恒审计）、
  `compute_domain_metals`（百分数 /100，g/t·ppm /1,000,000；品位取
  3G-2 域级估值，非 OK → NULL）、`aggregate_domain_summaries`（吨位加权
  平均品位、金属量求和、NULL 统计）、`total_summary`。
- `cutoff.py`：BLOCK 口径（块合成品位选矿，整块吨位计入）与 DOMAIN
  口径（域品位选域，仅该域吨位计入，支持单域统计）；输出矿石吨位、
  吨位加权平均品位、金属量、块数、域分布；每个结果标注 cutoff 为
  测试参数、不构成经济边界结论。
- `classification.py`：分类证据（钻孔分布/样品密度/域连续性/变异函数
  与估值参数/克里金方差/邻域/留孔 CV/地质可信度/密度质量）记录与
  人工确认接口（类别必须显式给出，禁止自动推导；非 QP 角色 → 
  PENDING_QP_REVIEW；证据不齐禁止确认）。

## 3. 密度纪律

- 区分密度口径：DRY_BULK_DENSITY / APPARENT_DENSITY / OTHER，全程记录
  basis 与单位（g/cm³ 与 t/m³ 数值一致但必须注明口径）。
- 无真实密度数据的块体/域：density=None、tonnage=None，**禁止自动填入
  假设值**。
- 经审核的域平均密度（AUDITED）：显式参数 + 审核人 + 说明，缺失域
  仍然 NULL（不回退），记录与样品统计并列对比。

## 4. 吨位/金属量纪律

- 只计 active leaf（is_active & is_leaf）——inactive 父块排除、子块
  计入，禁止父子重复计量（单元测试覆盖 + 管线体积守恒审计）。
- 混合域：各域独立记录（有效体积/吨位/品位/金属量），汇总保留域级
  结果，不只剩合成值。
- 品位口径（决定金属量公式）：Mo/Cu percent；Re/Au/Ag g/t。
- 品位缺失（域估值非 OK）或吨位 NULL → metal=NULL（不预填 0）。

## 5. 边界品位纪律

- 多 cutoff 可配置（演示：Mo/Cu 0.03–0.20%，Re/Au/Ag 0.5–5 g/t，
  均为测试参数）。
- 输出：矿石吨位、吨位加权平均品位、金属量、块数、域吨位分布；
  元素独立分析 + 单域统计。
- 曲线：每元素吨位/平均品位/金属量 vs cutoff（3 行子图）。
- **不自动假定经济边界品位**；结果 note 明确“测试参数，不构成经济
  边界结论”。

## 6. 资源分类纪律

- 证据模块只记录证据：钻孔空间分布（hole_spacing）、样品密度
  （domain_density，样品数/包围盒体积）、域连续性（域体积占比、混合
  块比例）、变异函数与估值参数、克里金方差统计、邻域样品数、留孔 CV
  （fixed-variogram，复用 3F-2 引擎）、地质解释可信度（文字）、密度
  数据质量（样品数/异常率）。
- **不自动确定资源类别**：不得仅凭钻孔间距或克里金方差分类；类别须
  用户显式给出并经 QP 审核（confirm_classification 记录类别/依据/
  审核人/时间）；证据不齐禁止确认。
- 本阶段不计算储量、不生成经济可采结论。

## 7. 验证（合成数据）

- 单元测试 25 项（密度 6 / 吨位金属量 8 / 边界品位 5 / 分类证据 6），
  覆盖：active leaf 过滤、吨位与金属量公式（percent 与 g/t 两口径）、
  混合域分域、NULL 纪律、守恒审计、cutoff 单调性、域口径与单域统计、
  经济边界标注、证据齐全性与人工确认、非 QP 状态。
- 管线端到端：读 3G-2 Parquet → 合成密度样品（575 点，域均值
  2.65/2.85 g/cm³ + 噪声）→ 密度赋值（AUDITED）→ 吨位/金属量 →
  边界品位曲线 → 分类证据（含留孔 CV）→ PyVista 渲染（密度/吨位/
  品位/金属量）→ Parquet/JSON/PNG 输出，独立 run_id。

## 8. 已知限制

- 密度为合成演示参数与合成样品，非真实测定；
- 品位单位 synthetic units，吨位/品位/金属量数值无实际意义；
- 留孔 CV 为点位（组合样中点）层面的 fixed-variogram conditional
  validation，块级 CV 未做（块级留孔成本高，记录为后续工作）；
- 混合域块体域品位来自 3G-2 域级估值（n=4 离散），界面附近选择性
  平滑已由 3G-2 报告披露。
