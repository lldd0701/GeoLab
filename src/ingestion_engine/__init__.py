"""GeoLab — 数据接入引擎（Phase 4.2）。

新钻孔数据进入系统后：自动识别、QA/QC、审核、入库，并刷新三维钻孔
和相关模型。核心能力：

- detection  ：文件类型自动识别 + 字段同义词映射
- pipeline   ：识别 → 标准化 → QA/QC → 差异比较 → 导入报告 → 审核入库
- registry   ：批次/指纹/数据版本持久化登记表
- trajectories：钻孔轨迹重建（模型更新任务之一）
- monitor    ：data/incoming 文件夹自动监控（Watchdog）

纪律：
- 复用 data_engine / qaqc_engine / drillhole_engine，不重写规则与算法；
- SHA-256 去重；审核通过才进入项目数据版本，历史版本不覆盖；
- 全部输入为合成数据时如实标注，不得冒充真实矿床数据。
"""

from .detection import detect, detect_file_type, map_columns
from .monitor import IncomingMonitor
from .pipeline import (approve_batch, baseline_tables, compute_diff,
                       process_batch, reject_batch)
from .registry import IngestionRegistry
from .schemas import BatchRecord, FileRecord, STATUSES
from .trajectories import rebuild_trajectories

__version__ = "0.4.2"

__all__ = [
    "__version__",
    "STATUSES",
    "FileRecord",
    "BatchRecord",
    "IngestionRegistry",
    "IncomingMonitor",
    "detect",
    "detect_file_type",
    "map_columns",
    "process_batch",
    "approve_batch",
    "reject_batch",
    "compute_diff",
    "baseline_tables",
    "rebuild_trajectories",
]
