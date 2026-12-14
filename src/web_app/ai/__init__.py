"""GeoLab AI 助手模块（Phase 4.3）。

子模块：
- config:   AIConfig 加载与 Provider 预置（env > .env > config 目录）
- provider: OpenAI 兼容 Provider + Mock 演示 Provider
- schemas:  OpenAI function calling JSON Schema（16 个注册工具）
- tools:    8 个 AI 工具 handler（复用既有引擎，不重写算法）
- assistant: 对话循环 / 确认机制 / 异步任务 / 持久化
- scene:    AI 三维截图与视图联动
- demo:     场景 A–G 离线演示（mock provider）
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from web_app.ai.assistant import AssistantService, ToolCallRecord
from web_app.ai.config import AIConfig, PROVIDER_PRESETS, load_ai_config
from web_app.ai.provider import MockProvider, OpenAICompatProvider, ProviderError
from web_app.ai.scene import AssistantScene
from web_app.ai.tools import (CONFIRM_TOOLS, LONG_RUNNING_TOOLS,
                              register_ai_tools)

__all__ = [
    "AIConfig", "PROVIDER_PRESETS", "load_ai_config",
    "OpenAICompatProvider", "MockProvider", "ProviderError",
    "AssistantService", "ToolCallRecord", "AssistantScene",
    "register_ai_tools", "CONFIRM_TOOLS", "LONG_RUNNING_TOOLS",
]
