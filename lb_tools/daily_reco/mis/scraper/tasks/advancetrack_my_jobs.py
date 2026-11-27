from ..kendo_jobs import build_jobs_dataframe, fetch_kendo_json, fetch_kendo_total
from .base import Task

_STATUS_FILTER = (
    "JobStatusName~eq~%27Incoming%27~or~JobStatusName~eq~%27Pending%20Allocation%27"
    "~or~JobStatusName~eq~%27In%20Progress%27~or~JobStatusName~eq~%27On%20Hold%27"
    "~or~JobStatusName~eq~%27Returned%20from%20Hold%27~or~JobStatusName~eq~%27Outgoing%27"
)


class AdvanceTrackMyJobsTask(Task):
    """Pulls every job in an active status and writes 'My Jobs.xlsx' into
    the 4 Stats day folder."""

    name = "advancetrack_my_jobs"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        base_url = f"{config.advancetrack_base_url}/Jobs/GetJobsAsKendoDataSource"

        count_url = f"{base_url}?sort=JobId-desc&page=1&pageSize=1&group=&filter={_STATUS_FILTER}"
        total_value = fetch_kendo_total(driver, count_url)
        print(total_value)

        data_url = (
            f"{base_url}?sort=JobId-desc&page=1&pageSize={total_value}&group=&filter={_STATUS_FILTER}"
        )
        data = fetch_kendo_json(driver, data_url)
        df_sorted_columns = build_jobs_dataframe(data)

        folder_path = config.today_stats_day_folder()
        df_sorted_columns.to_excel(folder_path + "\\My Jobs.xlsx", index=False)
        print("My Jobs Created")
