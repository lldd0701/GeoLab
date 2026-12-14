"""Phase 4.2 Web 界面截图：CDP（Chrome DevTools Protocol）驱动 Edge headless。

用法：
  python scripts/screenshot_cdp.py <out_dir>
依赖：aiohttp（trame 依赖链已含）。Edge 用 --remote-debugging-port=9223。
"""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

import aiohttp

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DEBUG_PORT = 9222
APP_URL = "http://127.0.0.1:8765/"
W, H = 1920, 1080

VIEWS = [
    ("dashboard", "Dashboard"),
    ("geological", "3D 地质模型"),
    ("block", "Block Model"),
    ("resource", "Resource Evaluation"),
    ("drillholes", "Drillhole Data"),
    ("ingestion", "Data Ingestion"),
    ("model_update", "Model Updates"),
]


class CDP:
    def __init__(self, ws_url: str):
        self.ws_url = ws_url
        self.ws = None
        self.mid = 0
        self.session = None

    async def connect(self):
        self.session = aiohttp.ClientSession()
        self.ws = await self.session.ws_connect(self.ws_url, max_msg_size=0)
        await self.call("Runtime.enable")
        await self.call("Page.enable")

    async def close(self):
        if self.ws:
            await self.ws.close()
        if self.session:
            await self.session.close()

    async def call(self, method: str, params: dict | None = None,
                   timeout: float = 60.0):
        self.mid += 1
        await self.ws.send_json({"id": self.mid, "method": method,
                                 "params": params or {}})
        while True:
            msg = await self.ws.receive_json(timeout=timeout)
            if msg.get("id") == self.mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def eval(self, expr: str):
        res = await self.call("Runtime.evaluate", {
            "expression": expr, "returnByValue": True})
        return res.get("result", {}).get("value")

    async def screenshot(self, path: Path):
        res = await self.call("Page.captureScreenshot",
                              {"format": "png", "captureBeyondViewport": False})
        data = base64.b64decode(res["data"])
        path.write_bytes(data)
        print("shot:", path, len(data), flush=True)


async def wait_ready(cdp: CDP, tries: int = 60):
    for _ in range(tries):
        v = await cdp.eval(
            "!!(window.trame && document.querySelector('.v-application') "
            "&& !document.querySelector('trame-loading'))")
        if v:
            return True
        await asyncio.sleep(1)
    return False


async def click_menu(cdp: CDP, label: str):
    js = (
        "(() => { const btns = document.querySelectorAll('button, .v-list-item');"
        " for (const b of btns) { if (b.innerText && "
        "b.innerText.includes('%s')) { b.click(); return true; } }"
        " return false; })()" % label
    )
    return await cdp.eval(js)


async def main(out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as s:
        page = None
        for _ in range(8):
            try:
                async with s.get(f"http://127.0.0.1:{DEBUG_PORT}/json"
                                 ) as resp:
                    targets = await resp.json()
                    page = next(t for t in targets
                                if t.get("type") == "page")
                    break
            except Exception:
                await asyncio.sleep(1)
        if page is None:
            # 端口未开：启动 Edge headless
            subprocess.Popen(
                [EDGE, "--headless=new",
                 f"--remote-debugging-port={DEBUG_PORT}",
                 "--disable-gpu", "--hide-scrollbars",
                 f"--window-size={W},{H}",
                 f"--user-data-dir={out_dir / 'edge_profile'}", APP_URL],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(60):
                try:
                    async with s.get(
                            f"http://127.0.0.1:{DEBUG_PORT}/json") as resp:
                        targets = await resp.json()
                        page = next(t for t in targets
                                    if t.get("type") == "page")
                        break
                except Exception:
                    await asyncio.sleep(1)
            else:
                raise RuntimeError("Edge DevTools 未就绪")

    cdp = CDP(page["webSocketDebuggerUrl"])
    await cdp.connect()
    await cdp.call("Emulation.setDeviceMetricsOverride",
                   {"width": W, "height": H, "deviceScaleFactor": 1,
                    "mobile": False})
    await cdp.call("Page.navigate", {"url": APP_URL})
    if not await wait_ready(cdp):
        raise RuntimeError("页面未就绪（Vue 未挂载）")
    await asyncio.sleep(3)

    # 默认首页
    await cdp.screenshot(out_dir / "01_dashboard.png")
    for key, label in VIEWS[1:]:
        ok = await click_menu(cdp, label)
        if not ok:
            print("menu not found:", label, flush=True)
            continue
        await asyncio.sleep(6)
        await cdp.screenshot(out_dir / f"{key}.png")
    await cdp.close()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
