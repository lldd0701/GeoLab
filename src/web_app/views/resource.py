"""views：Resource Evaluation —— 吨位/品位/金属量汇总、边界品位曲线、
分矿化域统计、历史模型版本对比。"""

from __future__ import annotations

import html as html_mod

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note


def _fmt(v, nd=3):
    if v is None:
        return "NULL"
    if isinstance(v, float):
        return f"{v:.{nd}g}"
    return str(v)


def build(server, app_state) -> list:
    state = server.state
    ctrl = server.controller
    service = app_state.service
    runs = service.resource_runs()
    has = bool(runs)
    widgets = []
    with Div(style="display:flex;min-height:calc(100vh - 150px);gap:8px;"
                   "overflow:auto;") as root:
        with Div(style="width:340px;display:flex;flex-direction:column;"
                       "gap:8px;overflow:auto;") as left:
            with v3.VCard(classes="pa-2", variant="outlined") as sel:
                v3.VCardTitle(children=["模型版本"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("resource_run_id",),
                           items=("resource_run_ids",),
                           label="资源评价 run_id", density="compact",
                           hide_details=True,
                           disabled=(not has))
                if not has:
                    with v3.VCardText():
                        not_generated_note(
                            "资源评价结果未生成（data/processed/"
                            "resource_evaluation 为空）。")
            with v3.VCard(classes="pa-2", variant="outlined") as cls_:
                v3.VCardTitle(children=["资源分类状态"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_classification_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as cmp:
                v3.VCardTitle(children=["历史模型版本对比"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_version_compare_html",),
                             classes="text-caption")
        with Div(style="flex:1;min-width:0;display:flex;flex-direction:"
                       "column;gap:8px;overflow:auto;") as right:
            with v3.VCard(classes="pa-2", variant="outlined") as tot:
                v3.VCardTitle(children=["全域汇总（吨位 / 品位 / 金属量）"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_totals_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as doms:
                v3.VCardTitle(children=["分矿化域统计"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_summary_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as cut:
                v3.VCardTitle(children=[
                    "Mo 边界品位分析（测试参数，不构成经济边界结论）"],
                    classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_cutoff_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as curves:
                v3.VCardTitle(children=["品位-吨位曲线（各元素）"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("resource_curves_html",))
    widgets.append(root)

    # ---------------------------------------------------------- 渲染
    def _render(run_id: str) -> None:
        summary = service.resource_frame("domain_resource_summary", run_id)
        cutoff = service.resource_frame("cutoff_results", run_id)
        evid = service.classification_evidence(run_id)
        curves_dir = service.resource_curves_dir(run_id)
        from web_app.state import png_data_uri

        if summary is not None and len(summary):
            rows = []
            for _, r in summary.iterrows():
                grade = r.get("grade") or {}
                metal = r.get("metal") or {}
                cells = "".join(
                    f"<td style='padding:3px 6px;'>{_fmt(grade.get(a))}</td>"
                    for a in ("Mo", "Cu", "Re", "Au", "Ag"))
                mcells = "".join(
                    f"<td style='padding:3px 6px;'>{_fmt(metal.get(a))}</td>"
                    for a in ("Mo", "Cu", "Re", "Au", "Ag"))
                rows.append(
                    f"<tr><td>{html_mod.escape(str(r['domain_id']))}</td>"
                    f"<td>{int(r['n_blocks'])}</td>"
                    f"<td>{_fmt(r['total_volume'])}</td>"
                    f"<td>{_fmt(r['total_tonnage'])}</td>{cells}{mcells}</tr>")
            state.resource_summary_html = (
                "<table style='border-collapse:collapse;width:100%;"
                "font-size:12px;'><tr><th>域</th><th>块数</th><th>体积 m³"
                "</th><th>吨位 t</th><th>Mo%</th><th>Cu%</th><th>Re g/t"
                "</th><th>Au g/t</th><th>Ag g/t</th><th>Mo t</th><th>Cu t"
                "</th><th>Re t</th><th>Au t</th><th>Ag t</th></tr>"
                + "".join(rows) + "</table>")
            tot_t = float(summary["total_tonnage"].sum())
            tot_v = float(summary["total_volume"].sum())
            tot_metal = {}
            tot_grade = {}
            for _, r in summary.iterrows():
                for a in ("Mo", "Cu", "Re", "Au", "Ag"):
                    m = (r.get("metal") or {}).get(a)
                    if m is not None:
                        tot_metal[a] = tot_metal.get(a, 0.0) + float(m)
                    g = (r.get("grade") or {}).get(a)
                    t = r["total_tonnage"]
                    if g is not None and t:
                        tot_grade[a] = tot_grade.get(a, 0.0) + float(g) * t
            state.resource_totals_html = (
                "<table style='font-size:12.5px;width:100%;'><tr>"
                f"<td>总吨位</td><td>{tot_t:.4g} t</td>"
                f"<td>总体积</td><td>{tot_v:.4g} m³</td></tr>"
                + "".join(
                    f"<tr><td>{a} 加权平均品位</td>"
                    f"<td>{_fmt(tot_grade.get(a, 0.0) / tot_t if tot_t else None)}</td>"
                    f"<td>{a} 金属量</td>"
                    f"<td>{_fmt(tot_metal.get(a))} t</td></tr>"
                    for a in ("Mo", "Cu", "Re", "Au", "Ag"))
                + "</table>")
        else:
            state.resource_summary_html = "未生成"
            state.resource_totals_html = "未生成"

        if cutoff is not None and len(cutoff):
            mo = cutoff[(cutoff["analyte"] == "Mo")
                        & (cutoff["scope"] == "BLOCK")].sort_values("cutoff")
            rows = "".join(
                f"<tr><td>{_fmt(r['cutoff'])}</td>"
                f"<td>{_fmt(r['ore_tonnage'])}</td>"
                f"<td>{_fmt(r['average_grade'], 5)}</td>"
                f"<td>{_fmt(r['metal_tonnes'])}</td>"
                f"<td>{int(r['n_blocks'])}</td></tr>"
                for _, r in mo.iterrows())
            state.resource_cutoff_html = (
                "<table style='border-collapse:collapse;width:100%;"
                "font-size:12px;'><tr><th>cutoff %</th><th>矿石吨位 t"
                "</th><th>平均品位 %</th><th>金属量 t</th><th>块数</th></tr>"
                + rows + "</table>")
        else:
            state.resource_cutoff_html = "未生成"

        if curves_dir is not None:
            imgs = "".join(
                f"<img src='{png_data_uri(curves_dir / f'cutoff_curves_{a}.png')}' "
                f"style='width:32%;min-width:220px;margin:2px;'/>"
                for a in ("Mo", "Cu", "Re", "Au", "Ag")
                if (curves_dir / f"cutoff_curves_{a}.png").exists())
            state.resource_curves_html = imgs or "曲线图未生成"
        else:
            state.resource_curves_html = "曲线图未生成"

        if evid:
            cv = evid.get("leave_hole_cv") or {}
            lines = [
                f"状态：{html_mod.escape(str(evid.get('status', '?')))}"
                "（本工作台不自动分类）",
                f"钻孔：{evid.get('drillhole_spacing', {}).get('n_holes', '?')} 孔，"
                f"最近间距均值 "
                f"{_fmt(evid.get('drillhole_spacing', {}).get('nearest_distance_mean'))} m",
            ]
            for dom, v in cv.items():
                lines.append(
                    f"域 {dom} 留孔 CV：RMSE {_fmt(v.get('rmse_mean'))} / "
                    f"ME {_fmt(v.get('me_mean'))}（{v.get('n_folds')} 折，"
                    f"失败预测 {v.get('n_failed_predictions', 0)}）")
            state.resource_classification_html = "<br/>".join(lines)
        else:
            state.resource_classification_html = "分类证据未生成"

    def _version_compare() -> None:
        rows = ["<tr><th>run_id</th><th>块数</th><th>体积 m³</th>"
                "<th>吨位 t</th><th>阶段</th></tr>"]
        for rid in service.block_runs():
            blocks = service.blocks_frame(rid)
            if blocks is None:
                continue
            phase = "3G-2" if service.block_vtu_path(rid) and \
                service.block_vtu_path(rid).name.startswith(
                    "block_model_kriging") else "3G-1"
            n = int(len(blocks))
            vol = (float(blocks["block_volume"].sum())
                   if "block_volume" in blocks.columns else None)
            rows.append(f"<tr><td>{rid}</td><td>{n}</td><td>{_fmt(vol)}"
                        f"</td><td>{_fmt(None)}</td><td>{phase}</td></tr>")
        for rid in service.resource_runs():
            summary = service.resource_frame("domain_resource_summary", rid)
            if summary is not None:
                rows.append(
                    f"<tr><td>{rid}</td><td>{int(summary['n_blocks'].sum())}"
                    f"</td><td>{_fmt(summary['total_volume'].sum())}</td>"
                    f"<td>{_fmt(summary['total_tonnage'].sum())}</td>"
                    f"<td>3H 汇总</td></tr>")
        state.resource_version_compare_html = (
            "<table style='border-collapse:collapse;width:100%;"
            "font-size:12px;'>" + "".join(rows) + "</table>")

    def _run_changed(**_):
        if state.resource_run_id:
            _render(str(state.resource_run_id))
    state.change("resource_run_id")(_run_changed)

    _version_compare()
    if runs:
        state.resource_run_id = runs[-1]  # watcher 触发 _render
    else:
        state.resource_summary_html = "未生成"
        state.resource_totals_html = "未生成"
        state.resource_cutoff_html = "未生成"
        state.resource_curves_html = "未生成"
        state.resource_classification_html = "未生成"
    return widgets
