import shutil
import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC

from ..dom_utils import safe_click
from ..file_utils import wait_for_download
from .base import Task


class AdvanceTrackPartnerJobsTask(Task):
    name = "advancetrack_partner_jobs"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver

        driver.get(f"{config.advancetrack_base_url}/partner/jobs/")
        wait = ctx.new_wait(60)
        time.sleep(4)

        # The favourite-view dropdown this used to select from was replaced
        # by the portal with a per-column filter menu -- filter the Status
        # column down to "Waiting Closure" instead.
        safe_click(
            driver, wait,
            (
                By.XPATH,
                "//th[@data-field='PartnerJobStatusName']"
                "//span[contains(@class, 'k-grid-column-menu')]",
            ),
        )

        safe_click(
            driver, wait,
            (By.XPATH, "//div[contains(@class, 'k-columnmenu-item')][normalize-space()='Filter']"),
        )

        wait.until(
            EC.presence_of_element_located(
                (By.XPATH, "//li[@class='k-item']//label[@for='Waiting Closure']")
            )
        )

        safe_click(driver, wait, (By.XPATH, "//input[@id='Waiting Closure']"))

        safe_click(
            driver, wait,
            (
                By.XPATH,
                "//button[contains(@class, 'k-button-solid-primary')]"
                "[.//span[@class='k-button-text'][normalize-space()='Filter']]",
            ),
        )
        time.sleep(5)

        export_button = wait.until(
            EC.presence_of_element_located((By.XPATH, "//button[span[text()='Export to Excel']]"))
        )
        # Applying the filter above leaves the grid scrolled such that the
        # export button sits under the fixed header, intercepting a plain
        # click -- scroll it into view first; safe_click's retry + JS-click
        # fallback handles it if the header still intercepts afterward.
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", export_button)
        time.sleep(1)
        safe_click(driver, wait, (By.XPATH, "//button[span[text()='Export to Excel']]"))

        time.sleep(3)
        downloaded_file_path = wait_for_download(config.download_folder, "jobs-export", timeout=60)
        if downloaded_file_path:
            print("File download completed:My partner jobs")
        else:
            print("Download timed out.")

        folder_path = config.yesterday_delivered_day_folder()
        shutil.copy(downloaded_file_path, folder_path)
