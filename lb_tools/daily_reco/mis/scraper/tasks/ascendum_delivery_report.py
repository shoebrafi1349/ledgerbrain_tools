import os
import shutil
import time
from datetime import timedelta

from selenium.common.exceptions import ElementNotInteractableException, StaleElementReferenceException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from ..dom_utils import safe_click
from ..file_utils import wait_for_download
from .base import Task


def _send_keys_to_active_with_retry(driver, value, attempts=4, delay=0.5):
    """driver.switch_to.active_element.send_keys(value), tolerating the
    calendar-popup-closing race (see call site): retries a few times with a
    short pause instead of failing on the first ElementNotInteractable /
    StaleElementReference."""
    last_exc = None
    for _ in range(attempts):
        try:
            driver.switch_to.active_element.send_keys(value)
            return
        except (ElementNotInteractableException, StaleElementReferenceException) as e:
            last_exc = e
            time.sleep(delay)
    raise last_exc


class AscendumDeliveryReportTask(Task):
    """Downloads yesterday's Delivery Report and copies it into the
    Delivered/<year>/<month>/<day> folder."""

    name = "ascendum_delivery_report"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        wait = ctx.new_wait(60)

        driver.get(f"{config.ascendum_base_url}/#/report/deliveryreport")
        time.sleep(6)

        safe_click(driver, wait, (By.XPATH, '//input[@id="FromDate"]'))

        actions = ActionChains(driver)
        # When yesterday fell on a weekend, roll back to the last working
        # day (Friday) so the report actually covers a day with data,
        # instead of typing the back-dated value and then re-selecting
        # the weekend date from the calendar anyway.
        target_date = config.yesterday_date_dt - timedelta(days=config.back_date_days)

        actions.key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
        driver.switch_to.active_element.send_keys(target_date.strftime("%d/%m/%Y"))

        aria_label = (
            target_date.strftime("%A, %B") + f" {target_date.day}, " + target_date.strftime("%Y")
        )
        print("Searching for:", aria_label)

        safe_click(
            driver, wait,
            (
                By.XPATH,
                "//asc-datepicker[@id='FromDate']//i[contains(@class, 'fa-calendar-alt') and contains(@class, 'custom-calender')]",
            ),
        )
        safe_click(
            driver, wait,
            (
                By.XPATH,
                f"//div[@role='gridcell' and contains(@aria-label, '{aria_label}')]//div[@ngbdatepickerdayview]",
            ),
        )

        safe_click(
            driver, wait,
            (
                By.XPATH,
                "//asc-datepicker[@id='ToDate']//i[contains(@class, 'fa-calendar-alt') and contains(@class, 'custom-calender')]",
            ),
        )

        print("Searching for:", aria_label)
        safe_click(
            driver, wait,
            (
                By.XPATH,
                f"//div[@role='gridcell' and contains(@aria-label, '{aria_label}')]//div[@ngbdatepickerdayview]",
            ),
        )

        # The calendar popup closes (Angular re-render) right after this
        # click, so "whatever is currently the active element" is briefly
        # undefined -- querying it immediately intermittently raises
        # ElementNotInteractableException or StaleElementReferenceException
        # depending on exactly how far the re-render has gotten. A short
        # settle + a couple of retries rides out that race without needing a
        # selector for "calendar has finished closing".
        _send_keys_to_active_with_retry(driver, Keys.TAB)
        _send_keys_to_active_with_retry(driver, target_date.strftime("%d/%m/%Y"))

        safe_click(driver, wait, (By.XPATH, "//button[text()='Export']"))
        time.sleep(2)

        latest_file = wait_for_download(config.download_folder, "Delivery_Report", timeout=10)
        print(latest_file)

        folder_path = config.yesterday_delivered_day_folder()
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"Folder created at: {folder_path}")
        else:
            print(f"Folder already exists at: {folder_path}")

        shutil.copy(latest_file, folder_path)
