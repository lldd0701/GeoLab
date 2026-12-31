# GeoLab Frontend 2.0 成熟项目参考分析（布局 / 信息架构 / 交互模式）

> 调研时间：2026-12（GeoLab Frontend 2.0 重构启动阶段）。
> **原则**：只借鉴设计模式、信息架构与交互方式，**不复制**任何 GPL / AGPL / LGPL
> 项目的源代码、样式表、图标或界面资源。所有前端代码均为本项目原创实现；
> 图标统一使用 `lucide-react`（ISC 许可证）；三维引擎使用 Three.js（MIT）。

## 1. 参考对象与许可证核查

| 项目 | 仓库 | 主要许可证（核查结果） | 借鉴的设计模式（仅模式层） | 明确不做的复制 |
|---|---|---|---|---|
| PZero | https://github.com/gecos-lab/PZero | AGPL-3.0 | 地质对象树（几何/钻孔/模型分组）、对象属性与样式面板、中央三维视图优先、对象颜色与不透明度独立控制 | 不引用其 PyQt 代码、QSS、图标或组件结构源码 |
| Loop3D（含 LoopStructural） | https://github.com/Loop3D/Loop3D | Loop3D GUI 部分 LGPL-3.0；LoopStructural 核心 MIT | 建模工作流阶段化（数据 → 地质域/结构 → 矿化域 → 估值 → 块体 → 资源），阶段间显式依赖与一键链式推进、模型版本演进 | 不复制 GUI 源码；工作流后端仍走 GeoLab 自有 ModelUpdateService |
| geomodelatorgui | https://github.com/bnakaten/geomodelatorgui | GPL-3.0-only | 分步向导、参数 Schema 校验、明确错误提示与回退 | 不复制 GPL 代码与界面文本资源 |
| ParaView | https://github.com/Kitware/ParaView | BSD-3-Clause | Pipeline Browser（左侧对象管线与显隐）+ Render View（中央唯一三维视口）+ Properties（右侧上下文属性）+ Output/Log（底部输出与日志）四区工作台布局 | 不复制 ParaView C++/Qt/VTK 界面代码与品牌资源 |
| Three.js Examples | https://threejs.org/examples/ | MIT（three） | InstancedMesh 实例化渲染、`instanceId` 拾取映射、BufferGeometry / TypedArray 属性驱动顶点/实例颜色、按需渲染 | 仅使用公开 API 模式，不引入示例工程脚手架 |

## 2. 模式落地对照

### 2.1 ParaView 四区布局 → GeoLab 工作台主框架
- 顶部工具栏（Logo / 项目 / 模型版本 / 撤销重做 / 保存 / 数据导入 / 模型重算 / AI Assistant / 主题与设置）
  + 其下 **7 个工作区 strip**（Project Dashboard / Geological Modeling / Drillhole Explorer /
  Block Model / Resource Evaluation / Data Management / AI Assistant）。
- 左侧 **Project Explorer**（树状对象：钻孔数据、地质模型 Lithology/Faults/Intrusions/Alteration/
  Mineralization Domains、Block Model、Resource Evaluation、Model Versions；支持显隐、颜色、
  不透明度、重命名、双击聚焦、右键菜单、模型版本切换）。
- 中央 **Three.js 3D Viewport**：唯一 `ThreeScene` 实例跨 7 个工作区复用（切换工作区只切图层与
  过滤参数，不重复创建 WebGL 上下文，规避显卡上下文耗尽）。
- 右侧 **Properties Inspector**：随选中对象（图层 / 钻孔 / 块体 / 块选集）动态切换属性页；打开
  AI 助手时右侧切换为可收起的 AI 面板，三维视口保持充足宽度。
- 底部 **Analysis Workspace**：可折叠、拖拽调高（`bottomHeight` 持久于本地状态），包含
  数据表、化验曲线、品位统计、变异函数、交叉验证、品位-吨位曲线、数据管理、运行日志、任务状态
  共 9 个 tab。

### 2.2 PZero 集合树 + 属性控制 → 地质对象图层管理
- 每个三维对象在左侧树与 Inspector 中共享同一 `ObjectOverride` 状态（`visible/color/opacity/label`），
  通过 Zustand 单源驱动 Three.js 场景更新；撤销/重做（`undoStack` / `redoStack`）同时恢复图层显隐
  与块体颜色、品位过滤参数。

### 2.3 Loop3D 工作流推进 → 模型重算与版本对比
- 顶栏「模型重算」与数据管理中的 `ModelTasksPanel` 复用后端 `ModelUpdateService` 的五类任务
  （轨迹、地质结构、矿化域、品位估值、块体模型），可单独触发或按依赖一键链式触发；
  前端只做状态轮询、确认拦截与结果 Diff 展示，不重新实现计算。

## 3. 前端新增第三方依赖许可证清单（锁定于 `frontend/package-lock.json`）

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| react / react-dom | 19.3.1 | MIT | UI 组件层 |
| three | 0.188.0 | MIT | 浏览器三维渲染（InstancedMesh / GLTFLoader / OrbitControls） |
| zustand | 5.1.1 | MIT | 轻量状态管理 |
| lucide-react | 1.98.0 | ISC | 矢量图标 |
| vite / @vitejs/plugin-react | 8.4.6 / 6.4.0 | MIT | 构建工具（devDependencies） |
| vitest | 5.1.2 | MIT | 前端单元测试（devDependencies） |
| typescript | 7.1.2 | Apache-2.0 | 类型检查（devDependencies） |

Python 端适配层使用项目已有 `aiohttp`（Apache-2.0），**未新增任何 Python 依赖**，
因此 `requirements-phase4.3-lock.txt` 保持不变；前端依赖锁定由已入库的
`frontend/package-lock.json` 承担。
