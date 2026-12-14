"""AI 助手服务（Phase 4.3）：多轮对话 + 工具调用循环 + 确认/异步执行管理。

- 只通过 ToolRegistry 调用注册工具，禁止生成或执行任意代码/命令；
- 需确认工具（导入 / 轨迹重建 / 模型重算）先暂停并等用户确认；
- 长耗时任务异步提交，返回 task_run_id，可用 query_run_status 查询/取消；
- 每次对话保存参数、输入版本、run_id 与输出结果（JSON 落盘）；
- 对话在后台线程执行，UI 状态经 publish 回调推送（trame StateQueue），
  不阻塞服务器事件循环。
"""

from __future__ import annotations

import html as _html
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from web_app.ai.config import PROVIDER_PRESETS, load_ai_config
from web_app.ai.provider import ProviderError, make_provider
from web_app.ai.schemas import openai_tools, param_schema

ELEMENTS = ("Mo", "Cu", "Re", "Au", "Ag")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class ToolCallRecord:
    round: int
    tool: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    status: str
    at: str
    task_run_id: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in
                ("round", "tool", "arguments", "result", "status", "at",
                 "task_run_id", "note")}


def _render_result(result: dict[str, Any]) -> str:
    """把工具返回 dict 渲染成聊天内嵌 HTML（表格 + 截图，截断大列表）。"""
    from web_app.state import png_data_uri

    def cell(v: Any) -> str:
        if isinstance(v, dict):
            return ("<div style='font-size:11px;'>" +
                    _render_result(v).replace("<table", "<table").strip()
                    + "</div>")
        if isinstance(v, list):
            if not v:
                return "[]"
            head = v[:8]
            more = f" …（共 {len(v)} 项）" if len(v) > 8 else ""
            return _html.escape("; ".join(str(x) for x in head)[:300]) + more
        if isinstance(v, float):
            return f"{v:.6g}"
        return _html.escape(str(v))[:300]

    rows = []
    for k, v in result.items():
        if k.endswith("_png") and isinstance(v, str) and Path(v).exists():
            uri = png_data_uri(v)
            if uri:
                rows.append(f"<tr><td style='color:#9aa0a6;width:140px;'>"
                            f"{_html.escape(str(k))}</td><td>"
                            f"<img src='{uri}' style='max-width:520px;"
                            f"max-height:340px;border-radius:4px;'/></td></tr>")
                continue
        if k == "block_ids" and isinstance(v, list):
            v = v[:8] + ([f"…共 {len(v)} 个"] if len(v) > 8 else [])
        rows.append(
            f"<tr><td style='color:#9aa0a6;width:140px;"
            f"vertical-align:top;'>{_html.escape(str(k))}</td>"
            f"<td style='vertical-align:top;'>{cell(v)}</td></tr>")
    return ("<table style='border-collapse:collapse;font-size:12px;"
            "width:100%;'>" + "".join(rows) + "</table>")


