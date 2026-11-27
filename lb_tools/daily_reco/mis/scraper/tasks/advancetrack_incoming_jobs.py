import os

from ..kendo_jobs import build_jobs_dataframe, empty_jobs_dataframe, fetch_kendo_json, fetch_kendo_total
from .base import Task

_INCOMING_FILTER = "JobStatusName~eq~%27Incoming%27"


class AdvanceTrackIncomingJobsTask(Task):
    """Writes 'Missed incoming Jobs.xlsx' into the Incoming day folder, and
    stores `pending_jobs` in ctx.state for downstream Excel macro tasks."""

    name = "advancetrack_incoming_jobs"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        base_url = f"{config.advancetrack_base_url}/Jobs/GetJobsAsKendoDataSource"

        count_url = f"{base_url}?sort=&page=1&group=&filter={_INCOMING_FILTER}"
        total_value = fetch_kendo_total(driver, count_url)

        folder_path = config.today_incoming_day_folder()
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"Folder created at: {folder_path}")
        else:
            print(f"Folder already exists at: {folder_path}")

        if total_value != 0:
            print(total_value)
            data_url = f"{base_url}?sort=&page=1&pageSize={total_value}&group=&filter={_INCOMING_FILTER}"
            data = fetch_kendo_json(driver, data_url)
            df_sorted_columns = build_jobs_dataframe(data)
            df_sorted_columns.to_excel(folder_path + "\\Missed incoming Jobs.xlsx", index=False)
            print("incoming Jobs Created")
            ctx.state["pending_jobs"] = True
        else:
            empty_jobs_dataframe().to_excel(folder_path + "\\Missed incoming Jobs.xlsx", index=False)
            ctx.state["pending_jobs"] = False
