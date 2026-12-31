# GeoLab

模块化三维地质建模系统代码库（开发代号 **GeoLab**）。

以 GemPy V3（NumPy 后端）为建模引擎、PyVista + VTK 为三维可视化栈、Blender
为高阶渲染出口，面向地质建模、矿体圈定与资源评估工作流的工程化实现。

> **状态**：**GeoLab Frontend 2.0 专业三维地质建模工作台**已完成——React 19 + TypeScript +
> Vite + Three.js + Zustand 主前端 + Python `aiohttp` API 适配层（ParView/PZero 风格四区布局，
> 7 个工作区共用单一 Three.js 渲染器，InstancedMesh 块体实例化渲染，16 个 AI 工具联动三维场景）。
> 默认入口 `http://127.0.0.1:8765`（`start_geolab.bat`）；原 Trame 工作台完整保留在
> `http://127.0.0.1:8766`（`start_geolab_trame.bat`）。后端 GemPy / GSTools / PyKrige /
> PyVista 计算引擎、QA/QC 流程、历史模型版本与历史资源评价结果全部保持不变。
> API Key 仅存本地环境变量或 `.env`。本仓库不包含任何真实地质数据。

## 开发历程

| 阶段 | 内容 | 状态 |
|---|---|---|
| Phase 1 | 环境审计（硬件、磁盘、已有软件清单） | ✅ 完成 |
| Phase 2 | 开发环境初始化（Python 3.12.10 / Git / VS Code / 虚拟环境） | ✅ 完成 |
| Phase 3A | 基础科学计算环境（NumPy / Pandas / SciPy / pyproj 等） | ✅ 完成 |
| Phase 3B | PyVista 三维可视化（VTK 9.7.2 + PyVista 0.49.3） | ✅ 完成 |
| Phase 3C | GemPy 隐式建模（gempy 2026.0.3 + gempy_engine 2026.0.3.post1 + gempy_viewer 2026.0.5，NumPy 后端） | ✅ 完成 |
| Phase 3D | 钻孔数据引擎与 QA/QC（标准化、轨迹、质量检查） | ✅ 完成 |
| Phase 3E | 矿化域管理、组合样与品位统计（Domain/Compositing/Statistics） | ✅ 完成 |
| Phase 3F-1 | 空间统计、3D 去丛集与变异函数（GSTools 1.7.0，实验/方向/孔内/理论拟合） | ✅ 完成 |
| Phase 3F-2 | 三维普通克里金与交叉验证（PyKrige 1.7.3，邻域引擎/OK 求解器/LOOCV/留孔/空间分块） | ✅ 完成 |
| Phase 3G-1 | 块体模型几何与地质域编码（规则父块/子块/域编码/体积占比/Parquet+VTU/PyVista） | ✅ 完成 |
| Phase 3G-2 | 三维块体普通克里金（点-块/块-块平均协方差、多域独立估值+混合域合成、5 元素、合成场验证） | ✅ 完成 |
| Phase 3H | 资源评价（密度赋值、吨位/品位/金属量、边界品位与品位-吨位曲线、资源分类证据） | ✅ 完成 |
| Phase 4.1 | 浏览器地质建模工作台（Trame + PyVista，本地 Web，3C–3H 成果整合与 AI 工具注册表） | ✅ 完成 |
| Phase 4.2 | 实时钻孔数据接入与模型更新（CSV 上传 + 目录监控、QA/QC 审核入库、模型更新链） | ✅ 完成 |
| Phase 4.3 | AI 地质建模助手（自然语言对话调用 16 个注册工具，OpenAI 兼容 Provider，确认/异步/持久化） | ✅ 完成 |
| Phase 5 | Orebit 01-Emas 浅成金银脉公开数据集全流程验收（ADR-014） | ✅ 完成 |
| Frontend 2.0 | 专业三维建模工作台重构（React + TypeScript + Vite + Three.js + Zustand + aiohttp 适配层，ADR-015） | ✅ 完成 |

Phase 3C 关键记录：PyVista 0.49.3 / VTK 9.7.2；19 项自动化测试通过；
模型报告 `outputs/reports/phase3c_demo_report.md`；决策记录 ADR-003。

Phase 3D 关键记录：54 项自动化测试全部通过；六类钻孔数据标准模型与数据字典、
16 条 QA/QC 规则、Minimum Curvature 轨迹（ADR-004）；最终报告
`outputs/reports/phase3d_final_report.md`。**QA/QC 演示使用合成数据
（tests/fixtures），尚未经过真实矿区数据验证。**

