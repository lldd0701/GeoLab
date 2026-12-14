# GeoLab — Architecture Decisions

## ADR-001：src 模块目录标准化（采纳，2026-12-14，Phase 3A）

**背景**：项目初期（Phase 2 / 2.5）按“引擎归属”层级嵌套目录，导致同一模块散落在
`data_engine`、`geology_engine`、`orebody_engine`、`core` 等父目录下，模块之间层级不统一，
后续导入路径和包结构难以稳定。

**决策**：项目根 `src/` 下全部业务模块**彼此平级**，统一为以下 16 个顶层目录：

```
src/
├─ data_engine        ├─ coordinate_engine   ├─ drillhole_engine
├─ qaqc_engine        ├─ geology_engine      ├─ domain_engine
├─ geostat_engine     ├─ block_model_engine  ├─ orebody_engine
├─ resource_engine    ├─ exchange_engine     ├─ visualization
├─ validation         ├─ run_engine          ├─ core
└─ agent
```

新代码一律写入上述顶层标准目录。`coordinate_engine` 不属于 `data_engine`，
`domain_engine / geostat_engine / block_model_engine` 不属于 `geology_engine`，
`resource_engine` 不属于 `orebody_engine`。

**虚拟环境决策（2026-12-14 Phase 3B 修订）**：正式环境为项目内 `<PROJECT_ROOT>/.venv`；历史环境
（项目外 `<PROJECT_ROOT>/../GeoLab.venv`）已于 Phase 3B 完成五项安全核查后整体删除，项目中不再保留任何第二虚拟环境。

## 历史目录清理结果（2026-12-14，Phase 3B 完成）

迁移规则：同名文件 SHA-256 一致视为重复可删；不一致则保留并记录冲突。执行结果：
9 个历史目录**全部为空**（无任何文件），已逐一删除；无移动、无重复删除、无冲突记录。
`data_engine / geology_engine / orebody_engine / core` 四个父模块保留。

| 历史目录 | 处理结果 |
|---|---|
| `src/data_engine/drillhole` | 空目录，已删除 |
| `src/data_engine/coordinate_engine` | 空目录，已删除 |
| `src/data_engine/drillhole_engine` | 空目录，已删除 |
| `src/data_engine/qaqc_engine` | 空目录，已删除 |
| `src/geology_engine/domain_engine` | 空目录，已删除 |
| `src/geology_engine/geostat_engine` | 空目录，已删除 |
| `src/geology_engine/block_model_engine` | 空目录，已删除 |
| `src/orebody_engine/resource_engine` | 空目录，已删除 |
| `src/core/agent` | 空目录，已删除 |

## ADR-002：三维可视化栈（采纳，2026-12-14，Phase 3B）

**决策**：三维可视化采用 **VTK 9.7.2 + PyVista 0.49.3**（Python 3.12.10，Windows x64）。

- 版本约束：PyVista 0.49.3 要求 `vtk>=9.3.1,<9.8.0` 且排除 `9.4.0/9.4.1`；选定 vtk 9.7.2 位于窗口内。
- 依赖约束：安装解析确认**未改动** Phase 3A 锁定的 numpy 2.5.5 / pandas 2.3.3 / scipy 1.18.1。
- 后端说明：NumPy 后端，未安装 PyTorch / CUDA / PyKeOps / GemPy / Trame（下一阶段另行评估）。
- 镜像：华为云官方镜像（`repo.huaweicloud.com`，与 `mirrors.huaweicloud.com` 同源）。
- 验证结果：9/9 冒烟测试通过；离屏渲染成功（`outputs/renders/phase3b_smoke.png`，1280×800）。

**已知硬件限制**：无独立 GPU（Intel Iris Xe 核显，共享内存），无 CUDA；
大网格渲染与 GPU 加速不可用，重负载场景需控制网格规模或升级硬件。

