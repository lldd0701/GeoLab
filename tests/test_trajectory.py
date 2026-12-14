"""GeoLab — 三维钻孔轨迹测试（Minimum Curvature）。

全部使用合成数据（tests/fixtures，人工构造的单元测试数据）。
所有期望值均由测试内独立实现的公式参考计算核对。
"""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from data_engine.schemas import CollarRow, SurveyRow  # noqa: E402
from drillhole_engine.trajectory import (  # noqa: E402
    build_trajectory,
    dogleg_angle,
    inclination_to_theta,
    ratio_factor,
    tangent_vector,
)


def _collar(x=5000.0, y=5000.0, z=500.0, depth=200.0, hole="DH-T"):
    return CollarRow(hole_id=hole, x=x, y=y, z=z, total_depth=depth,
                     coordinate_crs="EPSG:4547", elevation_datum="EGM2008")


def _survey(hole, mds, incs, azis, convention="down_from_vertical"):
    return [SurveyRow(hole_id=hole, md=float(m), azimuth=float(a),
                      inclination=float(i),
                      inclination_convention=convention,
                      azimuth_reference="true_north")
            for m, i, a in zip(mds, incs, azis)]


def test_vertical_hole():
    """完全垂直钻孔：X/Y 不变，Z 随 MD 线性下降。"""
    traj = build_trajectory(_collar(), _survey("DH-T", [0, 50, 100, 150, 200],
                                               [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]))
    p = traj.positions
    assert np.allclose(p[:, 0], 5000.0, atol=1e-9)
    assert np.allclose(p[:, 1], 5000.0, atol=1e-9)
    assert np.allclose(p[:, 2], 500.0 - traj._mds, atol=1e-9)


def test_straight_inclined_hole():
    """固定倾角/方位：直线，按独立三角公式核对。"""
    inc, azi = 30.0, 90.0  # 倾角 30°（自铅垂），方位 90°（正东）
    mds = [0, 100, 200]
    traj = build_trajectory(_collar(), _survey("DH-T", mds, [inc] * 3, [azi] * 3))
    theta = math.radians(inc)
    az = math.radians(azi)
    # 独立参考：ΔE = s·sinθ·sinAz，ΔN = s·sinθ·cosAz，ΔD = s·cosθ
    for s, (x, y, z) in zip(mds, traj.positions):
        assert x == pytest.approx(5000.0 + s * math.sin(theta) * math.sin(az), abs=1e-9)
        assert y == pytest.approx(5000.0 + s * math.sin(theta) * math.cos(az), abs=1e-9)
        assert z == pytest.approx(500.0 - s * math.cos(theta), abs=1e-9)


def test_azimuth_change():
    """方位角变化：与独立最小曲率公式参考值核对。"""
    t1 = tangent_vector(math.radians(30), 0.0)
    t2 = tangent_vector(math.radians(30), 90.0)
    beta = dogleg_angle(t1, t2)
    rf = ratio_factor(beta)
    s = 100.0
    dE = s / 2 * (t1[0] + t2[0]) * rf
    dN = s / 2 * (t1[1] + t2[1]) * rf
    dD = s / 2 * (t1[2] + t2[2]) * rf
    traj = build_trajectory(_collar(), _survey("DH-T", [0, 100], [30, 30], [0, 90]))
    x, y, z = traj.positions[-1]
    assert x == pytest.approx(5000.0 + dE, abs=1e-9)
    assert y == pytest.approx(5000.0 + dN, abs=1e-9)
    assert z == pytest.approx(500.0 - dD, abs=1e-9)


def test_multi_segment():
    """多段测斜：逐段独立计算后累计核对。"""
    segs = [(0, 30, 0), (80, 30, 60), (160, 45, 60)]
    traj = build_trajectory(_collar(), _survey("DH-T", [s[0] for s in segs],
                                               [s[1] for s in segs],
                                               [s[2] for s in segs]))
    x, y, z = 5000.0, 5000.0, 500.0
    prev = None
    for (md, inc, azi) in segs:
        t = tangent_vector(math.radians(inc), azi)
        if prev is not None:
            seg = md - prev[0]
            beta = dogleg_angle(prev[1], t)
            rf = ratio_factor(beta)
            d = seg / 2 * (prev[1] + t) * rf
            x += d[0]; y += d[1]; z -= d[2]
        else:
            x += md * t[0]; y += md * t[1]; z -= md * t[2]
        prev = (md, t)
    assert np.allclose([x, y, z], traj.positions[-1], atol=1e-9)


