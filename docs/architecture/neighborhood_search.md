# 搜索邻域引擎说明（Phase 3F-2）

## 1. 目标

为每个估值目标建立**真正的三维局部搜索椭球**，只把有资格参与估值的
邻域样品交给克里金求解器。搜索椭球与变异函数主方向一致。

## 2. 参数（NeighborhoodConfig）

| 参数 | 含义 |
|---|---|
| major_range / semi_major_range / minor_range | 搜索椭球三轴变程（m），须 major ≥ semi ≥ minor > 0 |
| major_azimuth_deg | 主轴方位角：自北（+Y）顺时针 0–360° |
| major_plunge_deg | 主轴倾伏：自水平面向下为正 −90–90° |
| rotation_convention | 当前唯一支持 azplunge_clockwise_from_north |
| min_points / max_points | 邻域最小/最大样品数（不足 min_points → INSUFFICIENT_NEIGHBORS） |
| max_samples_per_hole | 每孔最大样品数（防单孔主导） |
| min_sectors / max_per_sector | 八分区方向约束（防样品集中在单一方位） |
| search_radius_factor | 搜索半径放大系数（≥1，余量采样后择优） |
| allow_insufficient | false：样品不足直接阻断（禁止全域平均替代） |

## 3. 各向异性坐标变换

- 方位/倾伏 → 主轴系三轴：
  `u = (sin az·cos pl, cos az·cos pl, −sin pl)`（主轴），
  `v`（水平面内垂直 u）、`w = u×v`。
- 变换空间内的搜索半径 R 对应主轴范围 R、semi 方向 R·semi/major、
  minor 方向 R·minor/major（major 最长）。
- azplunge → GSTools angles：`θz=arcsin(cos az·cos pl)`、
  `θy=atan2(sin pl, sin az·cos pl)`、`θx=0`（仅 semi_major==minor 时成立；
  三轴不等须显式 gstools_angles）。
- 与 GSTools `isometrize`（先 derotate 后各向同性化）保持同一坐标语义，
  测试验证：**最大变程方向搜索范围最长、次长变程次之、最小变程最短，
  旋转后椭球方向与理论主方向一致**。

## 4. 搜索流程

1. 目标点与目标域 → 域内 cKDTree（每域独立树，变换后空间）；
2. 球查询（半径 = search_radius_factor × 各向同性半径）→ 候选集；
3. 剔除排除索引（交叉验证留出样品）；
4. 按变换后距离升序，逐点收纳入邻域：
   - 超过 max_points 停止；
   - 每孔计数超过 max_samples_per_hole 跳过该孔后续样品；
   - 八分区计数（主轴系投影象限）受 max_per_sector 约束（min_sectors 优先）；
5. 邻域样品数 < min_points → status=INSUFFICIENT_NEIGHBORS；
   否则返回 NeighborhoodResult。

## 5. NeighborhoodResult

indices（输入数组索引，按距离升序）、distances（原始空间欧氏距离）、
hole_ids、sector_counts（八分区计数）、max_distance（最远样品原始距离）、
status（OK | INSUFFICIENT_NEIGHBORS）。

## 6. 纪律

- **不允许跨估值域搜索**（每域独立 cKDTree）；
- 不足最小样品数时标记 INSUFFICIENT_NEIGHBORS，
  **不允许自动采用全域平均品位替代失败估值**；
- 与 PyKrige 原生 n_closest_points 移动窗口是两套逻辑，
  不混用（PyKrige 原生移动窗口先独立测试，GeoLab 自定义搜索为生产接口候选）；
- 所有角度与坐标定义以本文件与 `direction_convention.py` 为准；
  真实项目参数不得硬编码（从 config/algorithm_profiles 加载并记录来源）。
