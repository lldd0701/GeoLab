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


## ADR-009：离散化块体普通克里金（采纳，2026-12-14，Phase 3G-2）

**背景**：Phase 3G-1 已交付父块/子块几何与地质域体积占比。本阶段实现三维
块体普通克里金：点-块与块-块平均协方差、Nugget 正确收敛、多域独立估值与
混合域合成、多元素支持；不开发正式资源量分类。

**决策**：

- 模块：在 `src/block_model_engine/` 内扩展（不新建重复目录）——
  `block_support.py`（块体离散化：单元中心 (i+0.5)/n，2/4/8/16 测试
  分辨率，局部框架→世界坐标经正交变换）、`block_covariance.py`
  （点-块平均半变差 γ̄(p,V) 与块内平均半变差 γ̄(V,V)；d≤1e-12 时 γ=0，
  即 C(0)=sill；块内对角置零；纯块金模型解析纪律：C̄(V,V)=nugget/N、
  γ̄(V,V)=nugget·(1−1/N)；成对计算按 chunk 分块向量化，不建 N×N×3
  无界数组）、`block_kriging.py`（DomainBlockKrigingConfig、
  BlockKrigingEngine：单一全量邻域索引 + 按域 cKDTree 域隔离；块 OK
  系统 K·λ=k₀、k₀=[γ̄(pᵢ,V),1]；块方差 σ²=λ·k₀+μ−γ̄(V,V)；混合域按
  有效体积分数合成 Σw·ẑ_d、合成方差 Σw²σ²_d 误差独立近似；只估值
  active leaf，禁止父块与子块重复估值）、`block_validation.py`
  （平面界面解析块平均 + Sutherland–Hodgman 精确占比 + 可分离正弦
  合成场 + 数值参考 + RMSE/方差有效性/分辨率收敛/块尺寸效应指标）。
- **先决审计修正**：3G-1 Block Schema 缺 is_leaf/is_active，已补并落地
  `mark_leaf_activity`/`active_leaf_blocks`/`leaf_volume_audit`；3G-1
  `subdivide_block` 质心在旋转网格下错误（世界坐标直接加局部偏移），
  已改为经 `local_to_global` 正交变换。
- **Nugget 纪律**：GSTools `variogram(0)=nugget`（非 0），与 3F-2 注释
  假设相反；所有协方差路径对 d≤1e-12 显式置零。禁止把离散点矩阵对角项
  重复计入连续块体协方差（单元测试 6 项纯块金解析断言精确通过）。
- **网格旋转与轴对齐**：az=0 主轴指北（+Y）；az=90 为轴对齐（R=I）。
  演示与合成场验证用 az=90（解析块平均成立）；旋转网格的子块质心修复
  由 3G-1 旋转测试覆盖。
- 求解：复用 Phase 3F-2 OK 求解纪律（γ(0)=0、条件数 >1e12 伪逆回退、
  负方差容差、cond_err 可选测量误差）。块估值与同邻域 64 离散点点克里金
  均值机器精度一致（共享 K 矩阵），块方差 < 点方差均值（支撑平滑正确）。
- 输出字段：BlockRecord 新增 9 个估值字段（analyte/estimated_grade/
  kriging_variance/kriging_std/neighbor_count/distinct_hole_count/
  estimation_status/variogram_model_id/estimation_domain_id），默认
  None 不预填 0；BlockDomainEstimate（块×域×元素独立）与 BlockEstimate
  （块×元素合成）独立落盘；状态常量 EST_*/BLOCK_*/COMPOSITE_DOMAIN。
- 输出：`data/processed/block_models/<run_id>/` 的 blocks /
  block_domain_fractions / block_model_metadata / block_estimates /
  block_domain_estimates Parquet + block_model_kriging.vtu（29 个单元
  数据字段，含 5 元素 grade/var/std + is_leaf/is_active + est_code）；
  `outputs/reports/block_model/<run_id>/` 12 张图（5 元素品位、方差、
  未估值灰显、混合域、水平/垂直切片、界面放大、方向变差函数）+ 元数据
  JSON + file_manifest。每次运行独立 run_id。
