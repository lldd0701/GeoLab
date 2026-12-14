"""Drillhole 页交互演示：开启新旧对比 + 切换基线版本截图。"""
import asyncio
import base64
import sys
from pathlib import Path

import aiohttp

OUT = Path(r"E:\GeoLab\outputs\renders\phase42_web")


class CDP:
    def __init__(self, ws_url):
        self.ws_url = ws_url
        self.ws = None
        self.mid = 0

    async def __aenter__(self):
        self.session = aiohttp.ClientSession()
        self.ws = await self.session.ws_connect(self.ws_url, max_msg_size=0)
        return self

    async def __aexit__(self, *a):
        if self.ws:
            await self.ws.close()
        if self.session:
            await self.session.close()

    async def call(self, method, params=None, timeout=60.0):
        self.mid += 1
        await self.ws.send_json({"id": self.mid, "method": method,
                                 "params": params or {}})
        while True:
            msg = await self.ws.receive_json(timeout=timeout)
            if msg.get("id") == self.mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def eval(self, expr):
        res = await self.call("Runtime.evaluate",
                              {"expression": expr, "returnByValue": True})
        return res.get("result", {}).get("value")

    async def mouse_click(self, expr_for_rect):
        """对 expr_for_rect 返回的元素中心做真实鼠标点击（VSelect 需要）。"""
        rect = await self.eval(expr_for_rect)
        import json as _json
        try:
            x, y = _json.loads(rect)["x"], _json.loads(rect)["y"]
        except Exception:
            return False
        for typ in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent",
                            {"type": typ, "x": x, "y": y, "button": "left",
                             "clickCount": 1})
        return True

    async def shot(self, name):
        res = await self.call("Page.captureScreenshot", {"format": "png"})
        (OUT / name).write_bytes(base64.b64decode(res["data"]))
        print("shot:", name)


async def main():
    async with aiohttp.ClientSession() as s:
        async with s.get("http://127.0.0.1:9222/json/list") as r:
            pages = [t for t in await r.json() if t.get("type") == "page"]
    async with CDP(pages[0]["webSocketDebuggerUrl"]) as cdp:
        await cdp.call("Runtime.enable")
        await cdp.call("Page.enable")
        await cdp.call("Page.navigate",
                       {"url": "http://127.0.0.1:8765/?view=drillholes"})
        await asyncio.sleep(12)
        # 点击 Drillhole Data 菜单（确保进入页面）
        ok = await cdp.eval(
            "(() => { const items = document.querySelectorAll('.v-list-item');"
            " for (const b of items) { if (b.innerText.includes('Drillhole Data'))"
            " { b.click(); return true; } } return false; })()")
        print("menu click:", ok)
        await asyncio.sleep(8)
        # 点击“新旧钻孔空间位置对比”复选框
        ok = await cdp.eval(
            "(() => { const els = document.querySelectorAll('.v-selection-control');"
            " for (const c of els) { if (c.innerText.includes('对比')) {"
            " const i = c.querySelector('input'); if (i) { i.click(); return true; }"
            " } } return false; })()")
        print("checkbox click:", ok)
        await asyncio.sleep(6)
        await cdp.shot("drillholes_compare.png")
        # 切换版本到 BASELINE-FIXTURES：真实鼠标点击打开下拉，选中基线项
        ok = await cdp.mouse_click(
            "(() => { const els = document.querySelectorAll('.v-field');"
            " for (const c of els) { if (c.innerText.includes('版本 run_id')) {"
            " const r = c.getBoundingClientRect();"
            " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2}); } }"
            " return 'NONE'; })()")
        print("select open:", ok)
        await asyncio.sleep(3)
        ok = await cdp.eval(
            "(() => { const items = document.querySelectorAll('.v-overlay__content .v-list-item');"
            " for (const b of items) { if (b.innerText.includes('BASELINE-FIXTURES'))"
            " { b.click(); return true; } } return false; })()")
        print("baseline click:", ok)
        await asyncio.sleep(8)
        await cdp.shot("drillholes_baseline.png")


asyncio.run(main())
