"""GeoLab Tool Registry：把已有功能注册为固定工具接口。

AI / 脚本只能通过这些接口操作现有模块：
load_project / show_geological_model / show_block_model / query_block /
query_drillhole / generate_section / run_grade_statistics /
run_resource_report

- 工具全部只读历史成果（唯一写入：generate_section 的 PNG 落到
  outputs/web_app/，属工具定义内的输出）；
- 不直接暴露底层文件路径修改能力；
- 本阶段只做注册与接口调用测试，不开发复杂 Agent。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from web_app.project_service import ProjectService
from web_app.visualization_service import (BlockScene, GeoScene,
                                           generate_section)

OUT_DIR = "web_app"  # 相对于项目 root 的输出子目录


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: list[str] = field(default_factory=list)
    handler: Callable[..., dict[str, Any]] | None = None
    requires_confirmation: bool = False  # Phase 4.3：执行前须用户确认
    long_running: bool = False           # Phase 4.3：异步提交，返回任务 ID


def _ok(**kw) -> dict[str, Any]:
    return {"status": "ok", **kw}


def _err(msg: str) -> dict[str, Any]:
    return {"status": "error", "error": msg}


def _not_generated(msg: str) -> dict[str, Any]:
    return {"status": "not_generated", "error": msg}


# ------------------------------------------------------------- 工具实现
def _load_project(state: Any, project: str | None = None) -> dict[str, Any]:
    service: ProjectService = state.service
    root = Path(project) if project else service.root
    if not root.exists():
        return _err(f"项目目录不存在: {root}")
    svc = service if root == service.root else ProjectService(root)
    return _ok(project=str(root), overview=svc.project_overview())


def _show_geological_model(state: Any) -> dict[str, Any]:
    scene = GeoScene(state.service)
    info = scene.info()
    if not info["available"]:
        return _not_generated("Phase 3C 地质模型未生成")
    snap = state.root / "outputs" / OUT_DIR / "geo_model.png"
    scene.screenshot(snap)
    return _ok(info=info, screenshot=str(snap))


def _show_block_model(state: Any, run_id: str | None = None,
                      color_by: str = "grade_Mo") -> dict[str, Any]:
    scene = BlockScene(state.service, run_id)
    info = scene.info()
    if not info["available"]:
        return _not_generated("块体模型未生成")
    try:
        scene.set_color(color_by)
    except ValueError:
        return _err(f"未知着色字段 {color_by}（可用：{info['color_fields']}）")
    snap = state.root / "outputs" / OUT_DIR / f"block_{color_by}.png"
    scene.screenshot(snap)
    return _ok(info=info, screenshot=str(snap))


def _query_block(state: Any, block_id: str, run_id: str | None = None
                 ) -> dict[str, Any]:
    service: ProjectService = state.service
    blocks = service.blocks_frame(run_id)
    if blocks is None:
        return _not_generated("块体模型表未生成")
    sub = blocks[blocks["block_id"].astype(str) == str(block_id)]
    if sub.empty:
        return _err(f"未找到 block_id={block_id}")
    row = sub.iloc[0]
    rec = {k: (None if (isinstance(v, float) and np.isnan(v)) else v)
           for k, v in row.items()}
    rec = {k: (float(v) if isinstance(v, (np.floating,)) else
               (int(v) if isinstance(v, (np.integer,)) else v))
           for k, v in rec.items()}
    return _ok(block_id=block_id, attributes=rec,
               n_fields=len(rec))


def _query_drillhole(state: Any, hole_id: str) -> dict[str, Any]:
    service: ProjectService = state.service
    sp = service.spatial_samples_frame()
    if sp is None:
        return _not_generated("空间样品未生成")
    sub = sp[sp["hole_id"] == hole_id]
    if sub.empty:
        # 回退：该数据版本未生成组合样，显示版本原始化验区间（真实数据）
        raw = service.drill_version_assay_frame()
        if raw is not None:
            sub_raw = raw[raw["hole_id"] == hole_id]
            if not sub_raw.empty:
                intervals = sub_raw.sort_values(
                    ["analyte", "from_depth"])[[
                        "analyte", "from_depth", "to_depth", "value",
                        "unit", "below_detection"
                    ]].to_dict("records")
                return _ok(
                    hole_id=hole_id, n_samples=int(len(sub_raw)),
                    analytes={}, raw_intervals=intervals,
                    source="version_assay_raw",
                    note="该数据版本未生成组合样，显示原始化验区间（合成数据）。")
        return _err(f"未找到钻孔 {hole_id}")
    analytes: dict[str, list[dict[str, Any]]] = {}
    for a, grp in sub.groupby("analyte"):
        analytes[str(a)] = grp.sort_values("z")[
            ["composite_id", "z", "grade", "unit",
             "estimation_domain_id"]].to_dict("records")
    qc = service.qaqc_summary() or {}
    render_png = ""
    scene = getattr(state, "ai_scene", None)
    if scene is not None:
        try:
            res = scene.show_drillholes(hole_id)
            render_png = res.get("png", "") if res.get("status") == "ok" else ""
        except Exception:  # noqa: BLE001 —— 三维失败不影响查询
            pass
    return _ok(hole_id=hole_id, n_samples=int(len(sub)),
               analytes=analytes,
               qaqc_status=qc.get("summary", "未生成 QA/QC 汇总"),
               render_png=render_png)


def _generate_section(state: Any, axis: str = "Z", position: float = 0.0,
                      run_id: str | None = None) -> dict[str, Any]:
    out_dir = state.root / "outputs" / OUT_DIR
    try:
        png = generate_section(state.service, run_id, axis, position, out_dir)
    except (ValueError, RuntimeError) as exc:
        return _err(str(exc))
    return _ok(axis=axis.upper(), position=float(position),
               section_png=str(png))


def _run_grade_statistics(state: Any) -> dict[str, Any]:
    service: ProjectService = state.service
    comp = service.composites_frame()
    if comp is None:
        return _not_generated("组合样未生成")
    stats: dict[str, Any] = {}
    for a, grp in comp.groupby("analyte"):
        g = pd_series_float(grp["grade"])
        stats[str(a)] = {
            "n": int(g.size), "mean": float(g.mean()),
            "std": float(g.std(ddof=1)) if g.size > 1 else 0.0,
            "min": float(g.min()), "max": float(g.max()),
            "by_domain": {str(d): {
                "n": int(gg.size), "mean": float(gg.mean()),
            } for d, gg in grp.groupby("estimation_domain_id")},
        }
    return _ok(analyte_statistics=stats,
               note="描述统计，未做截顶；合成数据仅作工作流演示")


def _run_resource_report(state: Any, run_id: str | None = None
                         ) -> dict[str, Any]:
    service: ProjectService = state.service
    run_id = run_id or service.latest_run("resource_evaluation")
    if run_id is None:
        return _not_generated("资源评价结果未生成")
    summary = service.resource_frame("domain_resource_summary", run_id)
    cutoff = service.resource_frame("cutoff_results", run_id)
    evid = service.classification_evidence(run_id)
    report: dict[str, Any] = {"run_id": run_id}
    if summary is not None:
        doms = []
        for _, row in summary.iterrows():
            doms.append({
                "domain_id": str(row["domain_id"]),
                "n_blocks": int(row["n_blocks"]),
                "total_volume": float(row["total_volume"]),
                "total_tonnage": float(row["total_tonnage"]),
                "grade": row["grade"], "metal": row["metal"],
                "n_null_metal": row["n_null_metal"],
            })
        report["domain_summaries"] = doms
    if cutoff is not None:
        mo = cutoff[(cutoff["analyte"] == "Mo")
                    & (cutoff["scope"] == "BLOCK")].sort_values("cutoff")
        report["mo_cutoffs"] = mo[[
            "cutoff", "ore_tonnage", "average_grade", "metal_tonnes",
            "n_blocks"]].to_dict("records")
    report["classification_status"] = (
        evid.get("status", "PENDING_QP_REVIEW") if evid else "未生成")
    report["notes"] = [
        "合成数据，非真实矿床；吨位/品位/金属量数值无实际意义。",
        "cutoff 为测试参数，不构成经济边界结论；不计算储量、不自动分类。"]
    return _ok(report=report)


def pd_series_float(series) -> "np.ndarray":
    import pandas as pd
    return pd.to_numeric(series, errors="coerce").to_numpy(
        dtype=float, na_value=np.nan)


# ------------------------------------------------------------- 注册表
class ToolRegistry:
    """固定工具接口注册表：invoke() 是唯一调用入口。"""

    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}
        self.register("load_project", "加载项目并返回成果概览",
                      ["project"], _load_project)
        self.register("show_geological_model", "展示三维地质模型并输出快照",
                      [], _show_geological_model)
        self.register("show_block_model", "展示块体模型（可选着色字段）",
                      ["run_id", "color_by"], _show_block_model)
        self.register("query_block", "查询单个 block_id 的全部属性",
                      ["block_id", "run_id"], _query_block)
        self.register("query_drillhole", "查询单个钻孔的样品与 QA/QC 状态",
                      ["hole_id"], _query_drillhole)
        self.register("generate_section", "生成块体模型剖切图（PNG）",
                      ["axis", "position", "run_id"], _generate_section)
        self.register("run_grade_statistics", "组合样按元素/域的描述统计",
                      [], _run_grade_statistics)
        self.register("run_resource_report", "生成资源评价汇总报告",
                      ["run_id"], _run_resource_report)
        # Phase 4.3：AI 助手扩展工具（8 个，含需确认/异步标志）
        # 延迟导入避免与 ai.tools 的模块级依赖形成循环。
        from web_app.ai.tools import register_ai_tools
        register_ai_tools(self, None)

    def register(self, name: str, description: str, parameters: list[str],
                 handler: Callable, requires_confirmation: bool = False,
                 long_running: bool = False) -> None:
        self._tools[name] = ToolSpec(name, description, parameters, handler,
                                     requires_confirmation=requires_confirmation,
                                     long_running=long_running)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def spec(self, name: str) -> dict[str, Any]:
        t = self._tools[name]
        return {"name": t.name, "description": t.description,
                "parameters": t.parameters}

    def specs(self) -> list[dict[str, Any]]:
        return [self.spec(n) for n in self.names()]

    def invoke(self, state: Any, name: str, **kwargs: Any) -> dict[str, Any]:
        """按注册接口调用工具；未注册工具一律拒绝。"""
        if name not in self._tools:
            return _err(f"未注册工具: {name}（可用: {self.names()}）")
        tool = self._tools[name]
        unknown = set(kwargs) - set(tool.parameters)
        if unknown:
            return _err(f"{name} 不接受参数: {sorted(unknown)}")
        try:
            return tool.handler(state, **kwargs)
        except Exception as exc:  # 工具失败不中断宿主
            return _err(f"{name} 执行失败: {exc}")

    def dumps(self) -> str:
        return json.dumps(self.specs(), ensure_ascii=False, indent=2)