- 验证（全部合成数据）：575 样品（5×5 孔 × 23 层）对 6660 active leaf ×
  5 元素；Mo RMSE 0.071 / corr 0.961；离散分辨率 2→16 最大块品位差
  2.0e-3→1.2e-4、平均方差 0.0819→0.0751 单调收敛；块尺寸效应（父块 vs
  子块体积加权）corr 0.983；域隔离删样品不变性（单元测试）；各向异性
  方向在协方差层确定性断言（估值层方向信号弱，报告注明）；体积守恒
  conserved=true。var/MSE 因确定性平滑合成场与共享变差函数模型呈
  元素相关偏差（Mo/Cu/Re/Au 偏保守、Ag 场幅 >> sill 而偏低），属
  合成演示已知行为，报告注明。
- 测试：新增 47 项（test_block_covariance 21 + test_block_kriging 26），
  全量 298 项通过；pip check 通过。
- 依赖：**零新增**第三方依赖；环境与 requirements-phase3f2-lock.txt
  逐包一致（59 包；仅 pip 本体版本不同）。配置
  `config/algorithm_profiles/block_kriging.yaml`（YAML 为参数规范文档，
  管线用一致的内联字典，不引入 PyYAML）。
- 本阶段不开发正式资源量分类；下一阶段（若开展）需按规范执行分类规则，
  且块体克里金已预留 kriging_variance/estimation_status 等输入。

**验证**：全量 298 项测试通过；演示运行 `G2-20261214-170320-5a69f8`；
GitHub main 提交 `phase3g2: block kriging engine`（不打 Tag）。

## ADR-010：Phase 3H 资源评价（复用块体模型 + 密度 + 吨位/金属量 + 边界品位 + 分类证据）

- 状态：已接受（2026-12-14）
- 背景：Phase 3G-2 已产出块体模型（几何、域体积占比、多元素块体克里金
  与方差）。3H 将其转化为吨位/品位/金属量与品位-吨位曲线，形成资源估算
  工作流；不重新开发克里金、统计与三维可视化引擎。
- 决策：
  - 代码落 `src/resource_engine/`（ADR-001 规划的顶层目录，此前为空）：
    schemas / density / tonnage / cutoff / classification 五模块。
  - 密度：`DensityRow` 口径含 density_basis 与 density_unit；统计与
    异常检查（物理界 + 域内 k·σ）只标记不删除；赋值方法 AUDITED
    （经审核域平均密度：显式参数 + 审核人，缺失域不回退）与
    FROM_SAMPLES（域样品均值）两种；无真实数据域 → density/tonnage
    NULL，禁止自动假设值。
  - 吨位：只计 is_active & is_leaf（父子禁止重复计量，单元测试 +
    管线守恒审计双重保证）；混合域按体积占比分域，各域独立保留
    （Domain Volume = Block Volume × Fraction；Domain Tonnage =
    Volume × Density）；UNASSIGNED/DOMAIN_CONFLICT 块 → NULL。
  - 金属量：品位单位决定公式——percent → Tonnes×Grade/100；
    g/t、ppm → Tonnes×Grade/1,000,000；Mo/Cu=percent、
    Re/Au/Ag=g/t；品位取 3G-2 域级估值，非 OK → NULL（不预填 0）；
    域级汇总采用吨位加权平均品位。
  - 边界品位：SCOPE_BLOCK（块合成品位选整块）与 SCOPE_DOMAIN
    （域品位选域吨位，支持单域统计）；多 cutoff 可配置（演示：
    Mo/Cu 0.03–0.20%、Re/Au/Ag 0.5–5 g/t，均为测试参数）；输出矿石
    吨位/吨位加权平均品位/金属量/块数/域吨位分布；每元素吨位-品位-
    金属量曲线（3 行子图 PNG）；不自动假定经济边界品位，结果 note
    明确“测试参数，不构成经济边界结论”。
  - 资源分类：只记录证据（钻孔分布/样品密度/域连续性/变异函数与估值
    参数/克里金方差/邻域统计/留孔 CV/地质可信度/密度质量），状态
    PENDING_QP_REVIEW；确认接口要求类别显式给出 + 证据齐全 + 审核人，
    非 QP 角色 → PENDING_QP_REVIEW；**不自动分类**；不计算储量、
    不生成经济可采结论。
  - 留孔 CV 复用 3F-2 `leave_one_hole_out`（fixed-variogram conditional
    validation）；本阶段顺手修复 `_fold_metrics`：预测失败的样品显式
    计 `n_failed` 且不污染折级指标（此前 NaN 传播使整折 RMSE=NaN，
    域边缘邻域不足时触发——合成演示域 1/2 各 2 个失败预测）。
  - 管线 `src/run_engine/phase3h_pipeline.py`：读 3G-2 四表 → 合成密度
    样品（575 点，界面 z=-100-0.3x 两域，域均值 2.65/2.85 g/cm³ +
    N(0,0.04)，非真实测定）→ 密度统计/赋值 → 吨位/金属量 → 边界品位
    曲线 → 分类证据 → PyVista 渲染（块密度/吨位/品位/金属量）→
    Parquet/JSON/PNG；配置 `config/algorithm_profiles/
    resource_evaluation.yaml`（与管线内联字典一致，不引入 PyYAML）。
  - 依赖：**零新增**；环境与 requirements-phase3f2-lock.txt 逐包一致。
  - 输出：`data/processed/resource_evaluation/<run_id>/`（7 Parquet +
    分类证据 JSON）与 `outputs/reports/resource_evaluation/<run_id>/`
    （9 图 + 元数据 + manifest），`data/processed/density/<run_id>/`
    （密度样品）；`data/`、`outputs/` 不入 Git；每次运行独立 run_id。
