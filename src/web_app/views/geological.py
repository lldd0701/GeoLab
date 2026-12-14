"""views：3D Geological Model —— 地层模型 / 钻孔轨迹 / 图层开关 / 剖切。

交互约定（trame 3.13）：
- 值驱动动作（开关/选择/滑杆）用 @state.change 服务端监听器，
  由 v-model 状态同步触发（Vuetify 3 无 change 事件）；
- 按钮动作用 click=("fn",) 元组 → trigger('fn') 调用服务端控制器；
- 纯客户端表达式用普通字符串。
"""

from __future__ import annotations

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note, records_table


def build(server, app_state, vtk_factory=None) -> list:
    state = server.state
    ctrl = server.controller
    scene = app_state.scenes.get("geo")

    info = scene.info() if scene else {"available": False}
    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        with Div(style="width:330px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as layers:
                v3.VCardTitle(children=["图层显隐"],
                              classes="text-subtitle-1")
                if info["available"]:
                    v3.VCheckbox(
                        v_model=("geo_show_lithology",), label="地层模型 (VTI)",
                        density="compact", hide_details=True)
                    v3.VCheckbox(
                        v_model=("geo_show_drillholes",),
                        label="钻孔轨迹" if info["n_holes"]
                        else "钻孔轨迹（未生成）",
                        density="compact", hide_details=True,
                        disabled=(not info["n_holes"]))
                    v3.VCheckbox(
                        v_model=("geo_show_domains",),
                        label="矿化域（未生成，无独立域网格成果）",
                        density="compact", hide_details=True, disabled=True)
                else:
                    with v3.VCardText():
                        not_generated_note(
                            "Phase 3C 地质模型未生成。")
            with v3.VCard(classes="pa-2", variant="outlined") as slices:
                v3.VCardTitle(children=["剖切"], classes="text-subtitle-1")
                v3.VSwitch(v_model=("geo_slice_enabled",),
                           label="启用剖切", density="compact",
                           hide_details=True)
                v3.VSelect(v_model=("geo_slice_axis",),
                           items=("['X','Y','Z']",), label="剖切轴",
                           density="compact", hide_details=True)
                v3.VSlider(v_model=("geo_slice_position",),
                           min=("geo_slice_min",), max=("geo_slice_max",),
                           step=10, label="剖切位置", density="compact",
                           hide_details=True)
            with v3.VCard(classes="pa-2", variant="outlined") as actions:
                v3.VCardTitle(children=["操作"], classes="text-subtitle-1")
                v3.VBtn(children=["重置视角"],
                        prepend_icon="mdi-crop-free",
                        block=True, click=("reset_geo_camera",),
                        disabled=(not info["available"]))
                v3.VBtn(children=["服务端渲染快照"],
                        prepend_icon="mdi-camera",
                        block=True, classes="mt-2",
                        click=("snapshot_geo",),
                        disabled=(not info["available"]))
                v3.VCardText(children=[
                    "快照为兼容选项：服务端离屏渲染当前场景并返回 PNG；"
                    "默认三维视图为浏览器客户端渲染。"],
                    classes="text-caption", style="color:#9aa0a6;")
            if info["available"]:
                with v3.VCard(classes="pa-2", variant="outlined") as meta:
                    v3.VCardTitle(children=["模型信息"],
                                  classes="text-subtitle-1")
                    with v3.VCardText(classes="pa-0"):
                        records_table([
                            {"项": "序列化模型", "值": info["model_path"]},
                            {"项": "岩性网格", "值": info["grid_path"]},
                            {"项": "钻孔数", "值": info["n_holes"]},
                            {"项": "范围", "值": str(info["bounds"])},
                        ], columns=["项", "值"])
        with Div(style="flex:1;min-width:0;display:flex;"
                       "flex-direction:column;gap:8px;") as right:
            with v3.VCard(classes="pa-1", style="flex:1;min-height:0;",
                          variant="outlined") as view3d:
                with v3.VDialog(v_model=("snapshot_open",),
                                max_width="900"):
                    with v3.VCard() as snap_card:
                        v3.VCardTitle(children=["服务端渲染快照"])
                        v3.VImg(src=("snapshot_image",), max_width="860")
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

    # ---------------------------------------------------------- 交互
    def _slice_changed(**_):
        if scene:
            scene.set_slice(state.geo_slice_axis, state.geo_slice_position,
                            bool(state.geo_slice_enabled))

    def _reset(**_):
        if scene:
            scene.reset_camera()

    def _snapshot(**_):
        if scene is None:
            return
        from web_app.state import png_data_uri
        out = app_state.root / "outputs" / "web_app" / "geo_snapshot.png"
        scene.screenshot(out)
        state.snapshot_image = png_data_uri(out)
        state.snapshot_open = True

    @state.change("geo_show_lithology")
    def on_lithology(geo_show_lithology, **_):
        if scene:
            scene.set_layer("lithology", bool(geo_show_lithology))

    @state.change("geo_show_drillholes")
    def on_drillholes(geo_show_drillholes, **_):
        if scene:
            scene.set_layer("drillholes", bool(geo_show_drillholes))

    for key in ("geo_slice_enabled", "geo_slice_axis", "geo_slice_position"):
        state.change(key)(_slice_changed)

    ctrl.trigger("reset_geo_camera")(_reset)
    ctrl.trigger("snapshot_geo")(_snapshot)

    return widgets