Phase 3E 关键记录：全量 108 项自动化测试全部通过（Phase 3D 54 项 + 本阶段 54 项）；
矿化域管理（五类域、统一 Schema、版本历史、MIXED_DOMAIN 处理）、固定长度组合样
（长度加权、残余/检出限/单位策略、Parquet 输出）与品位统计（描述统计、分域统计、
特高品位敏感性分析，禁止默认截顶）；决策记录 ADR-005；算法说明
`docs/architecture/algorithm_compositing.md`；数据字典
`docs/data_dictionary/phase3e_data_dictionary.md`；最终报告
`outputs/reports/phase3e_final_report.md`。**本阶段演示使用合成数据
（tests/fixtures），尚未经过真实矿区数据验证；不含克里金与资源量估算。**

Phase 3F-1 关键记录：全量 154 项自动化测试全部通过（Phase 3E 108 项 + 本阶段 46 项）；
GSTools 1.7.0（LGPL-3.0，无本地 Cython 编译）；组合样三维空间定位（Minimum
Curvature 轨迹、标准空间样品表）、空间统计（最近邻/成对距离/钻孔间距/域密度，
cKDTree 实现）、3D 单元去丛集（多网格偏移、Σw=n 约定、敏感性分析，仅诊断参考）、
实验变异函数（全向/方向/Downhole，Matheron 与 Cressie-Hawkins）与理论拟合
（Spherical/Exponential/Gaussian，不自动选模型）；决策记录 ADR-006；
演示运行 `F1-20261214-143820-da26de`（16 个空间样品、10 张图）。
**本阶段全部演示基于合成数据（Cholesky 合成场与合成钻孔组合样），
未经过真实矿区数据验证；不执行块体模型、克里金与资源量估算。**

Phase 3F-2 关键记录：全量 204 项自动化测试全部通过（Phase 3F-1 154 项 +
本阶段 50 项）；新增 PyKrige 1.7.3（BSD-3-Clause，cp312 预编译 wheel）；
邻域引擎（搜索椭球、域隔离、每孔配额、八分区、INSUFFICIENT_NEIGHBORS 阻断）
+ OK 求解器（变差函数系统、γ(0)=0 对角约定、cond_err 方差公式、伪逆回退）
+ 三种交叉验证（LOOCV / 留孔 / 空间分块，fixed-variogram conditional
validation 标注）；GeoLab 求解器与 PyKrige OK3D、GSTools krige 三方对照
差异 ~1e-15；决策记录 ADR-007；算法说明
`docs/architecture/{kriging_algorithm,neighborhood_search,cross_validation}.md`；
演示运行 `F2-20261214-152522-2aaa9e`（点位估值 731 目标、邻域敏感性、10 张图）。
**本阶段仅点位估值（组合样中点作点支持近似），不开发块体模型、不计算资源量；
全部演示基于合成数据，未经过真实矿区数据验证。**

Phase 3G-1 关键记录：全量 251 项自动化测试全部通过（Phase 3F-2 204 项 +
本阶段 47 项）；**零新增第三方依赖**；规则块体网格（旋转约定显式化：
原点=局部最小角、azimuth→dip→roll 顺序、往返变换、非整数倍边界截断、
block_id 稳定可复现）、子块引擎（固定比例 + 边界一级细分、几何验证强制：
无重叠/无越界/体积守恒/无零负体积）、地质域编码（GemPy 规则网格编码优先、
封闭网格检查门禁、仅中心点标记 CENTROID_ONLY、重叠不重复计量）、
体积占比引擎（确定性采样 2/4/8、UNASSIGNED 与 DOMAIN_CONFLICT 单独记录、
占比总和 ≤1、收敛性报告、数值近似标注）、GemPy 适配器（lith_block
C-order 实测、输入哈希、save_model 不作为唯一来源）、Parquet + VTU 输出、
PyVista 展示（域着色/切片/放大/交互查询）；决策记录 ADR-008；算法与
Schema 文档 `docs/architecture/{block_model_algorithm,block_model_schema,
domain_volume_fraction}.md`；演示运行 `G1-20261214-155825-141f16`
（4000 父块、400 混合父块细分 3200 子块、占比 2/4/8 收敛 0.25→0.125、
7 张图）。**本阶段不执行块体克里金、不计算吨位/金属量、不进行资源量
分类；全部演示基于合成数据，未经过真实矿区数据验证。**