**测试几何体声明**：`tests/test_vtk_pyvista_smoke.py` 与 `src/visualization/smoke_test.py`
中全部几何体均为 Demo Geometry（软件功能验证用演示几何体），非真实地质数据。

## ADR-003：引入 GemPy 2026.0.3（采纳，2026-12-14，Phase 3C）

**决策**：以 `gempy[base]==2026.0.3` 为核心建模引擎（NumPy 后端）。

- 组件版本：gempy 2026.0.3 + gempy_engine 2026.0.3.post1 + gempy_viewer 2026.0.5，
  由官方依赖元数据自动解析（未手动固定子组件）。
- 版本约束：gempy 要求 `pandas>=2.2,<3.0`（现 2.3.3 满足）；Python 3.12 支持。
- 核心包零变动：安装仅新增 8 个包（gempy 三件套 + pydantic 2.14.4 及 4 个传递依赖），
  numpy/pandas/scipy/vtk/pyvista 版本不变，pip check 无冲突。
- 后端：NumPy（环境变量 DEFAULT_BACKEND=numpy）；未安装 torch / CUDA / PyKeOps。
- 许可证：GemPy 三件套均为 EUPL-1.2（互惠条款），与本项目 LICENSE 选择需保持兼容
  （见 THIRD_PARTY_NOTICES.md）。
- 数据组织：dense grid 为 cell-centered、Z 轴最快排列；lith id 1 = 界面上方单元，
  id 2 = 界面下方单元（以 scalar field 符号实测确认）。
- 验证：首个合成演示模型（2 单元、1 倾斜界面、15 界面点、1 产状、20×20×15）
  计算 0.52 s；PyVista ImageData 转换保留原始坐标；10 项自动化测试通过。

**已知上游问题**（非阻断）：gempy_engine 在已调用 update_transform 后仍打印
"default transform" 警告；gempy save_model 标注为开发中功能。

## ADR-004：钻孔数据标准、QA/QC 分级与 Minimum Curvature 轨迹（采纳，2026-12-14，Phase 3D）

**决策**：建立钻孔数据工程基线，模块分置于 src 下四个平级目录：
`data_engine`（六类 pydantic 数据模型 + CSV 标准化 + 溯源）、`coordinate_engine`
（CRS 注册表与转换）、`drillhole_engine`（Minimum Curvature 轨迹）、
`qaqc_engine`（规则与报告）。

- 数据模型：Collar / Survey / Lithology / Assay / Structure / Density；
  统一 snake_case，单位明确（长度 m、角度 °、密度 g/cm³）；
  原始字段存每行 `raw` 字典，与标准化字段分离；Assay 长表结构（多元素）。
- 数据原则：缺失值不推测；低于检出限保留原值 + `below_detection` 标记（不转零）；
  区间间隔不自动补齐；原始数据只读 + SHA-256 + run_id 溯源。
- QA/QC 分级：ERROR（阻断）/ WARNING（记录放行）/ INFO（提示），共 16 条规则
  （DUP-HOLE、CLR、SUR、LIT、ASY、CRS、STR、DEN 系列）。
- 轨迹：Minimum Curvature；X=Easting、Y=Northing、Z=Elevation 向上为正；
  方位角自北顺时针；倾角支持 down_from_vertical / from_horizontal 两种约定
  （内部统一为自铅垂角 θ）；测斜末端外推必须标记；公式见
  `docs/architecture/algorithm_minimum_curvature.md`。
- 测试数据政策：仅 `tests/fixtures/` 存放人工构造的单元测试数据，
  禁止进入 `data/raw`、禁止当作真实矿床数据。
- 验证：35 项新增测试（轨迹 10、数据模型 8、QA/QC 11、坐标引擎 5、其他 1）
  全部通过；三维轨迹演示截图（岩性/品位双模式）生成成功。

## 记录

