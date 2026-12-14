# GeoLab — 钻孔数据字典（Phase 3D）

版本：1.0（2026-12-14）
适用：`src/data_engine/schemas.py` 中的六类标准数据模型。

## 0. 通用约定

- 字段命名：snake_case，统一英文。
- 单位：长度/深度/坐标 **米（m）**；角度 **度（°）**；密度 **g/cm³**（可 t/m³，须全表一致）；
  品位单位随 `analyte` 显式给出（%、ppm、g/t、ppb 等）。
- 空值规则：**缺失值保持缺失（None/空串），不自行推测**；由 QA/QC 记录。
- 原始字段与标准化字段分离：每行 `raw` 字典原样保存原始列值。
- 低于检出限：保留原值 + `below_detection=True`，**不转零**。
- 内部坐标：X = Easting，Y = Northing，Z = Elevation（向上为正）。

## 1. Collar（孔口表）

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空，全数据集唯一 | 空 → ERROR |
| x | float | m | 数值（Easting） | 缺失/NaN → ERROR |
| y | float | m | 数值（Northing） | 缺失/NaN → ERROR |
| z | float | m | 数值（Elevation） | 缺失/NaN → ERROR |
| total_depth | float | m | > 0；默认阈值 3000 m | 缺失 → WARNING；<=0 → ERROR；>阈值 → WARNING |
| coordinate_crs | str | - | 注册表内 CRS（如 EPSG:4547） | 缺失 → WARNING；不支持 → ERROR |
| elevation_datum | str | - | EGM2008 / CGCS2000 / 当地基准 | 缺失 → 保留空串 |
| raw | dict | - | 原始列值 | - |

## 2. Survey（测斜表）

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空 | 空 → ERROR |
| md | float | m | >= 0，同孔严格递增 | 非递增/重复 → ERROR |
| azimuth | float | ° | [0, 360)，自北顺时针 | 越界 → ERROR |
| inclination | float | ° | 见约定 | 越界 → ERROR |
| inclination_convention | str | - | `down_from_vertical`（0°=垂直向下，90°=水平）或 `from_horizontal`（0°=水平，+90°=向下） | 未知约定 → ERROR |
| azimuth_reference | str | - | true_north / magnetic_north / grid_north | 保留原始值 |
| raw | dict | - | 原始列值 | - |

## 3. Lithology（岩性表）

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空 | 空 → ERROR |
| from_depth | float | m | >= 0，< to_depth | from>=to → ERROR |
| to_depth | float | m | <= 总孔深 | 超出 → ERROR |
| lithology_code | str | - | 非空 | 空 → ERROR |
| lithology_description | str | - | 自由文本 | 可为空 |
| raw | dict | - | 原始列值 | - |

区间规则：重叠/重复 → ERROR；间隔（gap）→ WARNING 记录，**不自动补齐**。

## 4. Assay（化验表，长表结构）

一行 = 一个样品 × 一个分析元素。支持 Mo、Cu、Re、Au、Ag 等任意 `analyte`。

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空 | 空 → ERROR |
| sample_id | str | - | 非空，全数据集唯一 | 重复 → ERROR |
| from_depth | float | m | >= 0，< to_depth | 异常 → ERROR |
| to_depth | float | m | <= 总孔深 | 超出 → ERROR |
| analyte | str | - | Mo / Cu / Re / Au / Ag / … | 空 → ERROR |
| value | float | 随 unit | 数值；支持 `<x`（低于检出限）、`>x` 前缀 | 缺失/非数值 → ERROR |
| unit | str | - | %、ppm、g/t、ppb 等，同 analyte 应一致 | 不一致 → WARNING |
| detection_limit | float | 随 unit | 可选 | 缺失 → INFO |
| below_detection | bool | - | 派生标记（原始 `<` 或 value < DL） | - |
| laboratory | str | - | 自由文本 | 可为空 |
| batch_id | str | - | 自由文本 | 可为空 |
| raw | dict | - | 原始列值 | - |

区间规则：重叠/重复 → ERROR；低于检出限 → INFO（原值保留）。

## 5. Structure（构造表）

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空 | 空 → ERROR |
| md | float | m | >= 0，<= 总孔深 | 超出 → ERROR |
| structure_type | str | - | fault / joint / bedding / … | 空 → ERROR |
| dip | float | ° | 数值 | 缺失 → ERROR |
| dip_direction | float | ° | [0, 360)，自北顺时针 | 越界 → ERROR |
| measurement_method | str | - | 自由文本 | 可为空 |
| raw | dict | - | 原始列值 | - |

## 6. Density（密度表）

| 字段 | 类型 | 单位 | 允许值 | 空值处理 |
|---|---|---|---|---|
| hole_id | str | - | 非空 | 空 → ERROR |
| sample_id | str | - | 非空 | 空 → ERROR |
| from_depth | float | m | >= 0，< to_depth | 异常 → ERROR |
| to_depth | float | m | <= 总孔深 | 超出 → ERROR |
| density | float | g/cm³ | > 0 | 缺失/<=0 → ERROR |
| density_unit | str | - | g/cm3 或 t/m3（全表一致） | 混用 → WARNING |
| measurement_method | str | - | 自由文本 | 可为空 |
| raw | dict | - | 原始列值 | - |
