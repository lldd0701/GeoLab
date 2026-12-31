"""AI 专用工具集（Phase 4.3）。

在既有 Tool Registry 上追加 8 个接口，全部复用现有引擎与服务：
    ingest_drillhole_data / run_qaqc / compare_model_versions /
    rebuild_drillhole_trajectory / run_model_update / query_run_status /
    filter_blocks / export_analysis_report

原则：
- 固定参数 Schema + 输入验证（未知参数一律拒绝，由 ToolRegistry.invoke 把关）；
- 导入、轨迹重建、模型重算等操作为「需确认」工具，AI 执行前必须经用户确认；
- 长耗时任务异步提交，返回 task_run_id，由 query_run_status 查询/取消；
- 不绕过 QA/QC 与现有数据管理流程（ingest 只处理到 REVIEW_REQUIRED，审核入库
  仍走既有审批动作）。
"""

from __future__ import annotations

import html as _html
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from web_app.project_service import ProjectService  # noqa: E402
from web_app.tool_registry import ToolSpec, _err, _not_generated, _ok  # noqa: E402

ELEMENTS = ("Mo", "Cu", "Re", "Au", "Ag")


def _grade_col(element: str) -> str:
    return f"grade_{element}"


def _block_table(service: Any, run_id: str = "") -> Any:
    """块体数据表：VTU 单元数组优先（grade_*/volume/domain/block_id），
    无 VTU 时回退 blocks_frame（测试合成树）。"""
    import pyvista as pv
    vtu = service.block_vtu_path(run_id or None)
    if vtu is not None:
        try:
            mesh = pv.read(str(vtu))
        except Exception:  # noqa: BLE001 —— 损坏 VTU 降级
            mesh = None
        if mesh is not None:
            data: dict[str, Any] = {}
            for k in mesh.cell_data.keys():
                arr = np.asarray(mesh.cell_data[k])
                if arr.ndim == 2:  # centroid 三维向量列跳过
                    continue
                data[k] = arr
            if "block_id" not in data:
                data["block_id"] = np.arange(mesh.n_cells).astype(str)
            cents = mesh.cell_centers().points
            data["x"], data["y"], data["z"] = (cents[:, 0], cents[:, 1],
                                               cents[:, 2])
            import pandas as pd
            return pd.DataFrame(data)
    fr = service.blocks_frame(run_id or None)
    if fr is not None and "grade_Mo" not in fr.columns and "block_id" in fr.columns:
        # 对未把估值写入 VTU/单表的历史 run，按 block_id 合并 block_estimates 估值表
        est = service.block_estimates_frame(run_id or None)
        if est is not None and {"block_id", "analyte", "estimated_grade"} <= set(est.columns):
            import pandas as pd
            piv = est.pivot_table(index="block_id", columns="analyte",
                                  values="estimated_grade", aggfunc="first")
            piv = piv.rename(columns={c: f"grade_{c}" for c in piv.columns})
            fr = fr.merge(piv, on="block_id", how="left")
    return fr


# --------------------------------------------------------------- 工具实现
def _ingest(state: Any, directory: str = "") -> dict[str, Any]:
    """处理 data/incoming（或指定子目录）的新钻孔 CSV。

    只进入 QA/QC 与批次登记（REVIEW_REQUIRED），审核入库仍由用户在
    Data Ingestion 页完成——AI 不绕过审核流程。
    """
    svc = state.ingestion
    incoming = svc.incoming
    if directory:
        target = (incoming / directory) if not Path(directory).is_absolute() \
            else Path(directory)
    else:
        target = incoming
    files = sorted(p for p in target.glob("*.csv") if p.is_file())
    if not files:
        return _not_generated(f"未发现待导入 CSV: {target}")
    batch = svc.process_incoming(files)
    if batch is None:
        return _not_generated("处理失败：没有可识别的钻孔文件")
    detail = svc.batch_detail(batch.batch_id)
    return _ok(batch_id=batch.batch_id, status=batch.status,
               n_files=len(batch.files),
               qaqc=detail.get("qaqc", {}),
               blocked=detail.get("blocked", False),
               note="已进入 REVIEW_REQUIRED，需人工审核后才入库")


def _run_qaqc(state: Any, batch_id: str = "") -> dict[str, Any]:
    """查询指定接入批次的 QA/QC 结果（默认最近批次）。"""
    svc = state.ingestion
    if not batch_id:
        batches = svc.registry.batches()
        batch_id = batches[0].batch_id if batches else ""
    if not batch_id:
        return _not_generated("没有任何接入批次")
    detail = svc.batch_detail(batch_id)
    if not detail.get("found"):
        return _err(f"批次不存在: {batch_id}")
    return _ok(batch_id=batch_id, status=detail["status"],
               qaqc=detail.get("qaqc", {}), blocked=detail.get("blocked", False),
               findings=detail.get("findings", [])[:30])