Phase 3G-2 关键记录：全量 298 项自动化测试全部通过（Phase 3G-1 251 项 +
本阶段 47 项：块协方差 21 + 块克里金 26）；**零新增第三方依赖**
（环境与 requirements-phase3f2-lock.txt 逐包一致，59 包）；块体离散化
（2/4/8/16 单元中心，局部→世界正交变换）、块协方差（γ̄(p,V)/γ̄(V,V)，
γ(0)=0 约定，纯块金解析纪律 C̄(V,V)=nugget/N、γ̄(V,V)=nugget·(1−1/N)，
禁止离散点对角重复计入）、块 OK 求解（复用 3F-2 求解纪律，块方差
σ²=λ·k₀+μ−γ̄(V,V)）、多域独立估值 + 混合域按有效体积分数合成
（Σw·ẑ_d，方差 Σw²σ²_d 近似，保留各域独立结果）、is_leaf/is_active
与活跃末级体积守恒审计（禁止父块与子块重复估值）、修复 3G-1 旋转网格
子块质心；合成场验证（解析块平均 + Sutherland–Hodgman 精确界面占比 +
独立数值参考）：Mo RMSE 0.071 / corr 0.961，离散分辨率 2→16 块品位
最大差 2.0e-3→1.2e-4、平均方差单调收敛 0.0819→0.0751，块尺寸效应
corr 0.983，域隔离删样品不变性，体积守恒 conserved=true；输出
blocks/block_domain_fractions/block_model_metadata/block_estimates/
block_domain_estimates Parquet + block_model_kriging.vtu（29 个单元
数据字段）+ 12 张图（5 元素品位、方差、未估值灰显、混合域、切片、
界面放大、方向变差函数）；决策记录 ADR-009；算法说明
`docs/architecture/block_kriging_algorithm.md`；演示运行
`G2-20261214-170320-5a69f8`（575 合成样品 → 6660 active leaf × 5 元素）。
**本阶段不开发正式资源量分类、不计算吨位/金属量；全部演示基于合成数据，
未经过真实矿区数据验证。**

Phase 3H 关键记录：全量 323 项自动化测试全部通过（Phase 3G-2 298 项 +
本阶段 25 项：密度 6 + 吨位金属量 8 + 边界品位 5 + 分类证据 6）；
**零新增第三方依赖**（环境与 requirements-phase3f2-lock.txt 逐包一致）；
密度模块（口径 DRY_BULK/APPARENT/OTHER、按域统计、物理界 + 域内 k·σ
异常只标记不删除、AUDITED 经审核域平均密度与 FROM_SAMPLES 两种赋值、
无真实数据域 → NULL 禁止自动假设）；吨位金属量（只计 is_active 末级块
禁止父子重复计量，混合域按体积占比分域，各域独立保留；percent → /100、
g/t·ppm → /1e6；Mo/Cu=percent、Re/Au/Ag=g/t；品位非 OK → NULL 不预填 0；
吨位加权平均品位汇总）；边界品位（BLOCK 整块选矿 / DOMAIN 分域选矿两种
口径、多 cutoff、矿石吨位/平均品位/金属量/块数/域分布、每元素吨位-品位-
金属量曲线；不自动假定经济边界，结果标注测试参数）；资源分类证据（钻孔
分布/样品密度/域连续性/变异函数与估值参数/克里金方差/邻域/留孔 CV/地质
可信度/密度质量九类证据，状态 PENDING_QP_REVIEW，确认须类别显式给出 +
证据齐全 + 审核人，不自动分类）；顺手修复 3F-2 留孔 CV 折级指标 NaN 传播
（失败预测显式计 n_failed 不污染 RMSE/MAE/ME）；决策记录 ADR-010；算法
说明 `docs/architecture/resource_evaluation.md`；演示运行
`H-20261214-173957-8c91f6`（6660 active leaf，体积守恒 conserved=true，
5 元素吨位/品位/金属量，Mo 留孔 CV RMSE 0.067 / ME -0.004，域占比
54.8%/45.2%，混合块 1040 个；9 张图：块密度/吨位/品位/金属量 +
5 元素品位-吨位曲线）。**本阶段不计算储量、不自动生成经济可采结论、
不自动确定资源类别；全部演示基于合成数据，未经过真实矿区数据验证。**

Phase 4.1 关键记录：全量 337 项自动化测试全部通过（Phase 3H 323 项 +
本阶段 14 项 Web 集成测试）；新增 Trame 栈 24 个包（trame 3.13.2 /
trame-pyvista 0.3.6 / trame-vuetify 3.3.0 / trame-vtk 2.11.17 /
wslink 2.6.0 等，核心包 GemPy/GSTools/PyKrige/VTK 未升级，PyYAML 与
more-itertools 为传递依赖、GeoLab 代码不用 PyYAML）；本地 Web 工作台
6 页面（总览 / 三维地质模型 / 块体模型 / 资源评价 / 钻孔数据 / AI 工具
注册表），浏览器客户端渲染（vtk.js）+ 服务端离屏快照兼容选项；Artifact
Registry 自动登记 3C–3H 成果与 run_id（未生成如实显示，不造假数据）；
AI 固定 8 工具接口（load_project / show_geological_model /
show_block_model / query_block / query_drillhole / generate_section /
run_grade_statistics / run_resource_report），只经 ToolRegistry 调用；
仅监听 127.0.0.1:8765（不开放局域网/公网），一键启动
`start_geolab.bat`；交互实测通过：单体块查询（4408 字符属性表）、
Cu 着色切换、剖切、服务端快照、钻孔切换与化验曲线、工具调用；
决策记录 ADR-011；启动说明 `docs/architecture/web_workbench.md`；
依赖锁定 `requirements-phase4.1-lock.txt`（82 包）。
已知上游问题记录在 ADR-011（trame-client 3.13.6 teardown 崩溃属
issue #76、`POST /paraview/ 405` 良性探测、快速连续更新时序列化缓存
时序竞态自愈）。**本工作台只读展示合成演示成果，不产生任何新资源量结论。**

