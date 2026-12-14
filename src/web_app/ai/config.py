"""AI 模型接入配置（Phase 4.3）。

API Key 只保存在本地环境变量或项目根目录 `.env`（Git 已忽略），
永不进入前端 state、永不提交 GitHub。

优先级：环境变量 > 项目根目录 .env > config/ai_provider.env。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

ENV_PREFIX = "GEOLAB_AI_"

# 预置 Provider（仅 Base URL 与默认模型名建议，不含任何密钥）
PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "note": "OpenAI 官方 API",
    },
    "kimi": {
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-32k",
        "note": "月之暗面 Kimi",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "note": "DeepSeek",
    },
    "glm": {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-flash",
        "note": "智谱 GLM",
    },
    "doubao": {
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_model": "doubao-seed-1-6-250615",
        "note": "火山方舟（豆包）",
    },
    "mock": {
        "base_url": "",
        "default_model": "mock-assistant",
        "note": "本地演示模式：脚本化回复，不调用任何外部模型",
    },
}


@dataclass
class AIConfig:
    provider: str = "mock"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: float = 120.0
    max_tool_rounds: int = 8
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        """是否具备真实模型调用条件（mock 模式始终可用）。"""
        if self.provider == "mock":
            return True
        return bool(self.api_key and self.base_url and self.model)

    def safe_summary(self) -> dict[str, Any]:
        """浏览器可见摘要（不含 API Key）。"""
        preset = PROVIDER_PRESETS.get(self.provider, {})
        return {
            "provider": self.provider,
            "base_url": self.base_url or preset.get("base_url", ""),
            "model": self.model or preset.get("default_model", ""),
            "configured": self.configured,
            "note": preset.get("note", "自定义 OpenAI 兼容服务"),
            "key_source": ("环境变量/本地 .env" if self.api_key else "未配置"),
        }


def _read_env_file(path: Path) -> dict[str, str]:
    """极简 .env 解析（KEY=VALUE，支持 # 注释；不新增第三方依赖）。"""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            out[key] = value
    return out


def load_ai_config(root: str | Path) -> AIConfig:
    """按优先级合并环境变量与 .env 文件。"""
    root = Path(root)
    merged: dict[str, str] = {}
    # 低优先级 → 高优先级
    for path in (root / "config" / "ai_provider.env", root / ".env"):
        merged.update(_read_env_file(path))
    merged.update({k: v for k, v in os.environ.items() if v})

    def _get(name: str) -> str:
        return merged.get(ENV_PREFIX + name, merged.get(name, ""))

    provider = (_get("PROVIDER") or "mock").strip().lower()
    preset = PROVIDER_PRESETS.get(provider, {})
    base_url = _get("BASE_URL").strip() or preset.get("base_url", "")
    model = _get("MODEL").strip() or preset.get("default_model", "")
    api_key = _get("API_KEY").strip()
    try:
        timeout = float(_get("TIMEOUT") or 120.0)
    except ValueError:
        timeout = 120.0
    try:
        rounds = int(_get("MAX_TOOL_ROUNDS") or 8)
    except ValueError:
        rounds = 8
    return AIConfig(provider=provider, base_url=base_url, api_key=api_key,
                    model=model, timeout_seconds=timeout,
                    max_tool_rounds=max(1, min(rounds, 20)))
