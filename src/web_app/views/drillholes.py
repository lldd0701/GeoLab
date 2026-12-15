"""views：Drillhole Data —— 钻孔列表 / 轨迹 / 化验曲线 / QA/QC 状态。

Phase 4.2：
- 轨迹来自数据版本（新审核通过的钻孔自动出现在三维视图）；
- 数据版本切换与新旧钻孔空间位置对比；
- 化验曲线按空间样品表刷新（无组合样的新钻孔如实提示）。
"""

from __future__ import annotations

import html as html_mod

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note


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
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as pick:
                v3.VCardTitle(children=["钻孔选择"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("hole_id",), items=("hole_options",),
                           label="hole_id", density="compact",
                           hide_details=True,
                           disabled=(not info["available"]))
                if not info["available"]:
                    with v3.VCardText():
                        not_generated_note(
                            "钻孔轨迹与空间样品均未生成。")
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as version:
                v3.VCardTitle(children=["数据版本"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("drill_data_version",),
                           items=("drill_data_versions",),
                           label="版本 run_id", density="compact",
                           hide_details=True)
                v3.VCheckbox(v_model=("dh_compare_old",),
                             label="新旧钻孔空间位置对比（旧版灰色）",
                             density="compact", hide_details=True,
                             disabled=("!drill_has_old",))
                v3.VCardText(v_html=("dh_version_note",),
                             classes="text-caption", style="color:#9aa0a6;")
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as info_card:
                v3.VCardTitle(children=["钻孔信息"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("hole_info_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as qc:
                v3.VCardTitle(children=["QA/QC 状态"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("qaqc_html",), classes="text-caption")
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as actions:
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
            with v3.VCard(classes="pa-2", style="flex:0 0 auto;", variant="outlined") as curves:
                v3.VCardTitle(v_html=("hole_assay_label",),
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("hole_assay_html",),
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
            if res.get("source") == "version_assay_raw":
                analytes = sorted({r["analyte"]
                                   for r in res.get("raw_intervals", [])})
                rows = [f"<tr><td>区间数</td><td>{res['n_samples']}</td></tr>",
                        f"<tr><td>元素</td><td>"
                        f"{', '.join(html_mod.escape(str(a)) for a in analytes)}"
                        f"</td></tr>",
                        "<tr><td>数据来源</td><td>原始化验（该版本未生成组合样）"
                        "</td></tr>"]
            else:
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
        elif res["status"] == "not_generated":
            state.hole_info_html = (
                f"<span style='color:#e8b339;'>钻孔 {html_mod.escape(hole)} "
                "已有轨迹，但空间样品未生成（未做组合样），无化验曲线。</span>")
            state.hole_assay_image = ""
            state.hole_assay_html = "<span>选择钻孔后显示。</span>"
            if scene:
                scene.highlight_hole(hole)
        else:
            state.hole_info_html = (
                f"<span style='color:#e8b339;'>"
                f"{html_mod.escape(res['error'])}</span>")
            state.hole_assay_image = ""
            state.hole_assay_html = "<span>选择钻孔后显示。</span>"

    def _assay_curve(hole: str) -> None:
        from web_app.state import png_data_uri
        frame = app_state.service.spatial_samples_frame()
        sub = None
        source = "组合样"
        if frame is not None:
            cand = frame[frame["hole_id"] == hole]
            if not cand.empty:
                sub = cand
        if sub is None:
            raw = app_state.service.drill_version_assay_frame()
            if raw is not None:
                cand = raw[raw["hole_id"] == hole]
                if not cand.empty:
                    source = "原始化验"
                    sub = cand[["analyte", "from_depth", "to_depth",
                                "value", "unit"]].rename(
                        columns={"from_depth": "z_from", "to_depth": "z_to",
                                 "value": "grade"})
        if sub is None or sub.empty:
            state.hole_assay_image = ""
            state.hole_assay_html = "<span>选择钻孔后显示。</span>"
            return
        state.hole_assay_label = f"Assay 化验曲线（{source}，合成数据）"
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        analytes = sorted(sub["analyte"].unique())
        if not analytes:
            state.hole_assay_image = ""
            state.hole_assay_html = "<span>选择钻孔后显示。</span>"
            return
        n = len(analytes)
        fig, axes = plt.subplots(1, n, figsize=(3.4 * n, 3.2), squeeze=False)
        for ax, a in zip(axes[0], analytes):
            d = sub[sub["analyte"] == a]
            if "z" in d.columns:
                z = d["z"]
            else:
                z = (d["z_from"] + d["z_to"]) / 2.0
            ax.plot(d["grade"], z, marker="o", ms=3, lw=1)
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
        uri = png_data_uri(out)
        state.hole_assay_image = uri
        state.hole_assay_html = (
            f"<img src='{uri}' style='max-width:100%;width:640px;' "
            f"alt='assay curves'/>")

    def _version_changed(**_):
        """数据版本切换 → 轨迹按所选版本重建显示。"""
        version = str(state.drill_data_version or "")
        if scene:
            scene.reload(version if version else "")
            info2 = scene.info()
            state.hole_options = info2["holes"]
            state.drill_has_old = bool(info2.get("has_old_version"))
            state.dh_version_note = (
                f"显示版本：{version or '最新'}"
                f"（{len(info2.get('data_versions', []))} 个数据版本）")
            if state.hole_id not in info2["holes"]:
                state.hole_id = info2["holes"][0] if info2["holes"] else ""

    def _compare_changed(**_):
        if scene:
            scene.set_compare(bool(state.dh_compare_old))

    def _reset(**_):
        if scene and scene.available():
            scene.reset_camera()
    ctrl.trigger("reset_drill_camera")(_reset)

    state.change("hole_id")(_hole_changed)
    state.change("drill_data_version")(_version_changed)
    state.change("dh_compare_old")(_compare_changed)

    # QA/QC 摘要（静态，来自 3D 阶段成果）
    qc = service.qaqc_summary() or {}
    summary = qc.get("summary", "未生成 QA/QC 汇总")
    state.qaqc_html = html_mod.escape(str(summary)[:2000])
    if info["available"]:
        state.hole_options = info["holes"]
        state.drill_data_versions = info["data_versions"]
        state.drill_data_version = info["current_version"]
        state.drill_has_old = info.get("has_old_version", False)
        state.dh_version_note = (
            f"当前版本：{info['current_version'] or 'BASELINE-FIXTURES'}；"
            f"共 {len(info['data_versions'])} 个数据版本")
        if not state.hole_id and info["holes"]:
            state.hole_id = info["holes"][0]  # watcher 触发 _hole_changed
    return widgets
