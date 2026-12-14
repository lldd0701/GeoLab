# THIRD_PARTY_NOTICES

GeoLab 使用以下第三方组件。本文件由 Phase 4 发布安全审查生成：
许可证信息来源于各发行包元数据（PEP 639 License-Expression / License 字段 / Trove
Classifier）以及 PyPI 官方元数据 API（`https://pypi.org/pypi/<name>/json`）。

## 一、已安装运行时依赖（Python 3.12.10，共 43 个发行包）

| 组件 | 版本 | 许可证 |
|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0（复合许可表达式） |
| pandas | 2.3.3 | BSD-3-Clause |
| scipy | 1.18.1 | BSD-3-Clause |
| matplotlib | 3.11.2 | PSF（Python Software Foundation License） |
| pyproj | 3.8.0 | MIT |
| shapely | 2.2.0 | BSD-3-Clause |
| vtk | 9.7.2 | BSD-3-Clause |
| pyvista | 0.49.3 | MIT |
| pyvista-validation | 0.2.2 | MIT |
| pytest | 9.2.0 | MIT |
| pip | 26.3.1 | MIT |
| setuptools | 84.2.1 | MIT |
| wheel | 0.48.0 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| attrs | 26.1.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| charset-normalizer | 3.5.3 | MIT |
| colorama | 0.4.6 | BSD-3-Clause |
| contourpy | 1.4.0 | BSD-3-Clause |
| cycler | 0.12.1 | BSD-3-Clause |
| cyclopts | 5.7.5 | Apache-2.0 |
| docstring_parser | 0.18.0 | MIT |
| fonttools | 4.69.1 | MIT |
| idna | 3.22 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| kiwisolver | 1.5.1 | BSD-3-Clause |
| markdown-it-py | 4.3.0 | MIT |
| mdurl | 0.1.2 | MIT |
| pillow | 13.0.0 | MIT-CMU |
| platformdirs | 4.14.10 | MIT |
| pluggy | 1.7.0 | MIT |
| pooch | 1.9.0 | BSD-3-Clause |
| Pygments | 2.21.0 | BSD-2-Clause |
| pyparsing | 3.3.3 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| pytz | 2026.6 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| rich | 15.0.0 | MIT |
| rich-rst | 2.2.0 | MIT |
| scooby | 0.12.1 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| urllib3 | 2.8.0 | MIT |

结论：当前运行时依赖全部为宽松许可证（MIT / BSD 系 / Apache-2.0 / PSF / MPL-2.0），
**无 GPL / LGPL / AGPL 组件**，无商业授权组件。

## 二、计划引入（尚未安装，许可证已核实）

| 组件 | 计划版本 | 许可证 | 说明 |
|---|---|---|---|
| gempy | 2026.0.3 | EUPL-1.2 | 核心建模引擎，PyPI 官方元数据核实 |
| gempy_engine | 2026.0.3.post1 | EUPL-1.2 | 计算引擎，PyPI 官方元数据核实 |
| gempy_viewer | 2026.0.5 | EUPL（PyPI 字段值，上游项目许可证为 EUPL-1.2） | 可视化前端 |

**注意**：EUPL-1.2 为欧盟公共许可证，含互惠（copyleft）条款。引入 GemPy 系组件前
需完成许可证兼容性评估（见 README「许可证」章节及发布审查报告）。

## 三、特别说明

1. **numpy**：上游以复合表达式分发（BSD-3-Clause 主体，含 0BSD / MIT / Zlib / CC0-1.0 组件）。
2. **pyproj**：随包附带 PROJ 坐标系数据（含 EPSG 数据集）。EPSG 数据集使用需注明版权
   （© EPSG, 不保证准确性）；公开发布含 proj.db 的行为应保留 PROJ 与 EPSG 版权声明。
3. **vtk**：BSD-3-Clause；VTK 上游内嵌的部分第三方库各有独立许可证，均属宽松类别。
4. **matplotlib / typing_extensions**：PSF 系许可证。
5. 本文件基于各发行包**自带元数据**与 PyPI 官方 API 核实；各组件完整许可证文本以其
   上游仓库及发行包内 LICENSE 文件为准。
