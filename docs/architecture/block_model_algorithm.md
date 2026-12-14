# 块体模型算法说明（Phase 3G-1）

## 1. 范围与边界

- 本阶段只建立**块体模型几何框架**：规则父块、子块、地质域编码、
  体积占比、存储与展示。
- 不执行块体克里金，不计算吨位、金属量，不进行资源量分类。
- 品位、吨位、金属量字段不存在（未估值的属性保持 NULL，
  禁止预先填 0）。

## 2. 坐标与旋转约定（必须显式，禁止屏幕/渲染坐标）

- 世界坐标：X=Easting、Y=Northing、Z=Elevation（向上为正），右手系；
  CRS 与高程基准在配置中显式记录（如 EPSG:32650）。
- **网格原点 = 模型局部坐标最小角点**（min corner），块体沿局部
  +X'+Y'+Z' 延伸。
- 旋转顺序（先方位、再倾伏、后横滚）：
  1. `rotation_azimuth`：绕世界 Z 轴，自北（+Y）顺时针为正；
     全局→局部矩阵 `R_az = [[sin az, cos az, 0], [−cos az, sin az, 0], [0,0,1]]`
     （az=0 主轴指北，az=90 指东）。
  2. `rotation_dip`：绕旋转后的 X' 轴，向下倾为正（右手 `R_x(dip)`）。
  3. `rotation_roll`：绕旋转后的 Y'' 轴，逆时针为正（右手 `R_y(roll)`）。
- 变换：全局→局部 `q = R·(p − origin)`，`R = R_y(roll)·R_x(dip)·R_az`；
  局部→全局 `p = Rᵀ·q + origin`。R 正交（测试锁定）。

## 3. 规则网格生成

- `nx,ny,nz = ceil(extent/size)`：extent 非整数倍块尺寸时最后一块截断
  （geometry_status=TRUNCATED，真实尺寸保存），**不生成超出模型范围
  的块体**。
- block_id 稳定可复现：`{model_name}-P{i:05d}-{j:05d}-{k:05d}`；
  子块 `{parent_block_id}-S{a}{b}{c}`；i/j/k 全网格唯一。
- 分块（chunk）生成；`max_blocks` 上限与内存估算；按 bbox / block_id
  查询；每块唯一中心坐标、真实尺寸、几何体积 = size_x·size_y·size_z。

## 4. 子块细分（第一版）

- 模式：
  - `fixed_ratio`：全部父块 nx×ny×nz 均分（可配置）；
  - `boundary_one_level`：边界块一级细分——父块体积占比混合判定
    （最大非空域占比 < 1−mixed_threshold，默认 0.02）或相邻父块
    dominant 域变化 → 2×2×2 细分一级。
- 约束：最小子块尺寸、最大细分层级（禁止无限细分）；子块几何验证
  强制通过：无重叠、完全在父块内、体积和=父块体积、ID 唯一、
  parent_block_id 可追溯、无零/负体积。

## 5. 地质域编码

- **Regular Grid Coding（优先）**：GemPy 等规则地质网格 →
  GeoClassificationGrid（类别数组+原点+间距+编码表+哈希）；
  世界坐标 → 最近网格单元索引 → 类别编码；坐标变换一致时直接索引。
- **Closed Mesh Coding**：封闭三角网格实体，内部采样点判别
  （vtkSelectEnclosedPoints）；使用前必须通过网格检查：
  闭合（无边界边）、无非流形边、无重复面、无退化面、法向存在、
  包围盒与期望范围一致。**不闭合、无效或坐标不一致的实体不得用于
  正式域编码。**
- 仅中心点编码必须标记 **CENTROID_ONLY**（仅供初步展示），
  禁止用单点判断冒充完整块体域占比。
- 重叠实体 hits>1 不静默重复计量（交由体积占比引擎标记冲突）。

## 6. 体积占比

- 确定性规则采样：每块内部 2×2×2 / 4×4×4 / 8×8×8 采样点
  （**测试分辨率，不代表生产参数**），逐点分类统计占比。
- 输出每块每域 volume_fraction 与 estimated_domain_volume；
  UNASSIGNED 单独记录；DOMAIN_CONFLICT 单独记录且不重复计量；
  各域占比总和 ≤1（数值容差 1e-9）。
- 收敛性：2/4/8 三档占比对比，报告最大占比差。
- **方法为数值近似**：精度受采样分辨率限制，报告中必须注明；
  精确几何求交接口预留，本阶段不实现布尔实体运算。

## 7. GemPy 适配

- 输入 GemPy GeoModel + solutions → `extract_classification_grid`：
  - `raw_arrays.lith_block`（实测展平 C-order (i,j,k)，k 变化最快）；
  - `grid.regular_grid.extent / resolution / dx`（节点间距，实测
    20 分辨率 → dx=50）；
  - 类别编码表（默认 unit-N，可用 stack 名覆盖，来源记录）。
- 输出 GeoClassificationGrid + 适配质量报告（版本、范围、分辨率、
  类别计数、lith_block SHA-256、警告）。
- `save_model` 有开发中提示，**不作为唯一模型数据来源**；原始数组
  哈希保留；不修改 Phase 3C 历史模型。

## 8. 存储与展示

- Parquet：blocks（父+子块）、block_domain_fractions、metadata；
  VTU：六面体单元 + block_id/level/i/j/k/volume/domain_status 等单元
  数据；全部按 run_id 独立目录，禁止覆盖历史成果。
- PyVista：按域着色、混合/未赋值单独显示、域显隐、水平/垂直切片、
  局部放大、单击查询（交互模式）；渲染只读块记录，**禁止修改原始
  块体坐标**。

## 9. 未来 Block Kriging 接口

`BlockKrigingInput`（本阶段仅定义）：block_id、质心、尺寸、
几何体积、estimation_domain_id、domain_volume_fraction、
variogram_model_id。下一阶段采用**离散化块体克里金**：必须计算
点-块平均协方差与块-块平均协方差；点位克里金平均不得冒充块体克里金。
