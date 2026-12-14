"""GeoLab Web 工作台入口（Phase 4.1）。

启动：
    E:\\GeoLab\\.venv\\Scripts\\python.exe -m src.web_app.main
访问：
    http://127.0.0.1:8765   （仅监听本机回环地址）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import pyvista as pv  # noqa: E402
pv.OFF_SCREEN = True

from trame.app import get_server  # noqa: E402

from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import DEFAULT_STATE, AppState  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402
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


def build_app(root: str | Path | None = None, server=None,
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
                         tools=ToolRegistry())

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
    state.block_run_id = block_runs[-1] if block_runs else ""
    state.resource_run_ids = service.resource_runs()

    # ---- 三维场景（只读历史成果）----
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
        from trame_pyvista import PyVistaLocalView
        from trame.widgets import vuetify3 as v3

        made: dict[str, object] = {}  # page -> PyVistaLocalView

        def view_factory(scene, page: str):
            """在页面 VCard 上下文内创建 PyVistaLocalView。

            工厂在调用点执行：此时最内层活动元素是三维视图 VCard，
            本地视图直接挂到卡片（trame connect_parent 机制），
            避免“先挂 layout.content 再 children+= 到卡片”的双重渲染
            （双重渲染会让同一场景出现多个画布）。
            """
            if scene is None:
                return None

            def _make():
                try:
                    view = PyVistaLocalView(scene.plotter)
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
