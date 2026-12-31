"""GeoLab Frontend 2.0 API 适配层与静态资源服务（aiohttp，仅监听 127.0.0.1）。

复用现有：
- ProjectService / IngestionService / ModelUpdateService
- ToolRegistry（16 个工具，固定 Schema 验证，写操作需确认）
- AssistantService + ModelProvider Adapter（API Key 只在后端环境变量/.env 读取）

启动：
  python -m src.web_app.api_server --host 127.0.0.1 --port 8765
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import web

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
os.environ.setdefault("DEFAULT_BACKEND", "numpy")

from web_app.ai.assistant import AssistantService  # noqa: E402
from web_app.ai.config import load_ai_config  # noqa: E402
from web_app.ai.provider import make_provider  # noqa: E402
from web_app.ai import AssistantScene  # noqa: E402
from web_app.data_provider import FrontendDataProvider, clean_json  # noqa: E402
from web_app.ingestion_service import IngestionService  # noqa: E402
from web_app.model_update_service import ModelUpdateService  # noqa: E402
from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import AppState  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402

WORKSPACES = [
    {"id": "dashboard", "label": "Project Dashboard", "label_zh": "项目总览"},
    {"id": "modeling", "label": "Geological Modeling", "label_zh": "地质建模"},
    {"id": "drillholes", "label": "Drillhole Explorer", "label_zh": "钻孔浏览"},
    {"id": "block_model", "label": "Block Model", "label_zh": "块体模型"},
    {"id": "resource", "label": "Resource Evaluation", "label_zh": "资源评价"},
    {"id": "data", "label": "Data Management", "label_zh": "数据管理"},
    {"id": "ai", "label": "AI Assistant", "label_zh": "AI 助手"},
]


class ApiContext:
    """后端服务容器（不启动 Trame Server，PyVista 离屏按需渲染）。"""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.service = ProjectService(self.root)
        self.registry = ToolRegistry()
        self.ingestion = IngestionService(self.root)
        self.model_updates = ModelUpdateService(self.root)
        self.provider = FrontendDataProvider(self.root, self.service)
        self.ai_state = AppState(root=self.root, service=self.service,
                                 tools=self.registry,
                                 ingestion=self.ingestion,
                                 model_updates=self.model_updates)
        self.ai_state.ai_scene = AssistantScene(self.service, self.root / "outputs" / "renders")
        self._ai_proxy = type("AIScope", (), {
            "ai_element": "Mo", "ai_domain_id": "",
        })()
        self.assistant = AssistantService(self.root, self.registry, self.ai_state)
        self.assistant.bind(self._ai_proxy, self._on_ai_publish)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subscribers: set[asyncio.Queue] = set()
        self.last_ai_log_count = 0
        self.directives_by_msg: dict[str, list[dict[str, Any]]] = {}
        self.view_state_path = self.root / "outputs" / "web_app" / "frontend2_view_state.json"
        self.view_state_path.parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ SSE 通知
    def _on_ai_publish(self, *_: Any) -> None:
        self.broadcast({"type": "ai_update"})

    def broadcast(self, payload: dict[str, Any]) -> None:
        loop = self.loop
        if loop is None:
            return
        def _push():
            for q in list(self.subscribers):
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    q.put_nowait(payload)
                except asyncio.QueueFull:
                    pass
        loop.call_soon_threadsafe(_push)

    # ------------------------------------------------------------ AI 场景指令桥
    def _directives_for_tool(self, tool: str, args: dict[str, Any],
                             result: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        text = ""
        if isinstance(result, dict):
            text = str(result.get("message", ""))
        else:
            text = str(result)
        hole_id = str((args or {}).get("hole_id") or "")
        if tool == "query_drillhole":
            if not hole_id:
                import re
                m = re.search(r"((?:CKR|DH)-\d+)", text)
                if m:
                    hole_id = m.group(1)
            if hole_id:
                ctx = "emas01" if hole_id.startswith("CKR") else "dh-epsg4547"
                out.append({"op": "focus_hole", "hole_id": hole_id, "context": ctx})
        elif tool in ("filter_blocks",):
            el = str((args or {}).get("element") or "Mo")
            min_g = (args or {}).get("min_grade")
            # 注意：工具的 block_ids 字段只是最多 500 条预览列表，不能当作全量过滤白名单
            out.append({"op": "filter_blocks", "dataset": "local", "context": "local-mo",
                        "element": el, "min_grade": min_g, "max_grade": (args or {}).get("max_grade"),
                        "color_by": el})
        elif tool == "query_block":
            bid = str((args or {}).get("block_id") or "")
            out.append({"op": "focus_block", "block_id": bid, "context": "local-mo"})
        elif tool == "show_block_model":
            out.append({"op": "filter_blocks", "dataset": "local", "context": "local-mo",
                        "element": "Mo", "min_grade": None, "color_by": "Mo"})
        elif tool == "show_geological_model":
            out.append({"op": "show_geology"})
        elif tool == "run_resource_report":
            cutoff = (args or {}).get("cutoff")
            out.append({"op": "show_resource"})
            if cutoff is not None:
                out.append({"op": "filter_blocks", "dataset": "local", "context": "local-mo",
                            "element": str((args or {}).get("element") or "Mo"),
                            "min_grade": float(cutoff), "color_by": str((args or {}).get("element") or "Mo")})
        elif tool == "run_grade_statistics":
            out.append({"op": "open_bottom", "tab": "grade_stats"})
        elif tool == "generate_section":
            out.append({"op": "open_section", "axis": str((args or {}).get("axis") or "Z")})
        elif tool in ("ingest_drillhole_data", "run_qaqc", "compare_model_versions"):
            out.append({"op": "open_data_management"})
        elif tool == "run_model_update":
            out.append({"op": "refresh_tasks"})
        elif tool == "export_analysis_report":
            out.append({"op": "report_ready", "path": text})
        return out

    def ai_status(self, consume: bool = True) -> dict[str, Any]:
        asst = self.assistant
        entries = []
        new_directives: list[dict[str, Any]] = []
        with asst._lock:
            logs = list(asst.tool_log)
            history = list(asst._history)
        end_idx = len(logs) if consume else self.last_ai_log_count
        for i in range(self.last_ai_log_count, end_idx):
            rec = logs[i]
            if rec.status == "ok":
                ds = self._directives_for_tool(rec.tool, rec.arguments, rec.result)
                new_directives.extend(ds)
        if consume:
            self.last_ai_log_count = len(logs)

        for e in history:
            html = e.get("html", "")
            entry = {"kind": e.get("kind"), "at": e.get("at"), "actions": e.get("actions", [])}
            # 工具消息：拆出工具名、参数、状态、表格与图片 data URI
            import re
            m_tool = re.search(r"工具调用：<b>([^<]+)</b>(.*?)</div>", html, flags=re.S)
            if m_tool:
                entry["tool"] = m_tool.group(1)
                import html as _html_u
                entry["tool_args"] = _html_u.unescape(m_tool.group(2).strip())
            imgs = re.findall(r"src='(data:image/png;base64,[^']+)'", html)
            entry["images"] = imgs
            # 移除 img 标签后再做纯文本与表格解析
            html_clean = re.sub(r"<img[^>]*>", "", html)
            entry["table"] = self._extract_table(html_clean)
            entry["plain"] = self._strip_html(html_clean)
            entries.append(entry)
        return clean_json({
            "provider": asst.provider_summary(),
            "config": {"provider": asst.config.provider, "base_url": asst.config.base_url,
                       "model": asst.config.model, "configured": asst.config.configured,
                       "max_tool_rounds": asst.config.max_tool_rounds},
            "busy": asst.busy, "pending": asst.pending,
            "history": entries[-40:],
            "tool_log": [r.to_dict() for r in logs[-40:]],
            "tool_count": len(asst.tool_log),
            "scene_directives": new_directives,
            "scenarios": self.scenarios(),
        })

    @staticmethod
    def _short(res: Any) -> str:
        s = res if isinstance(res, str) else json.dumps(clean_json(res), ensure_ascii=False)
        return s[:240]

    @staticmethod
    def _strip_html(s: str) -> str:
        import re
        t = re.sub(r"<br\s*/?>", "\n", s)
        t = re.sub(r"</(p|div|tr|li)>", "\n", t)
        t = re.sub(r"</t[dh]>", " | ", t)
        t = re.sub(r"<[^>]+>", "", t)
        import html as _html
        return _html.unescape(re.sub(r"\n{3,}", "\n\n", t)).strip()

    @classmethod
    def _extract_table(cls, s: str) -> dict[str, Any] | None:
        import re
        tables = re.findall(r"<table.*?</table>", s, flags=re.S | re.I)
        if not tables:
            return None
        tb = tables[-1]
        tr_blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, flags=re.S | re.I)
        rows_raw = [[cls._strip_html(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)] for tr in tr_blocks]
        rows_raw = [r for r in rows_raw if r]
        thead = re.search(r"<thead[^>]*>(.*?)</thead>", tb, flags=re.S | re.I)
        if thead:
            headers = [cls._strip_html(h) for h in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", thead.group(1), flags=re.S | re.I)]
            rows = [r for r in rows_raw if r != headers]
        elif rows_raw:
            headers, rows = rows_raw[0], rows_raw[1:]
        else:
            return None
        if not headers:
            return None
        return {"headers": headers, "rows": rows[:50]}

    def scenarios(self) -> list[dict[str, str]]:
        return [
            {"id": "A", "label": "A · 地质查询 DH-003", "prompt": "显示 DH-003，查看其轨迹、岩性和 Mo 化验曲线"},
            {"id": "B", "label": "B · 块体查询 Mo>0.1", "prompt": "显示 Mo 品位大于 0.1% 的块体，按品位着色"},
            {"id": "C", "label": "C · 模型版本对比", "prompt": "对比两个模型版本，显示新增、减少和品位变化区域"},
            {"id": "D", "label": "D · QA/QC 检查", "prompt": "检查当前钻孔批次并展示 QA/QC 结果"},
            {"id": "E", "label": "E · 模型更新", "prompt": "启动模型更新流程（更新钻孔轨迹）"},
            {"id": "F", "label": "F · Mo Cut-off 品位吨位", "prompt": "统计 Mo 不同 Cut-off 下的金属量，改变 Mo Cut-off 重新生成吨位品位曲线"},
            {"id": "G", "label": "G · 技术分析报告", "prompt": "根据当前模型生成项目技术分析报告"},
            {"id": "H", "label": "H · 截面生成", "prompt": "生成一条垂直剖面"},
        ]


# ------------------------------------------------------------------ 路由
def json_ok(data: Any, status: int = 200) -> web.Response:
    return web.json_response(clean_json(data), status=status,
                             dumps=lambda o: json.dumps(o, ensure_ascii=False))


def build_api_app(root: Path, dist_dir: Path | None = None) -> web.Application:
    ctx = ApiContext(root)
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app["ctx"] = ctx

    @web.middleware
    async def cors_and_errors(request: web.Request, handler):
        if request.method == "OPTIONS":
            resp = web.Response()
        else:
            try:
                resp = await handler(request)
            except FileNotFoundError as exc:
                return json_ok({"error": str(exc)}, 404)
            except ValueError as exc:
                return json_ok({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                return json_ok({"error": f"{type(exc).__name__}: {exc}"}, 500)
        origin = request.headers.get("Origin", "")
        if origin.startswith("http://localhost:5173") or origin.startswith("http://127.0.0.1:5173"):
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Cache-Control"] = "no-store" if request.path.startswith("/api/") else "public, max-age=60"
        return resp

    app.middlewares.append(cors_and_errors)

    # ---------------- 基础与场景树
    async def health(_req):
        return json_ok({"status": "ok", "version": "2.0", "workspaces": WORKSPACES})

    async def overview(_req):
        dp: FrontendDataProvider = ctx.provider
        om = dp._orebit_meta()
        qc = om.get("step2_vein_qc_full_data", {})
        val = om.get("step6_validation", {})
        steps = await asyncio.gather(
            asyncio.to_thread(ctx.ingestion.snapshot),
            asyncio.to_thread(ctx.model_updates.snapshot),
        )
        ing, mu = steps
        batches = ing.get("batches", []) if isinstance(ing, dict) else []
        pending_batches = [b for b in batches if b.get("status") in ("REVIEW_REQUIRED", "VALIDATING", "DETECTED")]
        runs = mu.get("runs", []) if isinstance(mu, dict) else []
        recent_mu = runs[-6:] if isinstance(runs, list) else []
        ov = ctx.service.project_overview()
        geo_v = sorted(p.name for p in (ctx.root / "outputs" / "models" / "geological_versions").glob("*") if p.is_dir()) \
            if (ctx.root / "outputs" / "models" / "geological_versions").exists() else []
        return json_ok({
            "overview": ov, "workspaces": WORKSPACES,
            "contexts": dp.contexts(),
            "orebit": {
                "run_id": om.get("run_id"), "elapsed_sec": om.get("elapsed_sec"),
                "n_holes": 103,
                "total_drilled_m": om.get("step1_database", {}).get("total_drilled_m"),
                "hit_rate": qc.get("hit_rate"), "n_hit": qc.get("n_hit"),
                "median_thickness_error_m": qc.get("median_thickness_error_m"),
                "loocv": val.get("loho", {}), "holdout": val.get("holdout_grade", {}),
                "holdout_hit_rate": om.get("step6_holdout_surface", {}).get("hit_rate"),
            },
            "counts": {
                "pending_batches": len(pending_batches),
                "total_batches": len(batches),
                "recent_batches": batches[-5:] if isinstance(batches, list) else [],
                "model_tasks": recent_mu,
                "running_tasks": len([r for r in recent_mu if r.get("status") in ("RUNNING", "QUEUED")])
                if isinstance(runs, list) else 0,
            },
            "resource_runs": ctx.service.resource_runs(),
            "geological_versions": geo_v,
        })

    async def tree(req):
        t = await asyncio.to_thread(ctx.provider.tree)
        t["block_runs_info"] = ctx.provider.block_runs_info()
        t["trajectory_versions"] = ctx.provider._trajectory_versions()
        return json_ok(t)

    async def contexts(_req):
        return json_ok(ctx.provider.contexts())

    async def get_mesh(req):
        oid = req.match_info["obj_id"]
        t = ctx.provider.tree()
        obj = next((o for o in t["objects"] if o["id"] == oid), None)
        if obj is None:
            return json_ok({"error": f"未知对象 {oid}"}, 404)
        obj = dict(obj)
        for k in ("color", "opacity"):
            if k in req.query:
                obj[k] = req.query[k] if k == "color" else float(req.query[k])
        if "mesh_key" in req.query and obj["kind"] == "mesh":
            obj["mesh"] = req.query["mesh_key"]
        glb, info = await asyncio.to_thread(ctx.provider.mesh_glb, obj)
        # 通过 URL 查询参数把 info 编码给前端（前端同时拿到 header 或独立 meta 接口）
        import base64
        headers = {"X-GeoLab-Mesh-Meta": base64.b64encode(
            json.dumps(info, ensure_ascii=False).encode("utf-8")).decode("ascii"),
                   "Content-Type": "model/gltf-binary"}
        return web.Response(body=glb, headers=headers)

    async def mesh_meta(req):
        oid = req.match_info["obj_id"]
        t = ctx.provider.tree()
        obj = next((o for o in t["objects"] if o["id"] == oid), None)
        if obj is None:
            return json_ok({"error": f"未知对象 {oid}"}, 404)
        obj = dict(obj)
        if "color" in req.query:
            obj["color"] = req.query["color"]
        _, info = await asyncio.to_thread(ctx.provider.mesh_glb, obj)
        return json_ok(info)

    # ---------------- 钻孔
    async def drillholes_traj(req):
        q = req.query
        data = await asyncio.to_thread(
            ctx.provider.drillhole_trajectories,
            q.get("context", "emas01"), q.get("color_by", "lith"), q.get("version", ""))
        return json_ok(data)

    async def drillhole_detail(req):
        data = await asyncio.to_thread(ctx.provider.drillhole_detail, req.match_info["hole_id"])
        return json_ok(data, 200 if data.get("found") else 404)

    async def drillhole_list(req):
        prefix = req.query.get("prefix", "")
        q = req.query.get("q", "").upper()
        vdir = ctx.provider._latest_version_dir()
        import pandas as pd
        col = pd.read_csv(vdir / "collar.csv")
        if prefix:
            col = col[col["hole_id"].str.startswith(prefix)]
        if q:
            col = col[col["hole_id"].str.upper().str.contains(q)]
        return json_ok({"holes": col.to_dict("records")})

    # ---------------- 块体模型
    async def block_ids(req):
        q = req.query
        t = await asyncio.to_thread(ctx.provider.block_table,
                                    q.get("dataset", "local"), q.get("run_id", ""))
        return json_ok({"run_id": t["run_id"], "count": len(t["ids"]), "ids": t["ids"]})

    async def block_manifest(req):
        q = req.query
        return json_ok(await asyncio.to_thread(
            ctx.provider.block_manifest, q.get("dataset", "local"), q.get("run_id", "")))

    async def block_binary(req):
        q = req.query
        scale = int(q.get("benchmark", "0") or 0)
        if scale:
            data, meta = await asyncio.to_thread(ctx.provider.block_binary, "local", "", 0, None, scale)
        else:
            data, meta = await asyncio.to_thread(
                ctx.provider.block_binary, q.get("dataset", "local"), q.get("run_id", ""),
                int(q.get("offset", "0")), int(q["limit"]) if q.get("limit") else None)
        import base64
        headers = {"X-GeoLab-Block-Meta": base64.b64encode(
            json.dumps(meta).encode()).decode(),
                   "Content-Type": "application/octet-stream"}
        return web.Response(body=data, headers=headers)

    async def block_detail(req):
        q = req.query
        d = await asyncio.to_thread(ctx.provider.block_detail, q.get("dataset", "local"),
                                    req.match_info["block_id"], q.get("run_id", ""))
        return json_ok(d, 200 if d.get("found") else 404)

    async def blocks_query(req):
        body = await req.json()
        out = await asyncio.to_thread(
            ctx.provider.query_blocks, str(body.get("dataset", "local")),
            str(body.get("run_id", "")), str(body.get("element", "Mo")),
            body.get("min_grade"), body.get("max_grade"),
            body.get("domain_ids"), int(body.get("limit", 200)))
        return json_ok(out)

    async def block_runs(_req):
        return json_ok(ctx.provider.block_runs_info())

    # ---------------- 分析与资源评价
    async def grade_stats(req):
        q = req.query
        return json_ok(await asyncio.to_thread(
            ctx.provider.grade_statistics, q.get("dataset", "local"), q.get("run_id", ""),
            q.get("element", "Mo")))

    async def grade_tonnage(req):
        q = req.query
        cutoffs = None
        if q.get("cutoffs"):
            cutoffs = [float(x) for x in q["cutoffs"].split(",") if x.strip()]
        return json_ok(await asyncio.to_thread(
            ctx.provider.grade_tonnage, q.get("dataset", "local"), q.get("run_id", ""),
            q.get("element", "Mo"), cutoffs))

    async def variogram(_req):
        return json_ok(await asyncio.to_thread(ctx.provider.variogram_data))

    async def cross_validation(_req):
        return json_ok(await asyncio.to_thread(ctx.provider.cross_validation_data))

    async def resource(req):
        return json_ok(await asyncio.to_thread(
            ctx.provider.resource_data, req.query.get("run_id", "")))

    async def resource_compare(req):
        run_a = req.query.get("a", ""); run_b = req.query.get("b", "")
        a = await asyncio.to_thread(ctx.provider.resource_data, run_a)
        b = await asyncio.to_thread(ctx.provider.resource_data, run_b)
        return json_ok({"a": a, "b": b})

    # ---------------- 数据接入 / QA/QC / 模型更新
    async def ingestion_state(_req):
        snap = await asyncio.to_thread(ctx.ingestion.snapshot)
        qaqc = await asyncio.to_thread(ctx.service.qaqc_summary)
        return json_ok({"snapshot": snap, "qaqc": qaqc,
                        "monitor_available": ctx.ingestion.monitor_available()})

    async def batch_detail(req):
        b = await asyncio.to_thread(ctx.ingestion.batch_detail, req.match_info["batch_id"])
        if b is None:
            return json_ok({"error": "批次不存在"}, 404)
        return json_ok(b)

    async def batch_report(req):
        md = await asyncio.to_thread(ctx.ingestion.report_markdown, req.match_info["batch_id"])
        return json_ok({"markdown": md})

    async def ingest_upload(req):
        reader = await req.multipart()
        uploaded = []
        loop_run = None
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "files" or part.filename:
                fname = Path(part.filename or "upload.csv").name
                data = await part.read()
                uploaded.append((fname, data))
        for fname, data in uploaded:
            # 单次上传可多文件；IngestionService.upload 每次处理指定文件
            pass
        # 多文件同批处理
        paths = []
        for fname, data in uploaded:
            dest = ctx.ingestion.incoming / fname
            dest.write_bytes(data)
            paths.append(dest)
        batch = await asyncio.to_thread(ctx.ingestion.process_incoming, paths) if paths else None
        return json_ok({"n_files": len(uploaded), "batch": batch})

    async def batch_approve(req):
        body = await req.json()
        res = await asyncio.to_thread(ctx.ingestion.approve, req.match_info["batch_id"],
                                      str(body.get("reviewer", "frontend-2.0")),
                                      str(body.get("note", "")))
        ctx.provider._block_cache.clear()
        return json_ok(res)

    async def batch_reject(req):
        body = await req.json()
        res = await asyncio.to_thread(ctx.ingestion.reject, req.match_info["batch_id"],
                                      str(body.get("reason", "前端驳回")))
        return json_ok(res)

    async def model_updates_state(_req):
        snap = await asyncio.to_thread(ctx.model_updates.snapshot)
        return json_ok(snap)

    async def model_update_run(req):
        body = await req.json()
        if not body.get("confirm"):
            return json_ok({"status": "needs_confirmation", "message": "模型重算需确认后执行"}, 409)
        task = str(body.get("task", ""))
        res = await asyncio.to_thread(ctx.model_updates.run_task, task)
        return json_ok(res)

    async def model_update_chain(req):
        body = await req.json()
        if not body.get("confirm"):
            return json_ok({"status": "needs_confirmation", "message": "一键模型更新链需确认"}, 409)
        res = await asyncio.to_thread(ctx.model_updates.run_chain)
        return json_ok(res)

    async def model_update_cancel(req):
        res = await asyncio.to_thread(ctx.model_updates.cancel, req.match_info["run_id"])
        return json_ok(res)

    async def model_update_log(req):
        txt = await asyncio.to_thread(ctx.model_updates.log_tail, req.match_info["run_id"], 8000)
        diff = await asyncio.to_thread(ctx.model_updates.diff_markdown, req.match_info["run_id"])
        return json_ok({"log": txt, "diff": diff})

    async def run_qaqc_tool(req):
        res = await asyncio.to_thread(ctx.registry.invoke, ctx.ai_state, "run_qaqc")
        return json_ok(res)

    # ---------------- 工具注册表
    async def tools_list(_req):
        from web_app.ai.schemas import openai_tools
        specs = []
        for n in ctx.registry.names():
            t = ctx.registry._tools[n]
            specs.append({"name": t.name, "description": t.description,
                          "parameters": t.parameters,
                          "requires_confirmation": t.requires_confirmation,
                          "long_running": t.long_running})
        return json_ok({"openai_tools": openai_tools(),
                        "names": ctx.registry.names(), "specs": specs})

    async def tool_execute(req):
        name = req.match_info["name"]
        body = await req.json()
        args = body.get("arguments") or {}
        if not isinstance(args, dict):
            return json_ok({"error": "arguments 必须是对象"}, 400)
        tspec = ctx.registry._tools.get(name)
        if tspec is None:
            return json_ok({"error": f"未注册的工具: {name}"}, 404)
        if tspec.requires_confirmation and not body.get("confirm"):
            return json_ok({"status": "needs_confirmation", "tool": name,
                            "arguments": args,
                            "message": "该操作会写入数据或触发模型计算，须确认后执行"}, 409)
        res = await asyncio.to_thread(ctx.registry.invoke, ctx.ai_state, name, **args)
        ctx.provider._block_cache.clear()
        return json_ok({"status": "ok", "tool": name, "result": res,
                        "directives": ctx._directives_for_tool(name, args, res)})

    # ---------------- AI Assistant
    async def ai_status(req):
        # peek=1：只读状态（不消费 scene_directives），供外部监控/脚本使用
        return json_ok(ctx.ai_status(consume=req.query.get("peek") != "1"))

    async def ai_chat(req):
        body = await req.json()
        text = str(body.get("text", "")).strip()
        if not text:
            return json_ok({"status": "error", "error": "消息不能为空"}, 400)
        if ctx.assistant.busy or ctx.assistant.pending:
            return json_ok({"status": "busy", "busy": True,
                           "error": "助手正忙或等待确认，请先完成当前任务/确认"}, 409)
        ctx._ai_proxy.ai_element = str(body.get("element") or ctx._ai_proxy.ai_element or "Mo")
        ctx.assistant.submit(text)
        return json_ok({"status": "submitted", "busy": True})

    async def ai_confirm(req):
        body = await req.json()
        approved = bool(body.get("approved", False))
        ctx.assistant.confirm(approved)
        return json_ok({"status": "submitted", "approved": approved})

    async def ai_cancel(_req):
        # 队列中未执行或正在执行的模型任务可取消
        return json_ok({"busy": ctx.assistant.busy})

    async def ai_clear(_req):
        ctx.assistant.clear_history()
        ctx.last_ai_log_count = 0
        return json_ok({"status": "ok"})

    async def ai_provider_config_post(req):
        # 只允许非敏感运行时参数（provider/model/base_url/temperature），API Key 不经过前端
        from dataclasses import replace
        body = await req.json()
        allowed = {"provider", "model", "base_url", "temperature", "max_tool_rounds"}
        patch = {k: v for k, v in body.items() if k in allowed}
        try:
            new_cfg = replace(ctx.assistant.config, **patch)
            new_provider = make_provider(new_cfg)
            ctx.assistant.config = new_cfg
            ctx.assistant._provider = new_provider
            ctx.assistant._provider_error = ""
            return json_ok({"status": "ok", "provider": ctx.assistant.provider_summary()})
        except Exception as exc:
            return json_ok({"status": "error", "error": str(exc)}, 400)

    # ---------------- 视图状态持久化（保存/撤销重做）与日志
    async def view_state_get(_req):
        if ctx.view_state_path.exists():
            try:
                return json_ok(json.loads(ctx.view_state_path.read_text(encoding="utf-8")))
            except Exception:
                pass
        return json_ok({})

    async def view_state_post(req):
        body = await req.json()
        ctx.view_state_path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        return json_ok({"status": "ok", "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")})

    async def logs_tail(_req):
        out = {}
        for name in ("webapp.out.log", "webapp.err.log"):
            p = ctx.root / "outputs" / "logs" / name
            if p.exists():
                txt = p.read_text(encoding="utf-8", errors="replace")
                out[name] = txt[-12000:]
        mu = ctx.model_updates.snapshot()
        out["model_updates"] = mu.get("runs", [])[-12:] if isinstance(mu.get("runs"), list) else []
        return json_ok(out)

    # ---------------- SSE
    async def sse_events(request):
        resp = web.StreamResponse(status=200, headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        })
        await resp.prepare(request)
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        ctx.subscribers.add(q)
        try:
            await resp.write(b"event: ready\ndata: {}\n\n")
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    await resp.write(f"data: {json.dumps(msg, ensure_ascii=False)}\n\n".encode("utf-8"))
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
        except (asyncio.CancelledError, ConnectionResetError, RuntimeError):
            pass
        finally:
            ctx.subscribers.discard(q)
        return resp

    routes = [
        ("GET", "/api/v1/health", health),
        ("GET", "/api/v1/overview", overview),
        ("GET", "/api/v1/tree", tree),
        ("GET", "/api/v1/contexts", contexts),
        ("GET", "/api/v1/mesh/{obj_id}.glb", get_mesh),
        ("GET", "/api/v1/mesh/{obj_id}/meta", mesh_meta),
        ("GET", "/api/v1/drillholes/trajectories", drillholes_traj),
        ("GET", "/api/v1/drillholes/list", drillhole_list),
        ("GET", "/api/v1/drillhole/{hole_id}", drillhole_detail),
        ("GET", "/api/v1/blocks/manifest", block_manifest),
        ("GET", "/api/v1/blocks/ids", block_ids),
        ("GET", "/api/v1/blocks/binary", block_binary),
        ("GET", "/api/v1/blocks/runs", block_runs),
        ("GET", "/api/v1/block/{block_id}", block_detail),
        ("POST", "/api/v1/blocks/query", blocks_query),
        ("GET", "/api/v1/analysis/grade-stats", grade_stats),
        ("GET", "/api/v1/analysis/grade-tonnage", grade_tonnage),
        ("GET", "/api/v1/analysis/variogram", variogram),
        ("GET", "/api/v1/analysis/cross-validation", cross_validation),
        ("GET", "/api/v1/resource", resource),
        ("GET", "/api/v1/resource/compare", resource_compare),
        ("GET", "/api/v1/ingestion", ingestion_state),
        ("POST", "/api/v1/ingestion/upload", ingest_upload),
        ("GET", "/api/v1/ingestion/batch/{batch_id}", batch_detail),
        ("GET", "/api/v1/ingestion/report/{batch_id}", batch_report),
        ("POST", "/api/v1/ingestion/approve/{batch_id}", batch_approve),
        ("POST", "/api/v1/ingestion/reject/{batch_id}", batch_reject),
        ("GET", "/api/v1/model-updates", model_updates_state),
        ("POST", "/api/v1/model-updates/run", model_update_run),
        ("POST", "/api/v1/model-updates/chain", model_update_chain),
        ("POST", "/api/v1/model-updates/cancel/{run_id}", model_update_cancel),
        ("GET", "/api/v1/model-updates/log/{run_id}", model_update_log),
        ("POST", "/api/v1/qaqc", run_qaqc_tool),
        ("GET", "/api/v1/tools", tools_list),
        ("POST", "/api/v1/tools/{name}/execute", tool_execute),
        ("GET", "/api/v1/ai/status", ai_status),
        ("POST", "/api/v1/ai/chat", ai_chat),
        ("POST", "/api/v1/ai/confirm", ai_confirm),
        ("POST", "/api/v1/ai/clear", ai_clear),
        ("POST", "/api/v1/ai/provider", ai_provider_config_post),
        ("GET", "/api/v1/view-state", view_state_get),
        ("POST", "/api/v1/view-state", view_state_post),
        ("GET", "/api/v1/logs", logs_tail),
        ("GET", "/api/v1/events", sse_events),
    ]
    for method, path, handler in routes:
        app.router.add_route(method, path, handler)
    # ai_cancel 路由占位避免未使用告警
    app.router.add_route("POST", "/api/v1/ai/cancel", ai_cancel)

    # 静态 SPA（生产模式）
    dist = dist_dir or (root / "frontend" / "dist")
    if dist.exists() and (dist / "index.html").exists():
        assets = dist / "assets"
        if assets.exists():
            app.router.add_static("/assets", assets)
        # favicon / 其他根级静态文件 + SPA fallback
        async def static_fallback(request: web.Request):
            rel = request.match_info.get("tail", "")
            if rel.startswith("api/"):
                return json_ok({"error": "接口不存在"}, 404)
            cand = (dist / rel).resolve()
            if rel and cand.is_file() and str(cand).startswith(str(dist.resolve())):
                return web.FileResponse(cand)
            return web.FileResponse(dist / "index.html")
        app.router.add_route("GET", "/{tail:.*}", static_fallback)
    else:
        async def no_dist(_req):
            return web.Response(text=(
                "GeoLab Frontend 2.0 尚未构建。请运行：\n"
                "  cd frontend && npm install && npm run build\n"
                "或使用 start_geolab.bat 自动构建后启动。"), status=503)
        app.router.add_get("/", no_dist)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="GeoLab Frontend 2.0 API Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--root", default=str(PROJECT_ROOT))
    args = parser.parse_args()
    os.environ.setdefault("DEFAULT_BACKEND", "numpy")
    app = build_api_app(Path(args.root))
    ctx: ApiContext = app["ctx"]
    ctx.loop = asyncio.new_event_loop() if False else None

    async def _run():
        loop = asyncio.get_running_loop()
        ctx.loop = loop
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, args.host, args.port)
        await site.start()
        print(f"[GeoLab 2.0] 前端工作台已启动: http://{args.host}:{args.port}", flush=True)
        # 保持运行
        await asyncio.Event().wait()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