Phase 4.2 关键记录：全量 364 项自动化测试全部通过（Phase 4.1 337 项 +
本阶段 27 项：接入引擎 16 + 模型更新服务 9 + Web 场景 2，另修复
`new_run_id` 重复 id / 轨迹采样列错位 / SHA 登记时机 / 对比帧缺失等
7 个实测 bug）；新增第三方依赖仅 watchdog 7.1.1（目录监控）；实时数据
接入（浏览器 CSV 上传 + `data/incoming` Watchdog 监控，六类钻孔文件
自动识别与字段映射，SHA-256 去重，状态机 DETECTED→VALIDATING→
REVIEW_REQUIRED→APPROVED→COMPLETED，**审核通过才入库**，数据版本
历史不覆盖，基线 BASELINE-FIXTURES）；自动处理链（识别 → 标准化 →
QA/QC → 轨迹重建 → 新旧差异 → 导入报告）；三维钻孔实时刷新 + 数据
版本切换 + 新旧位置对比；模型更新面板（轨迹/地质结构/矿化域/品位估值/
块体模型五任务依赖链，单独触发或一键链式，历史版本保留 + 差异报告）；
Dashboard 新增接入与模型更新统计；端到端演示"合成新孔 DH-003/DH-004 →
QA/QC 拦截（跨孔重复 sample_id）→ 修正 → 审核 → 轨迹重建（4 孔 206 点）
→ 三维显示 → 模型更新链 5 任务 SUCCESS"；决策记录 ADR-012；
依赖锁定 `requirements-phase4.2-lock.txt`。**全部演示基于合成数据，
未经过真实矿区数据验证。**

Phase 4.3 关键记录：全量 402 项自动化测试全部通过（Phase 4.2 364 项 +
本阶段 38 项 AI 助手测试）；**零新增第三方依赖**（Provider 适配器复用
requests 直连 OpenAI 兼容 `/chat/completions`，内置极简 .env 解析）；
统一 Model Provider Adapter（OpenAI 兼容格式，预置 Kimi/DeepSeek/GLM/
豆包/OpenAI 配置，API Key 仅存本地环境变量或 `.env`，不进入前端、
不提交 GitHub）；AI Assistant 页面（对话历史、项目上下文、工具调用
状态、统计表/三维图内嵌、确认-取消机制、错误反馈、多轮交互、点击定位
跨页同步）；Tool Registry 扩展至 16 个工具（新增
ingest_drillhole_data / run_qaqc / compare_model_versions /
rebuild_drillhole_trajectory / run_model_update / query_run_status /
filter_blocks / export_analysis_report），固定参数 Schema + 输入验证，
AI 只调用注册工具、不执行任意代码；查询类工具直接执行，导入/轨迹重建/
模型重算执行前须用户确认（CONFIRM_TOOLS），长任务异步返回 task_run_id
可查询/取消（ModelUpdateService 新增 CANCELLED 状态），每次执行持久化
参数、输入版本、run_id 与输出（`outputs/reports/ai/`）；离线 mock 演示
覆盖 A–G 七个典型场景（钻孔查询/块体筛选/模型对比/QA/QC/模型更新确认-
取消/边界品位/报告导出）并产出三维截图；浏览器实测
filter_blocks（6652/6660 块）/确认-取消/钻孔查询与"定位钻孔"跨页同步
均正常；决策记录 ADR-013；配置说明见
`docs/architecture/web_workbench.md` 与 `config/ai_provider.env.example`。
**真实 LLM 路径已实现，本机演示使用 `GEOLAB_AI_PROVIDER=mock` 的
MockProvider；全部数据为合成演示，未经过真实矿区数据验证。**

