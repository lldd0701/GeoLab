"""AI 助手离线演示（Phase 4.3）：场景 A–G 端到端对话演示。

在真实项目数据（E:\\GeoLab）上，用 MockProvider 逐场景执行对话循环，
输出工具调用记录与三维截图；不依赖外部模型与网络、不修改项目数据
（场景 D/E 的“修改类”工具只演示确认流程，确认后提交的任务会在
ModelUpdateService 后台执行——演示默认对 E 场景点“取消”，避免真实重算）。

用法（在 E:\\GeoLab 下）：
    .venv\\Scripts\\python.exe -m src.web_app.ai.demo
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SRC = PROJECT_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from web_app.ai import AssistantScene, AssistantService  # noqa: E402
from web_app.ingestion_service import IngestionService  # noqa: E402
from web_app.model_update_service import ModelUpdateService  # noqa: E402
from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import AppState  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402

SCENARIOS = {
    "A": "显示 DH-001，查看其轨迹、岩性和 Mo 化验曲线。",
    "B": "显示 Mo 品位大于 0.1% 的块体，按品位着色。",
    "C": "对比更新前后的块体模型，显示新增、减少和品位变化区域。",
    "D": "检查指定新钻孔批次，展示 QA/QC 结果。",
    "E": "更新钻孔轨迹。",
    "F": "改变 Mo Cut-off，重新生成吨位品位曲线。",
    "G": "根据当前模型生成项目技术分析报告。",
}


def _wait(pred, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return False


def main() -> None:
    root = PROJECT_ROOT
    print(f"== GeoLab AI Assistant 演示（mock provider，离线）==\n项目: {root}")

    service = ProjectService(root)
    state = AppState(root=root, service=service, tools=ToolRegistry(),
                     ingestion=IngestionService(root),
                     model_updates=ModelUpdateService(root))
    state.ai_scene = AssistantScene(service, root / "outputs" / "renders")
    asst = AssistantService(root, state.tools, state)

    print("Provider:", json.dumps(asst.provider_summary(),
                                  ensure_ascii=False))
    print()

    for key, text in SCENARIOS.items():
        print(f"--- 场景 {key}: {text}")
        asst.submit(text)
        _wait(lambda: not asst.busy and asst.pending is None or asst.pending,
              timeout=45)
        if asst.pending:
            name = asst.pending["name"]
            if key == "E":  # 演示：修改类操作按用户确认流程走「取消」
                print(f"   [需确认工具 {name}] 演示选择: 取消")
                asst.confirm(False)
            else:
                print(f"   [需确认工具 {name}] 演示选择: 确认")
                asst.confirm(True)
            _wait(lambda: not asst.busy, timeout=60)
        _wait(lambda: not asst.busy, timeout=60)
        for rec in asst.tool_log[-3:]:
            print(f"   ▶ {rec.tool}{json.dumps(rec.arguments, ensure_ascii=False)}"
                  f" -> {rec.status} {rec.note}")
        last = next((e for e in reversed(asst._history)
                     if e["kind"] == "assistant"), None)
        if last:
            import html as _h
            print(f"   ● 助手: {_h.unescape(last['html'])[:110]}")
        print()

    print("== 工具调用记录 ==")
    for r in asst.tool_log:
        print(f"- [{r.at}] {r.tool} {r.status} "
              f"{json.dumps(r.arguments, ensure_ascii=False)}")
    print(f"\n共 {len(asst.tool_log)} 次工具调用，已持久化到 "
          f"outputs/reports/ai/tool_calls.json")
    print("三维截图目录: outputs/renders/phase43_ai/")


if __name__ == "__main__":
    main()
