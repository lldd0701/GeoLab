# GeoLab — Third-Party Licenses

本文件记录 GeoLab 虚拟环境（Python 3.12.10）中全部 59 个发行包的名称、版本与许可证。
信息提取自两处：① 本地 `.venv` 各包 dist-info/METADATA 的 License / License-Expression 字段；
② PyPI 官方元数据（`https://pypi.org/pypi/<name>/<version>/json` 的 `license_expression`）。

> 说明：本项目暂未附加自有 LICENSE 文件（等待许可证与知识产权审查完成）。
> 公开代码时请同时遵守下表中各依赖的许可证义务，尤其注意 **GemPy 三件套为
> EUPL-1.2（含互惠条款）**——对 GemPy 源代码的修改须以 EUPL-1.2 开源；
> **GSTools 组件为 LGPL-3.0**——作为独立组件调用不触发传播义务，
> 但不得静态链接或复制其源代码。

## 核心科学计算与可视化

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause（含 0BSD/MIT/Zlib/CC0-1.0 组件） | PyPI |
| pandas | 2.3.3 | BSD-3-Clause | METADATA |
| scipy | 1.18.1 | BSD-3-Clause | METADATA |
| matplotlib | 3.11.2 | PSF 衍生（Matplotlib License） | METADATA |
| pyproj | 3.8.0 | MIT | METADATA (License-Expression) |
| shapely | 2.2.0 | BSD-3-Clause | PyPI |
| vtk | 9.7.2 | BSD-3-Clause | METADATA |
| pyvista | 0.49.3 | MIT | PyPI |
| pyvista-validation | 0.2.2 | MIT | PyPI |
| scooby | 0.12.1 | MIT | PyPI |
| pillow | 13.0.0 | MIT-CMU | PyPI |
| pooch | 1.9.0 | BSD-3-Clause | PyPI |

## GemPy 建模栈（注意 EUPL-1.2 互惠条款）

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| gempy | 2026.0.3 | EUPL-1.2 | METADATA |
| gempy_engine | 2026.0.3.post1 | EUPL-1.2 | METADATA |
| gempy_viewer | 2026.0.5 | EUPL-1.2 | METADATA |
| cyclopts | 5.7.5 | Apache-2.0 | METADATA |
| docstring_parser | 0.18.0 | MIT | METADATA |
| typing-inspection | 0.4.5 | MIT | PyPI |

## 地质统计（GSTools，注意 LGPL-3.0）

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| gstools | 1.7.0 | LGPL-3.0 | METADATA |
| gstools_cython | 1.2.0 | LGPL-3.0-or-later | METADATA |
| PyKrige | 1.7.3 | BSD-3-Clause | METADATA (License-Expression) |
| emcee | 3.1.6 | MIT | METADATA |
| hankel | 1.2.2 | MIT | METADATA |
| meshio | 5.3.5 | MIT | METADATA |
| mpmath | 1.4.1 | BSD-3-Clause | METADATA |
| pyevtk | 1.7.0 | MIT | METADATA |

## 数据工程

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| pyarrow | 26.0.1 | Apache-2.0 | PyPI |
| pydantic | 2.14.4 | MIT | PyPI |
| pydantic_core | 2.50.5 | MIT | PyPI |
| annotated-types | 0.8.0 | MIT | METADATA |
| python-dotenv | 1.2.4 | BSD-3-Clause | METADATA |

## 网络与文本

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| requests | 2.34.2 | Apache-2.0 | METADATA |
| urllib3 | 2.8.0 | MIT | PyPI |
| certifi | 2026.11.20 | MPL-2.0 | METADATA |
| charset-normalizer | 3.5.3 | MIT | METADATA |
| idna | 3.22 | BSD-3-Clause | PyPI |
| rich | 15.0.0 | MIT | METADATA |
| rich-rst | 2.2.0 | MIT | PyPI |
| markdown-it-py | 4.3.0 | MIT | METADATA |
| mdurl | 0.1.2 | MIT | METADATA |
| Pygments | 2.21.0 | BSD-2-Clause | PyPI |

## 字体与图像

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| fonttools | 4.69.1 | MIT | METADATA |

## 数学与底层工具

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| contourpy | 1.4.0 | BSD-3-Clause | PyPI |
| cycler | 0.12.1 | BSD-3-Clause（matplotlib 项目） | METADATA |
| kiwisolver | 1.5.1 | BSD-3-Clause | METADATA |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | PyPI |
| pyparsing | 3.3.3 | MIT | PyPI |
| python-dateutil | 4.0.0 | BSD-3-Clause | PyPI |
| pytz | 2026.6 | MIT | METADATA |
| tzdata | 2026.6 | Apache-2.0 | METADATA |
| typing_extensions | 4.16.0 | PSF-2.0 | PyPI |
| attrs | 26.1.0 | MIT | PyPI |
| platformdirs | 4.14.10 | MIT | PyPI |

## 开发与测试工具

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| pytest | 9.2.0 | MIT | PyPI |
| pluggy | 1.7.0 | MIT | METADATA |
| iniconfig | 2.3.1 | MIT | PyPI |
| colorama | 0.4.6 | BSD | METADATA |

## 打包与安装

| 包 | 版本 | 许可证 | 来源 |
|---|---|---|---|
| pip | 26.3.1 | MIT | PyPI |
| setuptools | 84.2.1 | MIT | PyPI |
| wheel | 0.48.0 | MIT | PyPI |

## 许可证义务要点

1. **EUPL-1.2（gempy / gempy_engine / gempy_viewer）**：互惠条款——对 GemPy
   组件源代码的修改与衍生作品须以 EUPL-1.2 分发；本项目仅作为依赖调用，
   未复制其源代码。
2. **BSD-3-Clause**（numpy/pandas/scipy/vtk/shapely/PyKrige 等）：保留版权声明与免责声明。
3. **Apache-2.0**（pyarrow/requests/cyclopts 等）：保留版权、许可与 NOTICE 文件；
   修改文件须声明。
4. **MIT**（pyvista/pydantic/pytest 等）：保留版权与许可声明。
5. **MPL-2.0**（certifi）：文件级 copyleft，修改须以 MPL-2.0 提供修改文件。
6. **PSF-2.0**（typing_extensions）：保留 PSF 版权声明。
7. **LGPL-3.0**（gstools / gstools_cython）：本项目以独立组件方式调用 GSTools
   （未修改、未静态链接其源代码），无需开源自有代码；如未来修改或打包 GSTools
   源码，须以 LGPL-3.0 提供修改部分。

未发现 GPL/AGPL 依赖。未发现需要额外公开源码的复制型依赖。