- 后果：为后续吨位-品位曲线经济解读与资源分类人工流程提供完整输入；
  本阶段无储量、无自动分类、无经济结论。

**验证**：全量 323 项测试通过；演示运行 `H-20261214-173957-8c91f6`
（6660 active leaf，体积守恒 conserved=true，5 元素吨位/品位/金属量，
Mo 留孔 CV RMSE 0.067 / ME -0.004，分类状态 PENDING_QP_REVIEW）。

## ADR-011：浏览器地质建模工作台（采纳，2026-12-14，Phase 4.1）

**背景**：Phase 3C–3H 已产出地质模型（GemPy）、钻孔数据、组合样、变异函数、
克里金与块体模型、资源评价等全套成果（Parquet/VTU/VTI/PNG/JSON），但查看这些
成果仍需逐条跑命令行脚本。需要一个把现有计算能力整合起来的本地 Web 工作台。

**决策**：

- **技术栈**：Trame 全家桶——`trame==3.13.2`、`trame-pyvista==0.3.6`、
  `trame-vuetify==3.3.0`、`trame-vtk==2.11.17`、`trame-client==3.13.6`、
  `trame-server==3.15.0`、`wslink==2.6.0`。选 3.13.x 而非 4.0.0（3.x API
  更稳定、生态样例多）。**不升级** GemPy/GSTools/PyKrige/VTK 等核心包
  （`pip freeze` 对照：核心包版本与 Phase 3F-2 锁文件逐包一致）。
  PyVista 0.49.3 已将 trame 集成拆到独立包 trame-pyvista，不再内置于
  pyvista.trame。新增 24 个包（含传递依赖）：其中 **PyYAML 6.0.4 与
  more-itertools 11.2.1 为 trame 传递依赖，GeoLab 代码本身不使用 PyYAML**。
- **部署边界**：只监听 `127.0.0.1:8765`（`--host 127.0.0.1`），不开放局域网/
  公网；一键启动 `start_geolab.bat`（自动开浏览器）。
- **渲染策略**：默认浏览器客户端渲染（PyVistaLocalView → vtk.js）；保留
  “服务端渲染快照”按钮作为兼容选项（离屏 plotter.screenshot → PNG data URI）。
  不开发 Vue/React 前端、不重写渲染引擎。
- **数据接入**：Artifact Registry 惰性只读扫描（只登记元数据，不加载
  Parquet 内容），自动识别 3C–3H 各阶段成果与 run_id；扫描不到的功能一律
  显示“未生成”，不创建虚假数据。界面不硬编码路径/字段。
- **AI 接口**：GeoLab Tool Registry 固定 8 个工具
  （load_project / show_geological_model / show_block_model / query_block /
  query_drillhole / generate_section / run_grade_statistics /
  run_resource_report），AI/脚本只能经 `ToolRegistry.invoke()` 操作现有模块，
  不直接修改底层文件与算法；唯一写入为 generate_section 的 PNG（工具定义内
  输出，落 outputs/web_app/）。本阶段只做注册与接口调用测试，不开发复杂 Agent。