- 2026-12-14（Phase 3A）：确立 src 平级目录标准；历史目录标记待清理；正式虚拟环境确认为项目内 `.venv`。
- 2026-12-14（Phase 3B）：删除冗余虚拟环境（项目外 `GeoLab.venv`，删除前通过五项安全检查）；9 个历史空目录清理完毕，src 下 16 个正式模块平级且完整。
- 2026-12-14（Phase 3B）：安装 VTK 9.7.2 + PyVista 0.49.3；9/9 冒烟测试通过；离屏渲染截图成功；生成全量锁定文件 `requirements-phase3b-lock.txt`。
- 2026-12-14（Phase 4 发布准备）：公开展示前脱敏——移除文档与锁定文件中的本机绝对路径（以 `<PROJECT_ROOT>` 替代），`src/visualization/smoke_test.py` 截图输出路径改为项目相对路径。
- 2026-12-14（Phase 3C）：安装 GemPy 2026.0.3（NumPy 后端）；首个合成演示模型跑通；PyVista 三维展示与 10 项测试完成；生成 `requirements-phase3c-lock.txt`。
- 2026-12-14（Phase 3D）：钻孔数据引擎与 QA/QC 完成——六类数据模型、数据字典、Minimum Curvature 轨迹、16 条 QA/QC 规则、三维钻孔可视化；新增 35 项测试；无新增依赖。
- 2026-12-14（Phase 3E）：矿化域/组合样/品位统计三引擎完成；新增 54 项测试（全量 108）；新增 pyarrow 26.0.1；演示运行 E3-20261214-134245-a737fc。
- 2026-12-14（Phase 3F-1）：GSTools 1.7.0（LGPL-3.0）引入；空间统计/去丛集/变异函数三引擎完成；新增 46 项测试（全量 154）；演示运行 F1-20261214-143820-da26de；ADR-006。

## ADR-005：矿化域、组合样与品位统计基线（采纳，2026-12-14，Phase 3E）

**背景**：为后续三维地质统计估值提供标准数据，需要建立矿化域管理、
钻孔样品组合与品位统计分析三块能力，同时明确"不跨域合并、不拆分跨域样品、
不默认截顶"的纪律。

**决策**：

- 模块：新增 `src/domain_engine`（矿化域）、`src/compositing_engine`（组合样）、
  `src/grade_statistics_engine`（品位统计）三个平级模块；演示管线在 `src/run_engine/phase3e_pipeline.py`。
- 域管理：五类域（岩性/蚀变/矿化/氧化带/估值）；统一 Domain Schema
  （domain_id 项目内稳定、version 递增 + 修改历史、parent 域、有效期、来源、置信度）；
  来源支持人工解释区间与岩性编码映射（GemPy 分类仅定义数据契约）；按域类型分别保存；
  估值域强制互斥；跨估值域样品标记 MIXED_DOMAIN（记录涉及域，不拆分品位、不自动选域）；
  未指派标记 UNASSIGNED、边界不明标记 UNKNOWN。
- 组合样：固定长度 + 长度加权平均（Σ(Grade×Overlap)/Σ(Valid Overlap)）；
  按孔、按估值域独立组合；不跨域、不桥接缺失区间（不补零）；
  原始区间重叠裁剪并记录；长样品跨组合边界按重叠长度拆分；
  残余策略 retain（默认）/ merge_backward（合并后 ≤1.5×L）/ exclude；
  低于检出限策略 exclude（默认）/ half_dl / dl/√2 / dl，原始数据永不修改；
  单位未知直接阻断（UnitError，禁止猜测）；1% = 10000 ppm、1 ppm = 1 g/t；
  每个组合样记录源样品 ID、有效长度、覆盖率、检出限处理方式、run_id。
- 品位统计：描述统计（n/有效长度/均值/中位数/标准差/CV/P10–P99/偏度/峰度）、
  直方图与累积频率曲线（长度加权）、分域统计、多元素相关、特高品位敏感性分析
  （仅输出截顶候选表，严禁默认自动截顶）；空间去丛集仅预留接口（后续阶段实现）。
