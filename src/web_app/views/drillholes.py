"""views：Drillhole Data —— 钻孔列表 / 轨迹 / 化验曲线 / QA/QC 状态。"""

from __future__ import annotations

import html as html_mod

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note, records_table


def build(server, app_state, vtk_factory=None) -> list:
    state = server.state
    ctrl = server.controller
    scene = app_state.scenes.get("drillholes")
    service = app_state.service

    info = scene.info() if scene else {"available": False}
    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        with Div(style="width:330px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as pick:
                v3.VCardTitle(children=["钻孔选择"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("hole_id",), items=("hole_options",),
                           label="hole_id", density="compact",
                           hide_details=True,
                           disabled=(not info["available"]))
                if not info["available"]:
                    with v3.VCardText():
                        not_generated_note(
                            "空间样品未生成（data/processed/spatial_samples "
                            "为空）。")
            with v3.VCard(classes="pa-2", variant="outlined") as info_card:
                v3.VCardTitle(children=["钻孔信息"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("hole_info_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as qc:
                v3.VCardTitle(children=["QA/QC 状态"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("qaqc_html",), classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as actions:
                v3.VCardTitle(children=["操作"], classes="text-subtitle-1")
                v3.VBtn(children=["重置视角"],
                        prepend_icon="mdi-crop-free", block=True,
                        click=("reset_drill_camera",),
                        disabled=(not info["available"]))
        with Div(style="flex:1;min-width:0;display:flex;flex-direction:"
                       "column;gap:8px;") as right:
            with v3.VCard(classes="pa-1", style="flex:1;min-height:0;",
                          variant="outlined") as view3d:
                if vtk_factory is not None:
                    view = vtk_factory()
                    if view is not None:
                        if scene is not None:
                            scene.on_change = view.update
                    else:
                        v3.VCardText(children=["三维视图不可用"])
                else:
                    v3.VCardText(children=["三维视图不可用"])
            with v3.VCard(classes="pa-2", variant="outlined") as curves:
                v3.VCardTitle(children=["Assay 化验曲线（组合样，合成数据）"],
                              classes="text-subtitle-1")
                v3.VImg(src=("hole_assay_image",), max_width="640",
                        v_show="hole_assay_image !== ''")
                v3.VCardText(children=["选择钻孔后显示。"],
                             v_show="hole_assay_image === ''",
                             classes="text-caption")
    widgets.append(root)

    # ---------------------------------------------------------- 交互
    def _hole_changed(**_):
        hole = str(state.hole_id)
        if not hole or not info["available"]:
            return
        from web_app.tool_registry import _query_drillhole
        res = _query_drillhole(app_state, hole)
        if res["status"] == "ok":
            rows = [f"<tr><td>样品数</td><td>{res['n_samples']}</td></tr>"]
            for a, recs in res["analytes"].items():
                rows.append(f"<tr><td>{html_mod.escape(str(a))} 样品数</td>"
                            f"<td>{len(recs)}</td></tr>")
            state.hole_info_html = (
                "<table style='width:100%;border-collapse:collapse;'>"
                + "".join(rows) + "</table>")
            if scene:
                scene.highlight_hole(hole)
            _assay_curve(hole)
        else:
            state.hole_info_html = (
                f"<span style='color:#e8b339;'>"
                f"{html_mod.escape(res['error'])}</span>")
            state.hole_assay_image = ""

    def _assay_curve(hole: str) -> None:
        from web_app.state import png_data_uri
        frame = app_state.service.spatial_samples_frame()
        if frame is None:
            state.hole_assay_image = ""
            return
        sub = frame[frame["hole_id"] == hole].sort_values("z")
        analytes = sorted(sub["analyte"].unique())
        if not analytes:
            state.hole_assay_image = ""
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        n = len(analytes)
        fig, axes = plt.subplots(1, n, figsize=(3.4 * n, 3.2), squeeze=False)
        for ax, a in zip(axes[0], analytes):
            d = sub[sub["analyte"] == a]
            ax.plot(d["grade"], d["z"], marker="o", ms=3, lw=1)
            ax.set_title(str(a), fontsize=10)
            ax.set_xlabel("grade")
            ax.set_ylabel("z")
            ax.grid(alpha=0.3)
            ax.invert_yaxis()
        fig.suptitle(f"hole {hole} — assay curves (synthetic)", fontsize=10)
        fig.tight_layout()
        out = app_state.root / "outputs" / "web_app" / f"assay_{hole}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, dpi=110)
        plt.close(fig)
        state.hole_assay_image = png_data_uri(out)

    def _reset(**_):
        if scene and scene.available():
            scene.reset_camera()
    ctrl.trigger("reset_drill_camera")(_reset)

    state.change("hole_id")(_hole_changed)

    # QA/QC 摘要（静态，来自 3D 阶段成果）
    qc = service.qaqc_summary() or {}
    summary = qc.get("summary", "未生成 QA/QC 汇总")
    state.qaqc_html = html_mod.escape(str(summary)[:2000])
    if info["available"]:
        state.hole_options = info["holes"]
        if not state.hole_id and info["holes"]:
            state.hole_id = info["holes"][0]  # watcher 触发 _hole_changed
    return widgets


