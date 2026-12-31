"""Minimal Chrome DevTools Protocol helper for GeoLab Frontend 2.0 verification.

Uses only Python stdlib + existing dependency ``aiohttp`` (already in GeoLab lockfile).
Launches a dedicated Chrome instance with an isolated profile directory so user
browser sessions are never touched.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import aiohttp

CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


class CDPClient:
    def __init__(self, ws: aiohttp.ClientWebSocketResponse):
        self.ws = ws
        self._id = 0
        self.events: list[dict[str, Any]] = []

    @classmethod
    async def connect(cls, ws_url: str) -> "CDPClient":
        sess = aiohttp.ClientSession(trust_env=False)
        ws = await sess.ws_connect(ws_url, max_msg_size=64 * 1024 * 1024)
        c = cls(ws)
        c._session = sess  # type: ignore[attr-defined]
        return c

    async def close(self) -> None:
        await self.ws.close()
        await self._session.close()  # type: ignore[attr-defined]

    async def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 90.0) -> dict[str, Any]:
        self._id += 1
        mid = self._id
        await self.ws.send_json({"id": mid, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP timeout waiting for {method}")
            msg = await asyncio.wait_for(self.ws.receive(), timeout=rem)
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            if data.get("id") == mid:
                if "error" in data:
                    raise RuntimeError(f"CDP error {method}: {data['error']}")
                return data.get("result", {})
            self.events.append(data)

    async def eval(self, expr: str, await_promise: bool = False) -> Any:
        r = await self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True,
            "awaitPromise": await_promise, "userGesture": True,
        })
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS exception: {json.dumps(r['exceptionDetails'], ensure_ascii=False)[:600]}\nExpr: {expr[:200]}")
        return r.get("result", {}).get("value")

    async def set_viewport(self, width: int, height: int, scale: float = 1.0) -> None:
        await self.send("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": scale, "mobile": False,
        })

    async def screenshot(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        r = await self.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        path.write_bytes(base64.b64decode(r["data"]))
        return path

    async def wait_for(self, predicate_js: str, timeout: float = 45.0, interval: float = 0.5) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if await self.eval(f"Boolean({predicate_js})"):
                    return True
            except Exception:
                pass
            await asyncio.sleep(interval)
        return False


async def open_target(port: int = 9222, url_substr: str | None = None) -> CDPClient:
    async with aiohttp.ClientSession(trust_env=False) as sess:
        async with sess.get(f"http://127.0.0.1:{port}/json") as resp:
            targets = await resp.json()
    pages = [t for t in targets if t.get("type") == "page"]
    chosen = None
    if url_substr:
        chosen = next((t for t in pages if url_substr in t.get("url", "")), None)
    if chosen is None:
        chosen = pages[0]
    c = await CDPClient.connect(chosen["webSocketDebuggerUrl"])
    await c.send("Page.enable")
    await c.send("Runtime.enable")
    return c


def launch_chrome(url: str = "about:blank", port: int = 9222,
                  profile_dir: str = r"E:\GeoLab\outputs\frontend2\chrome-profile") -> subprocess.Popen:
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    proc = subprocess.Popen([
        CHROME_EXE,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run", "--no-default-browser-check",
        "--disable-features=Translate",
        "--window-size=1920,1080", "--window-position=0,0",
        "--force-device-scale-factor=1",
        "--use-gl=angle", "--enable-gpu-rasterization",
        url,
    ], env=env)
    return proc