- 数据安全：不覆盖旧版本（按 run_id 建目录）、输入 SHA-256、参数与版本记录；
  组合样 Parquet（pyarrow）+ CSV 双输出；合成测试数据仅放 tests/fixtures。
- 依赖：新增 pyarrow 26.0.1（Parquet 所需）；其余 50 包与 Phase 3D 锁定完全一致；
  pip check 无冲突。
- 验证：新增 54 项测试（域 15、组合 24、统计 15），全量 108 项测试通过；
  演示运行 `E3-20261214-134245-a737fc`：24 个组合样、17 条异常记录（0 ERROR）。

## ADR-006：空间统计、去丛集与 3D 变异函数基线（采纳，2026-12-14，Phase 3F-1）

**背景**：为后续三维地质统计估值建立空间统计、去丛集与变异函数能力。
本阶段不执行块体模型、克里金估值与资源量计算。

**决策**：

- 模块：新增 `src/spatial_statistics_engine`（空间定位与统计）、
  `src/declustering_engine`（3D 单元去丛集）、`src/variogram_engine`
  （实验/孔内/理论变异函数）三个平级模块；
  合成场生成器 `src/run_engine/phase3f1_generate_synthetic.py`、
  演示管线 `src/run_engine/phase3f1_pipeline.py`。
- 地质统计组件：**GSTools 1.7.0**（LGPL-3.0，Python 3.12 兼容，
  预编译 wheel，无本地 Cython 编译）；未安装 gstools[rust] /
  PyKrige / SciKit-GStat / GeostatsPy / PyGSLIB。
- 空间定位：组合样中点 `mid_md=(from+to)/2` 经 Minimum Curvature 轨迹
  `query_md` 换算真实三维坐标（禁止孔口坐标 + 深度近似）；输出 15 列
  标准空间样品表（Parquet + CSV）；单位不一致阻断；外推/缺失轨迹单独记录。
- 空间统计：XYZ 范围、最近邻距离与聚集指数、成对距离统计、钻孔间距、
  域密度、搜索距离配对计数；全部基于 scipy.spatial.cKDTree，
  不构造全 N×N 距离矩阵；大样本支持 sampling_size + 固定 seed。
- 去丛集：Deutsch 3D 单元法；支持多网格原点偏移（默认每维 3 档 ×27）
  消除网格相位；权重约定 Σw=n（分域独立归一）；输出不同 cell size 的
  敏感性分析表。**去丛集结果不自动替代算术平均；不以“加权均值最低”
  自动选择 cell size；不默认将权重应用于克里金输入**——权重与诊断
  供地质统计人员审查。
- 实验变异函数（GSTools 1.7 函数式 API `vario_estimate_unstructured`，
  pos 须 (3,N)）：全向 + 3D 方向（azimuth/plunge → 单位向量
  `(sin az·cos pl, cos az·cos pl, −sin pl)`，方位自北顺时针、
  倾伏向下为正）；Angular Tolerance / Bandwidth / Lag / Max Lag /
  Pair Count 全部记录；Matheron（默认）与 Cressie-Hawkins（稳健对照）；
  按估值域、按元素独立计算，不跨域混合。
- Downhole 变异函数：只使用同孔、同域组合样配对，按孔内测深差
  作为滞后距离；不将不同钻孔的空间距离混入。
- 理论拟合（GSTools `fit_variogram`，就地更新模型、返回三元组）：
  Spherical / Exponential / Gaussian，nugget + sill + range；
  记录拟合方法（scipy trf + soft_l1 损失）、目标函数、残差与 R²；
  **不以 R² 单一指标决定模型**；参数受地质合理性约束（range>0、
  nugget≥0、sill>nugget）；人工参数注入走 manual 分支并记录；
  嵌套结构预留接口；主方向必须人工输入并记录来源，
  不把全局 XYZ 默认当矿床主方向。
