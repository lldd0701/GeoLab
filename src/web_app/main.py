"""GeoLab Web 工作台入口（Phase 4.1 + 4.2）。

启动：
    E:\\GeoLab\\.venv\\Scripts\\python.exe -m src.web_app.main
访问：
    http://127.0.0.1:8765   （仅监听本机回环地址）

Phase 4.2 新增：
- Data Ingestion 页（CSV 上传 / data/incoming 监控 / 审核入库）
- Model Updates 页（五个模型更新任务 + 一键更新链 + 差异报告）
- 钻孔三维视图按数据版本实时刷新、新旧位置对比
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import pyvista as pv  # noqa: E402
pv.OFF_SCREEN = True

from trame.app import get_server  # noqa: E402

from web_app.ingestion_service import IngestionService  # noqa: E402
from web_app.model_update_service import ModelUpdateService  # noqa: E402
from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import DEFAULT_STATE, AppState  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402
from web_app.ai import AssistantScene, AssistantService  # noqa: E402
from web_app.visualization_service import (BlockScene, DrillholeScene,  # noqa: E402
                                           GeoScene)
from web_app.components.layout import build_shell  # noqa: E402
from web_app import views  # noqa: E402


def _safe_scene(name: str, builder) -> object | None:
    try:
        return builder()
    except Exception as exc:  # 数据缺失/损坏时降级，不中断启动
        print(f"[web_app] {name} 场景构建失败（降级为未生成）: {exc}")
        return None


def _wire_live_updates(server, app_state) -> None:
    """后台实时状态推送（Phase 4.2 + 4.3）。

    - 工作线程每 3s 把接入/模型更新快照放入线程安全队列；
    - AI 助手对话线程把 UI 状态（对话/确认/定位按钮）放入独立队列；
    - 服务器事件循环上的监控任务把快照应用到 trame state
      （官方 StateQueue 机制），各页面 @state.change 实时刷新。

    注意：trame 的 trigger handler 在事件循环内同步执行，任何长耗时调用
    （Provider HTTP、工具重算）都会冻结服务——因此 AI 对话只在队列
    入队一个消息，真正对话在后台线程执行。
    """
    import queue as _queue
    try:
        from trame.app.asynchronous import (
            StateQueue,
            create_state_queue_monitor_task,
        )
    except Exception as exc:  # pragma: no cover
        print(f"[web_app] 实时推送不可用: {exc}")
        return

    q_live = _queue.Queue(maxsize=40)
    sq_live = StateQueue(q_live, auto_flush=True)
    q_ai = _queue.Queue(maxsize=200)
    sq_ai = StateQueue(q_ai, auto_flush=True)
    stop = threading.Event()

    def _publisher():
        while not stop.is_set():
            stop.wait(3.0)
            try:
                sq_live.update({
                    "live_ing": app_state.ingestion.snapshot(),
                    "live_mu": app_state.model_updates.snapshot(),
                    "live_tick": time.time(),
                })
            except Exception:  # noqa: BLE001 —— 队列满等瞬态问题直接跳过
                pass

    threading.Thread(target=_publisher, daemon=True,
                     name="geolab-live-push").start()

    # AI 助手：绑定服务端状态读取 + 线程安全发布（经队列回流事件循环）
    if app_state.assistant is not None:
        app_state.assistant.bind(server.state, sq_ai.update)

    @server.controller.add_task("on_server_ready")
    async def _start_monitor(**_):
        try:
            create_state_queue_monitor_task(server, sq_live.queue, delay=2)
            create_state_queue_monitor_task(server, sq_ai.queue, delay=0.25)
        except Exception as exc:  # pragma: no cover
            print(f"[web_app] 实时监控任务创建失败: {exc}")


def build_app(root: str | Path | None = None, server=None,
              enable_live: bool = True,
              ) -> tuple[object, AppState]:
    """构建应用（不启动监听）。返回 (server, app_state)。"""
    root = Path(root) if root else PROJECT_ROOT
    if server is None:
        server = get_server(client_type="vue3")
    server.client_type = "vue3"
    state = server.state
    state.update(DEFAULT_STATE)
    state.trame__title = "GeoLab"

    service = ProjectService(root)
    app_state = AppState(root=root, service=service,
                         tools=ToolRegistry(),
                         ingestion=IngestionService(root),
                         model_updates=ModelUpdateService(root))

    # ---- Phase 4.3：AI 工具注册在 ToolRegistry 内部完成；此处建助手服务 ----
    app_state.ai_scene = AssistantScene(service,
                                        root / "outputs" / "renders")
    app_state.assistant = AssistantService(root, app_state.tools, app_state)

    # ---- 启动期静态数据（浏览器可见的轻量 JSON）----
    overview = service.project_overview()
    state.overview = overview
    state.overview_json = json.dumps(overview, ensure_ascii=False)
    state.recent_runs_json = json.dumps(service.recent_runs(),
                                        ensure_ascii=False)
    state.registry_table_json = json.dumps(service.registry.summary_table(),
                                           ensure_ascii=False)
    block_runs = service.block_runs()
    state.block_run_ids = block_runs
    state.block_run_id = service.latest_block_run() or ""
    state.resource_run_ids = service.resource_runs()

    # ---- 三维场景（只读历史成果；钻孔场景支持 4.2 实时刷新）----
    app_state.scenes["block"] = _safe_scene("block",
                                            lambda: BlockScene(service))
    app_state.scenes["geo"] = _safe_scene("geo", lambda: GeoScene(service))
    app_state.scenes["drillholes"] = _safe_scene(
        "drillholes", lambda: DrillholeScene(service))

    # 剖切滑杆范围（按场景包围盒）
    for prefix, scene in (("", app_state.scenes.get("block")),
                          ("geo_", app_state.scenes.get("geo"))):
        info = scene.info() if scene else {}
        bounds = info.get("bounds")
        if bounds and len(bounds) == 6:
            axis = {"": "slice_axis", "geo_": "geo_slice_axis"}[prefix]
            state[f"{prefix}slice_min"] = float(bounds[4])
            state[f"{prefix}slice_max"] = float(bounds[5])
            state[f"{prefix}slice_position"] = float(
                (bounds[4] + bounds[5]) / 2)
            state[axis] = "Z"

    def content_builder() -> dict[str, list]:
        from trame_pyvista import PyVistaRemoteView
        from trame.widgets import vuetify3 as v3

        made: dict[str, object] = {}  # page -> PyVistaRemoteView

        def view_factory(scene, page: str):
            """在页面 VCard 上下文内创建 PyVistaRemoteView。

            工厂在调用点执行：此时最内层活动元素是三维视图 VCard，
            本地视图直接挂到卡片（trame connect_parent 机制），
            避免“先挂 layout.content 再 children+= 到卡片”的双重渲染
            （双重渲染会让同一场景出现多个画布）。
            """
            if scene is None:
                return None

            def _make():
                try:
                    # 服务端渲染：浏览器端 vtk.js 本地视图在含 7 万体素 + 双色标的
                    # 场景上会白屏/黑屏，且相机不同步；改远程渲染保证所见即所得。
                    view = PyVistaRemoteView(scene.plotter)
                    made[page] = view
                    return view
                except Exception as exc:
                    print(f"[web_app] 三维视图创建失败: {exc}")
                    return None

            return _make

        scene_page = {"geo": "geological", "block": "block",
                      "drillholes": "drillholes"}
        builders = {
            "dashboard": lambda: views.dashboard.build(server, app_state),
            "geological": lambda: views.geological.build(
                server, app_state,
                view_factory(app_state.scenes.get("geo"), "geological")),
            "block": lambda: views.block_model.build(
                server, app_state,
                view_factory(app_state.scenes.get("block"), "block")),
            "resource": lambda: views.resource.build(server, app_state),
            "drillholes": lambda: views.drillholes.build(
                server, app_state,
                view_factory(app_state.scenes.get("drillholes"),
                             "drillholes")),
            "ingestion": lambda: views.ingestion.build(server, app_state),
            "model_update": lambda: views.model_updates.build(server,
                                                              app_state),
            "assistant": lambda: views.assistant.build(server, app_state),
            "tools": lambda: views.tools.build(server, app_state),
        }
        pages: dict[str, list] = {}
        with v3.VTabsWindow(v_model=("active_view",)):
            for key, builder in builders.items():
                with v3.VTabsWindowItem(value=key):
                    pages[key] = builder()

        # ---- 视图推送门控：只在页面激活时把场景变更推给客户端 ----
        # 直接 scene.on_change = view.update 会让隐藏页面的场景更新也产生
        # 数组推送（服务端序列化缓存被清空后，客户端按旧 hash 取数组会
        # 报 KeyError / "Error getting data array"）。改为按 active_view 门控，
        # 并在切页时对激活页做一次全量同步。
        for scene_key, page in scene_page.items():
            scene = app_state.scenes.get(scene_key)
            view = made.get(page)
            if scene is None or view is None:
                continue

            def forward(view=view, page=page):
                if state.active_view == page:
                    view.update()

            scene.on_change = forward

        @state.change("active_view")
        def on_active_view(active_view, **_):
            page = active_view
            scene = app_state.scenes.get(scene_page.get(page, ""))
            if scene is not None and made.get(page) is not None:
                made[page].update()

        return pages

    build_shell(server, content_builder)
    if enable_live:
        _wire_live_updates(server, app_state)
    return server, app_state


def run() -> None:
    parser = argparse.ArgumentParser(
        description="GeoLab Web 工作台（仅本机访问）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="监听地址（默认 127.0.0.1，仅本机）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--root", default=str(PROJECT_ROOT))
    args = parser.parse_args()

    server, _ = build_app(root=args.root)
    print(f"[GeoLab] 启动 Web 工作台: http://{args.host}:{args.port}")
    server.start(host=args.host, port=args.port, open_browser=False,
                 show_connection_info=True)


if __name__ == "__main__":
    run()
