"""GeoLab — Orebit 01-Emas Epithermal 数据集适配器。

把 Orebit Synthetic Drillhole Datasets 的 `01-emas-epitermal` 原始 CSV
（宽表化验、BHID/AT/DIP 列名、DIP 自水平面起算、SG 内嵌于化验表）转换为
GeoLab 六类标准数据模型 CSV：

- collar.csv   hole_id, x, y, z, total_depth, coordinate_crs, elevation_datum
- survey.csv   hole_id, md, azimuth, inclination, inclination_convention,
               azimuth_reference（DIP 自水平面向下为正 → from_horizontal）
- lithology.csv hole_id, from_depth, to_depth, lithology_code,
               lithology_description（ALT 蚀变代码）
- assay.csv    长表：hole_id, sample_id, from_depth, to_depth, analyte,
               value, unit, detection_limit（未采样区间无化验，不生成行；
               低于检出限保留原值并携带 detection_limit，由读取器派生
               below_detection 标记，绝不自动转零）
- density.csv  hole_id, sample_id, from_depth, to_depth, density,
               density_unit=g/cm3（bulk density，来自化验表 SG 列）

数据来源：https://github.com/ghoziankarami/orebit-datasets（CC BY 4.0，
全合成数据，虚构勘查区 Cikaruncang，不包含任何真实矿床数据）。

单位与约定：
- 坐标：WGS84 / UTM 48S（EPSG:32748），米；Z 向上为正
- 方位角：自北顺时针，°（数据源未声明基准，按 true_north 记录并在
  验收报告中标注假设）
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

DATASET_DIR = PROJECT_ROOT / "data" / "external" / "orebit-datasets" / \
    "01-emas-epitermal"

SOURCE_URL = "https://github.com/ghoziankarami/orebit-datasets"
SOURCE_LICENSE = "CC BY 4.0"

# 检出限（数据字典：低于检出限报告为半检出限值）
DETECTION_LIMITS = {"Au": 0.01, "Ag": 0.5}
UNIT = "g/t"


def sample_id_of(hole_id: str, from_d: float, to_d: float) -> str:
    """确定性样品号：孔号 + 区间（源数据无 sample_id 列，逐区间派生）。"""
    return f"{hole_id}-{from_d:.2f}-{to_d:.2f}"


def convert_dataset(src_dir: str | Path | None = None,
                    out_dir: str | Path | None = None) -> dict[str, Any]:
    """把 4 个原始 CSV 转换为 5 个 GeoLab 标准 CSV。

    参数：
    - src_dir: 原始数据集目录（默认 data/external/orebit-datasets/01-emas-epitermal）
    - out_dir: 输出目录（默认 data/incoming，由接入管线处理）

    返回统计信息（各表行数、孔数、Au/Ag 化验行数与低于检出限行数等）。
    """
    src = Path(src_dir) if src_dir else DATASET_DIR
    out = Path(out_dir) if out_dir else PROJECT_ROOT / "data" / "incoming"
    out.mkdir(parents=True, exist_ok=True)

    collar = pd.read_csv(src / "collar.csv")
    survey = pd.read_csv(src / "survey.csv")
    litho = pd.read_csv(src / "litho.csv")
    assay = pd.read_csv(src / "assay.csv")

    # ------------------------------------------------------------- collar
    collar_std = pd.DataFrame({
        "hole_id": collar["BHID"].astype(str),
        "x": collar["XCOLLAR"],
        "y": collar["YCOLLAR"],
        "z": collar["ZCOLLAR"],
        "total_depth": collar["TD"],
        "coordinate_crs": "EPSG:32748",
        "elevation_datum": "",
    })

    # ------------------------------------------------------------- survey
    survey_std = pd.DataFrame({
        "hole_id": survey["BHID"].astype(str),
        "md": survey["AT"],
        "azimuth": survey["AZ"],
        "inclination": survey["DIP"],
        "inclination_convention": "from_horizontal",
        "azimuth_reference": "true_north",
    })

    # ----------------------------------------------------------- lithology
    litho_std = pd.DataFrame({
        "hole_id": litho["BHID"].astype(str),
        "from_depth": litho["FROM"],
        "to_depth": litho["TO"],
        "lithology_code": litho["LITH"].astype(str),
        "lithology_description": litho["ALT"].astype(str),
    })

    # -------------------------------------------------------------- assay
    # 宽表 → 长表：未采样区间（Au/Ag 均为 NaN）不生成化验行；
    # 低于检出限的 0.005 / 0.25 原值保留，detection_limit 供读取器
    # 派生 below_detection 标记。
    melted = assay.melt(
        id_vars=["BHID", "FROM", "TO"],
        value_vars=["AU_GPT", "AG_GPT"],
        var_name="src_col", value_name="value",
    )
    melted["analyte"] = melted["src_col"].map(
        {"AU_GPT": "Au", "AG_GPT": "Ag"})
    melted = melted.dropna(subset=["value"]).reset_index(drop=True)
    assay_std = pd.DataFrame({
        "hole_id": melted["BHID"].astype(str),
        "sample_id": [
            sample_id_of(h, f, t)
            for h, f, t in zip(melted["BHID"].astype(str),
                               melted["FROM"], melted["TO"])
        ],
        "from_depth": melted["FROM"],
        "to_depth": melted["TO"],
        "analyte": melted["analyte"],
        "value": melted["value"],
        "unit": UNIT,
        "detection_limit": melted["analyte"].map(DETECTION_LIMITS),
    })

    # ------------------------------------------------------------- density
    sg = assay.dropna(subset=["SG"])
    density_std = pd.DataFrame({
        "hole_id": sg["BHID"].astype(str),
        "sample_id": [
            sample_id_of(h, f, t)
            for h, f, t in zip(sg["BHID"].astype(str), sg["FROM"], sg["TO"])
        ],
        "from_depth": sg["FROM"],
        "to_depth": sg["TO"],
        "density": sg["SG"],
        "density_unit": "g/cm3",
        "measurement_method": "",
    })

    tables = {
        "collar": collar_std,
        "survey": survey_std,
        "lithology": litho_std,
        "assay": assay_std,
        "density": density_std,
    }
    for name, frame in tables.items():
        frame.to_csv(out / f"{name}.csv", index=False, encoding="utf-8-sig")

    below = {
        a: int(((assay_std["analyte"] == a)
                & (assay_std["value"] < DETECTION_LIMITS[a])).sum())
        for a in DETECTION_LIMITS
    }
    stats = {
        "source_dir": str(src),
        "out_dir": str(out),
        "source_url": SOURCE_URL,
        "license": SOURCE_LICENSE,
        "n_holes": int(collar_std["hole_id"].nunique()),
        "total_drilled_m": float(collar_std["total_depth"].sum()),
        "survey_rows": int(len(survey_std)),
        "lithology_rows": int(len(litho_std)),
        "assay_rows": int(len(assay_std)),
        "assay_au_rows": int((assay_std["analyte"] == "Au").sum()),
        "assay_ag_rows": int((assay_std["analyte"] == "Ag").sum()),
        "below_detection": below,
        "density_rows": int(len(density_std)),
        "sg_range": [float(sg["SG"].min()), float(sg["SG"].max())],
        "lith_codes": sorted(litho_std["lithology_code"].unique().tolist()),
        "alt_codes": sorted(
            litho_std["lithology_description"].unique().tolist()),
    }
    return stats


if __name__ == "__main__":
    import json
    print(json.dumps(convert_dataset(), ensure_ascii=False, indent=2,
                     default=str))