def test_md_duplicate_rejected():
    with pytest.raises(ValueError):
        build_trajectory(_collar(), _survey("DH-T", [0, 50, 50, 100],
                                            [10, 10, 10, 10], [0, 0, 0, 0]))


def test_md_non_increasing_rejected():
    with pytest.raises(ValueError):
        build_trajectory(_collar(), _survey("DH-T", [0, 50, 40, 100],
                                            [10, 10, 10, 10], [0, 0, 0, 0]))


def test_query_mid_segment_matches_formula():
    """任意 MD 插值：段内 40% 处与独立公式核对。"""
    inc1, azi1, inc2, azi2 = 30.0, 0.0, 30.0, 90.0
    traj = build_trajectory(_collar(), _survey("DH-T", [0, 100], [inc1, inc2],
                                               [azi1, azi2]))
    t1 = tangent_vector(math.radians(inc1), azi1)
    t2 = tangent_vector(math.radians(inc2), azi2)
    beta = dogleg_angle(t1, t2)
    f = 0.4
    w1 = math.sin((1 - f) * beta) / math.sin(beta)
    w2 = math.sin(f * beta) / math.sin(beta)
    tm = w1 * t1 + w2 * t2
    rf_f = 2.0 / (f * beta) * math.tan(f * beta / 2.0)
    d = 100.0 * f / 2.0 * (t1 + tm) * rf_f
    q = traj.query_md(40.0)
    assert q["x"] == pytest.approx(5000.0 + d[0], abs=1e-9)
    assert q["y"] == pytest.approx(5000.0 + d[1], abs=1e-9)
    assert q["z"] == pytest.approx(500.0 - d[2], abs=1e-9)
    assert q["is_extrapolated"] is False


def test_extrapolation_flags():
    """测斜末端外推必须标记；首测点之上同样标记。"""
    traj = build_trajectory(_collar(), _survey("DH-T", [50, 100, 150],
                                               [30, 30, 30], [0, 0, 0]))
    q_below = traj.query_md(20.0)   # 第一测点(50)之上
    q_beyond = traj.query_md(400.0)  # 最后测点(150)之下
    assert q_below["is_extrapolated"] and q_below["extrapolation"] == "above_first_survey"
    assert q_beyond["is_extrapolated"] and q_beyond["extrapolation"] == "beyond_last_survey"
    # 外推方向为最后姿态直线
    t = tangent_vector(math.radians(30), 0.0)
    assert q_beyond["z"] == pytest.approx(traj.positions[-1, 2] - (400 - 150) * t[2], abs=1e-9)


def test_interval_localization():
    """样品区间空间定位：端点、中点与外推标记。"""
    traj = build_trajectory(_collar(), _survey("DH-T", [0, 100, 200],
                                               [30, 30, 30], [90, 90, 90]))
    loc = traj.interval_position(20.0, 80.0)
    assert loc["from_xyz"][2] == pytest.approx(500.0 - 20.0 * math.cos(math.radians(30)), abs=1e-9)
    assert loc["to_xyz"][2] == pytest.approx(500.0 - 80.0 * math.cos(math.radians(30)), abs=1e-9)
    assert loc["mid_xyz"][2] == pytest.approx((loc["from_xyz"][2] + loc["to_xyz"][2]) / 2, abs=1e-9)
    assert not loc["from_is_extrapolated"] and not loc["to_is_extrapolated"]


def test_inclination_conventions_equivalent():
    """两种倾角约定的等价性：from_horizontal 60° == down_from_vertical 30°。"""
    t1 = build_trajectory(_collar(hole="H1"),
                          _survey("H1", [0, 100], [30, 30], [0, 0], "down_from_vertical"))
    t2 = build_trajectory(_collar(hole="H2"),
                          _survey("H2", [0, 100], [60, 60], [0, 0], "from_horizontal"))
    assert np.allclose(t1.positions, t2.positions, atol=1e-9)
