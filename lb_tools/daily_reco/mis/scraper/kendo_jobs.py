import json

import pandas as pd
from selenium.webdriver.common.by import By

REQUIRED_COLUMNS = [
    "JobId",
    "JobName",
    "ApprovedDate",
    "DueDate",
    "Estimate",
    "JobTierName",
    "CustomerName",
    "CustomerDepartmentName",
    "ResponsibleCustomerName",
    "ClientName",
    "JobStatusName",
    "ResponsibleUserName",
    "ResponsibleForSections",
    "JobRecurring",
]

COLUMN_RENAME_MAP = {
    "JobId": "Job ID",
    "JobName": "Job",
    "ApprovedDate": "Approved Date",
    "DueDate": "Required Date",
    "Estimate": "Budget",
    "JobTierName": "Job Type",
    "CustomerName": "Customer",
    "CustomerDepartmentName": "Department",
    "ResponsibleCustomerName": "Customer Responsible",
    "ClientName": "Client",
    "JobStatusName": "Status",
    "ResponsibleUserName": "Responsible",
    "ResponsibleForSections": "Sections Responsible",
    "JobRecurring": "Recurring",
}

EMPTY_JOBS_HEADERS = [
    "JobID",
    "Job",
    "ApprovedDate",
    "RequiredDate",
    "Budget",
    "JobType",
    "Customer",
    "Department",
    "CustomerResponsible",
    "Client",
    "Status",
    "Responsible",
    "SectionsResponsible",
    "Recurring",
]


def fetch_kendo_json(driver, url):
    driver.get(url)
    pre_element = driver.find_element(By.XPATH, "//pre")
    return json.loads(pre_element.text)


def fetch_kendo_total(driver, url):
    return fetch_kendo_json(driver, url)["Total"]


def build_jobs_dataframe(data):
    """Turns a raw Kendo `{"Data": [...]}` payload into the cleaned,
    renamed DataFrame used for both the "My Jobs" and "Incoming Jobs"
    exports."""
    df = pd.DataFrame(data["Data"])

    df["ApprovedDate"] = pd.to_datetime(df["ApprovedDate"], errors="coerce")
    df["DueDate"] = pd.to_datetime(df["DueDate"], errors="coerce")

    # Excel serial date conversion: Excel's "Day 1" is 1900-01-01, but it
    # erroneously treats 1900 as a leap year, hence the 1899-12-30 epoch.
    df["ApprovedDate"] = (df["ApprovedDate"] - pd.Timestamp("1899-12-30")) // pd.Timedelta("1D")
    df["DueDate"] = (df["DueDate"] - pd.Timestamp("1899-12-30")) // pd.Timedelta("1D")

    df = df.map(lambda x: x.strip() if isinstance(x, str) else x)
    df = df.map(lambda x: " ".join(x.split()) if isinstance(x, str) else x)

    df = df[REQUIRED_COLUMNS]
    df = df.rename(columns=COLUMN_RENAME_MAP)
    return df


def empty_jobs_dataframe():
    return pd.DataFrame(columns=EMPTY_JOBS_HEADERS)