- **页面结构**：VTabsWindow + VTabsWindowItem 单页挂载（Vuetify 3 无
  `VTabItem`，trame 3.13 组件名为 `VTabsWindowItem`）；PyVistaLocalView 在
  页面三维卡片（VCard）上下文内创建，借助 trame `connect_parent` 机制恰好
  挂载一次（若先挂 layout.content 再 `children+=` 到卡片会双重挂载产生多个
  画布）；三维画布容器固定 `calc(100vh - 150px)` + min-height，杜绝无约束
  高度膨胀把内容挤出视口。
- **trame 3.13 事件模型**（实测硬规则，后续开发必须遵守）：
  - 按钮 → 服务端控制器：`click=("fn",)` 元组生成 `trigger('fn')`；控制器必须
    用 `ctrl.trigger("fn")(func)` 注册（`ctrl.fn = func` 只建 Python 侧函数，
    不进触发器表，客户端触发时报 “Trigger … seems to be missing”）。
    `click="fn()"` 字符串会被当作客户端 JS 表达式（`fn is not a function`）。
  - 值驱动动作（VSelect/VSwitch/VSlider/复选框）：Vuetify 3 **不发送 change
    事件**（`change=` 生成 `@change` 无人触发），改用服务端 `@state.change(key)`
    监听器，由 v-model 状态同步触发。
  - 纯客户端表达式（切页、关对话框）直接传字符串：`click="active_view = 'block'"`
    、`click="snapshot_open = false"`（JS 小写 false）。`html.Script` 会被 Vue
    模板编译剥离，不能放运行时脚本；moustache `{{ a.b }}` 用普通字符串子节点
    即可（`html.Template` 包裹会渲染成空 template）。
  - 组件树必须用 `with` 块构建（元素构造时自动挂到最内层活动上下文）。
- **三维视图推送门控**：三个页面的场景各自独立；`scene.on_change` 统一改为
  按 `active_view` 门控转发（仅激活页推送），切页时对激活页做一次全量同步，
  减少隐藏页面的无谓数组推送。

**已知问题（本阶段接受）**：

- trame-client 3.13.6 在页面关闭/重连路径存在崩溃缺陷（上游 Kitware/trame-client
  **issue #76**，`n[i[e]] is not a function`），已修复于 4.1.x 但 3.13.x 未回填；
  只影响页面关闭瞬间的日志，不影响正常使用。后续如需升级 trame 全栈 4.x 需
  评估 3.13 API 兼容性。
- `POST /paraview/ → 405` 为 trame-vtk 的 ParaViewWeb 客户端良性探测，无害。
- 快速连续场景更新时，trame-vtk 序列化缓存被新 push 清空，客户端按旧 hash 取
  数组会偶发 `KeyError` / “Error getting data array”；客户端自动重试恢复，
  最终渲染正确。属 trame-vtk 缓存时序竞态，记录在案。

**后果**：本地浏览器可一站式查看 3C–3H 全部成果（6 页面：总览/三维地质/
块体/资源评价/钻孔/工具），保留现有本地计算引擎与命令行管线；新增依赖锁定
文件 `requirements-phase4.1-lock.txt`（82 包全量锁定）与 14 项 Web 集成测试。


## ADR-012：实时钻孔数据接入与模型更新（采纳，2026-12-14，Phase 4.2）

**背景**：Phase 4.1 工作台只能查看历史成果；新钻孔数据进入项目仍需手工跑
导入脚本与各阶段管线。需要一条"新数据进入 → 识别/QA/QC → 人工审核 → 入库
→ 三维刷新 → 模型更新"的受控链路。

**决策**：

- **接入双通道**：浏览器 CSV 上传（多文件）+ `data/incoming` 目录 Watchdog
  监控（仅顶层 `*.csv`，防抖 1.5s）。六类文件（Collar/Survey/Lithology/
  Assay/Structure/Density）按"精确标准列名 → 同义词表"两轮匹配自动识别字段，
  复用 `data_engine` 六个 reader（均支持 `colmap`）。SHA-256 去重仅在批次进入
  REVIEW_REQUIRED 时登记——FAILED 批次（从未入库）修正后允许重交。
- **状态机**：DETECTED → VALIDATING → REVIEW_REQUIRED →（审核）APPROVED →
  COMPLETED；FAILED / REJECTED 为终态。**审核通过才写入项目数据版本**
  （`data/processed/drillholes/<batch_id>/`），基线为 `BASELINE-FIXTURES`
  （tests/fixtures 四表），版本元数据记录 parent_version / reviewer /
  review_note，历史版本不覆盖。
