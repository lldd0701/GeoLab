"""views：Dashboard —— 项目概览 / 各阶段成果 / 数据接入与模型更新状态。"""

from __future__ import annotations

import json

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

from web_app.components.plots import not_generated_note, records_table


def _card(title: str, value_expr: str, color: str = "primary"):
    with v3.VCard(classes="ma-1", min_width="160", color=color,
                  variant="tonal") as card:
        v3.VCardTitle(title, classes="text-subtitle-2")
        # 直接文本子节点（moustache 表达式），不要用 Template 包装
        v3.VCardText(value_expr, classes="text-h6")
    return card


def build(server, app_state) -> list:
    """Dashboard 视图组件（在布局上下文内调用）。"""
    state = server.state
    ctrl = server.controller
    registry_rows = json.loads(state.registry_table_json or "[]")
    recent_rows = json.loads(state.recent_runs_json or "[]")
    widgets = []
    with v3.VCard(classes="ma-1", variant="outlined") as head:
        v3.VCardTitle("GeoLab 项目总览")
        v3.VCardText(
            "Phase 1 – 4.2 全部完成；本工作台展示实际存在的成果，"
            "未生成的数据如实标注，不创建虚假数据。全部演示基于合成数据，"
            "非真实矿床。")
    widgets.append(head)
    with Div(style="display:flex;flex-wrap:wrap;"):
        widgets.append(_card("累计钻孔数量", "{{ dash42.n_holes }}"))
        widgets.append(_card("新增钻孔", "{{ dash42.n_new_holes }}"))
        widgets.append(_card("组合样 / 样品", "{{ overview.n_samples }}"))
        widgets.append(_card("块体总数", "{{ overview.n_blocks }}"))
        widgets.append(_card("已估值块体", "{{ overview.n_estimated_blocks }}"))
        widgets.append(_card(
            "总吨位 (t)", "{{ overview.total_tonnage_t ? "
            "overview.total_tonnage_t.toExponential(4) : '未生成' }}"))
    with v3.VCard(classes="ma-1", variant="outlined") as ingest:
        v3.VCardTitle("数据接入（Phase 4.2）")
        with v3.VCardText():
            Div(children=[
                "待审核批次 {{ dash42.pending }} 个 · 最近导入批次 "
                "{{ dash42.latest_batch || '无' }}（{{ dash42.latest_status "
                "|| '—' }}）· 当前数据版本 {{ dash42.data_version || "
                "'BASELINE-FIXTURES' }} · 轨迹覆盖钻孔 {{ dash42.traj_holes }}",
            ], style="font-size:13px;")
            Div(children=[
                "模型更新任务状态：{{ dash42.mu_status }}；最近模型更新 "
                "{{ dash42.mu_last || '无' }}",
            ], style="font-size:13px;margin-top:4px;")
            v3.VBtn(children=["刷新"], size="small",
                    prepend_icon="mdi-refresh", click=("dash_refresh",),
                    classes="mt-2")
    widgets.append(ingest)
    with v3.VCard(classes="ma-1", variant="outlined") as reg:
        v3.VCardTitle("各阶段成果登记")
        if registry_rows:
            with v3.VCardText(classes="pa-0"):
                records_table(
                    registry_rows,
                    columns=["phase", "label", "n_artifacts", "kinds"],
                    max_rows=20)
        else:
            with v3.VCardText():
                not_generated_note(
                    "未发现任何成果文件（data/processed、outputs/ 为空）。")
    widgets.append(reg)
    with v3.VCard(classes="ma-1", variant="outlined") as runs:
        v3.VCardTitle("最近运行记录")
        if recent_rows:
            with v3.VCardText(classes="pa-0"):
                records_table(
                    recent_rows, columns=["run_id", "phase", "kind", "name"],
                    max_rows=14)
        else:
            with v3.VCardText():
                not_generated_note("暂无运行记录。")
    widgets.append(runs)

    # ---------------------------------------------------------- 交互
    def _refresh(**_):
        try:
            ing = app_state.ingestion.snapshot()
            mu = app_state.model_updates.snapshot()
        except Exception:  # noqa: BLE001 —— 服务缺失时保持默认
            ing, mu = {}, {}
        latest = ing.get("latest") or {}
        last_mu = (mu.get("runs") or [{}])[0] if mu.get("runs") else {}
        state.dash42 = {
            "n_holes": ing.get("versions") and
            (ing["versions"][-1].get("n_holes", 0)) or
            state.overview.get("n_holes", 0),
            "n_new_holes": (len((latest.get("diff") or {}).get("new_holes", []))
                            if latest.get("found") else 0),
            "pending": ing.get("pending", 0),
            "latest_batch": (latest.get("batch_id", "")
                             if latest.get("found") else ""),
            "latest_status": latest.get("status", ""),
            "data_version": ing.get("current_version", ""),
            "traj_holes": (ing.get("trajectories") or {}).get("n_holes", 0),
            "mu_status": ("运行中 %d" % mu.get("running", 0)
                          if mu.get("running") else
                          (last_mu.get("status", "无任务") if last_mu
                           else "无任务")),
            "mu_last": (last_mu.get("task_run_id", "") + " " +
                        last_mu.get("label", "")
                        if last_mu else ""),
        }

    ctrl.trigger("dash_refresh")(_refresh)
    # 后台实时推送：接入/模型更新快照变化时刷新状态卡
    state.change("live_ing")(lambda **_: _refresh())
    state.change("live_mu")(lambda **_: _refresh())
    _refresh()
    return widgets
