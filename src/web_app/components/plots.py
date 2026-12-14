"""components：通用界面零件（表格、卡片、状态徽标）。

注意：trame 3.13 的挂载机制是“元素创建时自动挂到当前 with 上下文”
（connect_parent），因此：
- 程序化构建元素树一律用 `with` 块（元素恰好挂载一次）；
- 调用这些辅助函数时必须在 `with VCardText():` 等上下文内调用，
  不要通过 children=[helper(...)] 传参——否则同一棵树会被挂载两次，
  页面出现重复内容。
"""

from __future__ import annotations

from typing import Any

from trame.widgets.html import Div, Pre, Span, Table, Td, Th, Tr


def kv_table(records: dict[str, Any], label_width: str = "220px") -> Table:
    """字典 → 两列表格（在调用点的 with 上下文内挂载）。"""
    table = Table(style="border-collapse:collapse;width:100%;font-size:12.5px;")
    with table:
        for k, v in records.items():
            with Tr():
                Td(str(k), style=(
                    f"width:{label_width};color:#9aa0a6;padding:3px 8px;"))
                with Td(style="padding:3px 8px;word-break:break-all;") as cell:
                    if isinstance(v, (dict, list)):
                        Pre(str(v), style=(
                            "margin:0;font-size:12px;max-height:140px;"
                            "overflow:auto;white-space:pre-wrap;"))
                    elif v is None:
                        Span("NULL",
                             style="color:#9aa0a6;font-style:italic;")
                    elif isinstance(v, float):
                        cell.add_child(f"{v:.6g}")
                    else:
                        cell.add_child(str(v))
    return table


def records_table(records: list[dict[str, Any]], columns: list[str] | None = None,
                  max_rows: int = 30) -> Table:
    """记录列表 → 表格（列名取自首行）。在调用点的 with 上下文内挂载。"""
    table = Table(style="border-collapse:collapse;width:100%;")
    with table:
        if not records:
            with Tr():
                Td("（无数据）", style="color:#9aa0a6;")
            return table
        cols = columns or list(records[0].keys())
        with Tr():
            for c in cols:
                Th(str(c), style=(
                    "padding:4px 8px;text-align:left;"
                    "border-bottom:1px solid #3a3f47;"))
        for r in records[:max_rows]:
            with Tr():
                for c in cols:
                    v = r.get(c)
                    if isinstance(v, float):
                        v = f"{v:.6g}"
                    elif isinstance(v, (dict, list)):
                        v = str(v)[:80]
                    elif not isinstance(v, str):
                        v = str(v)
                    Td(v if v is not None else "NULL", style=(
                        "padding:4px 8px;border-bottom:1px solid #2a2e35;"
                        "word-break:break-all;"))
    return table


def badge(text: str, color: str = "#5a8f4c") -> Span:
    return Span(children=[text], style=(
        f"display:inline-block;background:{color};color:#0b0d10;"
        "border-radius:3px;padding:1px 8px;font-size:11px;"
        "font-weight:600;margin:2px;"))


def not_generated_note(text: str = "该数据尚未生成（本项目没有对应成果文件）。"
                       ) -> Div:
    return Div(children=[text], style=(
        "color:#e8b339;background:rgba(232,179,57,0.08);padding:10px 14px;"
        "border-radius:4px;border:1px solid rgba(232,179,57,0.35);"
        "margin:8px 0;font-size:13px;"))


def section_title(text: str) -> Div:
    return Div(children=[text], style=(
        "font-size:15px;font-weight:600;margin:14px 0 6px;color:#d7dae0;"))
