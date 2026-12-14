"""Phase 4.2 端到端演示脚本：合成新孔 DH-003/DH-004 全流程。

流程：生成六类文件 → data/incoming → 自动识别/QAQC/去重 → 审核通过
→ 数据版本入库 → 轨迹重建。模型更新链由 model_update_service 触发。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(r"E:\GeoLab")
sys.path.insert(0, str(ROOT / "src"))

from web_app.ingestion_service import IngestionService  # noqa: E402
from ingestion_engine.trajectories import rebuild_trajectories  # noqa: E402


def write_csv(name: str, header: list[str], rows: list[list]) -> Path:
    p = ROOT / "data" / "incoming" / name
    lines = [",".join(header)] + [",".join(str(v) for v in r) for r in rows]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def make_hole(hole: str, east: float, dip_az: float, td: float):
    write_csv(f"collar_{hole}.csv",
              ["hole_id", "east", "north", "elev", "total_depth",
               "coordinate_crs", "elevation_datum"],
              [[hole, east, 5300.0, 500.0, td, "EPSG:4547", "EGM2008"]])
    write_csv(f"survey_{hole}.csv",
              ["hole_id", "md", "azimuth", "inclination"],
              [[hole, 0.0, dip_az, 5.0],
               [hole, round(td * 0.4, 1), dip_az, 5.0],
               [hole, td, dip_az, 5.0]])
    write_csv(f"lithology_{hole}.csv",
              ["hole_id", "from_depth", "to_depth", "lithology_code",
               "lithology_description"],
              [[hole, 0.0, 50.0, "OVB", "Overburden"],
               [hole, 50.0, td, "SKN", "Skarn"]])
    rows, sid = [], 1
    profile = {"Mo": ("%", 0.08), "Cu": ("%", 0.3),
               "Re": ("g/t", 0.5), "Au": ("g/t", 0.15), "Ag": ("g/t", 2.0)}
    prefix = f"S{int(hole[-1])}0"  # S30x / S40x，跨孔唯一
    for i, (from_d, to_d) in enumerate([(0, 10), (10, 20), (20, 30)]):
        for el, (unit, base) in profile.items():
            rows.append([hole, f"{prefix}{sid:02d}", from_d, to_d, el,
                         round(base * (1 + 0.2 * i), 3), unit])
            sid += 1
    write_csv(f"assay_{hole}.csv",
              ["hole_id", "sample_id", "from_depth", "to_depth", "analyte",
               "value", "unit"], rows)
    write_csv(f"structure_{hole}.csv",
              ["hole_id", "md", "structure_type", "dip", "dip_direction"],
              [[hole, 30.0, "VEIN", 60.0, 90.0]])
    write_csv(f"density_{hole}.csv",
              ["hole_id", "sample_id", "from_depth", "to_depth", "density"],
              [[hole, "D01", 10.0, 20.0, 2.70],
               [hole, "D02", 20.0, 30.0, 2.72]])


def main() -> None:
    make_hole("DH-003", 5450.0, 45.0, 260.0)
    make_hole("DH-004", 5550.0, 315.0, 240.0)
    svc = IngestionService(ROOT)
    batch = svc.process_incoming()
    if batch is None:
        print("NO_BATCH")
        return
    print("BATCH", batch.batch_id, batch.status)
    print("REPORT", svc.report_markdown(batch.batch_id)[:400].replace("\n", " | "))
    res = svc.approve(batch.batch_id, reviewer="demo-operator",
                      note="Phase 4.2 合成新孔演示")
    print("APPROVE", res.get("status"), "->", res.get("data_version"))
    meta = rebuild_trajectories(ROOT)
    print("TRAJ", meta["run_id"], "holes:", sorted(meta["holes"]),
          "n_points:", meta["n_points"], "errors:", meta["errors"])


if __name__ == "__main__":
    main()
