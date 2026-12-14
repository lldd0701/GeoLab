# GeoLab — Phase 3E 数据字典（矿化域 / 组合样 / 品位统计）

阶段：Phase 3E　|　合成演示数据（tests/fixtures，非真实矿床数据）

## 1. 矿化域（Domain）

### 1.1 域定义 DomainRow（`src/domain_engine/schemas.py`）

| 字段 | 类型 | 单位 | 说明 | 空值处理 |
|---|---|---|---|---|
| domain_id | str | — | 项目内稳定唯一标识 | 必填，禁止重复 |
| domain_name | str | — | 域名称 | 必填 |
| domain_type | str | — | LITHOLOGICAL / ALTERATION / MINERALIZATION / OXIDATION / ESTIMATION | 必填，枚举校验 |
| domain_code | str | — | 域代码（如 1、SKN、OXI） | 必填 |
| description | str | — | 描述 | 允许空字符串 |
| parent_domain_id | str? | — | 父域标识 | 允许空 |
| effective_from / effective_to | str | 日期 ISO | 有效期（to 空 = 现行有效） | 允许空字符串 |
| source_type | str | — | manual_interval / lithology_mapping / gempy_classification | 必填，枚举校验 |
| source_reference | str | — | 来源引用（文件/解释人） | 允许空字符串 |
| confidence | str | — | high / medium / low / UNKNOWN | 默认 UNKNOWN |
| version | int | — | 版本号（更新自动 +1，历史保留） | 默认 1 |

### 1.2 域区间 DomainIntervalRow

| 字段 | 类型 | 单位 | 说明 |
|---|---|---|---|
| hole_id | str | — | 钻孔编号 |
| from_depth / to_depth | float | m | 半开区间 [from, to) |
| domain_id / domain_type | str | — | 所属域 |
| source_type / confidence | str | — | 同域定义 |

规则：

- 估值域（ESTIMATION）在同一钻孔内**互斥**，重叠即报错；
- 查询区间状态：单一域返回 domain_id；无指派 → `UNASSIGNED`；
  跨越多个估值域 → `MIXED_DOMAIN`（记录涉及域，禁止拆分/选域）；
  置信度 UNKNOWN → `UNKNOWN`；
- 不同域类型**分别保存**（domains_<type>.json），禁止合并。

## 2. 组合样（Composite）

### 2.1 输入（复用 Phase 3D Assay 长表）

assay 字段沿用 `docs/data_dictionary/drillhole_data_dictionary.md`；
组合前对每个样品做单位换算与检出限判断。

### 2.2 组合样标准表字段

| 字段 | 类型 | 单位 | 说明 |
|---|---|---|---|
| composite_id | str | — | 组合样编号（`{hole_id}-C{seq:03d}`） |
| hole_id | str | — | 钻孔编号 |
| from_depth / to_depth | float | m | 组合样深度区间 |
| composite_length | float | m | 名义长度（to − from） |
| valid_length | float | m | 有效覆盖长度 Σ(Valid Overlap) |
| coverage_ratio | float | — | 有效覆盖率 = valid_length / composite_length |
| analyte | str | — | 元素：Mo / Cu / Re / Au / Ag |
| grade | float? | 目标单位 | 长度加权品位；无有效覆盖时为空 |
| unit | str | — | 目标单位（% / ppm / g/t） |
| estimation_domain_id | str | — | 所属估值域 |
| source_sample_ids | str | — | 源样品 ID 列表（`\|` 分隔） |
| below_detection_method | str | — | 检出限处理方式（none / exclude / half_detection_limit / …） |
| processing_version | str | — | 算法版本（compositing-1.0） |
| run_id | str | — | 本次运行唯一标识 |

### 2.3 单位换算规则

| 元素 | 目标单位 | 备注 |
|---|---|---|
| Mo | % | 1% = 10000 ppm |
| Cu | % | 同上 |
| Re | ppm | ppm 与 g/t 等价（质量浓度） |
| Au | g/t | 同上 |
| Ag | g/t | 同上 |

未知单位 → `UnitError`，阻止组合（禁止猜测）。

## 3. 品位统计输出（`outputs/reports/grade_statistics/<run_id>/`）

- `grade_statistics_report.md`：描述统计、分域统计、截顶敏感性表
- `statistics.json`：机器可读统计结果
- `histogram_*.png` / `cumulative_frequency_*.png`：直方图与累积频率曲线（长度加权）
- `run_meta.json`：参数、输入 SHA-256、软件版本、异常汇总

特高品位：仅标记与敏感性分析，**严禁默认自动截顶**。
