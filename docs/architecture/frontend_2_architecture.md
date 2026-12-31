# GeoLab Frontend 2.0 架构说明（React + Three.js + Python aiohttp 适配层）

## 1. 总体拓扑

```
浏览器（Chrome / Edge, http://127.0.0.1:8765）
┌────────────────────────────────────────────────────────────┐
│ React 19 + TypeScript + Zustand（单一 useStore）            │
│ ├─ TopToolbar / Workspace Strip（7 工作区）                 │
│ ├─ ProjectExplorer ── ThreeEngine（单例 WebGL2 渲染器）     │
│ │                        ├─ DrillholeLayer（轨迹管/线+光环） │
│ │                        ├─ MeshLayer（GLB 实体/地形/壳体）  │
│ │                        └─ BlockModelLayer（InstancedMesh） │
│ ├─ PropertiesInspector（钻孔 / 块体 / 图层 / 选集）          │
│ ├─ AIAssistantPanel（对话 / 16 工具目录 / 调用记录）         │
│ └─ AnalysisWorkspace（9 个分析 Tab，可调高）                 │
└──────────────────────┬─────────────────────────────────────┘
                       │ HTTP JSON / Binary / SSE（仅 127.0.0.1）
┌──────────────────────▼─────────────────────────────────────┐
│ src/web_app/api_server.py（aiohttp 适配层，零新 Python 依赖）│
│ ├─ 静态托管 frontend/dist（SPA fallback）                   │
│ ├─ FrontendDataProvider（data_provider.py）                 │
│ │   ├─ GLB 导出 mesh_export.py（PyVista 网格 → glTF 2.0）    │
│ │   ├─ 块体二进制打包（stride=24 float32 + block_ids 列表）  │
│ │   ├─ 三 Scene Context / render_origin 偏移与包围盒        │
│ │   └─ 钻孔轨迹 / 化验曲线 / 品位统计 / 变异函数 / 吨位曲线   │
│ ├─ ToolRegistry（16 个工具，固定参数 Schema）               │
│ │   ├─ 查询工具：直接执行                                   │
│ │   └─ 写/重算工具：requires_confirmation → 409 未确认拦截  │
│ ├─ AssistantService + ModelProvider Adapter                │
│ │   （API Key 只从后端环境变量 / .env 读取，不进前端/Git）   │
│ ├─ IngestionService（CSV 上传、data/incoming 监控、审核）    │
│ └─ ModelUpdateService（模型任务单独/链式、历史版本保留）      │
└────────────────────────────────────────────────────────────┘
```

兼容模式：旧 Trame + PyVista 工作台完整保留，通过 `start_geolab_trame.bat`
在 `http://127.0.0.1:8766` 启动，后端地质算法与 AI 工具系统零重写。

## 2. 坐标系、CRS 与 render_origin

项目同时包含三类空间坐标域，若在浏览器中直接混用会发生远裁剪剔除或错误叠加。
GeoLab 2.0 定义三个互斥的 **Scene Context**（`context`），任何时刻主视口只激活一个：

| Context ID | 内容 | CRS | `render_origin` | 典型对象 |
|---|---|---|---|---|
| `emas01` | 01-Emas 浅成金银脉（103 孔 + 矿脉板体 + 蚀变/网脉壳体 + 脉内估值块） | EPSG:32748（WGS84 / UTM 48S） | `[682000, 9242000, 500]` | `dh-emas`, `emas-vein`, `emas-bx`, `alt-adl`, `bm-emas` |
| `local-mo` | 本地斑岩 Mo-Cu 块体模型与地质域（6,660 块） | 模型局部坐标（米） | `[0, 0, -250]` | `bm-local`, `mo-lith-iface` |
| `dh-epsg4547` | Phase 4.2 新孔钻孔区（DH-001..DH-004） | EPSG:4547 | `[5000, 5000, 200]` | `dh-local` |

**渲染偏移契约**：Three.js 内所有顶点、实例矩阵、相机位置与 target 统一使用
`local = world - render_origin` 局部坐标；界面 HUD、Inspector 与属性查询仍显示原始
`world` 坐标。偏移只发生在前端渲染层，不修改 Parquet/VTU/CSV 原始文件中的任何坐标。

## 3. 块体模型二进制协议与实例化渲染

- 二进制接口：`GET /api/v1/blocks/binary?dataset=local&run_id=...`（可选 `benchmark=N` 压测）。
- 载荷：连续 `Float32Array`，每个块 **24 个 float32 = 96 字节**（常量 `BLOCK_STRIDE = 24`）。
- `block_ids` 通过 `/api/v1/blocks/ids` 同序返回；二进制响应头 `X-GeoLab-Block-Meta`
  （base64 JSON）携带 `render_origin`、`run_id`、元素键映射与分块偏移信息。
- 关键槽位（`frontend/src/three/blockUtils.ts` 的 `B` 映射）：
  - `0..2` 中心局部坐标 XYZ，`3..5` 块尺寸 SX/SY/SZ（父块 50m、子块 25m 等），
  - `7` 层级 level，`8` Domain，`10` active 标志，`22` 密度，`23` 吨位，
  - `12..16` 五元素品位（Mo / Cu / Re / Au / Ag），`17..21` 对应克里金方差。
