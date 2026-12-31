# THIRD_PARTY_NOTICES

GeoLab 使用若干第三方组件。完整、逐包的许可证清单请见主记录：

**`docs/software_licenses/THIRD_PARTY_LICENSES.md`**

（当前覆盖虚拟环境全部 59 个发行包，信息来源于各包 METADATA 的
License-Expression / License / Trove Classifier 字段与 PyPI 官方元数据。）

## 关键许可证提示

1. **GemPy 系（gempy / gempy_engine / gempy_viewer）— EUPL-1.2（互惠条款）**：
   对 GemPy 组件源代码的修改与衍生作品须以 EUPL-1.2 分发；本项目仅作为依赖调用，
   未复制其源代码。
2. **GSTools 系（gstools / gstools_cython）— LGPL-3.0**：本项目以独立组件方式
   调用（未修改、未静态链接其源代码），无需开源自有代码；如修改或打包其源码，
   修改部分须以 LGPL-3.0 提供。
3. **PyKrige 1.7.3 — BSD-3-Clause**：作为独立克里金对照实现调用，
   保留其版权声明与免责声明即可。
4. **pyproj**：随包附带 PROJ 坐标系数据（含 EPSG 数据集），公开发布含 proj.db
   的行为应保留 PROJ 与 EPSG 版权声明（© EPSG）。
5. 其余依赖为 MIT / BSD 系 / Apache-2.0 / PSF / MPL-2.0 等宽松许可证；
   **无 GPL / AGPL 组件**。

## GeoLab Frontend 2.0（浏览器前端 npm 依赖，锁定于 `frontend/package-lock.json`）

- `react` / `react-dom`（19.3.1，MIT）、`three`（0.188.0，MIT）、`zustand`（5.1.1，MIT）
  —— 仅通过 npm 包依赖调用，未复制源码。
- `lucide-react`（1.98.0，**ISC**）—— 矢量图标。
- 开发构建依赖：`vite`（MIT）、`@vitejs/plugin-react`（MIT）、`vitest`（MIT）、
  `typescript`（Apache-2.0）。
- 前端同样**不含 GPL / AGPL 代码**。成熟地质软件 PZero（AGPL-3.0）、Loop3D GUI（LGPL-3.0）、
  geomodelatorgui（GPL-3.0-only）仅作信息架构与交互模式参考（见
  `docs/architecture/frontend_2_reference_analysis.md`），未引入、链接或复制其源代码与界面资源。
- Python 适配层使用项目已有的 `aiohttp`（Apache-2.0），未新增 Python 依赖。

本项目自身暂未附加 LICENSE 文件（等待许可证与知识产权审查完成）；
各组件完整许可证文本以其上游仓库及发行包内 LICENSE 文件为准。
