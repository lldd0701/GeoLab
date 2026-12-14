"""views：Model Updates —— 模型更新面板（Phase 4.2）。

五个计算任务（更新钻孔轨迹 / 地质结构模型 / 矿化域 / 品位估值 / 块体模型）
可单独触发，也支持按依赖关系一键顺序更新；保留历史模型版本；
任务完成后自动生成与上一次成功运行的差异报告。
"""

from __future__ import annotations

import json

from trame.widgets.html import Div, Pre
from trame.widgets import vuetify3 as v3

from web_app.model_update_service import STATUS_COLORS, TASK_MAP

STATUS_BADGE = {
    s: f"<span style='display:inline-block;background:{c};color:#0b0d10;"
       f"border-radius:3px;padding:0 8px;font-size:11px;font-weight:600;'>"
       f"{s}</span>"
    for s, c in STATUS_COLORS.items()
}


def _tasks_html(tasks: list[dict], running: int) -> str:
    if not tasks:
        return "<div style='color:#9aa0a6;padding:8px;'>任务未初始化。</div>"
    out = ["<table style='width:100%;border-collapse:collapse;"
           "font-size:12.5px;'>",
           "<tr><th>任务</th><th>依赖</th><th>上次状态</th>"
           "<th>上次运行</th></tr>"]
    for t in tasks:
        badge = STATUS_BADGE.get(t["last_status"], t["last_status"])
        out.append(
            f"<tr><td style='padding:4px 8px;'>{t['label']}</td>"
            f"<td style='padding:4px 8px;color:#9aa0a6;'>"
            f"{' → '.join(TASK_MAP[d].label for d in t['deps']) or '—'}</td>"
            f"<td style='padding:4px 8px;'>{badge}</td>"
            f"<td style='padding:4px 8px;color:#9aa0a6;font-size:11px;'>"
            f"{t.get('description', '')}</td></tr>")
    out.append("</table>")
    out.append(f"<div style='color:#9aa0a6;font-size:12px;margin-top:6px;'>"
               f"进行中任务 {running} 个（单工作线程按依赖顺序执行）</div>")
    return "".join(out)


def _runs_html(runs: list[dict]) -> str:
    if not runs:
        return ("<div style='color:#9aa0a6;padding:8px;'>"
                "暂无运行记录。</div>")
    out = ["<table style='width:100%;border-collapse:collapse;"
           "font-size:12.5px;'>",
           "<tr><th>运行</th><th>任务</th><th>状态</th><th>概要</th>"
           "<th>结束时间</th></tr>"]
    for r in runs[:25]:
        badge = STATUS_BADGE.get(r["status"], r["status"])
        out.append(
            f"<tr><td style='padding:4px 8px;'>{r['task_run_id']}</td>"
            f"<td style='padding:4px 8px;'>{r['label']}</td>"
            f"<td style='padding:4px 8px;'>{badge}</td>"
            f"<td style='padding:4px 8px;color:#9aa0a6;font-size:11px;'>"
            f"{r['summary'] or (r['error'][:120] if r.get('error') else '')}"
            f"</td><td style='padding:4px 8px;color:#9aa0a6;'>"
            f"{(r['finished_at'] or '')[:19]}</td></tr>")
    out.append("</table>")
    return "".join(out)