- **处理链**：识别 → 字段标准化 → QA/QC（复用 `qaqc_engine.runner.run_qaqc`，
  六类行合并检查）→ 轨迹重建（复用 Minimum Curvature，采样间隔可配）→ 新旧
  差异比较 → 导入报告（Markdown）。合成演示中跨孔重复 sample_id 被 QA/QC 拦截
  为 ERROR，验证了审核关卡有效性。
- **三维实时刷新**：轨迹来自轨迹重建产物（`data/processed/trajectories/`），
  新审核钻孔自动出现；数据版本切换用内存重建（`load_version_trajectories_frame`
  ，不落盘）；新旧对比把**上一版本**轨迹灰色叠加（版本列表含基线，基线为最早
  版本故切到基线时无更旧版本可对比）。
- **模型更新面板**：五个任务按依赖链
  trajectory → geological_model → domains → grade_estimation → block_model，
  可单独触发或一键链式执行（单工作线程 FIFO）。任务懒导入真实管线
  `run_engine/phase3{e,f2,g2,h}...` 的 `main()`；geological_model 运行前快照
  `phase3c_demo` 到 `outputs/models/geological_versions/<MU id>/`；3F-2/3G-2/3H
  管线自带 run_id 子目录天然保留历史；每次任务输出 task.log + diff_report.md。
- **实时推送**：trame 官方 StateQueue 机制（工作线程每 3s 入队
  ingestion/model_update 快照，事件循环 `create_state_queue_monitor_task` 应用
  到 state；`on_server_ready` 处理器必须是 async 函数），Dashboard/接入/更新页
  通过 `@state.change("live_ing"/"live_mu")` 实时刷新。
- **不重复造轮子**：QA/QC、轨迹、GemPy、克里金、块体模型全部只调用既有引擎与
  管线入口，不新增算法实现；新增第三方依赖仅 watchdog（目录监控）。

**修复记录（本阶段实测定位）**：

- `provenance.new_run_id` 秒级时间戳同微秒连调产生重复 id → 加进程内计数器
  混入哈希种子（否则一键链 5 个任务同 run_id、只执行第一个）。
- 轨迹重建 `float(p[3])`（折线点仅 x,y,z 三列）→ 用
  `np.arange(md_first, md_last+1e-9, step)` + `traj.query_md` 采样；CSV 往返后
  空字符串变 NaN → 字符串字段恢复 `""`。
- SHA 登记时机错误导致 FAILED 批次重交被误判重复 → 仅 REVIEW_REQUIRED 登记。
- Web 端 `click="if (...)"` 不是合法 JS 表达式（trame 用 `new Function`
  编译）→ 删除隐藏 input + `$refs` 触发写法，改为直接可见的原生文件输入。
- `DrillholeScene` 旧版对比帧从未赋值（`_old_frame` 恒为 None）→ reload 时按
  版本列表加载上一版本帧；版本列表补入 BASELINE-FIXTURES。
- `load_version_tables` 对 0 字节历史表文件抛 EmptyDataError → 按空表处理。

**后果**：端到端演示"合成新孔 DH-003/DH-004 六类文件 → QA/QC 拦截 → 修正 →
审核通过 → 轨迹重建（4 孔 206 点）→ 三维显示 → 模型更新链 5 任务 SUCCESS"
完整跑通；新增 27 项测试（接入 16 + 模型更新服务 9 + Web 场景 2）；
全量 364 项测试全绿；依赖锁定 `requirements-phase4.2-lock.txt`。

## ADR-013：AI 地质建模助手（采纳，2026-12-15，Phase 4.3）

**背景**：Phase 4.1/4.2 已把全部计算能力整合进本地 Web 工作台，并预留了
8 个只读工具接口。需要一条"自然语言 → 注册工具调用 → 三维/表格结果回显"
的对话通道，让用户不改代码即可操作已有地质建模、钻孔管理、块体估值与资源
评价能力，同时保证 AI 不直接触碰底层文件与算法。

**决策**：

