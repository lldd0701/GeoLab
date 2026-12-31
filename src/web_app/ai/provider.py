"""统一 Model Provider Adapter（Phase 4.3）。

- OpenAICompatProvider：兼容 OpenAI API 格式的任意模型服务
  （Kimi / DeepSeek / GLM / 豆包等只需改 Base URL + Model Name）；
- MockProvider：本地演示与自动化测试用，脚本化回复，不调用外部模型；
- 切换模型只改配置（环境变量 / .env），不动 GeoLab 核心业务代码。
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from web_app.ai.config import AIConfig


class ProviderError(RuntimeError):
    """模型服务调用失败（网络 / 鉴权 / 响应格式）。"""


def _tool_result_message(tool_call_id: str, payload: dict[str, Any]) -> dict:
    return {"role": "tool", "tool_call_id": tool_call_id,
            "content": json.dumps(payload, ensure_ascii=False,
                                  default=str)[:30000]}


# ------------------------------------------------------------- OpenAI 兼容
class OpenAICompatProvider:
    """OpenAI /chat/completions 兼容客户端（requests 直连，零新依赖）。"""

    def __init__(self, config: AIConfig):
        if not config.configured:
            raise ProviderError(
                "AI 模型未配置：请在项目根目录 .env 或环境变量中设置 "
                "GEOLAB_AI_PROVIDER / GEOLAB_AI_BASE_URL / "
                "GEOLAB_AI_API_KEY / GEOLAB_AI_MODEL")
        self.config = config

    def chat(self, messages: list[dict], tools: Optional[list[dict]] = None
             ) -> dict[str, Any]:
        import requests

        url = self.config.base_url.rstrip("/") + "/chat/completions"
        body: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        try:
            resp = requests.post(
                url,
                json=body,
                headers={"Authorization": f"Bearer {self.config.api_key}",
                         "Content-Type": "application/json"},
                timeout=(15, self.config.timeout_seconds),
            )
        except requests.RequestException as exc:
            raise ProviderError(f"模型服务不可达: {exc}") from exc
        if resp.status_code != 200:
            detail = resp.text[:300]
            raise ProviderError(
                f"模型服务返回 {resp.status_code}: {detail}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("模型服务返回非 JSON 响应") from exc
        return self._parse(data)

    @staticmethod
    def _parse(data: dict) -> dict[str, Any]:
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = {}
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw)
            except (ValueError, TypeError):
                args = {"_raw": raw}
            if not isinstance(args, dict):
                args = {"_raw": raw}
            tool_calls.append({
                "id": tc.get("id") or "",
                "name": fn.get("name") or "",
                "arguments": args,
            })
        return {
            "content": message.get("content") or "",
            "tool_calls": tool_calls,
            "finish_reason": choice.get("finish_reason") or "stop",
            "usage": data.get("usage") or {},
        }


# ------------------------------------------------------------- Mock（演示）
class MockProvider:
    """脚本化演示 Provider：按用户意图调用真实注册工具，不调用外部模型。

    仅用于：离线演示 / 自动化测试 / 前端联调。回复内容为预置模板，
    不代表任何真实 LLM 能力。
    """

    ROUTES: list[tuple[list[str], str, dict, str]] = [
        # 关键词（任一命中即匹配，按顺序短路）-> 工具 -> 参数 -> 过渡语
        (["对比", "compare", "更新前后", "新增、减少"],
         "compare_model_versions", {},
         "我来对比更新前后的块体模型。"),
        (["剖面", "section"],
         "generate_section", {"axis": "Y", "position": 500.0},
         "我来生成块体模型剖切图。"),
        (["更新", "重算", "重建", "run model"],
         "run_model_update", {"task": "trajectory"},
         "模型更新属于重算操作，需要您确认后才会执行。"),
        (["qa/qc", "qaqc", "批次", "检查"],
         "run_qaqc", {},
         "我来检查最近的接入批次 QA/QC 状态。"),
        (["dh-", "ckr", "化验", "钻孔", "定位", "轨迹"],
         "query_drillhole", {"hole_id": "DH-001"},
         "我来查询该钻孔的样品、轨迹与化验信息。"),
        (["cutoff", "cut-off", "边界品位", "吨位品位", "金属量", "资源量", "资源评价"],
         "run_resource_report", {},
         "我来汇总资源评价与边界品位曲线。"),
        (["大于", "小于", "超过", "低于", "筛选", "filter", "0.1"],
         "filter_blocks", {"element": "Mo", "min_grade": 0.1},
         "我来按指定品位区间筛选块体。"),
        (["矿化域", "地质模型", "地层界面", "地质体"],
         "show_geological_model", {},
         "我来展示三维地质模型。"),
        (["块体模型", "显示块体", "着色"],
         "show_block_model", {},
         "我来展示块体模型。"),
        (["品位统计", "描述统计", "统计"],
         "run_grade_statistics", {},
         "我来计算品位描述统计。"),
        (["进度", "状态", "status", "查询任务"],
         "query_run_status", {"kind": "model_update"},
         "我来查询最近的模型更新任务状态。"),
        (["报告", "export", "技术分析"],
         "export_analysis_report", {"element": "Mo"},
         "我来基于当前模型生成项目技术分析报告。"),
    ]

    def __init__(self, config: AIConfig):
        self.config = config
        self.step = 0

    def chat(self, messages: list[dict], tools: Optional[list[dict]] = None
             ) -> dict[str, Any]:
        """根据最后一条用户消息路由到工具；工具结果返回后生成小结。

        工具结果判定只看“最后一条用户消息之后”的 tool 消息——
        新一轮用户输入会重置该判定，避免历史轮次污染本轮路由。
        """
        last_user = 0
        for i, m in enumerate(messages):
            if m.get("role") == "user":
                last_user = i
        if any(m.get("role") == "tool" for m in messages[last_user + 1:]):
            self.step += 1
            user_text = str(messages[last_user].get("content") or "")
            return {"content": self._summary(user_text),
                    "tool_calls": [], "finish_reason": "stop"}
        user_text = str(messages[last_user].get("content") or "")
        lower = user_text.lower()
        for keywords, tool, args, intro in self.ROUTES:
            if any(k in lower for k in keywords):
                params = self._extract_params(user_text, tool, dict(args))
                self.step += 1
                return {"content": intro, "finish_reason": "tool_calls",
                        "tool_calls": [{"id": f"mock-{self.step}",
                                        "name": tool, "arguments": params}]}
        self.step += 1
        return {"content": self._fallback(user_text), "tool_calls": [],
                "finish_reason": "stop"}

    @staticmethod
    def _extract_params(user_text: str, tool: str, args: dict) -> dict:
        """从中文自然语言中提取孔号、元素、品位阈值、任务名等参数。"""
        el_m = re.search(r"(?<![A-Za-z])(Mo|Cu|Re|Au|Ag)(?![A-Za-z])",
                         user_text, flags=re.I)
        el = el_m.group(1).capitalize() if el_m else None
        if tool == "query_drillhole":
            hm = re.search(r"\b((?:DH|CKR)[-_ ]?(\d+))\b", user_text, flags=re.I)
            if hm:
                prefix = "DH" if hm.group(1).upper().startswith("DH") else "CKR"
                args["hole_id"] = f"{prefix}-{int(hm.group(2)):03d}"
        elif tool == "filter_blocks":
            if el:
                args["element"] = el
            gm = re.search(r"(?:大于|超过|>=?|大于等于)\s*(\d+(?:\.\d+)?)", user_text)
            lm = re.search(r"(?:小于|低于|<=?)\s*(\d+(?:\.\d+)?)", user_text)
            if gm:
                args["min_grade"] = float(gm.group(1))
            if lm:
                args["max_grade"] = float(lm.group(1))
        elif tool == "run_model_update":
            t = "trajectory"
            if "一键" in user_text or "全部" in user_text or "全流程" in user_text:
                t = "chain"
            elif "地质" in user_text and "结构" in user_text:
                t = "geological_model"
            elif "矿化域" in user_text or "矿体" in user_text:
                t = "domains"
            elif "估值" in user_text:
                t = "grade_estimation"
            elif "块体模型" in user_text and "轨迹" not in user_text:
                t = "block_model"
            args["task"] = t
        elif tool == "generate_section":
            axis = "Y"
            if re.search(r"\bZ\b", user_text):
                axis = "Z"
            elif re.search(r"\bX\b", user_text):
                axis = "X"
            args["axis"] = axis
            args["position"] = -250.0 if axis == "Z" else 500.0
            pm = re.search(r"(?:位置|坐标|at)\s*(\d+(?:\.\d+)?)", user_text)
            if pm:
                args["position"] = float(pm.group(1))
        elif tool == "show_block_model" and el:
            args["color_by"] = f"grade_{el}"
        elif tool == "export_analysis_report" and el:
            args["element"] = el
        return {k: v for k, v in args.items() if not k.startswith("_")}

    @staticmethod
    def _summary(user_text: str) -> str:
        return ("已根据当前项目数据完成查询（合成数据演示）。"
                "结果见上方消息；如需三维展示可点击“定位”按钮，"
                "或继续描述下一步操作。")

    @staticmethod
    def _fallback(user_text: str) -> str:
        return (
            "（演示模式）我支持：钻孔查询（如“显示 DH-003”）、块体筛选"
            "（如“Mo 大于 0.1% 的块体”）、模型版本对比、接入批次 QA/QC、"
            "模型更新（需确认）、任务进度查询、边界品位资源汇总与技术报告"
            "生成。请用这些场景提问。"
        )


def make_provider(config: AIConfig):
    if config.provider == "mock":
        return MockProvider(config)
    return OpenAICompatProvider(config)
