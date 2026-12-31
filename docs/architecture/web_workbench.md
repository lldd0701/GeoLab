# GeoLab Web 工作台（Phase 4.1–4.3，现作为 8766 兼容服务保留）

> **注意（GeoLab Frontend 2.0 起）**：自 Frontend 2.0 重构后，`start_geolab.bat` 默认启动的是
> 新 **React + Three.js 主工作台**（`http://127.0.0.1:8765`，说明见
> [`frontend_2_architecture.md`](frontend_2_architecture.md)）。本文件描述的原 Trame + PyVista
> 工作台仍完整保留，通过 `start_geolab_trame.bat` 在 `http://127.0.0.1:8766` 启动使用。


把 Phase 3C–3H 的全部计算成果整合为一个通过 Chrome / Edge 访问的**本地** Web 工作台，
并持续扩展实时数据接入（4.2）与 AI 地质建模助手（4.3）。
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
E:\GeoLab\.venv\Scripts\python.exe -m pip install -r requirements-phase4.3-lock.txt
```

## 页面功能

| 页面 | 内容 |
|---|---|
| Dashboard | 项目总览：钻孔数量、样品数、块体数量、估值块数、总吨位、各阶段成果登记、最近运行记录 |
| 3D 地质模型 | 地层模型（lith_block VTI）+ 钻孔轨迹 + 图层显隐 + 剖切 + 模型信息（矿化域未生成时如实标注） |
| Block Model | 块体网格：按 Mo/Cu/Re/Au/Ag 品位、密度、吨位、金属量、克里金方差着色；域过滤；单体块属性查询；剖切；模型版本切换 |
| Resource Evaluation | 吨位/品位/金属量汇总、分矿化域统计、多边界品位分析、品位-吨位曲线、资源分类证据与状态、历史版本对比 |
| Drillhole Data | 钻孔选择、钻孔信息、Assay 化验曲线、QA/QC 状态 |
| Data Ingestion（4.2） | CSV 上传 + `data/incoming` 监控、批次状态机（DETECTED→…→COMPLETED/REJECTED）、审核、导入报告 |
| Model Updates（4.2） | 五任务依赖链（轨迹/地质结构/矿化域/品位估值/块体模型）、单独触发或一键链式、任务日志与差异报告 |
| AI Assistant（4.3） | 自然语言对话调用 16 个注册工具；对话历史、项目上下文、工具调用状态、统计表与三维图内嵌、确认-取消、异步任务查询/取消、点击定位跨页同步 |
| AI 工具注册表 | 16 个固定工具接口（8 个基础 + 8 个 AI 扩展）与参数 Schema |

三维视图默认浏览器客户端渲染（vtk.js）；“服务端渲染快照”按钮为兼容选项
（服务端离屏渲染 PNG）。剖切支持 X/Y/Z 轴向滑杆。

## AI Assistant 配置（Phase 4.3）

默认使用本地 mock 演示模式（`GEOLAB_AI_PROVIDER=mock`，脚本化回复，
按关键词路由到真实注册工具，不调用任何外部模型）。接入真实模型：

1. 复制模板：`copy config\ai_provider.env.example config\ai_provider.env`
   （或在 `E:\GeoLab` 根目录新建 `.env`，两者均已在 .gitignore，不会提交）。
2. 填写四项：

   ```
   GEOLAB_AI_PROVIDER=kimi
   GEOLAB_AI_BASE_URL=https://api.moonshot.cn/v1
   GEOLAB_AI_API_KEY=sk-...        # 只保存在本机，绝不进入前端与 GitHub
   GEOLAB_AI_MODEL=moonshot-v1-32k
   ```

3. 重启工作台。预置 Provider：`kimi`（api.moonshot.cn）、`deepseek`
   （api.deepseek.com）、`glm`（open.bigmodel.cn）、`doubao`
   （ark.cn-beijing.volces.com）、`openai`（api.openai.com）、`mock`；
   也可自定义任意 OpenAI 兼容服务（provider=openai + 自定义 base_url/model）。
   读取优先级：环境变量 `GEOLAB_AI_*` > 根目录 `.env` > `config/ai_provider.env`。

安全约束：AI 只调用 16 个注册工具（固定参数 Schema），不生成或执行任意
Python/PowerShell/系统命令；`ingest_drillhole_data` / `rebuild_drillhole_trajectory`
/ `run_model_update` 执行前弹出确认框；`run_model_update` 异步执行返回
task_run_id（Model Updates 页可查看进度与取消）；每次执行记录参数、输入版本、
run_id 与输出到 `outputs/reports/ai/`。AI 不绕过 QA/QC 与审核入库流程。

## 架构

```
src/web_app/
├─ main.py                    # 入口：build_app / run（--host 127.0.0.1 --port 8765）
├─ state.py                   # 浏览器可见状态默认值与 Python 侧重型对象（AppState）
├─ artifact_registry.py       # 成果登记表：扫描 3C–3H 成果与 run_id（惰性只读）
├─ project_service.py         # 数据访问层：Parquet 帧按需加载并缓存，缺数据返回 None
├─ tool_registry.py           # AI 固定工具接口（16 个，invoke() 唯一调用入口）
├─ ingestion_service.py       # 接入批次状态机、审核入库、数据版本（4.2）
├─ model_update_service.py    # 模型更新任务链、异步执行、取消（4.2/4.3）
├─ visualization_service.py   # 场景封装：GeoScene / BlockScene / DrillholeScene + 剖切图
├─ ai/                        # Phase 4.3 AI 助手
│   ├─ config.py              #   AIConfig + Provider 预置 + .env 极简解析（密钥不外泄）
│   ├─ provider.py            #   OpenAICompatProvider + MockProvider + make_provider
│   ├─ schemas.py             #   16 工具 function 调用 Schema
│   ├─ tools.py               #   8 个新增工具 handler（复用既有引擎，VTU 优先）
│   ├─ assistant.py           #   AssistantService：对话循环/确认/异步/持久化（后台线程）
│   ├─ scene.py               #   AssistantScene：离屏渲染块体/钻孔/差异
│   └─ demo.py                #   A–G 场景离线演示（python -m src.web_app.ai.demo）
├─ components/
│   ├─ layout.py              # 应用外壳（抽屉导航 + VTabsWindow 单页挂载）
│   └─ plots.py               # 表格/状态提示等复用组件
└─ views/                     # dashboard / geological / block_model / resource /
                              # drillholes / ingestion / model_updates / assistant / tools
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

- 自动化测试：`tests/test_web_app.py`（16 项）与 `tests/test_ai_assistant.py`
  （38 项，Provider/配置/Schema/注册表/对话循环/确认取消/异步取消/场景渲染/
  集成构建），随全量测试运行：`python -m pytest tests -v`（当前 402 项全绿）。
- 环境一致性：`python -m pip check`（No broken requirements）。
- 依赖锁定：`requirements-phase4.3-lock.txt`（83 包全量锁定；与 4.2 锁文件
  逐行一致——Phase 4.3 零新增第三方依赖，Provider 适配器复用 requests）。
