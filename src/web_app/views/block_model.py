"""views：Block Model —— 块体网格 / 域·品位·密度·方差着色 / 单体查询 / 剖切。"""

from __future__ import annotations

import html as html_mod

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note, records_table
from web_app.visualization_service import BLOCK_COLOR_FIELDS, FIELD_LABELS


def build(server, app_state, vtk_factory=None) -> list:
    state = server.state
    ctrl = server.controller
    scene = app_state.scenes.get("block")
    service = app_state.service

    info = scene.info() if scene else {"available": False}
    color_items = [{"title": FIELD_LABELS.get(f, f), "value": f}
                   for f in BLOCK_COLOR_FIELDS]
    domain_items = [{"title": f"域 {d}", "value": d}
                    for d in info.get("domains", [])]
    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        with Div(style="width:330px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as sel:
                v3.VCardTitle(children=["模型与着色"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("block_run_id",),
                           items=("block_run_ids",),
                           label="模型版本 (run_id)", density="compact",
                           hide_details=True,
                           disabled=(not info["available"]))
                v3.VSelect(v_model=("block_color_by",),
                           items=("block_color_items",), label="按属性着色",
                           density="compact", hide_details=True,
                           disabled=(not info["available"]))
                v3.VSelect(v_model=("block_domain_filter",), multiple=True,
                           chips=True, items=("block_domain_options",),
                           label="域过滤", density="compact",
                           hide_details=True,
                           disabled=(not info["available"]))
            with v3.VCard(classes="pa-2", variant="outlined") as qry:
                v3.VCardTitle(children=["单体块查询"],
                              classes="text-subtitle-1")
                v3.VTextField(v_model=("block_query_id",),
                              label="block_id", density="compact",
                              hide_details=True)
                v3.VBtn(children=["查询属性"], prepend_icon="mdi-magnify",
                        block=True, click=("query_block_attrs",),
                        disabled=(not info["available"]))
                v3.VCardText(v_html=("block_query_html",), classes="pa-0",
                             style="font-size:12px;max-height:300px;"
                                   "overflow:auto;")
            with v3.VCard(classes="pa-2", variant="outlined") as slices:
                v3.VCardTitle(children=["剖切"], classes="text-subtitle-1")
                v3.VSwitch(v_model=("slice_enabled",), label="启用剖切",
                           density="compact", hide_details=True)
                v3.VSelect(v_model=("slice_axis",), items=("['X','Y','Z']",),
                           label="剖切轴", density="compact",
                           hide_details=True)
                v3.VSlider(v_model=("slice_position",),
                           min=("slice_min",), max=("slice_max",), step=10,
                           label="剖切位置", density="compact",
                           hide_details=True)
            with v3.VCard(classes="pa-2", variant="outlined") as actions:
                v3.VCardTitle(children=["操作"], classes="text-subtitle-1")
                v3.VBtn(children=["重置视角"],
                        prepend_icon="mdi-crop-free", block=True,
                        click=("reset_block_camera",),
                        disabled=(not info["available"]))
                v3.VBtn(children=["服务端渲染快照"],
                        prepend_icon="mdi-camera",
                        block=True, classes="mt-2", click=("snapshot_block",),
                        disabled=(not info["available"]))
                v3.VCardText(children=[
                    "默认三维视图为浏览器客户端渲染（vtk.js）；"
                    "快照为服务端离屏渲染兼容选项。"],
                    classes="text-caption", style="color:#9aa0a6;")
            if not info["available"]:
                with v3.VCard(classes="pa-2", variant="outlined") as empty:
                    with v3.VCardText():
                        not_generated_note(
                            "块体模型未生成（data/processed/block_models "
                            "为空）。")
        with Div(style="flex:1;min-width:0;display:flex;"
                       "flex-direction:column;gap:8px;") as right:
            with v3.VCard(classes="pa-1", style="flex:1;min-height:0;",
                          variant="outlined") as view3d:
                with v3.VDialog(v_model=("snapshot_open",),
                                max_width="900"):
                    with v3.VCard() as snap_card:
                        v3.VCardTitle(children=["服务端渲染快照"])
                        v3.VCardText(v_html=("snapshot_image_html",))
                        v3.VBtn(children=["关闭"],
                                click="snapshot_open = false",
                                classes="ma-2")
                if vtk_factory is not None:
                    view = vtk_factory()
                    if view is not None:
                        if scene is not None:
                            scene.on_change = view.update
                    else:
                        v3.VCardText(children=["三维视图不可用"])
                else:
                    v3.VCardText(children=["三维视图不可用"])
    widgets.append(root)

    state.block_color_items = color_items
    state.block_domain_options = domain_items

    # ---------------------------------------------------------- 交互
    # 值驱动动作：@state.change 服务端监听器（v-model 状态同步触发）
    def _color_changed(**_):
        if scene and scene.available():
            scene.set_color(state.block_color_by)

    def _domain_changed(**_):
        if scene and scene.available():
            scene.set_domains(list(state.block_domain_filter))

    def _slice_changed(**_):
        if scene and scene.available():
            scene.set_slice(state.slice_axis, state.slice_position,
                            bool(state.slice_enabled))

    def _run_changed(**_):
        if scene and scene.available() and state.block_run_id != scene.run_id:
            # 模型版本切换：换 run 重建场景（历史模型只读复用）
            new_scene = __import__("web_app.visualization_service",
                                   fromlist=["BlockScene"]).BlockScene(
                service, state.block_run_id)
            app_state.scenes["block"] = new_scene
            state.message = f"已切换模型版本 {state.block_run_id}"

    state.change("block_color_by")(_color_changed)
    state.change("block_domain_filter")(_domain_changed)
    state.change("block_run_id")(_run_changed)
    for key in ("slice_enabled", "slice_axis", "slice_position"):
        state.change(key)(_slice_changed)

    def _query(**_):
        from web_app.tool_registry import _query_block
        res = _query_block(app_state, str(state.block_query_id).strip(),
                           state.block_run_id or None)
        if res["status"] == "ok":
            attrs = res["attributes"]
            rows = "".join(
                f"<tr><td style='color:#9aa0a6;padding:2px 8px;'>{html_mod.escape(str(k))}</td>"
                f"<td style='padding:2px 8px;word-break:break-all;'>{html_mod.escape(str(v))}</td></tr>"
                for k, v in attrs.items())
            state.block_query_html = (
                f"<table style='width:100%;border-collapse:collapse;'>"
                f"{rows}</table>")
            if scene and scene.available():
                scene.highlight_block(str(state.block_query_id).strip())
        else:
            state.block_query_html = (
                f"<span style='color:#e8b339;'>{html_mod.escape(res['error'])}</span>")
            if scene:
                scene.clear_highlight()
    ctrl.trigger("query_block_attrs")(_query)

    def _reset(**_):
        if scene and scene.available():
            scene.reset_camera()
    ctrl.trigger("reset_block_camera")(_reset)

    def _snapshot(**_):
        if scene is None or not scene.available():
            return
        from web_app.state import png_data_uri
        out = app_state.root / "outputs" / "web_app" / "block_snapshot.png"
        scene.screenshot(out)
        uri = png_data_uri(out)
        state.snapshot_image = uri
        state.snapshot_image_html = (
            f"<img src='{uri}' style='max-width:860px;width:100%' "
            f"alt='snapshot'/>")
        state.snapshot_open = True
    ctrl.trigger("snapshot_block")(_snapshot)

    return widgets
