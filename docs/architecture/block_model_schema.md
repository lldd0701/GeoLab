# 块体模型数据 Schema（Phase 3G-1）

## 1. Block Schema（blocks.parquet）

| 字段 | 类型 | 说明 |
|---|---|---|
| block_id | str | 稳定可复现：`{model}-P{i:05d}-{j:05d}-{k:05d}`，子块追加 `-S{a}{b}{c}` |
| parent_block_id | str/null | 子块追溯父块；父块为 NULL |
| block_model_id | str | 块模型标识（项目内稳定） |
| level | int | 0=父块，1=一级子块 …（≤ max_subdivision_level） |
| i, j, k | int | 父块网格索引（子块继承父块索引） |
| local_x, local_y, local_z | float | 局部最小角坐标（m） |
| centroid_x, centroid_y, centroid_z | float | 世界坐标中心（m，唯一） |
| size_x, size_y, size_z | float | 真实尺寸（m；边界截断块为截断值） |
| block_volume | float | 几何体积（m³）= size_x·size_y·size_z |
| center_domain_id | str/null | 仅中心点编码（须标记 CENTROID_ONLY，仅供展示） |
| dominant_domain_id | str/null | 体积占比最大域 |
| domain_status | str | SINGLE_DOMAIN / MIXED_DOMAIN / UNASSIGNED / DOMAIN_CONFLICT |
| geometry_status | str | FULL / TRUNCATED |
| run_id | str | 运行标识（溯源） |
| model_version | str | 模型版本 |

约定：长度单位米、体积单位立方米（配置 `unit` 明确记录）；
**品位、吨位、金属量字段不存在**（未估值属性保持 NULL，禁止预填 0）。

## 2. Block Domain Fraction Schema（block_domain_fractions.parquet）

| 字段 | 类型 | 说明 |
|---|---|---|
| block_id | str | 关联块体 |
| domain_id | str | 地质域；未归属记 "UNASSIGNED"，重叠记 "DOMAIN_CONFLICT" |
| volume_fraction | float | 体积占比（0..1，数值近似；各域合计 ≤1+容差） |
| estimated_domain_volume | float | 占比 × block_volume（m³） |
| sampling_method | str | deterministic_regular_grid |
| sampling_resolution | int | 每维采样点数（2/4/8，测试分辨率） |
| run_id | str | 运行标识 |

支持一个块体多个地质域占比（多行/块）。

## 3. Block Model Metadata（block_model_metadata.parquet / .json）

block_model_id、run_id、phase、config（完整网格与子块参数）、
input_sha256（地质模型输入哈希）、software_versions、domain_version、
gempy_version、块体计数（父/子/合计）、volume_algorithm、
fraction_sampling_resolution、output_files（文件清单）、elapsed_sec、
notes（含体积占比数值近似说明）、extra。

## 4. BlockKrigingInput（未来接口，本阶段仅定义）

block_id、centroid_x/y/z、size_x/y/z、geometry_volume、
estimation_domain_id、domain_volume_fraction、variogram_model_id。
下一阶段采用离散化块体克里金（点-块与块-块平均协方差）。

## 4. 3G-2 扩展：活跃末级与估值字段（Phase 3G-2）

### 4.1 Block Schema 新增字段

| 字段 | 类型 | 说明 |
|---|---|---|
| is_leaf | bool | 末级块体（未细分父块与子块 = true；已细分父块 = false） |
| is_active | bool | 参与估值标记：未细分父块与子块 = true；已细分父块 = false |
| analyte | str/null | 元素（Mo/Cu/Re/Au/Ag …），未估值 NULL |
| estimated_grade | float/null | 块平均品位（synthetic units 演示）；未估值 NULL（不预填 0） |
| kriging_variance | float/null | 块克里金方差 σ² = λ·k₀ + μ − γ̄(V,V)；未估值 NULL |
| kriging_std | float/null | 块克里金标准差（max(σ²,0) 开方） |
| neighbor_count | int/null | 邻域样品数（混合域为各域之和） |
| distinct_hole_count | int/null | 邻域钻孔数（混合域为各域并集计数之和） |
| estimation_status | str/null | OK / PARTIAL_DOMAINS / NO_VALID_DOMAIN / UNASSIGNED_BLOCK / INSUFFICIENT_NEIGHBORS / SINGULAR / FAILED |
| variogram_model_id | str/null | 变异函数模型 ID（合成域为逗号分隔列表） |
| estimation_domain_id | str/null | 单域=域 ID；混合域合成=COMPOSITE |

纪律：只对 active leaf（is_active & is_leaf）估值，禁止父块与子块重复估值；
`mark_leaf_activity` / `leaf_volume_audit`（活跃末级体积和守恒）强制校验。

### 4.2 Block Estimate Schema（block_estimates.parquet，3G-2 新增）

block_id / analyte / estimated_grade / kriging_variance / kriging_std /
neighbor_count / distinct_hole_count / estimation_status /
variogram_model_id / estimation_domain_id / domain_fraction_used /
is_composite / composition_note / run_id。

混合域合成：ẑ = Σ w_d·ẑ_d（w_d 为有效占比归一权重）；合成方差
σ² = Σ w_d²·σ²_d（各域估值误差独立近似，报告注明）。

### 4.3 Block Domain Estimate Schema（block_domain_estimates.parquet，3G-2 新增）

block_id / analyte / estimation_domain_id / domain_volume_fraction /
discretization_resolution / estimated_grade / kriging_variance /
kriging_std / neighbor_count / distinct_hole_count / estimation_status /
variogram_model_id / run_id。

各域独立估值**全部保留**，不得强行合并。