- 纪律：不自动特高品位截顶；数据不足明确报告；所有结果保留输入 SHA-256；
  合成数据不得冒充真实矿床成果。
- 测试数据：Cholesky 协方差分解生成六类合成空间场（各向同性/各向异性/
  高块金/短变程/非均匀采样/双域，固定种子，精确目标协方差），
  仅存放于 tests/fixtures。
- 依赖：新增 gstools 1.7.0 及 6 个传递依赖（gstools_cython/emcee/hankel/
  meshio/mpmath/pyevtk），其余 51 包不变；pip check 无冲突；
  生成 `requirements-phase3f1-lock.txt`（58 包）。
- 验证：新增 46 项测试（空间统计 14、去丛集 10、变异函数 22），
  全量 154 项测试通过；演示运行 `F1-20261214-143820-da26de`：
  16 个空间样品、10 张图、去丛集与变异函数输出完整。

## ADR-007：三维普通克里金与交叉验证（采纳，2026-12-14，Phase 3F-2）

**背景**：在 Phase 3F-1 变异函数能力之上建立三维普通克里金（OK）估值与
交叉验证能力。本阶段仅点位估值（组合样中点作为点支持近似），
**不开发正式块体模型、不计算资源量**。

**决策**：

- 模块：新增 `src/neighborhood_engine`（搜索椭球、域隔离、样品配额、
  方向分区）、`src/kriging_engine`（GSTools CovModel 构建、OK 求解器、
  批量估值与运行控制）两个平级模块；`src/validation` 扩展交叉验证
  与验证指标；演示管线 `src/run_engine/phase3f2_pipeline.py`；
  配置文件 `config/algorithm_profiles/search_neighborhood.yaml` 与
  `ordinary_kriging.yaml`。
- 混合架构：**GSTools + PyKrige + GeoLab Neighborhood Engine**。
  GSTools 负责 CovModel 定义（Spherical/Exponential/Gaussian、
  nugget/sill/range、anisotropy、rotation）与小规模全局对照；
  PyKrige 1.7.3（`pykrige.ok3d.OrdinaryKriging3D`）作为独立对照实现；
  GeoLab 自研 OK 求解器 + 邻域搜索为**生产接口候选**。
  GSTools Ordinary 对全部条件样品建矩阵，禁止直接用于大型全样品全局估值；
  PyKrige 原生移动窗口先独立测试，不与 GeoLab 自定义邻域搜索混用。
- 接口兼容性（已实测）：GSTools CovModel 经 `pykrige_kwargs` 属性族
  传给 PyKrige OK3D 后，exact_values=True 下估值与方差**完全一致**，
  含各向异性 len_scale=[80,15,15] 与三维旋转 angles=[30°,20°,10°]；
  exact_values=False 两者不一致（≈0.03 量级）→ 生产接口固定精确插值模式，
  cond_err 显式处理。PyKrige 1.7.3 对 int64 坐标报类型错误 →
  坐标必须显式 float64。
- 各向异性坐标处理：GSTools `isometrize(pos)` 返回 (3,N)，
  `M = matrix_isotropify @ matrix_derotate`（先 derotate 再缩放，
  derotate 为 Tait-Bryan z→y→x、取负角交替符号）。GeoLab 方位/倾伏约定：
  X=Easting、Y=Northing、Z=Elevation（向上为正）、方位自北（+Y）顺时针、
  倾伏向下为正；主轴单位向量
  `u=(sin az·cos pl, cos az·cos pl, −sin pl)`；
  azplunge→GSTools angles 映射（已数值验证）：
  `θz=arcsin(cos az·cos pl)`、`θy=atan2(sin pl, sin az·cos pl)`、
  `θx=0`（仅 semi_major==minor 时成立；三轴不等须显式 gstools_angles）。
  搜索椭球在 `isometrize` 变换空间内以球查询，与变异函数主方向一致。