Phase 5 关键记录（Orebit 01-Emas 数据集验收）：公开合成数据集
`01-emas-epitermal`（103 孔 / 20,187.1 m / 11,526 段化验，CC BY 4.0）打通
"CSV 导入 → 轨迹重建 → 岩性/蚀变分类 → 矿脉实体 → Au/Ag 普通克里金 →
留孔验证 → 图文报告"全流程；验收 run `E01-20261215-132559-9a0aa7`
（646.5 s）：全数据矿脉命中 101/103（98.1%）、留出 20 孔命中 18/20、
Au LOOCV MAE 4.43 g/t、留出 MAE 5.02 g/t、90% 预测区间覆盖率 90.3%。
三维展示暴露并修复一个网格索引缺陷：`cell_centers()` 用 C 序展平
（k 最快），与 VTK `ImageData` 单元顺序（i 最快）不一致，导致
lith/alt/dist 三个场在 VTI 内整体错位（矿脉单元三维展布 91 m，实际
3.52 m）；修复为 `ravel(order="F")` 后矿脉单元 PCA 展布
293.6 × 128.7 × 2.2 m，607 个克里金目标点与矿脉单元逐点重合
（<1e-6 m），算法与指标不变。同时网页 3D 只渲染矿脉实体单元
（原先把整块 71,921 单元画成不透明盒子，把内部矿脉挡住）、中线面裁剪
至模型包围盒、初始相机对准 UTM 验收网格。新增回归测试 3 项，全量
407 项通过；决策记录 ADR-014。客户端渲染另有三个实测问题一并修掉：
几何量级上去后浏览器 vtk.js 本地视图会出现黑屏/白屏且相机不同步，
三维视图改用 `PyVistaRemoteView`（服务端渲染、所见即所得）；
`pv.lines_from_points` 会把所有钻孔首尾串成一条折线（满屏锯齿），
改为显式 line cells；在线性色标（inferno）下低品位块显示近黑，
品位着色改用 turbo 并只画有估值的单元。离线单文件查看器同步修正
体素颜色（按面角索引取色，原先 Au 体素一半变黑）、加描边与单元尺寸

Phase Frontend 2.0 关键记录（专业三维建模工作台重构）：详见下方专章、
决策记录 ADR-015、架构说明 `docs/architecture/frontend_2_architecture.md`、
参考调研与许可证核查 `docs/architecture/frontend_2_reference_analysis.md`。

## GeoLab Frontend 2.0（当前默认主界面）

将原管理后台式 Trame 界面重构为 ParaView / PZero 风格的专业三维地质建模工作台：
**React 19 + TypeScript + Vite + Three.js + Zustand** 主前端 + Python **`aiohttp`** API
适配层（零新增 Python 依赖，复用既有 `ProjectService` / `IngestionService` /
`ModelUpdateService` / `ToolRegistry` / `AssistantService`，不重新实现任何地质算法）。
原 Trame 工作台完整保留在 `127.0.0.1:8766` 作为兼容入口。

### 启动方式（仅监听本机 127.0.0.1）

```powershell
# 方式 1（推荐）：一键启动 GeoLab 2.0 主工作台（若缺 frontend/dist 自动 npm ci + npm run build）
start_geolab.bat
# 浏览器访问：http://127.0.0.1:8765

# 手动启动主工作台（已存在 frontend/dist 时）
.\.venv\Scripts\python.exe -m src.web_app.api_server --host 127.0.0.1 --port 8765 --root .

# 旧 Trame 兼容工作台（Phase 4.1–4.3 原界面，保留全部旧页面功能）
start_geolab_trame.bat
# 浏览器访问：http://127.0.0.1:8766
```

前端源码开发模式：

```powershell
cd frontend
npm ci
npm run dev      # Vite 开发服务器（/api 代理至 127.0.0.1:8765）
npm test         # Vitest 单元测试（9 项）
npm run build    # tsc --noEmit && vite build（生产包输出 frontend/dist）
```

### 主界面与工作区

- **布局**：顶栏（项目 / 模型版本 / 撤销重做 / 保存 / 数据导入 / 模型重算 / AI Assistant /
  设置）+ 7 工作区 strip + 左 Project Explorer（图层树、显隐、颜色、不透明度、右键菜单、
  模型版本）+ 中央 Three.js 3D 视口 + 右 Properties Inspector（图层 / 钻孔 / 块体 / 选集）
  + 底部可折叠可拖拽调高 Analysis Workspace（9 个分析 Tab）。支持深色 / 浅色主题，
  适配 1920×1080 与 1440×900。
- **7 个工作区**：Project Dashboard、Geological Modeling、Drillhole Explorer、Block Model、
  Resource Evaluation、Data Management、AI Assistant。**所有工作区共享单一 Three.js
  渲染器实例**，切换页面只切图层与过滤条件，不重复创建 WebGL 上下文。
- **三维图层**：钻孔轨迹（岩性着色 / 选中光环高亮）、地层与矿脉实体（GLB）、角砾岩与
  蚀变/网脉壳体、矿化域壳体、块体模型（父块 / 子块 / 混合显示、Mo/Cu/Re/Au/Ag/密度/吨位/
  克里金方差切换、品位范围过滤、框选多选、单击查询、水平/垂直剖切、模型版本对比）。
- **坐标与 CRS 契约**：三个互斥 Scene Context（`emas01` EPSG:32748、`local-mo` 模型局部坐标、
  `dh-epsg4547` EPSG:4547），渲染只用 `local = world - render_origin` 局部偏移，不改原始坐标，
  HUD/属性表仍显示真实世界坐标与 CRS。
- **AI 联动三维**：右侧 AI 面板保留 Provider Adapter（OpenAI 兼容 Kimi/DeepSeek/GLM/豆包，
  API Key 仅后端 `.env`/环境变量读取）与 16 个注册工具；执行结果通过 `scene_directives`
  直接驱动 Three.js（自动切上下文、定位钻孔并高亮、应用块体品位过滤、显示图层、打开剖切与
  统计面板）。导入、轨迹重建、模型重算等写操作仍需人工确认（未确认返回 409 / `pending`）。