- **统一 Model Provider Adapter**：`OpenAICompatProvider` 用 requests 直连
  `{base}/chat/completions`（tools / tool_choice=auto / temperature 0.2），
  任何 OpenAI 兼容服务只需配 Provider / Base URL / API Key / Model。
  `PROVIDER_PRESETS` 预置 openai、kimi（api.moonshot.cn）、deepseek
  （api.deepseek.com）、glm（open.bigmodel.cn）、doubao
  （ark.cn-beijing.volces.com）与 mock 六组；`MockProvider` 供离线演示与
  测试，按用户文本关键词路由到**真实注册工具**、脚本化回复，不冒充真实 LLM。
  **零新增第三方依赖**：HTTP 用既有 requests，`.env` 用内置极简解析
  （环境无 python-dotenv）。
- **API Key 纪律**：读取优先级 环境变量 `GEOLAB_AI_*` > 根目录 `.env` >
  `config/ai_provider.env`；`.env` 在 .gitignore 中，示例模板
  `config/ai_provider.env.example` 不含任何密钥；前端只显示 provider / model /
  configured / key_source（有无配置），安全摘要函数永不返回密钥本身。
- **工具纪律**：Tool Registry 从 8 扩到 16（新增 ingest_drillhole_data /
  run_qaqc / compare_model_versions / rebuild_drillhole_trajectory /
  run_model_update / query_run_status / filter_blocks /
  export_analysis_report），全部复用既有 Data Engine / QAQC / 模型更新 /
  块体/资源引擎，不新增算法。`ToolSpec` 增加 `requires_confirmation` /
  `long_running` 标志；`CONFIRM_TOOLS = {ingest_drillhole_data,
  rebuild_drillhole_trajectory, run_model_update}`——导入、轨迹重建、模型重算
  必须先经用户确认；`LONG_RUNNING_TOOLS = {run_model_update}`——异步提交返回
  task_run_id；ModelUpdateService 新增 CANCELLED 状态与 cancel()（排队可取消，
  运行中拒绝）。每个工具固定参数 Schema + 类型校验，未知参数拒绝；AI 只通过
  `ToolRegistry.invoke` 调用，不生成、不执行任何 Python/PowerShell/系统命令。
- **对话循环与线程模型**：AssistantService 在后台 daemon 线程执行对话循环
  （`geolab-ai-chat` / `geolab-ai-confirm`），trame 3.13 的 trigger handler 在
  事件循环内同步执行，长耗时 Provider 调用不得直接放 trigger；结果经
  StateQueue + `create_state_queue_monitor_task`（delay 0.25s）推回 state
  （与 Phase 4.2 的 live 快照队列并存，双队列）。每次执行持久化
  `outputs/reports/ai/tool_calls.json`（参数、输入版本、run_id、输出）与对话
  记录 `conversations/ai_*.json`；AI 不得绕过 QA/QC 与现有数据管理流程。
- **数据源修正**：真实 3G-2 数据的品位/体积/域/块号等 28 个数组在 **VTU 单元
  数组**（grade_Mo / krig_var_* / volume / dominant_domain_id / block_id /
  centroid / is_active / is_leaf），而 blocks_frame（Parquet）是长表
  （analyte / estimated_grade，无 grade_Mo 列）。因此 AI 场景与 filter/compare/
  export 工具统一 **VTU 优先、blocks_frame 回退**；钻孔轨迹在 ProjectService
  无 drillholes_frame 时回退 spatial_samples_frame。
- **UI 动作按钮**：工具结果生成动作（定位钻孔/打开块体视图/刷新任务进度），
  助手小结按"继承上一条工具消息动作"规则保留按钮（否则小结会把按钮状态清空）；
  确认/取消按钮的 v_show 挂在 VBtn 上（挂在 Div 上不生效）。

**修复记录（本阶段实测定位）**：

- MockProvider 路由 `all()` 匹配过严 + `_pending` 队列导致空参工具被调用两次
  → `any()` 匹配 + 工具结果只统计"最后一条用户消息之后"的 tool 消息。
- tools.py 三个 handler 误引用 `state.assistant` 拿场景（实际在
  `state.ai_scene`）→ 改引用；`_compare`/`_filter` 把 dict 字符串化 → 取
  `res["png"]`；`highlight_blocks(ids, element)` 位置参数错位 → 关键字调用。
- **trame/Vue 前端编译崩溃**：`label=("中文…",)` 元组+中文字面量被当作 JS
  状态绑定表达式（new Function 编译）报 `SyntaxError: Invalid or unexpected
  token` 导致整页白屏；moustache 字符串子节点同样触发。修复：字面文本一律用
  普通字符串或 list children，moustache 改为 `text=("state_key",)` 属性绑定
  （用 scratch 最小应用 8766 端口隔离定位，调试文件已移除）。
