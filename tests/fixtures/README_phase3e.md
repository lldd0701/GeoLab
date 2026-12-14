# GeoLab — Phase 3E 合成单元测试数据（人工构造，非真实矿床数据）

本目录所有 CSV 均为人工构造的合成数据，仅用于单元测试与算法验证，
**严禁**当作真实矿床数据使用，严禁移入 data/raw。

- assay_multielement.csv：多元素化验长表（Mo/Cu/Re/Au/Ag），
  含长样品、缺失区间、区间重叠、低于检出限（Mo S40，DL=0.02）、
  跨估值域样品（Mo S21，[96,106) 跨 DH-001 的 ED-01/ED-02 边界）。
- domains_definition.csv：统一域定义（3 个估值域 + 3 个岩性域）。
- estimation_domains.csv：人工解释估值域区间。
