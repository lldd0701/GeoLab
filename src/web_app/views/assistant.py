"""views：AI Assistant —— 自然语言 AI 助手页（Phase 4.3）。

- 对话历史 + 项目上下文 + 工具调用状态 + 结果/错误展示；
- 需确认工具执行前弹确认条，用户点确认/取消后才继续；
- 长任务异步执行，提供“刷新任务进度”按钮；
- 查询结果可一键定位到对应钻孔/块体页面；
- AI 只调用注册工具，不执行任意代码。
"""

from __future__ import annotations

import html as html_mod
import json

from trame.widgets.html import Div
from trame.widgets import vuetify3 as v3

ELEMENT_ITEMS = ["Mo", "Cu", "Re", "Au", "Ag"]

RULES_NOTE = (
    "AI 只调用已注册的固定工具接口（共 {n} 个），不执行任意代码；"
    "导入、轨迹重建、模型重算需你确认；长任务异步执行并返回任务 ID；"
    "API Key 仅存本地 .env，不进入前端、不提交 GitHub。"
)


def build(server, app_state) -> list:
    state = server.state
    ctrl = server.controller
    assistant = app_state.assistant
    service = app_state.service

    block_info = {}
    scene = app_state.scenes.get("block")
    if scene is not None:
        block_info = scene.info()
    domain_items = [{"title": f"域 {d}", "value": str(d)}
                    for d in block_info.get("domains", [])]
    domain_items.insert(0, {"title": "全部域", "value": ""})
    state.ai_domain_options = domain_items
    state.ai_element_items = ELEMENT_ITEMS

    widgets = []
    with Div(style="display:flex;height:calc(100vh - 150px);"
                   "min-height:480px;gap:8px;") as root:
        # ---------------------------------------------------- 左栏
        with Div(style="width:330px;overflow:auto;display:flex;"
                       "flex-direction:column;gap:8px;"):
            with v3.VCard(classes="pa-2", variant="outlined") as provider:
                v3.VCardTitle(children=["模型 Provider"],
                              classes="text-subtitle-1")
                v3.VCardText(v_html=("ai_provider_html",),
                             classes="text-caption")
            with v3.VCard(classes="pa-2", variant="outlined") as ctx:
                v3.VCardTitle(children=["当前项目上下文"],
                              classes="text-subtitle-1")
                v3.VSelect(v_model=("ai_element",),
                           items=("ai_element_items",), label="分析元素",
                           density="compact", hide_details=True)
                v3.VSelect(v_model=("ai_domain_id",),
                           items=("ai_domain_options",), label="地质域（估值域）",
                           density="compact", hide_details=True)
                v3.VCardText(v_html=("ai_ctx_html",),
                             classes="text-caption",
                             style="color:#9aa0a6;")
            with v3.VCard(classes="pa-2", variant="outlined") as rules:
                v3.VCardTitle(children=["安全规则"],
                              classes="text-subtitle-1")
                v3.VCardText(children=[
                    RULES_NOTE.format(n=len(app_state.tools.names()))],
                    classes="text-caption", style="color:#9aa0a6;")
                v3.VBtn(children=["清空对话"], prepend_icon="mdi-broom",
                        size="small", block=True, click=("ai_clear",))
        # ---------------------------------------------------- 右栏
        with Div(style="flex:1;min-width:0;display:flex;"
                       "flex-direction:column;gap:8px;") as right:
            with v3.VCard(classes="pa-2", variant="outlined",
                          style="flex:1;min-height:0;display:flex;"
                                "flex-direction:column;") as chat_card:
                v3.VCardTitle(children=["AI Assistant · 对话"],
                              classes="text-subtitle-1")
                v3.VProgressLinear(indeterminate=True, color="primary",
                                   v_show="ai_busy", height="3")
                with Div(style=("flex:1;overflow:auto;padding:4px 8px;"
                                "border:1px solid #33363b;border-radius:6px;"
                                "min-height:300px;")):
                    Div(v_html=("ai_chat_html",), style="font-size:13px;")
                # 需确认工具：确认/取消
                v3.VAlert(density="compact", type="warning",
                          variant="tonal", classes="mt-2",
                          v_show="ai_confirm_visible",
                          text=("ai_pending_label",))
                with Div(style="display:flex;gap:8px;margin-top:4px;"):
                    v3.VBtn(children=["确认执行"], color="success",
                            prepend_icon="mdi-check", size="small",
                            v_show="ai_confirm_visible",
                            click=("ai_confirm_yes",))
                    v3.VBtn(children=["取消"], color="secondary",
                            prepend_icon="mdi-close", size="small",
                            v_show="ai_confirm_visible",
                            click=("ai_confirm_no",))
                # 结果定位 / 任务进度
                with Div(style="display:flex;gap:8px;margin-top:6px;"
                               "flex-wrap:wrap;"):
                    v3.VBtn(children=["定位钻孔"], size="small",
                            color="info", prepend_icon="mdi-map-marker",
                            v_show="ai_locate_hole",
                            click=("ai_goto_hole",))
                    v3.VBtn(children=["打开块体视图"], size="small",
                            color="info", prepend_icon="mdi-cube-outline",
                            v_show="ai_locate_block",
                            click=("ai_goto_block",))
                    v3.VBtn(children=["刷新任务进度"], size="small",
                            color="info", prepend_icon="mdi-refresh",
                            v_show="ai_refresh_task",
                            click=("ai_refresh_task_btn",))
                # 输入区
                with Div(style="display:flex;gap:8px;margin-top:8px;"):
                    v3.VTextField(v_model=("ai_input",),
                                  label="请描述任务，例如：显示 DH-001 的 Mo 化验曲线",
                                  density="compact", hide_details=True,
                                  style="flex:1;",
                                  disabled=("ai_busy",))
                    v3.VBtn(children=["发送"], color="primary",
                            prepend_icon="mdi-send", click=("ai_send",),
                            disabled=("ai_busy",))
                v3.VCardText(children=[
                    "AI 理解当前打开的项目、模型版本、元素与估值域；"
                    "查询工具直接执行，修改/重算操作会先请你确认。"],
                    classes="text-caption", style="color:#9aa0a6;")
    widgets.append(root)

    # ---------------------------------------------------------- 交互
    def _send(**_):
        text = str(state.ai_input or "").strip()
        if not text:
            return
        state.ai_input = ""
        assistant.submit(text)

    def _confirm_yes(**_):
        assistant.confirm(True)

    def _confirm_no(**_):
        assistant.confirm(False)

    def _clear(**_):
        assistant.clear_history()

    def _goto_hole(**_):
        hole = str(state.ai_locate_hole or "")
        if not hole:
            return
        state.hole_id = hole          # 钻孔页 watcher 自动加载信息+高亮
        state.active_view = "drillholes"

    def _goto_block(**_):
        bid = str(state.ai_locate_block or "").strip()
        if not bid:
            return
        from web_app.tool_registry import _query_block
        res = _query_block(app_state, bid, state.block_run_id or None)
        if res["status"] == "ok":
            attrs = res["attributes"]
            rows = "".join(
                f"<tr><td style='color:#9aa0a6;padding:2px 8px;'>"
                f"{html_mod.escape(str(k))}</td>"
                f"<td style='padding:2px 8px;word-break:break-all;'>"
                f"{html_mod.escape(str(v))}</td></tr>"
                for k, v in attrs.items())
            state.block_query_html = (
                "<table style='width:100%;border-collapse:collapse;'>"
                f"{rows}</table>")
            bscene = app_state.scenes.get("block")
            if bscene and bscene.available():
                bscene.highlight_block(bid)
        else:
            state.block_query_html = (
                f"<span style='color:#e8b339;'>"
                f"{html_mod.escape(res['error'])}</span>")
        state.block_query_id = bid
        state.active_view = "block"

    def _refresh_task(**_):
        assistant.query_task_status(str(state.ai_refresh_task or ""))

    ctrl.trigger("ai_send")(_send)
    ctrl.trigger("ai_confirm_yes")(_confirm_yes)
    ctrl.trigger("ai_confirm_no")(_confirm_no)
    ctrl.trigger("ai_clear")(_clear)
    ctrl.trigger("ai_goto_hole")(_goto_hole)
    ctrl.trigger("ai_goto_block")(_goto_block)
    ctrl.trigger("ai_refresh_task_btn")(_refresh_task)

    # Provider 信息渲染（状态变化时重建 HTML）
    def _provider_html(**_):
        try:
            info = json.loads(str(state.ai_provider_json or "{}"))
        except json.JSONDecodeError:
            return
        rows = []
        for k, v in info.items():
            rows.append(
                f"<tr><td style='color:#9aa0a6;width:110px;'>"
                f"{html_mod.escape(str(k))}</td><td>"
                f"{html_mod.escape(str(v))[:160]}</td></tr>")
        state.ai_provider_html = (
            "<table style='width:100%;border-collapse:collapse;'>"
            + "".join(rows) + "</table>")

    def _ctx_html(**_):
        ov = service.project_overview()
        block_runs = service.block_runs()
        state.ai_ctx_html = (
            f"项目：{html_mod.escape(service.root.name)}<br/>"
            f"钻孔 {ov.get('n_holes', '?')} · 组合样 "
            f"{ov.get('n_composites', '?')} · 块体 "
            f"{ov.get('n_blocks', '?')}<br/>"
            f"块体模型 run：{html_mod.escape(str(block_runs))}<br/>"
            f"资源评价 run：{html_mod.escape(str(service.resource_runs()))}"
        )

    state.change("ai_provider_json")(_provider_html)
    state.change("active_view")(_ctx_html)

    _provider_html()
    _ctx_html()
    return widgets
