"""views：AI 工具注册表 —— 已注册的固定工具接口与调用演示。"""

from __future__ import annotations

import html as html_mod
import json

from trame.widgets.html import Div, Pre
from trame.widgets import vuetify3 as v3

from web_app.components.plots import records_table


def build(server, app_state) -> list:
    state = server.state
    ctrl = server.controller
    registry = app_state.tools

    specs = registry.specs()
    rows = [{"name": s["name"], "description": s["description"],
             "parameters": ", ".join(s["parameters"])} for s in specs]
    widgets = []
    with Div(style="display:flex;min-height:calc(100vh - 150px);gap:8px;"
                   "overflow:auto;") as root:
        with Div(style="flex:1;min-width:0;display:flex;flex-direction:"
                       "column;gap:8px;overflow:auto;") as left:
            with v3.VCard(classes="pa-2", variant="outlined") as table:
                v3.VCardTitle(children=["GeoLab Tool Registry（固定工具接口）"],
                              classes="text-subtitle-1")
                with v3.VCardText(classes="pa-0"):
                    records_table(
                        rows, columns=["name", "description", "parameters"],
                        max_rows=20)
                v3.VCardText(children=[
                    "AI / 脚本只能通过这些接口操作现有模块；Phase 4.3 新增 "
                    "ingest_drillhole_data / run_qaqc / "
                    "compare_model_versions / rebuild_drillhole_trajectory / "
                    "run_model_update / query_run_status / filter_blocks / "
                    "export_analysis_report，共 16 个固定工具。"
                    "不允许直接修改底层文件与算法。"], classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as demo:
                v3.VCardTitle(children=["接口调用演示"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("tool_name",), items=("tool_names",),
                           label="工具", density="compact", hide_details=True)
                v3.VTextField(v_model=("tool_args",),
                              label="参数（JSON，如 {\"block_id\": \"B-000001\"}）",
                              density="compact", hide_details=True)
                v3.VBtn(children=["调用"], prepend_icon="mdi-play",
                        block=True, click=("invoke_tool",))
                v3.VCardText(v_html=("tool_result_html",), classes="pa-0",
                             style="max-height:340px;overflow:auto;")
        with Div(style="flex:1;min-width:0;overflow:auto;") as right:
            with v3.VCard(classes="pa-2", variant="outlined") as json_card:
                v3.VCardTitle(children=["注册表 JSON"],
                              classes="text-subtitle-1")
                with v3.VCardText():
                    Pre(registry.dumps(), style="font-size:11px;"
                                              "max-height:calc(100vh"
                                              " - 180px);overflow:auto;"
                                              "white-space:pre-wrap;")
    widgets.append(root)

    state.tool_names = registry.names()
    if not state.tool_name:
        state.tool_name = "query_block"
    if not state.tool_args:
        state.tool_args = "{}"

    def _invoke(**_):
        name = str(state.tool_name)
        try:
            kwargs = json.loads(state.tool_args or "{}")
        except Exception as exc:
            state.tool_result_html = (f"<span style='color:#e85d4c;'>"
                                      f"参数不是合法 JSON: {exc}</span>")
            return
        if not isinstance(kwargs, dict):
            state.tool_result_html = ("<span style='color:#e85d4c;'>"
                                      "参数必须是 JSON 对象</span>")
            return
        res = registry.invoke(app_state, name, **kwargs)
        pretty = json.dumps(res, ensure_ascii=False, indent=2, default=str)
        state.tool_result_html = (f"<pre style='font-size:11px;margin:0;"
                                  f"max-height:320px;overflow:auto;'>"
                                  f"{html_mod.escape(pretty)}</pre>")
    ctrl.trigger("invoke_tool")(_invoke)

    return widgets