def _compare(state: Any, run_id_a: str = "", run_id_b: str = "",
             element: str = "Mo") -> dict[str, Any]:
    """对比两个块体模型 run：新增 / 减少 / 品位变化块体与变化统计。"""
    if element not in ELEMENTS:
        return _err(f"未知元素 {element}（可用: {ELEMENTS}）")
    service: ProjectService = state.service
    runs = service.block_runs()
    if len(runs) < 2:
        return _not_generated("块体模型 run 少于 2 个，无法对比")
    run_b = run_id_b or service.latest_block_run() or runs[-1]
    idx_b = runs.index(run_b) if run_b in runs else len(runs) - 1
    default_a = runs[idx_b - 1] if idx_b > 0 else runs[-1]
    run_a = run_id_a or default_a
    if run_a not in runs or run_b not in runs:
        return _err(f"run 不存在（可用: {runs}）")
    fa = _block_table(service, run_a)
    fb = _block_table(service, run_b)
    col = _grade_col(element)
    if fa is None or fb is None or col not in fa.columns \
            or col not in fb.columns:
        return _not_generated("块体表缺少品位列")
    a = fa.set_index("block_id")[col].astype(float)
    b = fb.set_index("block_id")[col].astype(float)
    added = sorted(set(b.index) - set(a.index))
    removed = sorted(set(a.index) - set(b.index))
    common = a.index.intersection(b.index)
    delta = b.loc[common] - a.loc[common]
    delta = delta[delta.notna() & a.loc[common].notna()
                  & b.loc[common].notna()]
    changed = delta[delta.abs() > 1e-12]
    summary = {
        "run_id_a": run_a, "run_id_b": run_b, "element": element,
        "n_blocks_a": int(len(a)), "n_blocks_b": int(len(b)),
        "n_added": len(added), "n_removed": len(removed),
        "n_changed": int(len(changed)),
        "mean_delta": float(changed.mean()) if len(changed) else 0.0,
        "max_up": float(changed.max()) if len(changed) else 0.0,
        "max_down": float(changed.min()) if len(changed) else 0.0,
        "top_changes": [
            {"block_id": str(i), "before": float(a.loc[i]),
             "after": float(b.loc[i]), "delta": float(d)}
            for i, d in changed.reindex(
                changed.abs().sort_values(ascending=False).index)
            .head(10).items()],
    }
    # 三维：差异区域着色（对话面板 + 截图）
    png = ""
    scene = getattr(state, "ai_scene", None)
    if scene is not None:
        try:
            res = scene.show_diff(run_a, run_b, element)
            png = res.get("png", "") if res.get("status") == "ok" else ""
        except Exception:  # noqa: BLE001 —— 三维失败不影响对比数据
            pass
    return _ok(comparison=summary, diff_png=png)


def _rebuild_traj(state: Any, version_run_id: str = "") -> dict[str, Any]:
    """按数据版本重建全部钻孔轨迹（需确认的操作）。"""
    from ingestion_engine.trajectories import rebuild_trajectories
    meta = rebuild_trajectories(state.root,
                                version_run_id=version_run_id or None)
    return _ok(trajectory_meta=meta)


def _run_update(state: Any, task: str = "trajectory") -> dict[str, Any]:
    """触发模型更新任务（异步，返回 task_run_id；chain 为按依赖一键链）。"""
    mu = state.model_updates
    if task == "chain":
        res = mu.run_chain()
        return _ok(submitted=res, note="一键更新链已提交，按依赖顺序执行")
    from web_app.model_update_service import TASK_MAP
    if task not in TASK_MAP:
        return _err(f"未知任务 {task}（可用: {list(TASK_MAP)} 或 chain）")
    res = mu.run_task(task)
    if res.get("status") != "ok":
        return _err(res.get("error", "任务提交失败"))
    return _ok(submitted=res, note="任务已提交，可用 query_run_status 查询进度")


def _run_status(state: Any, kind: str = "model_update",
                task_run_id: str = "", cancel: str = "") -> dict[str, Any]:
    """查询模型更新/接入/管线运行状态；cancel 参数可取消排队中的任务。"""
    mu = state.model_updates
    if cancel:
        res = mu.cancel(cancel)
        return _ok(cancelled=res)
    if task_run_id:
        tr = mu.get(task_run_id)
        if tr is None:
            return _err(f"任务不存在: {task_run_id}")
        return _ok(task_run=tr.to_dict(), log_tail=mu.log_tail(task_run_id, 2000))
    if kind == "ingestion":
        snap = state.ingestion.snapshot()
        return _ok(batches=snap["batches"], pending=snap["pending"],
                   current_version=snap["current_version"],
                   trajectories=snap["trajectories"])
    if kind == "pipelines":
        return _ok(recent_runs=state.service.recent_runs(12))
    snap = mu.snapshot()
    return _ok(running=snap["running"], tasks=snap["tasks"],
               recent_runs=[r["task_run_id"] + ":" + r["task"] + ":" + r["status"]
                            for r in snap["runs"][:8]])