class AssistantService:
    """对话服务：provider 循环 + 工具执行 + 确认 + 持久化。"""

    def __init__(self, root: str | Path, registry: Any, app_state: Any):
        self.root = Path(root)
        self.registry = registry
        self.app_state = app_state
        self.config = load_ai_config(root)
        self._provider: Any = None
        self._provider_error = ""
        try:
            self._provider = make_provider(self.config)
        except ProviderError as exc:
            self._provider_error = str(exc)

        self._lock = threading.RLock()
        self._pub_lock = threading.Lock()
        self._state: Any = None
        self._publish: Callable[[dict[str, Any]], None] = lambda _d: None
        self._messages: list[dict[str, Any]] = []   # provider 消息历史
        self._history: list[dict[str, Any]] = []    # UI 条目
        self.pending: Optional[dict[str, Any]] = None
        self.tool_log: list[ToolCallRecord] = []
        self.busy = False
        self._convo_dir = self.root / "outputs" / "reports" / "ai" \
            / "conversations"
        self._convo_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- 绑定
    def bind(self, state: Any, publish: Callable[[dict[str, Any]], None]
             ) -> None:
        self._state = state
        self._publish = publish

    # ------------------------------------------------------------- 上下文
    def provider_summary(self) -> dict[str, Any]:
        s = self.config.safe_summary()
        if self._provider_error:
            s["error"] = self._provider_error
        s["tool_count"] = len(self.registry.names())
        return s

    def context_block(self) -> str:
        """当前项目上下文（系统消息用，浏览器与 LLM 同源）。"""
        app = self.app_state
        svc = app.service
        overview = svc.project_overview()
        block_runs = svc.block_runs()
        ing_snap = (app.ingestion.snapshot() if app.ingestion is not None
                    else {})
        lines = [
            "【当前项目上下文 · 合成数据演示】",
            f"- 项目根: {self.root}",
            f"- 成果概览: {json.dumps(overview, ensure_ascii=False)[:800]}",
            f"- 块体模型 run: {block_runs}（当前: "
            f"{block_runs[-1] if block_runs else '无'}）",
            f"- 资源评价 run: {svc.resource_runs() or '无'}",
            f"- 数据接入版本: {ing_snap.get('current_version') or 'BASELINE-FIXTURES'}",
        ]
        if app.model_updates is not None:
            mu = app.model_updates.snapshot()
            last_mu = ", ".join(
                f"{t['name']}={t['last_status']}" for t in mu["tasks"])
            lines.append(f"- 模型更新任务最近状态: {last_mu or '无'}")
        st = self._state
        if st is not None:
            lines.append(f"- 界面上下文: 元素 {getattr(st, 'ai_element', 'Mo')}"
                         f"，地质域 {getattr(st, 'ai_domain_id', '全部')}")
        return "\n".join(lines)

    # ------------------------------------------------------------- UI 推送
    def _push(self) -> None:
        if self._state is None:
            return
        actions = self._history[-1].get("actions", []) if self._history else []
        has = {a["kind"] for a in actions}
        pending_label = (self.pending or {}).get("label", "")
        payload = {
            "ai_chat_html": self._render_chat(),
            "ai_busy": self.busy,
            "ai_status": _now(),
            "ai_pending_json": json.dumps(
                self.pending or {}, ensure_ascii=False),
            "ai_pending_label": pending_label,
            "ai_confirm_visible": "confirm" in has,
            "ai_locate_hole": next((a["payload"] for a in actions
                                    if a["kind"] == "locate_hole"), ""),
            "ai_locate_block": next((a["payload"] for a in actions
                                     if a["kind"] == "locate_block"), ""),
            "ai_refresh_task": next((a["payload"] for a in actions
                                     if a["kind"] == "refresh_task"), ""),
            "ai_provider_json": json.dumps(self.provider_summary(),
                                           ensure_ascii=False),
        }
        with self._pub_lock:
            try:
                self._publish(payload)
            except Exception:  # noqa: BLE001 —— 推送失败不影响对话
                pass

    def _append(self, kind: str, html: str,
                actions: Optional[list[dict[str, Any]]] = None) -> None:
        # 助手纯文本小结继承上一条（工具结果）的动作按钮：
        # 工具调用结果与最终小结在视觉上是同一轮，按钮不应随小结消失。
        if kind == "assistant" and actions is None:
            actions = (self._history[-1].get("actions", [])
                       if self._history else [])
        self._history.append({"kind": kind, "html": html,
                              "actions": actions or [],
                              "at": _now()})

    def _render_chat(self) -> str:
        out = []
        for e in self._history:
            if e["kind"] == "user":
                out.append(
                    f"<div style='margin:6px 0 2px;color:#9aa0a6;font-size:"
                    f"11px;'>你 · {e['at'][11:19]}</div>"
                    f"<div style='background:rgba(79,140,201,0.12);"
                    f"border-left:3px solid #4f8cc9;padding:6px 10px;"
                    f"border-radius:4px;font-size:13px;'>{e['html']}</div>")
            elif e["kind"] == "assistant":
                out.append(
                    f"<div style='margin:10px 0 2px;color:#5a8f4c;font-size:"
                    f"11px;'>助手 · {e['at'][11:19]}</div>"
                    f"<div style='font-size:13px;line-height:1.55;"
                    f"white-space:normal;'>{e['html']}</div>")
            else:
                out.append(e["html"])
        if not out:
            out.append(
                "<div style='color:#9aa0a6;padding:12px;font-size:13px;'>"
                "用自然语言描述任务，例如：<br/>· “显示 DH-003，查看轨迹和 "
                "Mo 化验曲线”<br/>· “Mo 品位大于 0.1% 的块体”<br/>"
                "· “对比更新前后的块体模型”<br/>· “检查最近批次 QA/QC”"
                "<br/>· “更新钻孔轨迹”<br/>· “查询任务进度”<br/>"
                "· “生成项目技术分析报告”</div>")
        return "".join(out)

    # ------------------------------------------------------------- 工具执行
    def _execute_tool(self, name: str, arguments: dict[str, Any],
                      round_no: int) -> dict[str, Any]:
        """按 Schema 校验参数后经 ToolRegistry 执行（唯一入口）。"""
        schema = param_schema(name)
        known = set(schema.get("params", {}).keys())
        filtered = {k: v for k, v in (arguments or {}).items()
                    if k in known and v is not None}
        unknown = sorted(set(arguments or {}) - known)
        note = ""
        if unknown:
            note = f"忽略未知参数: {unknown}"
        try:
            result = self.registry.invoke(self.app_state, name, **filtered)
        except Exception as exc:  # noqa: BLE001
            result = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        rec = ToolCallRecord(round=round_no, tool=name,
                             arguments=filtered, result=result,
                             status=str(result.get("status", "?")), at=_now(),
                             note=note)
        with self._lock:
            self.tool_log.append(rec)
        self._persist_log()
        return result

    def _tool_html(self, name: str, args: dict[str, Any],
                   result: dict[str, Any]) -> str:
        arg_txt = json.dumps(args, ensure_ascii=False)[:200] if args else ""
        status = result.get("status", "?")
        badge = {"ok": "#5a8f4c", "error": "#c05656",
                 "not_generated": "#e8b339"}.get(status, "#9aa0a6")
        head = (
            f"<div style='margin:8px 0 2px;font-size:11px;color:#9aa0a6;'>"
            f"▶ 工具调用：<b>{_html.escape(name)}</b>"
            f"{_html.escape(arg_txt)}</div>"
            f"<div style='display:inline-block;background:{badge};"
            f"color:#0b0d10;border-radius:3px;padding:0 8px;font-size:11px;"
            f"font-weight:600;margin-bottom:4px;'>{status}</div>")
        return head + "<div>" + _render_result(result) + "</div>"

    # ------------------------------------------------------------- 对话循环
    def submit(self, text: str) -> None:
        """UI 入口：在后台线程启动一轮对话（不阻塞事件循环）。"""
        text = (text or "").strip()
        if not text or self.busy:
            return
        threading.Thread(target=self._run, args=(text,), daemon=True,
                         name="geolab-ai-chat").start()

    def _system_messages(self) -> list[dict[str, Any]]:
        return [{
            "role": "system",
            "content": (
                "你是 GeoLab 三维地质建模工作台的 AI 助手。只能通过提供的"
                " function calling 工具操作项目，禁止建议或执行任意代码/"
                "命令。需要确认的工具在返回结果前必须征得用户同意。"
                "所有数据为合成演示数据。\n\n" + self.context_block()),
        }]

    def _run(self, text: str) -> None:
        with self._lock:
            if self.busy:
                return
            self.busy = True
        try:
            self._append("user", _html.escape(text).replace("\n", "<br/>"))
            self._messages.append({"role": "user", "content": text})
            self._push()
            self._loop()
        except Exception as exc:  # noqa: BLE001 —— 对话异常不崩溃服务
            self._append("assistant",
                         _html.escape(f"对话异常: {type(exc).__name__}: {exc}"))
            self._push()
        finally:
            with self._lock:
                self.busy = False
            self._push()
            self._persist_conversation(text)

    def _loop(self) -> None:
        """工具调用循环（provider ⇄ tools），最多 max_tool_rounds 轮。"""
        if self._provider is None:
            self._append("assistant", _html.escape(
                "AI 模型未配置。" + self._provider_error + "\n\n"
                "可用方式：\n1) 在项目根目录 .env 设置 GEOLAB_AI_PROVIDER / "
                "GEOLAB_AI_BASE_URL / GEOLAB_AI_API_KEY / GEOLAB_AI_MODEL；\n"
                "2) 设置 GEOLAB_AI_PROVIDER=mock 体验本地演示模式（脚本化回复，"
                "不调用外部模型）。").replace("\n", "<br/>"))
            self._push()
            return
        for round_no in range(1, self.config.max_tool_rounds + 1):
            resp = self._provider.chat(self._system_messages() + self._messages,
                                       openai_tools())
            calls = resp.get("tool_calls") or []
            content = resp.get("content") or ""
            if not calls:
                if content:
                    self._messages.append({"role": "assistant",
                                           "content": content})
                    self._append("assistant",
                                 _html.escape(content).replace("\n", "<br/>"))
                    self._push()
                return
            pending_hit = False
            for tc in calls:
                name, args = tc.get("name") or "", tc.get("arguments") or {}
                spec = self.registry._tools.get(name)
                if spec is None:
                    self._messages.append(
                        {"role": "tool", "tool_call_id": tc.get("id", ""),
                         "content": json.dumps({"status": "error",
                                                "error": f"未注册工具 {name}"},
                                               ensure_ascii=False)})
                    continue
                if spec.requires_confirmation:
                    # 暂停等待用户确认（不自动执行）
                    self.pending = {
                        "name": name, "arguments": args,
                        "label": f"确认执行工具 {name}？"
                                 f"{json.dumps(args, ensure_ascii=False)[:120]}",
                        "round": round_no,
                    }
                    self._append("assistant",
                                 _html.escape(
                                     f"即将执行「{spec.description[:60]}…」"
                                     "（参数见确认框）。该操作会修改数据/触发"
                                     "计算，请点击下方“确认执行”或“取消”。"
                                     ).replace("\n", "<br/>"),
                                 actions=[{"kind": "confirm",
                                           "payload": name}])
                    self._push()
                    return
                result = self._execute_tool(name, args, round_no)
                self._messages.append(
                    {"role": "tool", "tool_call_id": tc.get("id", ""),
                     "content": json.dumps(result, ensure_ascii=False,
                                           default=str)[:30000]})
                self._append("tool", self._tool_html(name, args, result),
                             self._actions_for(name, result))
                self._push()
                if spec.long_running:
                    # 异步任务：告知已提交，等用户查询进度
                    tid = (result.get("submitted") or {}).get("task_run_id", "")
                    self._messages.append(
                        {"role": "assistant",
                         "content": f"任务已提交：{tid}。可点击“刷新任务进度”"
                                    "或用“查询任务进度”跟进。"})
                    self._append("assistant", _html.escape(
                        f"任务已提交：{tid or '—'}（异步执行）。可点击下方"
                        "“刷新任务进度”跟进，或继续对话。"))
                    self._push()
                    return
            if pending_hit:
                return
        self._append("assistant", _html.escape(
            f"已达到最大工具调用轮数（{self.config.max_tool_rounds}）。"
            "如需继续请补充具体要求。"))
        self._push()

    def _actions_for(self, name: str, result: dict[str, Any]
                     ) -> list[dict[str, Any]]:
        actions = []
        if result.get("status") != "ok":
            return actions
        if name == "query_drillhole":
            actions.append({"kind": "locate_hole",
                            "payload": str(result.get("hole_id", "")),
                            "label": "定位钻孔"})
        if name == "filter_blocks" and result.get("block_ids"):
            actions.append({"kind": "locate_block",
                            "payload": str(result["block_ids"][0]),
                            "label": "打开块体视图"})
        if name == "run_model_update":
            tid = (result.get("submitted") or {}).get("task_run_id", "")
            actions.append({"kind": "refresh_task", "payload": tid,
                            "label": "刷新任务进度"})
        if name in ("rebuild_drillhole_trajectory", "ingest_drillhole_data"):
            actions.append({"kind": "refresh_task",
                            "payload": str(result.get("trajectory_meta", {}).get(
                                "run_id", result.get("batch_id", ""))),
                            "label": "查看结果"})
        return actions

    # ------------------------------------------------------------- 确认
    def confirm(self, approved: bool) -> None:
        with self._lock:
            if self.pending is None or self.busy:
                return
        threading.Thread(target=self._resume, args=(approved,), daemon=True,
                         name="geolab-ai-confirm").start()

    def _resume(self, approved: bool) -> None:
        with self._lock:
            if self.pending is None:
                return
            pending = dict(self.pending)
            self.pending = None
            self.busy = True
        try:
            name, args, round_no = (pending["name"], pending["arguments"],
                                    pending.get("round", 1))
            if not approved:
                self._append("assistant", _html.escape(
                    f"已取消：不执行「{name}」。"))
                self._push()
                return
            spec = self.registry._tools.get(name)
            result = self._execute_tool(name, args, round_no)
            self._messages.append(
                {"role": "tool", "tool_call_id": f"confirm-{round_no}",
                 "content": json.dumps(result, ensure_ascii=False,
                                       default=str)[:30000]})
            self._append("tool", self._tool_html(name, args, result),
                         self._actions_for(name, result))
            if spec is not None and spec.long_running:
                tid = (result.get("submitted") or {}).get("task_run_id", "")
                self._messages.append({"role": "assistant",
                                       "content": f"任务已提交：{tid}"})
                self._append("assistant", _html.escape(
                    f"任务已提交：{tid or '—'}（异步执行）。可点击下方"
                    "“刷新任务进度”跟进。"))
            else:
                # 继续对话循环，让模型基于工具结果给出小结
                self._loop()
            self._push()
        finally:
            with self._lock:
                self.busy = False
            self._push()
            self._persist_conversation("(confirm)")

    def query_task_status(self, task_run_id: str) -> None:
        """UI 按钮：查询任务状态并追加为助手消息。"""
        if not task_run_id:
            return
        mu = self.app_state.model_updates
        tr = mu.get(task_run_id)
        if tr is None:
            result = {"status": "error",
                      "error": f"任务不存在: {task_run_id}"}
        else:
            result = {"status": "ok", "task_run": tr.to_dict(),
                      "log_tail": mu.log_tail(task_run_id, 1500)[-1200:]}
        self._append("tool", self._tool_html("query_run_status",
                                             {"task_run_id": task_run_id},
                                             result),
                     self._actions_for("run_model_update", result))
        self._push()

    # ------------------------------------------------------------- 其他
    def clear_history(self) -> None:
        with self._lock:
            self._messages = []
            self._history = []
            self.pending = None
        self._push()

    def _persist_log(self) -> None:
        try:
            path = self.root / "outputs" / "reports" / "ai" / "tool_calls.json"
            with self._lock:
                data = [r.to_dict() for r in self.tool_log[-200:]]
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2,
                                       default=str), encoding="utf-8")
        except OSError:  # pragma: no cover
            pass

    def _persist_conversation(self, trigger: str) -> None:
        """保存对话：输入、上下文版本、工具记录与输出。"""
        try:
            app = self.app_state
            rec = {
                "at": _now(),
                "trigger": trigger[:200],
                "provider": self.config.safe_summary(),
                "context": {
                    "block_runs": app.service.block_runs(),
                    "resource_runs": app.service.resource_runs(),
                    "data_version": (
                        app.ingestion.snapshot().get("current_version")
                        if app.ingestion is not None else None),
                },
                "messages": self._messages[-40:],
                "tool_calls": [r.to_dict() for r in self.tool_log[-50:]],
            }
            path = self._convo_dir / f"ai_{time.strftime('%Y%m%d-%H%M%S')}"
            path = path.with_name(path.name + f"-{len(self._history)}.json")
            path.write_text(json.dumps(rec, ensure_ascii=False, indent=2,
                                       default=str), encoding="utf-8")
        except OSError:  # pragma: no cover
            pass
