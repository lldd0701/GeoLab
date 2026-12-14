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
