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

