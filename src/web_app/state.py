"""应用状态：Python 侧 AppState 与 trame 响应式状态的桥接。

trame 的 server.state 是浏览器可见的响应式状态；本模块定义其初始值
与变更处理，所有重型对象（Plotter、DataFrame、Scene）留在 Python 侧
AppState，绝不序列化到浏览器。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from web_app.project_service import ProjectService

# 浏览器可见状态的初始值（全部为 JSON 可序列化的轻量值）
DEFAULT_STATE = {
    "active_view": "dashboard",
    "app_theme": "dark",
    "message": "",
    # ---- 块体模型页 ----
    "block_run_id": "",
    "block_run_ids": [],
    "block_color_by": "grade_Mo",
    "block_domain_filter": ["1", "2"],
    "block_domain_options": [],
    "block_query_id": "",
    "block_query_result": "{}",
    "block_query_found": False,
    "slice_enabled": False,
    "slice_axis": "Z",
    "slice_position": -250.0,
    "slice_min": -500.0,
    "slice_max": 0.0,
    # ---- 三维地质模型页 ----
    "geo_show_lithology": False,
    "geo_show_drillholes": True,
    "geo_show_domains": False,
    "geo_slice_enabled": False,
    "geo_slice_axis": "Z",
    "geo_slice_position": -250.0,
    # ---- 验收模型图层（Orebit 01-Emas）----
    "geo_show_orebit": True,
    "geo_show_vein_surface": True,
    "geo_orebit_mode": "lith",
    "geo_orebit_modes": [],
    # ---- 钻孔页 ----
    "hole_options": [],
    "hole_id": "",
    "hole_info": "{}",
    "hole_assay_image": "",
    "hole_assay_html": "<span>选择钻孔后显示。</span>",
    "hole_assay_label": "Assay 化验曲线（组合样，合成数据）",
    # ---- 资源评价页 ----
    "resource_run_id": "",
    "resource_run_ids": [],
    "resource_summary_json": "[]",
    "resource_totals_json": "{}",
    "resource_cutoff_json": "[]",
    "resource_curves": [],
    "resource_version_compare_json": "[]",
    "classification_json": "{}",
    # ---- 快照（服务端渲染兼容选项）----
    "snapshot_image": "",
    "snapshot_image_html": "",
    "snapshot_note": "",
    "snapshot_open": False,
    # ---- Dashboard ----
    "overview_json": "{}",
    "recent_runs_json": "[]",
    "registry_table_json": "[]",
    "dash42": {},
    # ---- Phase 4.2 数据接入页 ----
    "ing_batches_json": "[]",
    "ing_pending_count": 0,
    "ing_incoming_dir": "",
    "ing_incoming_count": 0,
    "ing_monitor_available": False,
    "ing_selected_batch": "",
    "ing_detail_json": "{}",
    "ing_report_md": "",
    "ing_message": "",
    "ing_versions_json": "[]",
    "ing_current_version": "",
    "ing_traj_runs_json": "[]",
    "ing_n_traj_holes": 0,
    # ---- Phase 4.2 模型更新页 ----
    "mu_tasks_json": "[]",
    "mu_runs_json": "[]",
    "mu_running": 0,
    "mu_selected_run": "",
    "mu_detail_json": "{}",
    "mu_log_tail": "",
    "mu_diff_md": "",
    "mu_message": "",
    # ---- Phase 4.2 钻孔页：数据版本切换 / 新旧对比 ----
    "drill_data_versions": [],
    "drill_data_version": "",
    "dh_compare_old": False,
    "dh_version_note": "",
    # ---- Phase 4.3 AI 助手页 ----
    "ai_chat_html": "",
    "ai_busy": False,
    "ai_status": "",
    "ai_input": "",
    "ai_element": "Mo",
    "ai_domain_id": "",
    "ai_domain_options": [],
    "ai_provider_json": "{}",
    "ai_pending_json": "{}",
    "ai_pending_label": "",
    "ai_confirm_visible": False,
    "ai_locate_hole": "",
    "ai_locate_block": "",
    "ai_refresh_task": "",
}


@dataclass
class AppState:
    """Python 侧应用状态（持有重型对象，不进浏览器）。"""

    root: Path
    service: ProjectService
    scenes: dict[str, Any] = field(default_factory=dict)  # name -> Scene 对象
    tool_result: dict[str, Any] = field(default_factory=dict)
    tools: Any = None  # ToolRegistry（由 main 注入）
    ingestion: Any = None   # IngestionService（Phase 4.2，main 注入）
    model_updates: Any = None  # ModelUpdateService（Phase 4.2，main 注入）
    assistant: Any = None   # AssistantService（Phase 4.3，main 注入）
    ai_scene: Any = None    # AssistantScene（Phase 4.3，main 注入）


def png_data_uri(path: str | Path) -> str:
    """本地 PNG → data URI（用于浏览器 img 标签，无需文件服务）。"""
    p = Path(path)
    if not p.exists():
        return ""
    try:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception:
        return ""