- 渲染：单一 `THREE.InstancedMesh`（共享单位立方体 `BufferGeometry` + 单一材质）承载全部
  实例，每个实例仅写 `instanceMatrix` 与 `instanceColor`；拾取返回 `instanceId` →
  索引 `block_ids[instanceId]` → 按需请求 `/api/v1/block/{block_id}` 详情。
- 过滤：颜色字段、品位区间、Domain、父/子层级与 AI 过滤全部在前端 TypedArray 上筛选
  并重排 `instanceMatrix` / `instanceColor` 有效实例计数（`mesh.count = visibleCount`）。
- **避免透明穿插条纹**：块体默认 `opacity = 1.0`（`transparent=false, depthWrite=true`），
  保证八叉树父子块互不重叠、呈干净实体，不显示内部穿插条纹。
- 压测 `benchmark=N`（如 10,000 / 50,000 / 100,000）由后端把真实 6,660 块模板按 1,100m
  网格平铺复制到内存响应（`dataset='benchmark'`），不写入任何模型文件或数据目录。

## 4. AI 场景联动与指令桥

1. AI 面板发送对话到 `POST /api/v1/ai/chat`；后端 `AssistantService` 只调用注册工具，
   写操作返回 `pending` 等待 `/api/v1/ai/confirm` 确认。
2. 前端每 1.2s 轮询 `GET /api/v1/ai/status`（带 `statusInFlight` 防并发重入），后端从
   `tool_log` 增量生成 `scene_directives`（读取即消费，`last_ai_log_count` 单调推进）。
3. 指令类型：
   - `focus_hole`（`query_drillhole`）：自动切到目标钻孔所属 Context（CKR→`emas01`、
     DH→`dh-epsg4547`），高亮半透明青蓝光环，定位相机并打开底部化验曲线。
   - `filter_blocks`（`filter_blocks` / `show_block_model` / `run_resource_report`）：
     切到 `local-mo`、打开块体模型工作区、应用元素颜色与 Cut-off 过滤并打开数据表。
     注意：工具返回的 `block_ids` 仅为最多 500 条预览列表，三维过滤使用阈值条件覆盖全量。
   - `focus_block`、`show_geology`、`show_resource`、`open_bottom`、`open_section`、
     `open_data_management`、`refresh_tasks` 等。
4. 所有 `applyDirectives` 顺序同步执行（不使用延迟定时器改上下文），避免多轮对话指令
   交叉覆盖 `context` 状态。

## 5. 渲染循环、窗口节流兜底与 GPU 同步性能测试

- ThreeEngine 使用按需 + 连续渲染结合：相机交互、自动旋转或图层变化时持续渲染；
  针对无头 / 后台窗口 RAF 冻结情况，增加 40ms `setInterval` 看门狗，当距离上次帧间隔
  `>110ms` 时手动调用 `tick(now)`，保证后台工作台与自动化测试始终更新。
- `benchmarkFrames(n)`：使用 `requestAnimationFrame` 循环旋转相机执行 `renderer.render`，
  每帧后调用 `gl.readPixels(0,0,1,1,...)` **强制 GPU 同步**（规避 ANGLE/D3D11 仅提交命令
  队列造成的虚高帧率），结束后恢复原始相机状态。同时返回 `perfStats.ms`（CPU 提交耗时）、
  `drawCalls` 与 `triangles`。
- 注意：若测试 Chrome 窗口处于失焦/最小化后台状态，Chrome 会对 `requestAnimationFrame`
  做浏览器级节流（`live_autoRotate_fps` 可能显示 1–2 FPS，但单次 CPU 渲染提交 `live_ms`
  仍仅约 1.3–4ms）；因此交付指标以 `benchmarkFrames` 的 GPU 同步吞吐帧率与 `avgMs` 为准。

## 6. 安全与数据完整性约束

- 仅绑定 `127.0.0.1`；不监听局域网或公网地址。
- API Key 只存于后端环境变量或 `.env`（`.gitignore` 忽略 `.env` / `.env.*`）；
  `POST /api/v1/ai/provider` 只接受 `provider/model/base_url/temperature/max_tool_rounds`
  非密钥白名单字段，忽略并绝不回传 `api_key`。
- AI 只能调用 Tool Registry 中的 16 个注册工具（固定 JSON Schema 参数校验），不能执行
  任意 Python / PowerShell / 系统命令。
- 导入、轨迹重建、模型重算等写操作必须显式确认（未确认返回 HTTP 409 或 AI `pending`）。
- 所有历史模型版本与历史资源评价结果（`data/processed/resource_evaluation/`、
  `outputs/reports/resource_evaluation/`）只读保留、绝不覆盖。

## 7. 测试与验收脚本

- 后端 API 集成测试：`tests/test_frontend_api.py`（8 项，`aiohttp.test_utils.TestClient`）。
- 前端单元测试：`frontend/src/__tests__/core.test.ts`（Vitest，9 项，覆盖二进制协议、
  过滤、Turbo 色标与 CSS 单调性、undo/redo、AI 指令上下文优先级）。
- 真实浏览器 GPU 验收与截图/录屏/压测脚本：`scripts/verify_frontend2_browser.py`
  （基于 `scripts/frontend2_cdp.py` 直连 Chrome DevTools Protocol，驱动主 JS world 中
  `window.__geolabStore` 与 `window.__geolabEngine` 在 Intel Iris Xe 硬件 WebGL2 上验证，
  产出截图、GIF 与 `outputs/frontend2/browser_acceptance_report.json`）。
