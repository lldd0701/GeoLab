"""GeoLab — 品位统计报告与图表输出（Markdown + PNG，版本化目录）。"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

# 中文字体（Windows）：优先微软雅黑，回退黑体/宋体
for _candidate in ("Microsoft YaHei", "SimHei", "SimSun"):
    if any(_candidate.lower() in f.name.lower()
           for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.sans-serif"] = [_candidate]
        break
plt.rcParams["axes.unicode_minus"] = False

from .high_grade import capping_sensitivity, detect_high_grades
from .stats import cumulative_frequency, describe, histogram


def render_histogram_cdf(
    values,
    lengths,
    out_dir: Path,
    tag: str,
    unit: str,
    bins: int | str = "auto",
) -> dict[str, Path]:
    """直方图 + 累积频率曲线（返回图片路径）。tag 用于唯一文件名。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    hist = histogram(values, lengths, bins=bins)
    cdf = cumulative_frequency(values, lengths, ascending=True)

    p_hist = out_dir / f"histogram_{tag}.png"
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(hist["centers"], hist["counts"], width=(hist["edges"][1] - hist["edges"][0]) * 0.9)
    ax.set_xlabel(f"{tag.split('_')[0]} ({unit})")
    ax.set_ylabel("长度加权频数")
    ax.set_title(f"{tag} 直方图（长度加权）")
    fig.tight_layout()
    fig.savefig(p_hist, dpi=150)
    plt.close(fig)

    p_cdf = out_dir / f"cumulative_frequency_{tag}.png"
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot(cdf["values"], cdf["cum_freq"], linewidth=2)
    ax.set_xlabel(f"{tag.split('_')[0]} ({unit})")
    ax.set_ylabel("累积频率")
    ax.set_title(f"{tag} 累积频率曲线")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(p_cdf, dpi=150)
    plt.close(fig)

    return {"histogram": p_hist, "cumulative_frequency": p_cdf}


def build_report(
    out_dir: Path,
    run_id: str,
    records: dict[str, dict],
    composites_meta: dict,
) -> Path:
    """records: {key: {"analyte":.., "unit":.., "values":.., "lengths":.., "label":..}}"""
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# GeoLab · Phase 3E 品位统计报告",
        "",
        f"- run_id: `{run_id}`",
        f"- 数据来源：{composites_meta.get('source', '合成演示数据（tests/fixtures）')}",
        f"- 组合样数量：{composites_meta.get('n_composites', '—')}",
        f"- 组合样长度：{composites_meta.get('composite_length_m', '—')} m",
        "",
    ]

    stat_json: dict = {}
    for key, rec in records.items():
        stat = describe(rec["values"], rec["lengths"])
        stat_json[key] = stat
        lines += [
            f"## {rec.get('label', key)}",
            "",
            f"- 元素：{rec['analyte']}，单位：{rec['unit']}",
            f"- 样品数：{stat['n']}，有效长度合计：{stat['total_length']:.2f} m",
            f"- 最小值：{stat['min']:.6g}，最大值：{stat['max']:.6g}",
            f"- 算术平均：{stat['mean']:.6g}，中位数：{stat['median']:.6g}",
            f"- 标准差：{stat['std']:.6g}，变异系数：{stat['cv']:.3f}",
            f"- P10/P25/P50/P75/P90/P95/P99："
            + " / ".join(f"{stat[f'p{p}']:.6g}" for p in (10, 25, 50, 75, 90, 95, 99)),
            f"- 偏度：{stat['skewness']:.3f}，峰度：{stat['kurtosis']:.3f}",
            "",
        ]
        flagged = detect_high_grades(rec["values"], 97.5)
        lines.append(f"- 特高品位标记（P97.5 阈值 {flagged['cutoff']:.6g}）："
                     f"{flagged['n_flagged']} 个（仅标记，未截顶）")
        sens = capping_sensitivity(rec["values"], rec["lengths"],
                                   candidates=(99.0, 97.5, 95.0, 90.0))
        lines += ["", "| 截顶分位 | 截顶值 | 平均品位变化% | 金属量变化% | 截顶样品数 |",
                  "|---|---|---|---|---|"]
        for row in sens:
            lines.append(f"| P{row['cap_percentile']:g} | {row['cap_value']:.6g} | "
                         f"{row['mean_change_pct']:+.3f} | {row['metal_change_pct']:+.3f} | "
                         f"{row['n_capped']} |")
        lines.append("")
        paths = render_histogram_cdf(rec["values"], rec["lengths"], out_dir,
                                     f"{rec['analyte']}_{key}", rec["unit"])
        lines += [
            f"- 直方图：`{paths['histogram'].name}`",
            f"- 累积频率曲线：`{paths['cumulative_frequency'].name}`",
            "",
        ]

    report_path = out_dir / "grade_statistics_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "statistics.json").write_text(
        json.dumps(stat_json, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return report_path
