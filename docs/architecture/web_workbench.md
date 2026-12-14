# GeoLab Web 工作台（Phase 4.1）

把 Phase 3C–3H 的全部计算成果整合为一个通过 Chrome / Edge 访问的**本地** Web 工作台。
只读展示实际存在的成果，未生成的数据如实标注，不创建虚假数据。

## 启动方式

Windows 一键启动（推荐）：

```
E:\GeoLab\start_geolab.bat
```

脚本启动服务器并自动打开默认浏览器。等价的手动命令：

```
E:\GeoLab\.venv\Scripts\python.exe -m src.web_app.main --host 127.0.0.1 --port 8765
```

浏览器访问：<http://127.0.0.1:8765>（**仅监听本机回环地址**，不开放局域网/公网；
停止服务：关闭命令行窗口或按 Ctrl+C）。

依赖安装（首次使用）：

```
E:\GeoLab\.venv\Scripts\python.exe -m pip install -r requirements-phase4.1-lock.txt
```

## 页面功能

| 页面 | 内容 |
|---|---|
| Dashboard | 项目总览：钻孔数量、样品数、块体数量、估值块数、总吨位、各阶段成果登记、最近运行记录 |
| 3D 地质模型 | 地层模型（lith_block VTI）+ 钻孔轨迹 + 图层显隐 + 剖切 + 模型信息（矿化域未生成时如实标注） |
| Block Model | 块体网格：按 Mo/Cu/Re/Au/Ag 品位、密度、吨位、金属量、克里金方差着色；域过滤；单体块属性查询；剖切；模型版本切换 |
| Resource Evaluation | 吨位/品位/金属量汇总、分矿化域统计、多边界品位分析、品位-吨位曲线、资源分类证据与状态、历史版本对比 |
| Drillhole Data | 钻孔选择、钻孔信息、Assay 化验曲线、QA/QC 状态 |
| AI 工具注册表 | 8 个固定工具接口（load_project / show_geological_model / show_block_model / query_block / query_drillhole / generate_section / run_grade_statistics / run_resource_report）与调用演示 |

三维视图默认浏览器客户端渲染（vtk.js）；“服务端渲染快照”按钮为兼容选项
（服务端离屏渲染 PNG）。剖切支持 X/Y/Z 轴向滑杆。

## 架构

```
src/web_app/
├─ main.py                    # 入口：build_app / run（--host 127.0.0.1 --port 8765）
├─ state.py                   # 浏览器可见状态默认值与 Python 侧重型对象（AppState）
├─ artifact_registry.py       # 成果登记表：扫描 3C–3H 成果与 run_id（惰性只读）
├─ project_service.py         # 数据访问层：Parquet 帧按需加载并缓存，缺数据返回 None
├─ tool_registry.py           # AI 固定工具接口（8 个，invoke() 唯一调用入口）
├─ visualization_service.py   # 场景封装：GeoScene / BlockScene / DrillholeScene + 剖切图
├─ components/
│   ├─ layout.py              # 应用外壳（抽屉导航 + VTabsWindow 单页挂载）
│   └─ plots.py               # 表格/状态提示等复用组件
└─ views/                     # dashboard / geological / block_model / resource / drillholes / tools
```

- 数据流：Artifact Registry 启动时扫描一次 → ProjectService 惰性读 Parquet →
  各视图渲染；三维场景为只读历史成果，运行期仅写 `outputs/web_app/`
  （快照 PNG、化验曲线、工具输出）。
- 事件模型（trame 3.13）：按钮用 `click=("fn",)` 元组 + `ctrl.trigger("fn")(func)`
  注册；下拉/开关/滑杆用服务端 `@state.change(key)` 监听器（Vuetify 3 无 change
  事件）；纯客户端表达式用字符串（见 ADR-011）。

## 常见问题

- **页面显示“未生成”**：对应阶段成果目录不存在。运行对应阶段的演示管线
  （如 `python src\run_engine\phase3c_pipeline.py`）后重启工作台。
- **8765 端口被占用**：先关闭占用进程，或用 `--port 8766` 换端口（默认浏览器
  访问地址需同步修改）。
- **控制台偶发 “Error getting data array” / 服务端 KeyError**：trame-vtk
  序列化缓存的时序竞态（快速连续更新时旧 hash 失效），客户端自动重试恢复，
  不影响最终渲染（ADR-011）。
- **`POST /paraview/ → 405`**：trame-vtk 的 ParaViewWeb 客户端良性探测，无害。

## 验证

- 自动化测试：`tests/test_web_app.py`（14 项，覆盖注册表/数据服务/工具接口/
  状态/应用构建冒烟/启动脚本），随全量测试运行：`python -m pytest tests -v`。
- 环境一致性：`python -m pip check`（No broken requirements）。
- 依赖锁定：`requirements-phase4.1-lock.txt`（82 包全量锁定；核心包版本与
  Phase 3F-2 锁文件一致，新增 24 个 trame 栈包）。