def _filter(state: Any, element: str = "Mo", min_grade: Any = None,
            max_grade: Any = None, domain_ids: str = "",
            run_id: str = "") -> dict[str, Any]:
    """按元素品位区间 / 地质域筛选块体，并同步到三维视图。"""
    if element not in ELEMENTS:
        return _err(f"未知元素 {element}（可用: {ELEMENTS}）")
    service: ProjectService = state.service
    blocks = _block_table(service, run_id)
    col = _grade_col(element)
    if blocks is None or col not in blocks.columns:
        return _not_generated("块体模型未生成或缺少品位列")
    mask = np.ones(len(blocks), dtype=bool)
    g = blocks[col].astype(float)
    mask &= ~g.isna().to_numpy()
    try:
        if min_grade is not None:
            mask &= g.to_numpy() >= float(min_grade)
        if max_grade is not None:
            mask &= g.to_numpy() <= float(max_grade)
    except (TypeError, ValueError) as exc:
        return _err(f"品位阈值无效: {exc}")
    if domain_ids:
        try:
            doms = {str(int(d)) for d in str(domain_ids).split(",") if d}
        except ValueError:
            return _err(f"地质域格式无效: {domain_ids}")
        mask &= blocks["dominant_domain_id"].astype(str).isin(doms).to_numpy()
    sub = blocks[mask]
    if sub.empty:
        return _ok(n_blocks=0, note="无块体满足筛选条件")
    gsub = sub[col].astype(float)
    by_domain = {str(d): int(n) for d, n in
                 sub.groupby("dominant_domain_id").size().items()}
    png = ""
    scene = getattr(state, "ai_scene", None)
    if scene is not None:
        try:
            res = scene.highlight_blocks(
                sub["block_id"].astype(str).tolist(), element=element)
            png = res.get("png", "") if res.get("status") == "ok" else ""
        except Exception:  # noqa: BLE001
            pass
    return _ok(element=element, n_blocks=int(len(sub)),
               total_blocks=int(len(blocks)),
               grade_mean=float(gsub.mean()), grade_min=float(gsub.min()),
               grade_max=float(gsub.max()),
               total_volume=float(sub["volume"].sum())
               if "volume" in sub.columns else None,
               by_domain=by_domain,
               block_ids=sub["block_id"].astype(str).head(500).tolist(),
               highlight_png=png)