- **性能设计**：块体使用单 `InstancedMesh` + 24 float32 步长二进制协议（业务属性不塞进 GLB，
  通过 API 按需读取），默认 `opacity=1.0` 实体块避免条纹穿插；颜色字段过滤在 TypedArray 中完成；
  支持超 10 万实例的平铺压测与视口相机信息实时显示（FPS / drawCalls / triangles / 实例数）。

### 真实数据与 GPU 压测验证

- **真实模型数据加载**：默认加载最新块体 run `G2-20261214-214940-074325`（6,660 块，
  父块 3,620 / 子块 3,040，`block_id` 前缀 `G2-DEMO-P...`）与 Orebit 01-Emas 103 孔 /
  20,187 m 进尺 / 3.52 m 平均脉厚模型，以及 DH-001..DH-004 钻孔区。历史模型与历史资源评价
  结果未做任何覆盖或修改。
- **测试环境**：Intel i7-1165G7 / 16 GB RAM / **Intel Iris Xe** 核显（WebGL2 硬件渲染器：
  `ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x00009A49) Direct3D11 ...)`），
  Chrome 实机 1920×1080，`gl.readPixels` 每帧 GPU 同步测得的吞吐帧率（非异步命令入队虚高值）：

| 块体实例数 | 三角形数 | Draw Calls | GPU 同步帧率 (FPS) | 平均耗时 (ms/帧) | CPU 提交耗时 (ms) |
|---|---|---|---|---|---|
| 6,660（真实块体模型） | 79,950 | 8 | 169.9 | 5.88 | ~3.8 |
| 10,000（压测平铺） | 120,030 | 8 | 160.1 | 6.24 | ~3.6 |
| 50,000（压测平铺） | 600,030 | 8 | 150.0 | 6.67 | ~3.3 |
| 100,000（压测平铺） | 1,200,030 | 8 | 122.3 | 8.18 | ~3.2 |

> 说明：压测平铺仅在服务端内存中复制真实块体模板返回，不写入任何模型文件；若 Chrome 窗口
> 处于失焦后台状态，浏览器级 RAF 节流会把连续动画 FPS 压到 1–2（但单次 CPU 渲染提交仍仅约
> 3 ms），故表中指标以 GPU 同步吞吐帧率 `benchmarkFrames` 为准。详细方法与原始 JSON 见
> `docs/architecture/frontend_2_architecture.md` 第 5 节与 `scripts/verify_frontend2_browser.py`。

### 新旧界面对比与验收截图

![新旧界面对比](docs/screenshots/frontend2/00_新旧界面对比_旧Trame_vs_Frontend2.png)

| 场景 | 截图 |
|---|---|
| 首页完整界面（项目总览 1920×1080） | `docs/screenshots/frontend2/01_首页_项目总览_1920x1080.png` |
| 三维地质模型（金色石英脉 + 蚀变分带 + 103 钻孔） | `docs/screenshots/frontend2/02_三维地质模型_矿脉蚀变与钻孔_1920x1080.png` |
| Block Model（Mo 品位 Turbo 着色 + 数据表 / 父子块） | `docs/screenshots/frontend2/03_块体模型_Mo品位与数据表_1920x1080.png` |
| 钻孔查询 DH-003（轨迹高亮 + 岩性柱 + 五元素化验与曲线） | `docs/screenshots/frontend2/04_钻孔查询_DH003_轨迹岩性与化验_1920x1080.png` |
| AI 联动（场景 A 定位 DH-003 / 场景 B 过滤 Mo 块体 / 写确认保护） | `docs/screenshots/frontend2/05_AI助手联动_DH003地质查询_1920x1080.png`、`06_AI助手联动_Mo品位块体过滤_1920x1080.png`、`07_AI写操作确认保护_取消执行_1920x1080.png` |
| 资源评价 / 数据管理 QA-QC / 模型任务 / 浅色主题 / 1440×900 / 10 万压测 | `docs/screenshots/frontend2/` 下 `08`–`13` 同名文件 |
| 交互演示动图（43 帧，720×450） | `docs/screenshots/frontend2/GeoLab_Frontend2_交互演示.gif` |

### 测试与依赖锁定（Frontend 2.0）

- 全量 Python 测试：`pytest tests/ -q` **415 passed**（新增 `tests/test_frontend_api.py` 8 项
  API 集成测试，并更新启动脚本契约测试）；`pip check` 输出 `No broken requirements found.`。
- 前端单元测试：`cd frontend && npm test` **9 passed**（Vitest 覆盖二进制协议、块体过滤、
  Turbo 色标与 CSS 单调性、撤销重做、AI 指令上下文顺序）。
