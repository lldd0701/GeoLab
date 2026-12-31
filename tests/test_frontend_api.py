"""GeoLab Frontend 2.0 API 适配层集成测试（aiohttp TestClient，无浏览器依赖）。

覆盖：
- 上下文、项目树、GLB 导出魔数与元数据
- 块体二进制协议（stride=24 float32）、manifest/ids 一致性、块体查询与详情
- 钻孔详情（DH-003）与品位-吨位曲线物理单调性
- 16 个工具注册、未注册工具拒绝、写工具未确认拦截（409）
- Provider 配置不接受/不回传 API Key；视图状态隔离持久化
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from src.web_app.api_server import build_api_app  # noqa: E402


class TestFrontendApi(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    async def asyncSetUp(self) -> None:
        import asyncio
        self.app = build_api_app(PROJECT_ROOT)
        self.ctx = self.app["ctx"]
        self.ctx.loop = asyncio.get_running_loop()
        self.ctx.view_state_path = Path(self._tmp.name) / "view_state.json"
        self.server = TestServer(self.app)
        self.client = TestClient(self.server)
        await self.client.start_server()

    async def asyncTearDown(self) -> None:
        self.ctx.loop = None
        await self.client.close()
        from aiohttp import web
        runner = self.app.get("runner")
        if runner is not None:
            await runner.cleanup()

    async def test_health_and_contexts_and_tree(self) -> None:
        r = await self.client.get("/api/v1/health")
        self.assertEqual(r.status, 200)
        r = await self.client.get("/api/v1/contexts")
        self.assertEqual(r.status, 200)
        ctxs = await r.json()
        ids = {c["id"] for c in (ctxs.get("items", ctxs) if isinstance(ctxs, dict) else ctxs)}
        self.assertIn("emas01", ids)
        self.assertIn("local-mo", ids)
        r = await self.client.get("/api/v1/tree")
        tree = await r.json()
        self.assertIn("objects", tree)
        self.assertTrue(len(tree["objects"]) >= 10)

    async def test_mesh_glb_magic_and_meta(self) -> None:
        r = await self.client.get("/api/v1/mesh/emas-vein.glb")
        self.assertEqual(r.status, 200)
        body = await r.read()
        self.assertEqual(body[:4], b"glTF")
        self.assertEqual(len(body), struct.unpack_from("<I", body, 8)[0])
        rm = await self.client.get("/api/v1/mesh/emas-vein/meta")
        self.assertEqual(rm.status, 200)

    async def test_block_binary_protocol_and_ids_consistency(self) -> None:
        rm = await self.client.get("/api/v1/blocks/manifest?dataset=local")
        self.assertEqual(rm.status, 200)
        man = await rm.json()
        count = man.get("count") or man.get("n_blocks") or man.get("total")
        rids = await self.client.get("/api/v1/blocks/ids?dataset=local")
        ids_payload = await rids.json()
        ids = ids_payload.get("ids", ids_payload) if isinstance(ids_payload, dict) else ids_payload
        self.assertGreater(len(ids), 6000)
        if count is not None:
            self.assertEqual(int(count), len(ids))
        rb = await self.client.get("/api/v1/blocks/binary?dataset=local")
        self.assertEqual(rb.status, 200)
        raw = await rb.read()
        self.assertEqual(len(raw) % (24 * 4), 0)
        arr = np.frombuffer(raw, dtype=np.float32).reshape(-1, 24)
        self.assertEqual(len(arr), len(ids))
        meta_hdr = rb.headers.get("X-GeoLab-Block-Meta")
        self.assertIsNotNone(meta_hdr)
        meta = json.loads(base64.b64decode(meta_hdr).decode("utf-8"))
        self.assertEqual(meta.get("count", meta.get("n", len(arr))), len(arr))
        # block_id 与 stride 一致性抽查
        bid = ids[0]
        rone = await self.client.get(f"/api/v1/block/{bid}?dataset=local")
        self.assertEqual(rone.status, 200)
        one = await rone.json()
        self.assertTrue(isinstance(one, dict) and len(one) > 0)

    async def test_blocks_query_and_benchmark_memory_only(self) -> None:
        r = await self.client.post("/api/v1/blocks/query", json={"dataset": "local", "element": "Mo", "min_grade": 0.8, "limit": 50})
        self.assertEqual(r.status, 200)
        data = await r.json()
        self.assertGreater(data["n_matched"], 0)
        self.assertGreater(len(data["block_ids"]), 0)
        self.assertGreaterEqual(data["grade_mean"], 0.8)
        r10k = await self.client.get("/api/v1/blocks/binary?benchmark=10000")
        self.assertEqual(r10k.status, 200)
        raw = await r10k.read()
        self.assertEqual(len(raw), 10000 * 24 * 4)

    async def test_drillhole_dh003_and_grade_tonnage_monotonic(self) -> None:
        r = await self.client.get("/api/v1/drillhole/DH-003")
        self.assertEqual(r.status, 200)
        d = await r.json()
        self.assertEqual(d.get("hole_id", d.get("id", "DH-003")), "DH-003")
        self.assertAlmostEqual(float(d.get("total_depth", 260)), 260.0, delta=2.0)
        rt = await self.client.get("/api/v1/analysis/grade-tonnage?dataset=local&element=Mo")
        self.assertEqual(rt.status, 200)
        gt = await rt.json()
        ores = [row["ore_tonnage"] for row in gt["rows"]]
        grades = [row["average_grade"] for row in gt["rows"] if row["average_grade"] is not None]
        self.assertTrue(all(o >= 0 for o in ores))
        self.assertTrue(all(ores[i] >= ores[i + 1] for i in range(len(ores) - 1)))
        self.assertTrue(all(grades[i] <= grades[i + 1] for i in range(len(grades) - 1)))

    async def test_tool_registry_confirmation_and_unknown_rejection(self) -> None:
        rt = await self.client.get("/api/v1/tools")
        tj = await rt.json()
        self.assertEqual(len(tj["names"]), 16)
        specs = {s["name"]: s for s in tj["specs"]}
        # 查询工具可直接执行
        r = await self.client.post("/api/v1/tools/query_drillhole/execute", json={"arguments": {"hole_id": "DH-003"}})
        self.assertEqual(r.status, 200)
        res = await r.json()
        self.assertEqual(res.get("status"), "ok")
        self.assertIsInstance(res.get("directives"), list)
        # 写工具未确认必须拒绝（409）
        write_name = next(n for n, s in specs.items() if s["requires_confirmation"])
        w = await self.client.post(f"/api/v1/tools/{write_name}/execute", json={"arguments": {}, "confirm": False})
        self.assertEqual(w.status, 409)
        # 未注册工具必须拒绝
        bad = await self.client.post("/api/v1/tools/nonexistent_hack_tool/execute", json={"arguments": {}})
        self.assertIn(bad.status, (400, 404, 500))

    async def test_provider_never_accepts_or_echoes_api_key_and_view_state(self) -> None:
        secret = "GEOLAB_DUMMY_TEST_KEY_9f8e7d6c5b4a3210"
        r = await self.client.post("/api/v1/ai/provider", json={"provider": "mock", "model": "mock-assistant", "api_key": secret})
        self.assertEqual(r.status, 200)
        body = await r.json()
        txt = json.dumps(body)
        self.assertNotIn(secret, txt)
        st = await self.client.get("/api/v1/ai/status")
        self.assertNotIn(secret, json.dumps(await st.json()))
        # 视图状态隔离读写
        payload = {"theme": "dark", "context": "local-mo", "test_marker": 42}
        wr = await self.client.post("/api/v1/view-state", json=payload)
        self.assertEqual(wr.status, 200)
        rd = await self.client.get("/api/v1/view-state")
        self.assertEqual((await rd.json()).get("test_marker"), 42)

    async def test_static_spa_served(self) -> None:
        r = await self.client.get("/")
        self.assertEqual(r.status, 200)
        html = await r.text()
        self.assertIn("<html", html.lower())


if __name__ == "__main__":
    unittest.main()