def _export(state: Any, element: str = "Mo",
            out_name: str = "") -> dict[str, Any]:
    """基于当前模型生成项目技术分析报告（Markdown，写入 outputs/reports/ai/）。"""
    from data_engine.provenance import new_run_id
    if element not in ELEMENTS:
        return _err(f"未知元素 {element}（可用: {ELEMENTS}）")
    service: ProjectService = state.service
    overview = service.project_overview()
    stats: dict[str, Any] = {}
    comp = service.composites_frame()
    if comp is not None and _grade_col(element) not in comp.columns \
            and "grade" in comp.columns:
        sub = comp[comp["analyte"] == element]
        if len(sub):
            g = sub["grade"].astype(float)
            stats = {"n_samples": int(len(g)), "mean": float(g.mean()),
                     "std": float(g.std(ddof=1)) if len(g) > 1 else 0.0}
    block_runs = service.block_runs()
    latest_block = block_runs[-1] if block_runs else ""
    blocks = _block_table(service, latest_block)
    block_stats: dict[str, Any] = {}
    if blocks is not None and _grade_col(element) in blocks.columns:
        g = blocks[_grade_col(element)].astype(float)
        ok = g[~g.isna()]
        block_stats = {"run_id": latest_block, "n_blocks": int(len(blocks)),
                       "n_estimated": int(len(ok)), "mean": float(ok.mean()),
                       "min": float(ok.min()), "max": float(ok.max())}
    res_summary: dict[str, Any] = {}
    h_run = service.latest_run("resource_evaluation")
    if h_run:
        sdf = service.resource_frame("domain_resource_summary", h_run)
        if sdf is not None and len(sdf):
            res_summary = {"run_id": h_run,
                           "total_tonnage": float(
                               sdf["total_tonnage"].sum()),
                           "rows": sdf.to_dict("records")[:10]}
    mu_snap = state.model_updates.snapshot()
    qc = service.qaqc_summary() or {}
    lines = [
        "# GeoLab 项目技术分析报告（AI 生成）",
        "",
        f"- 生成时间：`{new_run_id('AIR')}`",
        f"- 分析元素：{element}",
        "- **合成数据演示，非真实矿床；所有数值仅作工作流验证。**",
        "",
        "## 1. 项目概览",
        "",
        f"- 钻孔数量：{overview.get('n_holes', '?')}",
        f"- 组合样/样品：{overview.get('n_composites', '?')}",
        f"- 块体总数：{overview.get('n_blocks', '?')}",
        f"- 已估值块体：{overview.get('n_estimated_blocks', '?')}",
        f"- 总吨位(t)：{overview.get('total_tonnage', '未生成')}",
        "",
        "## 2. 组合样品位统计",
        "",
    ]
    if stats:
        lines += [f"- 样品数 {stats['n_samples']}，均值 {stats['mean']:.4g}，"
                  f"标准差 {stats['std']:.4g}"]
    else:
        lines.append("- 组合样未生成或无可统计数据")
    lines += ["", "## 3. 块体模型（最新 run）", ""]
    if block_stats:
        lines += [f"- run_id：`{block_stats['run_id']}`",
                  f"- 块体 {block_stats['n_blocks']} 个，已估值 "
                  f"{block_stats['n_estimated']} 个",
                  f"- {element} 块品位均值 {block_stats['mean']:.4g}，"
                  f"范围 [{block_stats['min']:.4g}, {block_stats['max']:.4g}]"]
    else:
        lines.append("- 块体模型未生成")
    lines += ["", "## 4. 资源评价", ""]
    if res_summary:
        lines += [f"- run_id：`{res_summary['run_id']}`，"
                  f"总吨位 {res_summary['total_tonnage']:.6g} t",
                  "（边界品位为测试参数，不构成经济结论；不计算储量）"]
    else:
        lines.append("- 资源评价未生成")
    lines += ["", "## 5. 模型更新与数据接入状态", "",
              f"- 模型更新任务运行中：{mu_snap.get('running', 0)}",
              f"- 接入待审核批次：{state.ingestion.snapshot().get('pending', 0)}",
              f"- QA/QC 状态：{qc.get('summary', '未生成')}",
              "", "## 6. 结论与限制", "",
              "本报告由 AI 助手基于注册工具输出自动汇总，只引用既有成果，"
              "不生成新的资源量结论；资源分类需合资格专业人士审核。"]
    out_dir = state.root / "outputs" / "reports" / "ai"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = (out_name or f"analysis_{element}").replace("/", "_").replace("\\", "_")
    path = out_dir / f"{safe}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return _ok(report_path=str(path), element=element,
               block_stats=block_stats, resource_summary=res_summary,
               preview="\n".join(lines[:40]))


# --------------------------------------------------------------- 注册
CONFIRM_TOOLS = {"ingest_drillhole_data", "rebuild_drillhole_trajectory",
                 "run_model_update"}
LONG_RUNNING_TOOLS = {"run_model_update"}


def register_ai_tools(registry: Any, state: Any) -> None:
    """把 8 个 AI 工具注册进 ToolRegistry（闭包持有 AppState）。"""
    registry.register("ingest_drillhole_data",
                      "处理 data/incoming 新钻孔 CSV 并做 QA/QC（需确认；"
                      "只到 REVIEW_REQUIRED，不自动入库）",
                      ["directory"], _ingest,
                      requires_confirmation=True)
    registry.register("run_qaqc", "查看指定接入批次的 QA/QC 结果与发现项",
                      ["batch_id"], _run_qaqc)
    registry.register("compare_model_versions",
                      "对比两个块体模型 run：新增/减少/品位变化块体与统计",
                      ["run_id_a", "run_id_b", "element"], _compare)
    registry.register("rebuild_drillhole_trajectory",
                      "按数据版本重建全部钻孔轨迹（需确认）",
                      ["version_run_id"], _rebuild_traj,
                      requires_confirmation=True)
    registry.register("run_model_update",
                      "触发模型更新任务（trajectory/geological_model/domains/"
                      "grade_estimation/block_model/chain，需确认，异步执行）",
                      ["task"], _run_update,
                      requires_confirmation=True, long_running=True)
    registry.register("query_run_status",
                      "查询模型更新/接入/管线运行状态；cancel 参数取消排队任务",
                      ["kind", "task_run_id", "cancel"], _run_status)
    registry.register("filter_blocks",
                      "按元素品位区间与地质域筛选块体并同步三维视图",
                      ["element", "min_grade", "max_grade", "domain_ids",
                       "run_id"], _filter)
    registry.register("export_analysis_report",
                      "基于当前模型生成项目技术分析报告（Markdown）",
                      ["element", "out_name"], _export)