- **零新增 Python 依赖**（适配层使用既有 `aiohttp`），故 Python 锁文件
  `requirements-phase4.3-lock.txt` 保持不变；前端依赖精确锁定于已入库的
  `frontend/package-lock.json`（`npm ci` 严格按锁文件安装）。

## 特性

- 16 个平级业务模块（数据引擎、坐标引擎、钻孔引擎、QAQC、地质引擎、域划分、
  地质统计、块模型、矿体引擎、资源引擎、数据交换、可视化、验证、运行引擎、核心、智能体）
- 钻孔数据工程：六类标准数据模型（Collar/Survey/Lithology/Assay/Structure/Density）、
  原始/标准字段分离、16 条 QA/QC 规则（ERROR/WARNING/INFO 分级）、SHA-256 与 run_id 溯源
- Minimum Curvature 三维钻孔轨迹：任意 MD 查询、样品区间空间定位、外推标记
- GemPy 2026.0.3 地质建模引擎（NumPy 后端，无 GPU 要求）
- 矿化域管理：五类域统一 Schema、域版本历史、估值域互斥、MIXED_DOMAIN 处理
- 组合样引擎：固定长度、长度加权、按孔按估值域独立、残余/检出限/单位策略、
  Parquet + CSV 输出（pyarrow 26.0.1）
- 品位统计引擎：描述统计、分域统计、多元素相关、特高品位截顶敏感性分析
  （仅分析，禁止默认截顶）
- 空间统计引擎：组合样三维空间定位（Minimum Curvature 轨迹）、最近邻/成对距离/
  钻孔间距/域密度（cKDTree，无 N×N 距离矩阵）
- 去丛集引擎：3D 单元去丛集（Deutsch 单元法、多网格偏移、Σw=n），
  输出权重与敏感性诊断（不自动替代算术平均）
- 变异函数引擎：全向/三维方向/孔内（Downhole）实验变异函数
  （Matheron 默认、Cressie-Hawkins 对照）+ Spherical/Exponential/Gaussian
  理论拟合（GSTools 1.7.0，参数可追溯，不自动选模型）
- 邻域引擎：三维局部搜索椭球（与变异函数主方向一致、域隔离、每孔配额、
  八分区、最小样品数阻断）
- 克里金引擎：三维普通克里金点位估值（GSTools CovModel + 自研 OK 求解器，
  PyKrige/GSTools 三方对照 ~1e-15；条件数诊断、伪逆回退、负方差容差）
- 交叉验证：LOOCV / Leave-One-Hole-Out / Spatial Block CV + 全套验证指标
  （fixed-variogram conditional validation 标注，防数据泄漏）
- 块体模型几何：三维规则父块（旋转/局部全局双向坐标变换/边界截断/空间查询）、
  子块层级（固定比例 + 边界一级细分 + 几何验证）、block_id 稳定可复现
- 地质域编码：GemPy 规则网格编码 + 封闭三角网格编码（闭合/非流形/重复面检查
  门禁）、CENTROID_ONLY 标记、DOMAIN_CONFLICT 不重复计量
- 体积占比：确定性采样（2/4/8 测试分辨率）、UNASSIGNED 单独记录、
  占比总和 ≤1、三分辨率收敛性报告（数值近似，报告必注）
- GemPy 适配器：lith_block C-order 提取、类别编码、输入哈希、质量报告
- Parquet + VTU 输出：blocks / block_domain_fractions / metadata 三表 + 六面体
  网格，按 run_id 独立目录，禁止覆盖历史成果
- PyVista 三维展示：域着色、混合/未赋值块单独显示、水平/垂直切片、局部放大、
  单击查询 block_id（渲染不修改原始坐标）
- 资源引擎：密度赋值（口径/统计/异常标记/NULL 纪律）、吨位与金属量
  （active leaf + 混合域分域 + 单位公式）、多边界品位分析（两种选矿口径 +
  品位-吨位曲线）、资源分类证据（九类证据 + 人工确认，不自动分类）
- 依赖锁定：Python 完整精确版本（`requirements-phase4.3-lock.txt`）+ 前端 npm 精确锁定
  （`frontend/package-lock.json`）
- AI 地质建模助手：OpenAI 兼容 Model Provider（Kimi / DeepSeek / GLM / 豆包 /
  OpenAI / mock），16 个固定工具接口（参数 Schema + 输入验证），确认-取消机制、
  异步任务查询/取消、执行记录持久化、对话中三维展示与 Three.js 场景指令联动
- 自动化测试：Python 全量 **415 项通过**（含 Phase 4.x 全部测试、Orebit Phase 5 3 项、
  Frontend 2.0 API 集成测试 8 项）+ 前端 Vitest **9 项通过** + `pip check` 无破损依赖
- 离屏渲染支持：无 GPU 亦可生成测试渲染图

## 目录结构