def build(server, app_state) -> list:
    state = server.state
    ctrl = server.controller
    service = app_state.model_updates

    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        with Div(style="width:430px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as panel:
                v3.VCardTitle(children=["模型更新面板"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Div(v_html=("mu_tasks_html",))
                v3.VBtn(children=["一键更新（按依赖顺序）"],
                        prepend_icon="mdi-play-circle",
                        color="primary", block=True, classes="mt-2",
                        click=("mu_run_chain",))
                v3.VSelect(v_model=("mu_task_select",),
                           items=("mu_task_options",),
                           label="单独触发任务", density="compact",
                           hide_details=True)
                v3.VBtn(children=["触发所选任务"],
                        prepend_icon="mdi-play",
                        block=True, classes="mt-2",
                        click=("mu_run_one",))
                v3.VBtn(children=["刷新状态"], prepend_icon="mdi-refresh",
                        size="small", block=True, classes="mt-2",
                        click=("mu_refresh",))
                v3.VAlert(text=("mu_message",), dense=True,
                          v_show="mu_message !== ''", classes="mt-1")
            with v3.VCard(classes="pa-2", variant="outlined") as runs:
                v3.VCardTitle(children=["运行记录（历史版本不覆盖）"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Div(v_html=("mu_runs_html",))
        with Div(style="flex:1;min-width:0;display:flex;"
                       "flex-direction:column;gap:8px;overflow:auto;") as right:
            with v3.VCard(classes="pa-2", variant="outlined") as detail:
                v3.VCardTitle(children=["运行详情与差异报告"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("mu_selected_run",),
                           items=("mu_run_options",),
                           label="选择运行", density="compact",
                           hide_details=True)
                with v3.VCardText(classes="pa-0"):
                    Div(v_html=("mu_detail_html",))
            with v3.VCard(classes="pa-2", variant="outlined") as diff:
                v3.VCardTitle(children=["差异报告（vs 上一次成功运行）"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Pre(("mu_diff_md",), style=(
                        "margin:0;max-height:300px;overflow:auto;"
                        "white-space:pre-wrap;font-size:12px;"))
            with v3.VCard(classes="pa-2", variant="outlined") as log:
                v3.VCardTitle(children=["任务日志（末尾）"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    Pre(("mu_log_tail",), style=(
                        "margin:0;max-height:260px;overflow:auto;"
                        "white-space:pre-wrap;font-size:11px;"))
    widgets.append(root)

    # ---------------------------------------------------------- 交互
    def _apply(snap: dict) -> None:
        state.mu_tasks_json = json.dumps(snap["tasks"], ensure_ascii=False)
        state.mu_tasks_html = _tasks_html(snap["tasks"], snap["running"])
        state.mu_runs_json = json.dumps(snap["runs"], ensure_ascii=False)
        state.mu_runs_html = _runs_html(snap["runs"])
        state.mu_running = snap["running"]
        state.mu_task_options = [t["name"] for t in snap["tasks"]]
        if not state.mu_task_select:
            state.mu_task_select = state.mu_task_options[0] \
                if state.mu_task_options else ""
        run_ids = [r["task_run_id"] for r in snap["runs"]]
        state.mu_run_options = run_ids
        if state.mu_selected_run not in run_ids:
            state.mu_selected_run = run_ids[0] if run_ids else ""
        _detail()

    def _refresh(**_):
        _apply(service.snapshot())

    def _detail(**_):
        rid = str(state.mu_selected_run or "")
        tr = service.get(rid) if rid else None
        if tr is None:
            state.mu_detail_json = "{}"
            state.mu_detail_html = "选择运行查看详情。"
            state.mu_log_tail = ""
            state.mu_diff_md = ""
            return
        d = tr.to_dict()
        state.mu_detail_json = json.dumps(d, ensure_ascii=False)
        state.mu_detail_html = (
            f"<h4 style='margin:6px 0;'>{rid}</h4>"
            f"<div>任务：{TASK_MAP[tr.task].label}　状态："
            f"{STATUS_BADGE.get(tr.status, tr.status)}　"
            f"run_id：{tr.run_id or '—'}</div>"
            f"<div style='color:#9aa0a6;'>创建 {tr.created_at}　"
            f"开始 {tr.started_at}　结束 {tr.finished_at}</div>"
            f"<div style='margin-top:4px;'>{tr.note}</div>"
            + (f"<div style='color:#e07474;margin-top:4px;'>{tr.error}</div>"
               if tr.error else ""))
        state.mu_log_tail = service.log_tail(rid)
        state.mu_diff_md = service.diff_markdown(rid)

    def _run_one(**_):
        name = str(state.mu_task_select or "")
        if not name:
            state.mu_message = "请选择任务"
            return
        res = service.run_task(name)
        state.mu_message = (f"任务 {name} 已入队（{res['task_run_id']}）"
                            if res.get("status") == "ok"
                            else res.get("error", "触发失败"))
        _refresh()

    def _run_chain(**_):
        res = service.run_chain()
        if res.get("status") == "ok":
            state.mu_message = ("一键更新链已入队："
                                + ", ".join(res["task_run_ids"]))
        else:
            state.mu_message = res.get("error", "触发失败")
        _refresh()

    ctrl.trigger("mu_refresh")(_refresh)
    ctrl.trigger("mu_run_one")(_run_one)
    ctrl.trigger("mu_run_chain")(_run_chain)
    state.change("mu_selected_run")(_detail)

    # 后台实时推送（Phase 4.2 live 机制）
    def _apply_live(live_mu, **_):
        if isinstance(live_mu, dict) and live_mu.get("tasks") is not None:
            _apply(live_mu)
    state.change("live_mu")(_apply_live)

    _refresh()
    return widgets
