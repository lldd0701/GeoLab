# GeoLab — 固定长度组合样算法说明（Length-Weighted Compositing）

阶段：Phase 3E　|　实现：`src/compositing_engine/composite.py`　|　版本：compositing-1.0

## 1. 算法公式

对组合样区间 [c_from, c_to) 与原始化验区间 [a_from, a_to)，定义有效重叠长度：

```
Overlap(a, c) = max(0, min(a_to, c_to) − max(a_from, c_from))
```

组合样品位（长度加权平均）：

```
Composite Grade = Σ(Grade_i × Overlap_i) / Σ(Valid Overlap_i)
```

- 分子分母只累加**有效**重叠（低于检出限样品按策略取值或被排除；跨域样品被排除）。
- `coverage_ratio = Σ(Valid Overlap) / (c_to − c_from)`，有效覆盖率。
- 缺样区间既不计入分子也不计入分母（**不补零、不桥接**）。

## 2. 组合网格与域边界

- 组合网格按 `composite_origin` 对齐：起点 k = floor((max(seg_from, origin) − origin) / L)。
- 每个估值域分段独立生成组合样；组合样**绝不跨越估值域边界**。
- 原始样品跨两个估值域：标记 `MIXED_DOMAIN`，**从组合中排除**并记录涉及域——
  不按长度比例拆分品位、不自动选择一个域作为真实域。
- 长样品（同一域内）跨组合边界：按重叠长度在相邻组合样间**分摊**，属正常运算。

## 3. 特殊情形策略

| 情形 | 默认策略 | 行为 |
|---|---|---|
| 残余短组合样 | `retain` | 保留末端短组合样（记录实际长度） |
| | `merge_backward` | 与前一组合样合并重算，条件：合并后长度 ≤ L × 1.5 |
| | `exclude` | 排除并记录 `RESIDUAL_EXCLUDED` |
| 低于检出限 | `exclude` | 样品不参与加权（记 `BELOW_DL_EXCLUDED`） |
| | `half_detection_limit` | 取值 DL/2 |
| | `detection_limit_div_sqrt2` | 取值 DL/√2 |
| | `detection_limit` | 取值 DL |
| 原始区间重叠 | — | 记录 `RAW_OVERLAP`，重叠段只计前一样品（后一样品裁剪） |
| 缺失区间 | — | 记录 `MISSING_INTERVAL`，覆盖率如实下降，不补齐 |
| 覆盖率不足 | `minimum_coverage` | 低于阈值的组合样丢弃并记录 `LOW_COVERAGE` |

所有策略与参数写入运行元数据（run_meta.json），原始 Assay 数据永不修改。

## 4. 单位标准化

- 质量浓度：**1% = 10000 ppm；1 ppm = 1 g/t**。
- 元素默认目标单位：Mo %、Cu %、Re ppm、Au g/t、Ag g/t。
- 换算记录：原始值、原始单位、换算系数、目标单位全部保留（unit_records）。
- 单位缺失/未知/不支持：抛出 `UnitError`，**阻止自动组合，禁止猜测**。

## 5. 输出字段（组合样标准表）

composite_id、hole_id、from_depth、to_depth、composite_length、valid_length、
coverage_ratio、analyte、grade、unit、estimation_domain_id、source_sample_ids、
below_detection_method、processing_version、run_id。

输出格式：Parquet（主）+ CSV（导出），按 run_id 版本化目录，不覆盖旧版本。
