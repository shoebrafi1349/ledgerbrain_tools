import os

from ..kendo_jobs import build_jobs_dataframe, empty_jobs_dataframe, fetch_kendo_json, fetch_kendo_total
from .base import Task

_RETURNED_FILTER = "JobStatusName~eq~%27Returned%20by%20Customer%27"


class AdvanceTrackReturnedJobsTask(Task):
    """Saves today's snapshot of every job in 'Returned by Customer' status
    (same Kendo endpoint as advancetrack_incoming_jobs.py) into the
    Returned by Customer Snapshots folder, then prunes snapshots older than
    the lookback window. reco_py/returned_reco.py compares today's snapshot
    with the older ones to find jobs stuck in that status."""

    name = "advancetrack_returned_jobs"

    def run(self, ctx):
        from reco_py.returned_reco import prune_snapshots, snapshot_path

        config = ctx.config
        driver = ctx.driver
        base_url = f"{config.advancetrack_base_url}/Jobs/GetJobsAsKendoDataSource"

        count_url = f"{base_url}?sort=&page=1&pageSize=1&group=&filter={_RETURNED_FILTER}"
        total_value = fetch_kendo_total(driver, count_url)
        print(f"Returned by Customer jobs: {total_value}")

        folder = config.returned_snapshot_folder()
        os.makedirs(folder, exist_ok=True)
        out = snapshot_path(config, config.today_date_dt)

        if total_value != 0:
            data_url = f"{base_url}?sort=&page=1&pageSize={total_value}&group=&filter={_RETURNED_FILTER}"
            data = fetch_kendo_json(driver, data_url)
            build_jobs_dataframe(data).to_excel(out, index=False)
        else:
            empty_jobs_dataframe().to_excel(out, index=False)
        print(f"Returned by Customer snapshot saved: {out}")

        for removed in prune_snapshots(config, config.today_date_dt):
            print(f"Old snapshot removed: {removed}")
