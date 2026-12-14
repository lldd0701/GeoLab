"""views：Data Ingestion —— 浏览器 CSV 上传 / 文件夹监控 / 批次状态 / 审核。

状态机：DETECTED → VALIDATING → REVIEW_REQUIRED → (APPROVED) → COMPLETED，
以及 REJECTED / FAILED。审核通过后新数据进入项目数据版本并自动重建
钻孔轨迹（三维视图随之刷新）。
"""

from __future__ import annotations

import html as html_mod
import json

from trame.widgets.html import Div, Input, Pre
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note, records_table
from web_app.ingestion_service import STATUS_COLORS

STATUS_BADGE = {
    s: f"<span style='display:inline-block;background:{c};color:#0b0d10;"
       f"border-radius:3px;padding:0 8px;font-size:11px;font-weight:600;'>"
       f"{s}</span>"
    for s, c in STATUS_COLORS.items()
}


def _batches_html(rows: list[dict]) -> str:
    if not rows:
        return ("<div style='color:#9aa0a6;padding:8px;'>"
                "暂无导入批次。上传 CSV 或把文件放入 data/incoming 后刷新。</div>")
    out = ["<table style='width:100%;border-collapse:collapse;"
           "font-size:12.5px;'>",
           "<tr><th style='text-align:left;padding:4px 8px;'>批次</th>"
           "<th style='text-align:left;padding:4px 8px;'>状态</th>"
           "<th style='text-align:left;padding:4px 8px;'>文件</th>"
           "<th style='text-align:left;padding:4px 8px;'>钻孔</th>"
           "<th style='text-align:left;padding:4px 8px;'>时间</th></tr>"]
    for r in rows[:20]:
        badge = STATUS_BADGE.get(r["status"], r["status"])
        out.append(
            f"<tr><td style='padding:4px 8px;'>{r['batch_id']}</td>"
            f"<td style='padding:4px 8px;'>{badge}</td>"
            f"<td style='padding:4px 8px;'>{r['n_files']}</td>"
            f"<td style='padding:4px 8px;'>{html_mod.escape(r['holes'] or '—')}"
            f"</td><td style='padding:4px 8px;color:#9aa0a6;'>"
            f"{r['created_at'][5:19]}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _files_html(detail: dict) -> str:
    files = detail.get("files") or []
    if not files:
        return "（无）"
    out = ["<table style='width:100%;border-collapse:collapse;"
           "font-size:12px;'>",
           "<tr><th>文件</th><th>类型</th><th>状态</th><th>钻孔</th>"
           "<th>行数</th><th>说明</th></tr>"]
    for f in files:
        badge = STATUS_BADGE.get(f["status"], f["status"])
        note = f.get("note") or ""
        if f.get("duplicate_of"):
            note = f"重复：{f['duplicate_of']}"
        out.append(
            f"<tr><td>{html_mod.escape(f['file_name'])}</td>"
            f"<td>{f['file_type'] or '—'}</td><td>{badge}</td>"
            f"<td>{html_mod.escape(','.join(f['holes']) or '—')}</td>"
            f"<td>{sum(f['row_counts'].values())}</td>"
            f"<td>{html_mod.escape(note)}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _qaqc_html(detail: dict) -> str:
    q = detail.get("qaqc") or {}
    if not q and not detail.get("blocked"):
        return "（无）"
    lines = [f"<b>ERROR {q.get('ERROR', 0)} / WARNING {q.get('WARNING', 0)} "
             f"/ INFO {q.get('INFO', 0)}</b>"
             + ("（阻断）" if detail.get("blocked") else "")]
    for f in (detail.get("findings") or [])[:20]:
        sev = f.get("severity", "")
        color = {"ERROR": "#e07474", "WARNING": "#e8b339",
                 "INFO": "#9aa0a6"}.get(sev, "#9aa0a6")
        lines.append(
            f"<div style='color:{color};'>[{sev}] {f.get('rule_id', '')} "
            f"{html_mod.escape(str(f.get('hole_id', '')))}: "
            f"{html_mod.escape(str(f.get('message', ''))[:140])}</div>")
    return "".join(lines)


def _diff_html(detail: dict) -> str:
    d = detail.get("diff") or {}
    if not d:
        return "（无）"
    new = "、".join(d.get("new_holes", [])) or "无"
    upd = "、".join(d.get("updated_holes", [])) or "无"
    rows = [
        f"<div>对比基准：{html_mod.escape(str(d.get('compared_against', '')))}"
        f"（{d.get('n_prev_holes', '?')} 孔）</div>",
        f"<div><b>新增钻孔：</b>{html_mod.escape(new)}</div>",
        f"<div><b>数据变更钻孔：</b>{html_mod.escape(upd)}</div>",
        f"<div><b>对比后项目钻孔总数：</b>{d.get('n_new_total_holes', '?')}</div>",
        "<div style='color:#9aa0a6;margin-top:4px;'>各表行数：" +
        "；".join(f"{k} {v['n_rows']} 行/{v['n_holes']} 孔"
                  for k, v in (d.get("per_table") or {}).items()) + "</div>",
    ]
    return "".join(rows)


def _detail_html(detail: dict) -> str:
    if not detail.get("found"):
        return "选择左侧批次查看详情。"
    parts = [
        f"<h4 style='margin:6px 0;'>{detail['batch_id']}　"
        f"{STATUS_BADGE.get(detail['status'], detail['status'])}</h4>",
        f"<div style='color:#9aa0a6;'>创建 {detail['created_at']}"
        f"　审核人 {detail.get('reviewer') or '—'}"
        f"　数据版本 {detail.get('data_version') or '—'}</div>",
        "<h5 style='margin:10px 0 4px;'>文件</h5>",
        _files_html(detail),
        "<h5 style='margin:10px 0 4px;'>QA/QC</h5>",
        _qaqc_html(detail),
        "<h5 style='margin:10px 0 4px;'>新旧数据差异</h5>",
        _diff_html(detail),
    ]
    return "".join(parts)


def build(server, app_state) -> list:
    state = server.state
    ctrl = server.controller
    service = app_state.ingestion

    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        # ---------------- 左栏：上传 + 批次列表 ----------------
        with Div(style="width:380px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as upload_card:
                v3.VCardTitle(children=["浏览器 CSV 上传"],
                              classes="text-subtitle-1")
                Div(children=[
                    Input(type="file", multiple=True,
                          __events=["change"],
                          change="ing_upload_files = $event.target.files",
                          style="width:100%;font-size:13px;"),
                ], classes="mb-2")
                v3.VBtn(children=["重新扫描 data/incoming"],
                        prepend_icon="mdi-folder-refresh",
                        block=True, classes="mt-2",
                        click=("ing_rescan",))
                with v3.VCardText(classes="pa-0 mt-2"):
                    Div(children=[
                        "监控目录：{{ ing_incoming_dir }}",
                    ], style="font-size:12px;color:#9aa0a6;word-break:"
                             "break-all;")
                    Div(children=[
                        "待处理文件 {{ ing_incoming_count }} 个 · "
                        "Watchdog 监控 {{ ing_monitor_available ? "
                        "'已启用' : '未安装（仅手动扫描）' }} · "
                        "当前数据版本 {{ ing_current_version || 'BASELINE' }}",
                    ], style="font-size:12px;color:#9aa0a6;margin-top:4px;")
                v3.VAlert(text=("ing_message",), dense=True,
                          v_show="ing_message !== ''", classes="mt-1")
            with v3.VCard(classes="pa-2", variant="outlined") as batches:
                v3.VCardTitle(children=[
                    "导入批次（{{ ing_pending_count }} 个待审核）"],
                    classes="text-subtitle-1")
                v3.VBtn(children=["刷新状态"], prepend_icon="mdi-refresh",
                        size="small", block=True,
                        click=("ing_refresh",))
                with v3.VCardText(classes="pa-0 mt-1"):
                    Div(v_html=("ing_batches_html",))
            with v3.VCard(classes="pa-2", variant="outlined") as versions:
                v3.VCardTitle(children=["数据版本与轨迹"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Div(children=[
                        "数据版本：{{ ing_current_version || 'BASELINE-FIXTURES' }}",
                        "　轨迹重建 run：{{ ing_traj_runs_json }}"],
                        style="font-size:12px;")
                    Div(children=[
                        "轨迹覆盖钻孔 {{ ing_n_traj_holes }} 个（轨迹重建任务"
                        "随审核通过自动执行）"],
                        style="font-size:12px;color:#9aa0a6;margin-top:4px;")
        # ---------------- 右栏：详情 / 审核 / 报告 ----------------
        with Div(style="flex:1;min-width:0;display:flex;"
                       "flex-direction:column;gap:8px;overflow:auto;") as right:
            with v3.VCard(classes="pa-2", variant="outlined") as detail:
                v3.VCardTitle(children=["批次详情"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Div(v_html=("ing_detail_html",))
            with v3.VCard(classes="pa-2", variant="outlined") as review:
                v3.VCardTitle(children=["审核"], classes="text-subtitle-1")
                v3.VSelect(v_model=("ing_selected_batch",),
                           items=("ing_batch_options",),
                           label="选择批次", density="compact",
                           hide_details=True)
                with Div(style="display:flex;gap:8px;margin-top:8px;"):
                    v3.VBtn(children=["审核通过并入库"],
                            prepend_icon="mdi-check-circle",
                            color="success",
                            click=("ing_approve",),
                            disabled=("ing_can_review",))
                    v3.VBtn(children=["驳回"],
                            prepend_icon="mdi-close-circle",
                            color="error",
                            click=("ing_reject",),
                            disabled=("ing_can_review",))
                v3.VTextField(v_model=("ing_review_note",),
                              label="审核备注", density="compact",
                              hide_details=True, classes="mt-2")
                v3.VAlert(text=("ing_message",), dense=True,
                          v_show="ing_message !== ''", classes="mt-1")
            with v3.VCard(classes="pa-2", variant="outlined") as report:
                v3.VCardTitle(children=["导入报告"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Pre(("ing_report_md",), style=(
                        "margin:0;max-height:340px;overflow:auto;"
                        "white-space:pre-wrap;font-size:12px;"))
    widgets.append(root)

    # ---------------------------------------------------------- 交互
    def _apply(snap: dict) -> None:
        state.ing_batches_json = json.dumps(snap["batches"],
                                            ensure_ascii=False)
        state.ing_batches_html = _batches_html(snap["batches"])
        state.ing_pending_count = snap["pending"]
        state.ing_incoming_dir = snap["incoming_dir"]
        state.ing_incoming_count = snap["incoming_count"]
        state.ing_monitor_available = snap["monitor_available"]
        state.ing_versions_json = json.dumps(snap["versions"],
                                             ensure_ascii=False)
        state.ing_current_version = snap["current_version"]
        state.ing_traj_runs_json = json.dumps(
            snap["trajectories"]["runs"], ensure_ascii=False)
        state.ing_n_traj_holes = snap["trajectories"]["n_holes"]
        batch_ids = [b["batch_id"] for b in snap["batches"]]
        state.ing_batch_options = batch_ids
        state.ing_can_review = (
            snap["latest"]["found"]
            and snap["latest"]["status"] == "REVIEW_REQUIRED")
        # 保持当前选中的批次（默认最新）
        if state.ing_selected_batch not in batch_ids:
            state.ing_selected_batch = batch_ids[0] if batch_ids else ""
        _detail()

    def _refresh(**_):
        _apply(service.snapshot())

    def _detail(**_):
        bid = str(state.ing_selected_batch or "")
        detail = service.batch_detail(bid) if bid else {"found": False}
        state.ing_detail_json = json.dumps(detail, ensure_ascii=False)
        state.ing_detail_html = _detail_html(detail)
        state.ing_report_md = (service.report_markdown(bid)
                               if detail.get("found") else "")

    def _rescan(**_):
        service.process_incoming()
        _refresh()
        _after_ingestion()

    def _after_ingestion() -> None:
        """新数据入库后刷新三维钻孔场景。"""
        scene = app_state.scenes.get("drillholes")
        if scene is not None:
            scene.reload()
            info = scene.info()
            if info["available"]:
                state.hole_options = info["holes"]
                state.drill_data_versions = info["data_versions"]
                state.drill_data_version = info["current_version"]
                if not state.hole_id:
                    state.hole_id = info["holes"][0]
        geo = app_state.scenes.get("geo")
        if geo is not None:
            geo.reload()

    def _on_upload(ing_upload_files, **_):
        if not ing_upload_files:
            return
        files = (ing_upload_files if isinstance(ing_upload_files, list)
                 else [ing_upload_files])
        from trame.app.file_upload import ClientFile
        ok = 0
        for f in files:
            cf = ClientFile(f)
            if cf.is_empty or not cf.name:
                continue
            try:
                service.upload(cf.name, cf.content or b"")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                state.ing_message = f"上传失败 {cf.name}: {exc}"
        state.ing_upload_files = None
        state.ing_message = f"已上传 {ok} 个文件并进入处理管线"
        _refresh()
        _after_ingestion()

    def _approve(**_):
        bid = str(state.ing_selected_batch or "")
        if not bid:
            state.ing_message = "请先选择批次"
            return
        res = service.approve(bid, reviewer="web-user",
                              note=str(state.ing_review_note or ""))
        if res.get("status") == "ok":
            state.ing_message = (f"批次 {bid} 审核通过，已入库为新数据版本 "
                                 f"{res['data_version']}，轨迹已重建")
        else:
            state.ing_message = res.get("error", "审核失败")
        _refresh()
        _after_ingestion()

    def _reject(**_):
        bid = str(state.ing_selected_batch or "")
        if not bid:
            state.ing_message = "请先选择批次"
            return
        res = service.reject(bid, reason=str(state.ing_review_note or ""))
        state.ing_message = (f"批次 {bid} 已驳回"
                             if res.get("status") == "ok"
                             else res.get("error", "驳回失败"))
        _refresh()

    ctrl.trigger("ing_refresh")(_refresh)
    ctrl.trigger("ing_rescan")(_rescan)
    ctrl.trigger("ing_approve")(_approve)
    ctrl.trigger("ing_reject")(_reject)
    state.change("ing_selected_batch")(_detail)
    state.change("ing_upload_files")(_on_upload)

    # 后台实时推送（Phase 4.2 live 机制，服务器事件循环线程上执行）
    def _apply_live(live_ing, **_):
        if isinstance(live_ing, dict) and live_ing.get("batches") is not None:
            _apply(live_ing)
    state.change("live_ing")(_apply_live)

    _refresh()
    return widgets
