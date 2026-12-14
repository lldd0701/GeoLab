"""工具 JSON Schema（OpenAI function calling 格式，Phase 4.3）。

与 ToolRegistry 的工具一一对应；AI 只允许调用这些接口，
禁止生成并执行任意 Python / PowerShell / 系统命令。
"""

from __future__ import annotations

from typing import Any

_SCHEMAS: dict[str, dict[str, Any]] = {
    "load_project": {
        "description": "加载项目并返回成果概览（可选项目路径）",
        "params": {
            "project": {"type": "string", "description": "项目根目录路径，默认当前项目"},
        },
        "required": [],
    },
    "show_geological_model": {
        "description": "展示三维地质模型并输出快照",
        "params": {},
        "required": [],
    },
    "show_block_model": {
        "description": "展示块体模型（可选着色字段，如 grade_Mo）",
        "params": {
            "run_id": {"type": "string", "description": "块体模型 run_id"},
            "color_by": {"type": "string",
                         "description": "着色字段，如 grade_Mo/grade_Cu/krig_var_Mo"},
        },
        "required": [],
    },
    "query_block": {
        "description": "查询单个 block_id 的全部属性",
        "params": {
            "block_id": {"type": "string", "description": "块体编号，如 B-123"},
            "run_id": {"type": "string", "description": "块体模型 run_id"},
        },
        "required": ["block_id"],
    },
    "query_drillhole": {
        "description": "查询单个钻孔的样品、化验与 QA/QC 状态",
        "params": {
            "hole_id": {"type": "string", "description": "钻孔编号，如 DH-003"},
        },
        "required": ["hole_id"],
    },
    "generate_section": {
        "description": "生成块体模型剖切图（PNG）",
        "params": {
            "axis": {"type": "string", "enum": ["X", "Y", "Z"],
                     "description": "剖切轴"},
            "position": {"type": "number", "description": "剖切位置坐标"},
            "run_id": {"type": "string", "description": "块体模型 run_id"},
        },
        "required": ["axis", "position"],
    },
    "run_grade_statistics": {
        "description": "组合样按元素/地质域的描述统计",
        "params": {},
        "required": [],
    },
    "run_resource_report": {
        "description": "生成资源评价汇总（分域吨位/品位/金属量与边界品位曲线）",
        "params": {
            "run_id": {"type": "string", "description": "资源评价 run_id"},
        },
        "required": [],
    },
    # ---------------- Phase 4.3 新增 ----------------
    "ingest_drillhole_data": {
        "description": "处理 data/incoming 新钻孔 CSV：识别→标准化→QA/QC→批次登记"
                       "（需用户确认；只到 REVIEW_REQUIRED，不自动审核入库）",
        "params": {
            "directory": {"type": "string",
                          "description": "相对 data/incoming 的子目录，默认全部"},
        },
        "required": [],
    },
    "run_qaqc": {
        "description": "查看指定接入批次的 QA/QC 计数与发现项（默认最近批次）",
        "params": {
            "batch_id": {"type": "string", "description": "接入批次 ID"},
        },
        "required": [],
    },
    "compare_model_versions": {
        "description": "对比两个块体模型 run：新增/减少/品位变化块体与统计，"
                       "并输出差异三维图",
        "params": {
            "run_id_a": {"type": "string", "description": "对比基准 run_id（旧）"},
            "run_id_b": {"type": "string", "description": "对比目标 run_id（新）"},
            "element": {"type": "string", "enum": ["Mo", "Cu", "Re", "Au", "Ag"],
                        "description": "对比元素"},
        },
        "required": [],
    },
    "rebuild_drillhole_trajectory": {
        "description": "按数据版本重建全部钻孔轨迹（需用户确认）",
        "params": {
            "version_run_id": {"type": "string",
                               "description": "数据版本 run_id，默认当前版本"},
        },
        "required": [],
    },
    "run_model_update": {
        "description": "触发模型更新任务并返回任务 ID（需用户确认，异步执行；"
                       "任务: trajectory/geological_model/domains/"
                       "grade_estimation/block_model/chain）",
        "params": {
            "task": {"type": "string",
                     "enum": ["trajectory", "geological_model", "domains",
                              "grade_estimation", "block_model", "chain"],
                     "description": "任务名，chain 为按依赖一键更新"},
        },
        "required": ["task"],
    },
    "query_run_status": {
        "description": "查询模型更新/接入/管线运行状态；可取消排队中的任务",
        "params": {
            "kind": {"type": "string",
                     "enum": ["model_update", "ingestion", "pipelines"],
                     "description": "查询对象类型"},
            "task_run_id": {"type": "string", "description": "模型更新任务 ID"},
            "cancel": {"type": "string", "description": "要取消的任务 ID"},
        },
        "required": [],
    },
    "filter_blocks": {
        "description": "按元素品位区间与地质域筛选块体，返回统计并同步三维视图",
        "params": {
            "element": {"type": "string", "enum": ["Mo", "Cu", "Re", "Au", "Ag"]},
            "min_grade": {"type": "number", "description": "品位下限"},
            "max_grade": {"type": "number", "description": "品位上限"},
            "domain_ids": {"type": "string",
                           "description": "地质域 ID 逗号分隔，如 1,2"},
            "run_id": {"type": "string", "description": "块体模型 run_id"},
        },
        "required": ["element"],
    },
    "export_analysis_report": {
        "description": "基于当前模型生成项目技术分析报告（Markdown）",
        "params": {
            "element": {"type": "string", "enum": ["Mo", "Cu", "Re", "Au", "Ag"]},
            "out_name": {"type": "string", "description": "输出文件名（不含扩展名）"},
        },
        "required": [],
    },
}


def openai_tools() -> list[dict[str, Any]]:
    """全部注册工具的 OpenAI function calling Schema 列表。"""
    out = []
    for name, spec in _SCHEMAS.items():
        properties = {}
        for p, meta in spec["params"].items():
            properties[p] = dict(meta)
        out.append({
            "type": "function",
            "function": {
                "name": name,
                "description": spec["description"],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": spec["required"],
                    "additionalProperties": False,
                },
            },
        })
    return out


def param_schema(name: str) -> dict[str, Any]:
    return _SCHEMAS.get(name, {"description": "", "params": {}, "required": []})
