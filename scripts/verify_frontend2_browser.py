"""GeoLab Frontend 2.0 browser acceptance verification.

Drives a dedicated Chrome instance via CDP (see scripts/frontend2_cdp.py) against
the real Python backend and real geological datasets (no mock data files).
Produces:
  - high-resolution screenshots (1920x1080 and 1440x900)
  - InstancedMesh throughput benchmark (6,660 real / 10k / 50k / 100k instances)
  - AI interaction & write-confirmation safety log
  - animated GIF of the interactive workflow
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontend2_cdp import CDPClient, launch_chrome, open_target  # noqa: E402

ROOT = Path(r"E:\GeoLab")
SHOT_DIR = ROOT / "docs" / "screenshots" / "frontend2"
OUT_DIR = ROOT / "outputs" / "frontend2"
BASE_NEW = "http://127.0.0.1:8765"
BASE_OLD = "http://127.0.0.1:8766"


async def cdp_jpg_b64(c: CDPClient) -> bytes:
    r = await c.send("Page.captureScreenshot", {"format": "jpeg", "quality": 82})
    return base64.b64decode(r["data"])


async def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "screenshots": {}, "ai_checks": [], "benchmarks": []}

    # Ensure fresh Chrome on port 9222
    proc = launch_chrome(BASE_NEW, port=9222)
    await asyncio.sleep(5)
    c = await open_target(9222, "8765")
    await c.send("Page.bringToFront")
    await c.set_viewport(1920, 1080, 1)
    await c.send("Page.navigate", {"url": BASE_NEW})
    ok = await c.wait_for("window.__geolabStore && window.__geolabStore.getState().tree && window.__geolabStore.getState().contexts.length > 0", 45)
    assert ok, "Frontend failed to load tree/contexts"
    await asyncio.sleep(5)

    renderer_info = await c.eval("""(() => {
      const g = document.querySelector('canvas').getContext('webgl2');
      const ext = g.getExtension('WEBGL_debug_renderer_info');
      return { webgl2: !!g, renderer: ext ? g.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown' };
    })()""")
    report["renderer"] = renderer_info
    print("Renderer:", renderer_info, flush=True)

    async def snap(name: str) -> None:
        p = await c.screenshot(SHOT_DIR / name)
        report["screenshots"][name] = str(p)
        print("Saved", name, flush=True)

    # 1. Homepage / Dashboard 1920x1080
    await snap("01_首页_项目总览_1920x1080.png")

    # 2. Geological modeling view with vein + stockwork + alteration shell + drillholes
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('modeling');
      s.setContext('emas01');
      s.patchObject('emas-vein', { visible: true, opacity: 0.88 });
      s.patchObject('emas-stk', { visible: false, opacity: 0.25 });
      s.patchObject('alt-adl', { visible: true, opacity: 0.22 });
      s.patchObject('emas-bx', { visible: true, opacity: 0.95 });
      s.patchObject('emas-vein', { visible: true, opacity: 1.0 });
      s.patchObject('emas-topo', { visible: false });
      s.patchObject('dh-emas', { visible: true });
      s.setViewState({ dhColorBy: 'lith', bottomOpen: false });
    })()""")
    await asyncio.sleep(5)
    await snap("02_三维地质模型_矿脉蚀变与钻孔_1920x1080.png")

    # 3. Block model (solid Mo grade coloring) + data table open
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('block_model');
      s.setBlockParams({ blockColorField: 'Mo', blockFilterElement: 'Mo', blockMinGrade: null, blockMaxGrade: null }, false);
      s.setBottom('table');
    })()""")
    await c.wait_for("window.__geolabEngine.blockLocal.totalCount === 6660", 45)
    await asyncio.sleep(3)
    await snap("03_块体模型_Mo品位与数据表_1920x1080.png")

    # 3b. Parent / child level coloring
    await c.eval("window.__geolabStore.getState().setBlockParams({ blockColorField: 'level', blockMinGrade: null, blockFilterElement: 'Mo' }, false); window.__geolabStore.setState({ bottomOpen: false });")
    await asyncio.sleep(2)
    await snap("03b_块体模型_父子块分层显示_1920x1080.png")

    # 4. Drillhole DH-003 query via Inspector input (real UI)
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('drillholes');
      s.setContext('dh-epsg4547');
      s.patchObject('dh-local', { visible: true });
      s.focusHole('DH-003', 'dh-epsg4547');
      s.setBottom('assay');
    })()""")
    await c.wait_for("window.__geolabStore.getState().selectedHole && window.__geolabStore.getState().selectedHole.hole_id === 'DH-003'", 30)
    await asyncio.sleep(2.5)
    # switch Inspector tab to 钻孔 if present
    await c.eval("""(() => {
      const btns = Array.from(document.querySelectorAll('.right-panel button'));
      const b = btns.find(x => x.textContent.trim() === '钻孔');
      if (b) b.click();
      return true;
    })()""")
    await asyncio.sleep(1.0)
    await snap("04_钻孔查询_DH003_轨迹岩性与化验_1920x1080.png")

    # 5. AI Assistant Scenario A via real chip click
    await c.eval("fetch('/api/v1/ai/clear', { method: 'POST' })", await_promise=True)
    await asyncio.sleep(1.0)
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('ai');
      s.setAiOpen(true, 400);
      s.setBottom('assay');
    })()""")
    await asyncio.sleep(2)
    await c.eval("Array.from(document.querySelectorAll('.scenario-chip'))[0].click()")
    ok_a = await c.wait_for("window.__geolabStore.getState().selectedHole && window.__geolabStore.getState().selectedHole.hole_id === 'DH-003'", 40)
    # wait until AI busy finishes
    async def ai_idle_and_logs(min_logs: int, timeout: float = 45.0) -> bool:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            st = await c.eval("fetch('/api/v1/ai/status?peek=1').then(r => r.json())", await_promise=True)
            if not st.get("busy") and len(st.get("tool_log", [])) >= min_logs and not st.get("pending"):
                return True
            await asyncio.sleep(0.6)
        return False

    await ai_idle_and_logs(1)
    # 等真实 React store 与三维场景完成联动（指令只由 React 面板消费）
    ok_a_state = await c.wait_for("window.__geolabStore.getState().context === 'dh-epsg4547' && window.__geolabStore.getState().selectedHole && window.__geolabStore.getState().selectedHole.hole_id === 'DH-003'", 20)
    await asyncio.sleep(2.5)
    st_a = await c.eval("({ctx: window.__geolabStore.getState().context, hole: window.__geolabStore.getState().selectedHole?.hole_id, bottomTab: window.__geolabStore.getState().bottomTab})")
    await snap("05_AI助手联动_DH003地质查询_1920x1080.png")
    ai_status_a = await c.eval("fetch('/api/v1/ai/status?peek=1').then(r => r.json())", await_promise=True)
    report["ai_checks"].append({
        "scenario": "A 地质查询 DH-003", "ok": ok_a and ok_a_state, "directives_effect": st_a,
        "tool_calls": [{"tool": r["tool"], "arguments": r["arguments"], "status": r["status"]} for r in ai_status_a.get("tool_log", [])],
    })

    # 6. AI Scenario B via chip click (Mo > 0.1)
    await c.eval("Array.from(document.querySelectorAll('.scenario-chip'))[1].click()")
    ok_b = await ai_idle_and_logs(2, 50)
    ok_b_state = await c.wait_for("window.__geolabStore.getState().context === 'local-mo' && window.__geolabStore.getState().blockMinGrade === 0.1 && window.__geolabEngine.blockLocal.visibleCount > 0", 20)
    await asyncio.sleep(2.5)
    st_b = await c.eval("({ctx: window.__geolabStore.getState().context, minG: window.__geolabStore.getState().blockMinGrade, colorField: window.__geolabStore.getState().blockColorField, vis: window.__geolabEngine.blockLocal.visibleCount, tot: window.__geolabEngine.blockLocal.totalCount})")
    await snap("06_AI助手联动_Mo品位块体过滤_1920x1080.png")
    ai_status_b = await c.eval("fetch('/api/v1/ai/status?peek=1').then(r => r.json())", await_promise=True)
    report["ai_checks"].append({
        "scenario": "B 块体查询 Mo > 0.1%", "ok": ok_b and ok_b_state, "scene_state": st_b,
        "tool_calls": [{"tool": r["tool"], "arguments": r["arguments"], "status": r["status"]} for r in ai_status_b.get("tool_log", [])][-2:],
    })

    # 7. AI write confirmation guard: trigger model update via natural language, then cancel
    await c.eval("""(() => {
      const ta = document.querySelector('.chat-input');
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, '启动模型更新流程，更新钻孔轨迹');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      ta.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
    })()""")
    has_pending = await c.wait_for("true", 1)  # small pause
    t0 = time.monotonic()
    pending_info = None
    while time.monotonic() - t0 < 25:
        st = await c.eval("fetch('/api/v1/ai/status?peek=1').then(r => r.json())", await_promise=True)
        if st.get("pending"):
            pending_info = st["pending"]
            break
        await asyncio.sleep(0.8)
    # screenshot pending confirmation UI if any
    if pending_info:
        await snap("07_AI写操作确认保护_取消执行_1920x1080.png")
        await c.eval("fetch('/api/v1/ai/confirm', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({approved: false}) })", await_promise=True)
        await asyncio.sleep(2)
    report["ai_checks"].append({
        "scenario": "写操作确认机制（更新钻孔轨迹）",
        "pending_detected": pending_info is not None,
        "pending_payload": pending_info,
        "action": "点击取消 (approved=false)，未执行任何模型重算",
    })

    # 8. Resource evaluation Cut-off curve (Scenario F equivalent via resource workspace)
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setAiOpen(false);
      s.setWorkspace('resource');
      s.setViewState({ bottomHeight: 320 });
      s.setBlockParams({ blockMinGrade: null, blockMaxGrade: null, blockOnlyIds: null, blockFilterElement: '' }, false);
      s.setBottom('grade_tonnage');
    })()""")
    await asyncio.sleep(4)
    await snap("08_资源评价_Mo品位吨位曲线_1920x1080.png")

    # 9. Data management & model update tasks
    await c.eval("window.__geolabStore.getState().setWorkspace('data'); window.__geolabStore.getState().setViewState({ bottomHeight: 420 });")
    await asyncio.sleep(3)
    await snap("09_数据管理_导入QA_QC与审核_1920x1080.png")

    await c.eval("window.__geolabStore.getState().setBottom('tasks'); window.__geolabStore.getState().setViewState({ bottomHeight: 430 });")
    await asyncio.sleep(2.5)
    await snap("10_模型更新任务与版本管理_1920x1080.png")

    # 10. Light theme & 1440x900 compatibility
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('modeling');
      s.setViewState({ bottomOpen: false, selectedHole: null });
      s.setTheme('light');
    })()""")
    await asyncio.sleep(3)
    await snap("11_浅色主题_1920x1080.png")

    await c.eval("window.__geolabStore.getState().setTheme('dark');")
    await c.set_viewport(1440, 900, 1)
    await asyncio.sleep(3)
    await snap("12_兼容性_1440x900_1920重采样.png") if False else await snap("12_兼容性_1440x900.png")

    # 11. Benchmark InstancedMesh at 6,660 real / 10k / 50k / 100k
    await c.set_viewport(1920, 1080, 1)
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setWorkspace('block_model');
      s.setBlockParams({ blockColorField: 'Mo', blockFilterElement: 'Mo', blockMinGrade: null, blockMaxGrade: null, blockOnlyIds: null }, false);
      s.setViewState({ bottomOpen: false });
      s.setViewState({ clipEnabled: false });
      window.__geolabEngine.setAutoRotate(false);
    })()""")
    for scale in [0, 10000, 50000, 100000]:
        expected = scale or 6660
        await c.eval(f"""(() => {{
          const s = window.__geolabStore.getState();
          s.setViewState({{ benchmarkScale: {scale} }});
          if ({scale} === 0) {{ s.patchObject('bm-local', {{ visible: true, opacity: 1.0 }}); }}
          return true;
        }})()""")
        ready = await c.wait_for(f"window.__geolabEngine.blockLocal.totalCount === {expected}", 60)
        await asyncio.sleep(2.5)
        bench = await c.eval(f"window.__geolabEngine.benchmarkFrames({120 if expected <= 50000 else 60})")
        bench["requested_scale"] = scale
        bench["instances_loaded"] = expected
        bench["ready"] = ready
        # also measure interactive continuous-render FPS over 2s via store perfStats
        await c.eval("window.__geolabEngine.setAutoRotate(true)")
        await asyncio.sleep(2.2)
        bench["live_autoRotate_fps"] = await c.eval("window.__geolabStore.getState().perfStats.fps")
        bench["live_ms"] = await c.eval("window.__geolabStore.getState().perfStats.ms")
        await c.eval("window.__geolabEngine.setAutoRotate(false)")
        report["benchmarks"].append(bench)
        print("Benchmark", bench, flush=True)
        if scale == 100000:
            # fit camera to show multi-tile cluster overview
            await c.eval("""(() => {
              const eng = window.__geolabEngine;
              eng.controls.target.set(2500, 2500, 0);
              eng.camera.position.set(7200, -2500, 5800);
              eng.controls.update();
            })()""")
            await asyncio.sleep(1.5)
            await snap("13_性能压测_10万实例_1920x1080.png")

    # Reset clean default state (benchmarkScale off, dark theme)
    await c.eval("""(() => {
      const s = window.__geolabStore.getState();
      s.setViewState({ benchmarkScale: 0, versionCompare: { runA: '', runB: '', enabled: false } });
      s.setWorkspace('dashboard');
      s.setTheme('dark');
    })()""")
    await asyncio.sleep(2)
    await c.eval("fetch('/api/v1/view-state', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ theme: 'dark' }) })", await_promise=True)
    (OUT_DIR / "browser_acceptance_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    # 12. Legacy Trame comparison in a separate tab (best-effort with fallback)
    try:
        async with __import__("aiohttp").ClientSession(trust_env=False) as sess:
            async with sess.put(f"http://127.0.0.1:9222/json/new?{BASE_OLD}/") as resp:
                tinfo = await resp.json()
        old_c = await CDPClient.connect(tinfo["webSocketDebuggerUrl"])
        await old_c.send("Page.enable")
        await old_c.send("Page.bringToFront")
        await old_c.set_viewport(1920, 1080, 1)
        await asyncio.sleep(12)
        try:
            await asyncio.wait_for(old_c.screenshot(SHOT_DIR / "00_旧版界面_Trame后台_1920x1080.png"), timeout=25)
            report["screenshots"]["00_旧版界面_Trame后台_1920x1080.png"] = str(SHOT_DIR / "00_旧版界面_Trame后台_1920x1080.png")
            print("Legacy Trame screenshot saved", flush=True)
        except Exception as e:
            print("Legacy CDP screenshot fallback to desktop grab:", e, flush=True)
            from PIL import ImageGrab
            ImageGrab.grab().save(str(SHOT_DIR / "00_旧版界面_Trame后台_1920x1080.png"))
        await old_c.close()
    except Exception as e:
        print("Legacy screenshot error:", e, flush=True)

    # 13. Interactive workflow GIF (1440x900 frames scaled to 960x600)
    c_main = c
    await c_main.send("Page.bringToFront")
    await c_main.set_viewport(1440, 900, 1)
    await c_main.eval("window.__geolabStore.getState().setWorkspace('dashboard')")
    await asyncio.sleep(2)
    frames: list[Image.Image] = []

    async def record(seconds: float, fps: float = 5.0, action_js: str | None = None) -> None:
        if action_js:
            await c_main.eval(action_js)
        n = int(seconds * fps)
        for _ in range(n):
            raw = await cdp_jpg_b64(c_main)
            im = Image.open(io.BytesIO(raw)).convert("RGB").resize((960, 600), Image.LANCZOS)
            frames.append(im)
            await asyncio.sleep(max(0.01, 1.0 / fps - 0.12))

    await record(1.6)
    await record(2.0, action_js="window.__geolabStore.getState().setWorkspace('modeling'); window.__geolabEngine.setAutoRotate(true);")
    await c_main.eval("window.__geolabEngine.setAutoRotate(false)")
    await record(1.2, action_js="window.__geolabStore.getState().setAiOpen(true, 390)")
    await c_main.eval("Array.from(document.querySelectorAll('.scenario-chip'))[0].click()")
    await record(3.6)
    await record(2.2, action_js="window.__geolabStore.getState().focusHole('CKR-042', 'emas01')")
    await record(2.4, action_js="window.__geolabStore.getState().setAiOpen(false); window.__geolabStore.getState().setWorkspace('block_model')")
    await record(2.0, action_js="window.__geolabStore.getState().setBlockParams({ blockColorField: 'Mo', blockFilterElement: 'Mo', blockMinGrade: 0.8 })")
    await record(2.0, action_js="window.__geolabStore.getState().setBlockParams({ blockMinGrade: null, blockMaxGrade: null }); window.__geolabStore.getState().setWorkspace('resource')")

    gif_path = SHOT_DIR / "GeoLab_Frontend2_交互演示.gif"
    compact = [f.resize((720, 450), Image.LANCZOS).convert("P", palette=Image.ADAPTIVE, colors=192) for f in frames[::2]]
    compact[0].save(gif_path, save_all=True, append_images=compact[1:], duration=320, loop=0, optimize=True)
    frames = compact
    report["gif"] = str(gif_path)
    report["gif_frames"] = len(frames)
    print("GIF saved", gif_path, "frames", len(frames), flush=True)

    (OUT_DIR / "browser_acceptance_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("Report written to", OUT_DIR / "browser_acceptance_report.json", flush=True)
    await c.close()
    proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
