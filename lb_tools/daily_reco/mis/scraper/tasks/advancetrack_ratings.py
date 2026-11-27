import json

import pandas as pd
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base import Task

REQUIRED_COLUMNS = [
    "PartnerResponsible",
    "PartnerAssociates",
    "CustomerName",
    "ClientName",
    "CustomerDepartmentName",
    "ClientRef",
    "JobId",
    "JobName",
    "JobType",
    "ReviewerName",
    "DateReviewed",
    "FileAccuracy",
    "Queries",
    "WorkingPapers",
    "TimelyDelivery",
    "TotalScore",
    "NumberRejections",
    "HasComments",
]

COLUMN_RENAME_MAP = {
    "PartnerResponsible": "Responsible",
    "PartnerAssociates": "Associates",
    "CustomerName": "Customer",
    "ClientName": "Client",
    "CustomerDepartmentName": "Department",
    "ClientRef": "Ref",
    "JobId": "Job ID",
    "JobName": "Job Name",
    "JobType": "Job Type",
    "ReviewerName": "Reviewer",
    "DateReviewed": "Date",
    "FileAccuracy": "File Accuracy",
    "Queries": "Queries",
    "WorkingPapers": "Working Papers",
    "TimelyDelivery": "Timely Delivery",
    "TotalScore": "Total",
    "NumberRejections": "Rejected",
    "HasComments": "Comments",
}


class AdvanceTrackRatingsTask(Task):
    """Writes 'AdvanceTrack Job Ratings Report.xlsx' into the Delivered day
    folder, then quits the Selenium driver - Selenium's job is done after
    this task."""

    name = "advancetrack_ratings"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver

        driver.set_page_load_timeout(300)
        base_url = f"{config.advancetrack_base_url}/JobRatings/GetJobRatingsAsKendoDataSource"

        count_url = f"{base_url}?sort=PartnerResponsible-asc&page=1&pageSize=1&group=&filter="
        driver.get(count_url)
        total_value = json.loads(driver.find_element(By.XPATH, "//pre").text)["Total"]
        print(total_value)

        data_url = f"{base_url}?sort=PartnerResponsible-asc&page=1&pageSize={total_value}&group=&filter="
        print(data_url)

        driver.get(data_url)
        ctx.wait = WebDriverWait(driver, 600)
        driver.set_page_load_timeout(600)
        alljobs = driver.find_element(By.XPATH, "//pre").text
        ctx.wait = WebDriverWait(driver, 600)

        print("data--captured")
        data = json.loads(alljobs)
        df = pd.DataFrame(data["Data"])
        print("filtering--data")

        df["DateReviewed"] = pd.to_datetime(df["DateReviewed"], errors="coerce")
        df["DateReviewed"] = (df["DateReviewed"] - pd.Timestamp("1899-12-30")) // pd.Timedelta("1D")

        df = df.map(lambda x: x.strip() if isinstance(x, str) else x)
        df = df.map(lambda x: " ".join(x.split()) if isinstance(x, str) else x)

        df_sorted_columns = df[REQUIRED_COLUMNS]
        print("sorting--data")
        df_sorted_columns = df_sorted_columns.rename(columns=COLUMN_RENAME_MAP)

        folder_path = config.yesterday_delivered_day_folder()
        df_sorted_columns.to_excel(folder_path + "\\AdvanceTrack Job Ratings Report.xlsx", index=False)
        print("Rattings Created")
