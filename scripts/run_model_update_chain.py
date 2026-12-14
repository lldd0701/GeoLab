"""Phase 4.2 演示：触发模型更新链（真实任务，非 mock）。

trajectory → geological_model → domains → grade_estimation → block_model
完成后打印各任务状态；历史记录持久化在 data/processed/model_updates/state.json。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(r"E:\GeoLab")
sys.path.insert(0, str(ROOT / "src"))

from web_app.model_update_service import ModelUpdateService  # noqa: E402


def main() -> None:
    svc = ModelUpdateService(ROOT)
    print("chain start:", svc.run_chain(), flush=True)
    deadline = time.time() + 3600
    while time.time() < deadline:
        statuses = [r.status for r in svc.runs()]
        if all(s in ("SUCCESS", "FAILED", "SKIPPED") for s in statuses):
            break
        time.sleep(3)
    for r in svc.runs():
        print(r.task, r.status, r.error or "", flush=True)
        print("  meta:", {k: v for k, v in r.meta.items()
                          if k in ("run_id", "n_holes", "model_changed",
                                   "mu_run_id")}, flush=True)


if __name__ == "__main__":
    main()