- OK 求解器数学约定（已与 PyKrige/GSTools 三方对照 ~1e-15）：
  变差函数系统 `[[γ_ij,1],[1,0]]·λ=[γ_i0,1]`；对角 γ_ii=0
  （块金体现在非对角项与 k0 向量，与 PyKrige 对角置零约定一致）；
  exact 模式下目标与样品重合项（h0≤1e-12）置 0（精确插值）；
  带测量误差（cond_err>0）时对角加 σe² 且方差公式为
  `σ² = λ·γ₀ + μ + σe²·‖λ‖²`（σe²·‖λ‖² 项不可省略）；
  条件数 >1e12 伪逆回退并记录；浮点误差内微小负方差按容差截零并记录，
  明显负方差 FAILED；负估值不截零。
- 点支持边界：组合样为有限长度支持，以中点坐标作点支持近似
  （每个 run_meta 与验收报告均注明）；点位克里金结果**不是**块体平均
  品位，不用于资源量计算。
- 交叉验证策略：LOOCV / Leave-One-Hole-Out / Spatial Block CV 三种；
  变异函数参数冻结自 Phase 3F-1 全部数据拟合 → 标注
  **fixed-variogram conditional validation**（本阶段不开展每折重拟合
  的完整独立验证，不伪造）；留出样品品位不参与任何参数拟合；
  钻孔不足（<3）报告数据不足；区块尺度敏感性参考变程与钻孔分布；
  指标含 ME/MAE/RMSE/MedAE/Pearson/Spearman/回归斜率截距/
  标准化误差/RMSSE/90%95% 预测区间覆盖，**不以 R² 单一判断**。
- 依赖：新增 **PyKrige 1.7.3**（BSD-3-Clause；requires_python≥3.9；
  运行时依赖 numpy≥1.20 + scipy<2,≥1.5.4；cp312 win_amd64 预编译 wheel；
  未装 doc/plot/sklearn extra）。**未安装** PyTorch/CUDA/PyKeOps/
  GSTools 新版本/GeostatsPy/PyGSLIB；GSTools 保持 1.7.0。
  生成 `requirements-phase3f2-lock.txt`（59 包），pip check 无冲突。
- 验证：新增 50 项测试（邻域 15、克里金 17、交叉验证与指标 18），
  全量 **204 项**测试通过；关键计算与 PyKrige OK3D、GSTools krige 三方
  独立实现对照（差异 ~1e-15）；演示运行 `F2-20261214-152522-2aaa9e`
  （点位估值 731 目标、LOOCV/留孔/空间分块、邻域敏感性、10 张图）。

## ADR-008：块体模型几何与地质域编码（采纳，2026-12-14，Phase 3G-1）

**背景**：建立规则块体模型几何框架、子块、地质域编码与体积占比，
为后续块体克里金与资源量估算打基础。本阶段不执行块体克里金、
不计算吨位/金属量、不进行资源量分类。

**决策**：

- 模块：`src/block_model_engine/`（原空目录，本阶段填充）——`schemas.py`
  （Block Schema/域占比 Schema/元数据/BlockKrigingInput 接口）、
  `grid.py`（规则网格+旋转+双向坐标变换+查询）、`subblocking.py`
  （固定比例与边界一级细分+几何验证）、`domain_coding.py`（规则网格
  编码、封闭网格编码与网格检查、CENTROID_ONLY 标记）、
  `volume_fraction.py`（确定性采样 2/4/8 + 收敛性）、`gempy_adapter.py`、
  `export.py`（Parquet/VTU）、`visualization.py`（PyVista，含交互 pick）；
  配置 `config/algorithm_profiles/block_model.yaml`；
  演示管线 `src/run_engine/phase3g1_pipeline.py`。