```
config/        配置（模式、坐标注册表、算法配置、验证规则）
data/          本地数据（不进入版本库）
src/           16 个平级业务模块 + web_app（api_server/data_provider/mesh_export 适配层）
frontend/      GeoLab 2.0 前端（React + TypeScript + Vite + Three.js + Zustand，含锁文件）
tests/         自动化测试
docs/          架构决策（ADR）、数据字典、算法规格、许可证记录
outputs/       模型、网格、剖面、渲染、报告（不进入版本库）
logs/          安装与运行日志（不进入版本库）
```

## 快速开始

要求：Windows 10/11 x64，Python 3.12.10（64 位）。

```powershell
# 1. 创建虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装锁定依赖（含 numpy/pandas/scipy/vtk/pyvista/gempy/pyarrow/gstools/PyKrige 等）
python -m pip install -r requirements-phase3f2-lock.txt

# 3. 运行测试
python -m pytest tests -v

# 4. 三维可视化冒烟（离屏生成截图到 outputs/renders/）
python src\visualization\smoke_test.py

# 5. 构建首个 GemPy 合成演示模型（Synthetic Demo）
python src\geology_engine\gempy_smoke_test.py
python src\visualization\gempy_visualization.py   # 加 --interactive 打开交互窗口

# 6. Phase 3E 演示管线（矿化域 → 组合样 → 品位统计）
python src\run_engine\phase3e_pipeline.py

# 7. Phase 3F-1 演示管线（空间定位 → 空间统计 → 去丛集 → 变异函数 → 理论拟合）
python src\run_engine\phase3f1_pipeline.py

# 8. Phase 3F-2 演示管线（点位估值 → 三种交叉验证 → 邻域敏感性 → 可视化）
python src\run_engine\phase3f2_pipeline.py

# 9. Phase 3G-1 演示管线（GemPy 地质模型 → 块体网格 → 域编码与体积占比
#    → 边界子块 → Parquet/VTU → 三维展示与收敛性；不执行块体克里金）
python src\run_engine\phase3g1_pipeline.py

# 10. Phase 3G-2 演示管线（块体离散化 → 点-块/块-块协方差 → 多域块 OK → 合成场验证）
python src\run_engine\phase3g2_pipeline.py

# 11. Phase 3H 演示管线（读 3G-2 输出 → 密度赋值 → 吨位/金属量 → 边界品位
#     → 分类证据 → 三维展示；不计算储量、不自动分类）
python src\run_engine\phase3h_pipeline.py

# 12. Web 工作台（仅本机 127.0.0.1；浏览器访问 3C–3H、4.2、4.3 与全部三维成果）
#     默认主界面：GeoLab Frontend 2.0（React + Three.js），地址 http://127.0.0.1:8765
start_geolab.bat
# 或手动: .\.venv\Scripts\python.exe -m src.web_app.api_server --host 127.0.0.1 --port 8765 --root .
# 旧 Trame 兼容工作台（http://127.0.0.1:8766）:
# start_geolab_trame.bat

# 13. Phase 4.2 实时数据接入演示（合成新孔 DH-003/DH-004 → QA/QC → 审核 → 轨迹）
python scripts\demo_phase42.py

# 14. Phase 4.2 模型更新链（真实管线：轨迹 → 地质模型 → 域 → 估值 → 块体，逐任务 diff）
python scripts\run_model_update_chain.py
```

开发环境验证基准：Windows 11 x64 / Python 3.12.10 / pip 26.3.1；
离屏渲染在无独立 GPU（核显）机器上验证通过。

## 数据政策

本仓库**不包含任何真实地质数据**：无钻孔数据、无公司数据、无矿体模型。
所有测试几何体均为合成 Demo Geometry（软件功能验证用）；钻孔测试数据仅存放于
`tests/fixtures/`，为人工构造的单元测试数据。`data/`、`outputs/`、
`logs/` 目录被 Git 排除；原始数据保持只读并记录 SHA-256，
禁止将真实数据提交进仓库（见 CONTRIBUTING.md）。

## 许可证

**尚未选定**：本项目暂未附加 LICENSE。在许可证确定前，代码默认保留所有权利；
如欲复用请先联系维护者。已引入的 GemPy 系组件为 EUPL-1.2（含互惠条款）、
GSTools 为 LGPL-3.0（独立组件调用，无传播义务），最终许可证选择需与
这些依赖兼容（详见 `docs/software_licenses/THIRD_PARTY_LICENSES.md`）。

## 文档

- [Frontend 2.0 架构说明](docs/architecture/frontend_2_architecture.md)
- [Frontend 2.0 参考项目分析与许可证核查](docs/architecture/frontend_2_reference_analysis.md)
- [架构决策记录（含 ADR-015）](docs/architecture/architecture_decisions.md)
- [旧 Trame 工作台说明（8766 兼容服务）](docs/architecture/web_workbench.md)
- [第三方组件与许可证](THIRD_PARTY_NOTICES.md)
- [贡献指南](CONTRIBUTING.md)
- [安全策略](SECURITY.md)
