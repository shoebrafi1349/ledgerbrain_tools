"""Checks the Returned by Customer report logic (snapshots, working-day
lookback, pruning). Run: python tests/verify_returned.py"""
import os
import sys
import tempfile
from datetime import date

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lb_tools", "daily_reco", "mis"))
from reco_py import returned_reco as rr  # noqa: E402


class _Cfg:
    def __init__(self, root, today):
        self.root = root
        self.today_date_dt = today

    def returned_snapshot_folder(self):
        return os.path.join(self.root, "Snapshots")

    def today_returned_day_folder(self):
        return os.path.join(self.root, "out")


def _snap(cfg, d, ids, col="Job ID"):
    os.makedirs(cfg.returned_snapshot_folder(), exist_ok=True)
    pd.DataFrame({col: ids, "Job": [f"job {i}" for i in ids]}).to_excel(rr.snapshot_path(cfg, d), index=False)


def main():
    # Working-day counting
    assert rr.working_days_between(date(2026, 12, 10), date(2026, 12, 14)) == 2  # Thu -> Mon
    assert rr.working_days_between(date(2026, 12, 11), date(2026, 12, 14)) == 1  # Fri -> Mon
    assert rr.working_days_between(date(2026, 12, 9), date(2026, 12, 11)) == 2   # Wed -> Fri

    with tempfile.TemporaryDirectory() as root:
        today = date(2026, 12, 14)  # Monday
        cfg = _Cfg(root, today)
        assert rr.build_returned_reco(cfg) is None  # no snapshot today -> skipped

        _snap(cfg, date(2026, 12, 7), [111111])                       # 5 working days old -> pruned
        _snap(cfg, date(2026, 12, 8), [222222])                       # 4 working days old -> kept
        _snap(cfg, date(2026, 12, 9), [385065, 385865, 385226])        # 3 working days old -> counts
        _snap(cfg, date(2026, 12, 10), [385065, 386639])              # 2 working days back -> counts (Thu, Fri, Mon)
        _snap(cfg, date(2026, 12, 11), [384934])                      # 1 working day back -> does not count
        _snap(cfg, today, [385065, 384934, 386638, 385226, 386639], col="JobID")

        removed = rr.prune_snapshots(cfg, today)
        assert len(removed) == 1 and "07-12-2026" in removed[0], removed

        res = rr.build_returned_reco(cfg, exception_ids={"385226"})
        out = pd.read_excel(res["output_path"])
        assert list(out["JobID"]) == [385065, 386639], out
        assert out["On list since"][0] == "09-12-2026"
        assert out["Working days on list"][0] == 4  # Wed, Thu, Fri, Mon
        assert res["draft"]["attachment_path"] == res["output_path"]

        res = rr.build_returned_reco(cfg)
        got = pd.read_excel(res["output_path"])
        assert sorted(got["JobID"]) == [385065, 385226, 386639], got
        assert int(got[got["JobID"] == 386639]["Working days on list"].iloc[0]) == 3

        # Nothing old enough -> empty report, no attachment
        cfg2 = _Cfg(os.path.join(root, "b"), today)
        _snap(cfg2, date(2026, 12, 11), [385065])
        _snap(cfg2, today, [385065])
        res = rr.build_returned_reco(cfg2)
        assert res["rows"] == 0 and res["draft"]["attachment_path"] is None
    print("verify_returned: all checks passed")


if __name__ == "__main__":
    main()