- **坐标与旋转约定**（禁止屏幕/渲染坐标）：世界 X=Easting、Y=Northing、
  Z=Elevation（向上），右手系；网格原点=模型局部**最小角点**；旋转顺序
  azimuth（绕 Z，自北 +Y 顺时针）→ dip（绕 X'，向下为正）→ roll
  （绕 Y''，逆时针为正）；全局→局部 `R = R_y(roll)·R_x(dip)·R_az`，
  其中 `R_az = [[sin az, cos az, 0], [−cos az, sin az, 0], [0,0,1]]`
  （az=0 主轴指北、az=90 指东）；局部→全局 Rᵀ。测试锁定 az=90 恒等、
  az=0 主轴 +Y、往返一致、矩阵正交。
- 网格：nx,ny,nz=ceil(extent/size)，边界块截断（geometry_status=
  TRUNCATED、真实尺寸保存），不生成范围外块体；block_id =
  `{model}-P{i:05d}-{j:05d}-{k:05d}`（稳定可复现）；分块（chunk）生成、
  max_blocks 上限与内存估算；按 bbox 与 block_id 查询。
- 子块：第一版固定比例细分 + 边界块一级细分（体积分数混合判定
  max_domain_fraction < 1−0.02 或相邻块域变化）；验证器强制：子块互不
  重叠、完全在父块内、体积和=父块体积、ID 唯一、parent 可追溯、
  无零/负体积；细分层级受 max_subdivision_level 限制（禁止无限细分）。
- 域编码：优先 Regular Grid Coding（GemPy lith_block 经适配器转
  GeoClassificationGrid，变换一致时按最近单元索引）；Closed Mesh Coding
  使用前必须通过网格检查（闭合性/非流形边/重复面/退化面/包围盒与期望
  范围一致性），不闭合或坐标不一致的实体不得用于正式编码；仅中心点
  编码必须标记 CENTROID_ONLY 仅供展示；重叠实体 hits>1 不静默重复计量。
- 体积占比：确定性规则采样（2×2×2/4×4×4/8×8×8，测试分辨率，非生产
  参数），默认 4；UNASSIGNED 单独记录；DOMAIN_CONFLICT 单独记录且不
  重复计量；各域占比总和 ≤1（容差 1e-9）；收敛性对比 2/4/8 并报告
  最大占比差；数值近似方法写入报告；精确几何求交接口预留。
- GemPy 适配：`raw_arrays.lith_block`（展平 C-order i,j,k，实测）+ 
  `grid.regular_grid.extent/resolution/dx`（实测 20 分辨率→dx=50）；
  lith_block 哈希保留；save_model 有开发中提示，不作为唯一数据来源；
  类别编码保留并允许外部覆盖；不改 Phase 3C 历史模型。
- 数据输出：`data/processed/block_models/<run_id>/` 三个 Parquet
  （blocks / block_domain_fractions / block_model_metadata）+ VTU；
  品位/吨位/金属量字段不存在（未估值保持 NULL）；每次运行独立 run_id。
- 未来 Block Kriging：只定义 `BlockKrigingInput` 接口（block_id/质心/
  尺寸/几何体积/估值域/域占比/变异函数模型 ID）；下一阶段采用
  **离散化块体克里金**，必须计算点-块与块-块平均协方差，禁止把点位
  克里金平均宣称为块体克里金。
- 性能：分块生成、不构造无上限三维数组、不建 N×N 矩阵、记录几何与
  占比耗时及文件大小、高分辨率模型发资源预警（max_blocks 拦截）。
- 依赖：**零新增**第三方依赖（复用 numpy/pandas/pyarrow/pyvista/gempy）；
  锁定文件维持 59 包。
- 验证：新增 **47 项**测试（网格/坐标变换/子块/导出 26，域编码/体积
  占比/GemPy 适配 21），全量 **251 项**测试通过；演示运行
  `G1-20261214-155825-141f16`（4000 父块，400 混合父块细分 3200 子块，
  子块验证通过，占比 2/4/8 收敛 0.25→0.125，7 张图）。