- 助手小结覆盖工具动作按钮（定位钻孔在浏览器实测 display:none）→ `_append`
  对 assistant 消息继承上一条的 actions；确认按钮行挂在 html.Div 的 v_show
  不生效（Vue 不处理非组件属性）→ 移到 VBtn。

**后果**：AI 助手完整闭环跑通——离线 mock 演示覆盖 A–G 七个场景并产出三维
截图；浏览器实测 filter_blocks（6652/6660 块）、模型更新确认-取消、
query_drillhole 三维内嵌与"定位钻孔"跨页同步均正常；新增 38 项测试，
全量 402 项全绿；`pip check` 无破损依赖；依赖锁定
`requirements-phase4.3-lock.txt`。**真实 LLM 路径已实现但本机无 API Key
未实测（演示用 mock）；所有数据为合成演示，未经过真实矿区数据验证。**


## ADR-014：网格单元顺序契约（采纳，2026-12-15，Phase 5 缺陷修复）

**背景**：Orebit 01-Emas 验收管线把岩性/蚀变/距脉距离场写入
`orebit01_grid_classes.vti` 后，三维视图里矿脉单元"散成一片"，厚度方向
展布 91 m，而标定脉厚仅 3.52 m。复盘发现 `cell_centers(extent, res)` 用
`np.meshgrid(..., indexing="ij")` 后直接 `ravel()`（C 序，**k 最快**），而
VTK `ImageData` 的单元编号是 **i 最快**。`img.cell_data["lith_class"] = lith`
按数组下标写入，于是"值是对的、位置全错"。

**决策**：

- **唯一契约**：`cell_centers()` 返回的顺序必须与
  `pv.ImageData(...).cell_centers().points` 逐点一致（i 最快 → j → k），
  实现为 `ravel(order="F")`。任何按单元写 `cell_data` 的入口都只使用这一份
  中心点数组，禁止另行构造索引。
- **回归测试**：`tests/test_phase5_orebit_grid.py` 断言三点——与 VTK 顺序
  逐点一致（<1e-6 m）、x 变化最快、按索引回写后矿脉类仍是一张厚度方向
  亚米级薄片。该测试在修复前必失败，修复后 3 项通过。
- **诊断信号**：对矿脉单元做 PCA，σ 应呈"长 × 中 × 极薄"三轴分离
  （实测 293.6 × 128.7 × 2.2 m）；若最小轴达到单元尺度数十米，即为顺序错位。
- **连带确认**：克里金目标点（parquet 的 x/y/z）一直是真实世界坐标，
  607 点与矿脉实体单元逐点重合（max 1.9e-9 m），因此品位着色本身从未错位；
  错位只影响 VTI 中的 lith/alt/dist 三个场。
- **中线面语义**：`vein_centerline_surface.vtp` 是局部 (u,v,0) 参考平面
  （带 w_est 点数据），不是零等值面，拟合范围大于模型网格；显示时统一
  裁剪到网格包围盒，避免呈现为穿出模型的"巨墙"。

**后果**：重跑管线生成新 run `E01-20261215-132559-9a0aa7`（646.5 s），
验收指标与修复前逐项一致（命中 101/103、Au LOOCV MAE 4.43、holdout-20
MAE 5.02），证明修复只纠正空间索引、不改动任何算法结果；旧 run 保留。
网页三维与离线 HTML 的岩性/蚀变/距脉场自此与钻孔交切位置对齐。


## ADR-015：GeoLab Frontend 2.0 采用 React/Three.js 主前端 + Python aiohttp 适配层渐进迁移（采纳，2026-12-31）

**背景**：原工作台（Trame + PyVista）呈管理后台形态，三维视图与面板耦合在服务端
状态机中，块体与钻孔交互卡顿、跨页联动受限，且多上下文（UTM 48S 金银脉、局部斑岩
Mo 块体、EPSG:4547 新孔区）共用相机时坐标尺度不一致。用户要求重构为 ParaView / PZero
风格的专业三维建模工作台，同时**不重新开发地质算法**、保留 16 个 AI 工具、历史模型与
历史资源评价结果，兼容 Intel Iris Xe 核显与 1920×1080 / 1440×900 分辨率。

