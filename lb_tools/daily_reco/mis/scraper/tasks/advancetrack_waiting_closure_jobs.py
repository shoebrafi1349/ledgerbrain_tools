import os

from ..kendo_jobs import build_jobs_dataframe, empty_jobs_dataframe, fetch_kendo_json, fetch_kendo_total
from .base import Task

_WAITING_CLOSURE_FILTER = "JobStatusName~eq~%27Waiting%20Closure%27"


class AdvanceTrackWaitingClosureJobsTask(Task):
    """Pulls every job in 'Waiting Closure' status directly via the Kendo
    API (the same endpoint/pattern as advancetrack_incoming_jobs.py) and
    writes 'Waiting Closure Jobs.xlsx' into the Delivered day folder.

    Exists alongside advancetrack_partner_jobs.py's UI-driven Partner Jobs
    export (grid filter + "Export to Excel"), which was found to miss some
    jobs that are genuinely in Waiting Closure status -- delivered_reco.py
    checks both sources before flagging a delivered exception, so a job
    dropped by one export doesn't turn into a false positive."""

    name = "advancetrack_waiting_closure_jobs"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        base_url = f"{config.advancetrack_base_url}/Jobs/GetJobsAsKendoDataSource"

        count_url = f"{base_url}?sort=&page=1&pageSize=1&group=&filter={_WAITING_CLOSURE_FILTER}"
        total_value = fetch_kendo_total(driver, count_url)
        print(total_value)

        folder_path = config.yesterday_delivered_day_folder()
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"Folder created at: {folder_path}")
        else:
            print(f"Folder already exists at: {folder_path}")

        if total_value != 0:
            data_url = f"{base_url}?sort=&page=1&pageSize={total_value}&group=&filter={_WAITING_CLOSURE_FILTER}"
            data = fetch_kendo_json(driver, data_url)
            df_sorted_columns = build_jobs_dataframe(data)
            df_sorted_columns.to_excel(folder_path + "\\Waiting Closure Jobs.xlsx", index=False)
            print("Waiting Closure Jobs Created")
        else:
            empty_jobs_dataframe().to_excel(folder_path + "\\Waiting Closure Jobs.xlsx", index=False)
