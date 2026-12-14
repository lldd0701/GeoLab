"""GeoLab — Phase 3D QA/QC 演示运行（tests/fixtures 合成数据）。

输出：outputs/reports/qaqc/<run_id>/qaqc_report.md + qaqc_results.json
（run_id 唯一，不覆盖历史结果；输入文件记录 SHA-256）
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"

from data_engine import readers  # noqa: E402
from data_engine.provenance import file_manifest  # noqa: E402
from qaqc_engine.runner import run_qaqc  # noqa: E402


def main():
    paths = [
        FIXTURES / "collar_good.csv",
        FIXTURES / "survey_good.csv",
        FIXTURES / "lithology_good.csv",
        FIXTURES / "assay_good.csv",
    ]
    collars, ce = readers.read_collar_csv(paths[0])
    surveys, se = readers.read_survey_csv(paths[1])
    lith, le = readers.read_lithology_csv(paths[2])
    assays, ae = readers.read_assay_csv(paths[3])

    manifest = file_manifest(paths)
    result = run_qaqc(
        collars, surveys, lith, assays, [], [],
        assay_parse_errors=ae,
        collar_parse_errors=ce,
        source_manifest=manifest,
    )
    out_dir = PROJECT_ROOT / "outputs" / "reports" / "qaqc"
    md_path, json_path = result.save(out_dir)
    print(f"run_id  : {result.run_id}")
    print(f"counts  : {result.counts}")
    print(f"blocked : {result.blocked}")
    print(f"report  : {md_path}")
    print(f"json    : {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