**决策**：

1. **主前端独立为 React 19 + TypeScript + Vite + Three.js + Zustand**（`frontend/`），
   生产构建产物由后端静态托管，入口统一为 `http://127.0.0.1:8765`（`start_geolab.bat`）。
   旧 Trame 工作台完整保留在 `http://127.0.0.1:8766`（`start_geolab_trame.bat`）。
2. **Python 侧新增零依赖 `aiohttp` API 适配层**（`src/web_app/api_server.py` +
   `data_provider.py` + 纯 numpy/struct `mesh_export.py`），复用 `ProjectService`、
   `IngestionService`、`ModelUpdateService`、`ToolRegistry` 与 `AssistantService`。
   所有计算仍走既有 Python 引擎；PyVista/VTK 用于网格处理与 GLB 转换，不进入浏览器热路径。
3. **统一单 ThreeScene 实例 + 三 Scene Context（`render_origin` 渲染偏移）**：
   7 个工作区共享一个 WebGL 上下文，切换工作区只切换图层与过滤参数；激活上下文互斥切换
   （`emas01` / `local-mo` / `dh-epsg4547`），渲染只用 `local = world - render_origin` 局部
   坐标，HUD/Inspector 仍显示原始坐标；上下文切换且渲染原点就绪后自动重新对焦包围盒。
4. **块体二进制协议 + 单 InstancedMesh**：每块 24 个 float32（96B，`stride=24`）传输位置、
   尺寸、层级、Domain、五元素品位、方差与吨位，`block_ids` 独立列表映射 `instanceId`；
   块体默认 `opacity=1.0`（禁用深度写入关闭的半透明模式）避免八叉树相邻块内部面穿插条纹。
5. **AI 场景指令桥与同步消费顺序**：后端将 `tool_log` 增量映射为 `scene_directives`
   通过 `/ai/status` 增量下发；前端带防重入锁轮询，并在同一事件循环内**顺序同步**执行
   指令队列，禁止用延迟 `setTimeout` 修改 `context`（实测会导致后一条指令上下文被旧定时器覆盖）。
   写工具继续要求确认（未确认返回 HTTP 409 / AI `pending`），API Key 仅由后端 `.env`/环境变量读取，
   Provider 配置接口白名单忽略 `api_key` 字段。
6. **未聚焦窗口 RAF 看门狗与 GPU 同步压测**：增加 40ms `setInterval` 看门狗（间隔 >110ms 时
   兜底执行 `tick`）防止后台/无头 Chrome 冻结画面；`benchmarkFrames` 每帧调用 `gl.readPixels`
   强制 GPU 同步，避免 ANGLE D3D11 异步命令提交虚高帧率。压测数据仅在内存平铺真实块体模板，
   不写入磁盘模型。
7. **许可证边界**：只借鉴 PZero（AGPL-3.0）、Loop3D GUI（LGPL-3.0）、geomodelatorgui
   （GPL-3.0-only）的信息架构与交互模式，严禁复制其代码或样式；ParaView（BSD-3-Clause）
   仅借鉴布局模式。前端运行时依赖许可证：react/three/zustand（MIT）、lucide-react（ISC）。
8. **配色与 Cut-off 展示修正**：品位色标采用 Google Turbo 官方 256 色查找表抽样的 33 控制点
   插值，CSS 图例使用 `linear-gradient(to top, ...)` 正向递增位置（规避 reverse 后百分比
   非递增被 CSS 规范钳制为纯色的缺陷）；当历史 Cut-off 配置全部低于当前块体品位下限时，
   品位-吨位展示曲线改用块体自身分位区间 Cut-off（只改显示聚合，不触碰历史资源评价文件）。

**后果**：
- 界面由后台卡片式升级为顶栏 + 7 工作区 strip + 左项目树 + 中央 Three.js 视口 + 右 Inspector/AI
  + 底部可调高分析区的专业三维工作台，支持深/浅双主题。
- 后端算法、16 个 AI 工具、历史模型版本与历史资源评价结果全部原样保留。
- 新增前端 9 项 Vitest 单元测试与后端 8 项 API 集成测试；README、架构文档与本 ADR 同步更新。
  详见 `docs/architecture/frontend_2_architecture.md` 与 `docs/architecture/frontend_2_reference_analysis.md`。
