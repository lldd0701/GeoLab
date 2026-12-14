"""views：Dashboard —— 项目概览 / 各阶段成果 / 钻孔数量 / 模型版本 / 最近运行。"""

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
    registry_rows = json.loads(state.registry_table_json or "[]")
    recent_rows = json.loads(state.recent_runs_json or "[]")
    widgets = []
    with v3.VCard(classes="ma-1", variant="outlined") as head:
        v3.VCardTitle("GeoLab 项目总览")
        v3.VCardText(
            "Phase 1 – 3H 全部完成；本工作台只读展示实际存在的成果，"
            "未生成的数据如实标注，不创建虚假数据。全部演示基于合成数据，"
            "非真实矿床。")
    widgets.append(head)
    with Div(style="display:flex;flex-wrap:wrap;"):
        widgets.append(_card("钻孔数量", "{{ overview.n_holes }}"))
        widgets.append(_card("组合样 / 样品", "{{ overview.n_samples }}"))
        widgets.append(_card("块体总数", "{{ overview.n_blocks }}"))
        widgets.append(_card("已估值块体", "{{ overview.n_estimated_blocks }}"))
        widgets.append(_card(
            "总吨位 (t)", "{{ overview.total_tonnage_t ? "
            "overview.total_tonnage_t.toExponential(4) : '未生成' }}"))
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
    return widgets
