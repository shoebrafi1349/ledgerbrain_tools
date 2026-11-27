"""Step-by-step debugger for AdvanceTrackPartnerJobsTask.

Logs in, then walks through each action of the partner-jobs export one at a
time, printing a header before every step so the console output shows
exactly which action ran and its result.

Usage:
    cd lb_tools/daily_reco/mis
    python debug_partner_jobs.py

Requires ASCENDUM/ADVANCETRACK env vars are not needed here -- only
ADVANCETRACK_USERNAME / ADVANCETRACK_PASSWORD (login uses the same task the
real pipeline uses).
"""
import argparse
import shutil
import time

from selenium.common.exceptions import ElementClickInterceptedException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC

from scraper.browser import create_driver
from scraper.config import Config
from scraper.context import TaskContext
from scraper.file_utils import wait_for_download
from scraper.tasks.advancetrack_login import AdvanceTrackLoginTask


def step(step_desc):
    print(f"\n--- {step_desc} ---")


def main():
    parser = argparse.ArgumentParser(description="Step through the partner-jobs download for debugging.")
    parser.add_argument("--skip-login", action="store_true", help="Assume already logged in / driver reused elsewhere (rarely useful standalone).")
    args = parser.parse_args()

    config = Config()
    ctx = TaskContext(config)
    ctx.driver = create_driver(
        config.driver_path,
        headless=False,
        download_dir=config.download_folder,
        page_load_timeout=300,
    )
    driver = ctx.driver

    try:
        if not args.skip_login:
            step("Log in to AdvanceTrack")
            AdvanceTrackLoginTask().run(ctx)
            print("Login step done.")

        step("Navigate to /partner/jobs/")
        driver.get(f"{config.advancetrack_base_url}/partner/jobs/")
        wait = ctx.new_wait(20)
        time.sleep(2)
        print("Current URL:", driver.current_url)

        step("Click the Status column's kebab (more-vertical) menu icon")
        kebab_icon = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//th[@data-field='PartnerJobStatusName']"
                    "//span[contains(@class, 'k-grid-column-menu')]",
                )
            )
        )
        time.sleep(2)
        kebab_icon.click()
        print("Kebab menu clicked.")

        step("Click the 'Filter' item in the column menu")
        filter_menu_item = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//div[contains(@class, 'k-columnmenu-item')][normalize-space()='Filter']",
                )
            )
        )
        filter_menu_item.click()
        print("Filter menu item clicked.")

        step("Wait for the 'Waiting Closure' filter option to load")
        wait.until(
            EC.presence_of_element_located(
                (By.XPATH, "//li[@class='k-item']//label[@for='Waiting Closure']")
            )
        )
        print("'Waiting Closure' option is present.")

        step("Click the 'Waiting Closure' checkbox")
        waiting_closure_checkbox = wait.until(
            EC.element_to_be_clickable((By.XPATH, "//input[@id='Waiting Closure']"))
        )
        waiting_closure_checkbox.click()
        print("'Waiting Closure' checkbox clicked.")

        step("Click the 'Filter' apply button")
        filter_apply_button = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//button[contains(@class, 'k-button-solid-primary')]"
                    "[.//span[@class='k-button-text'][normalize-space()='Filter']]",
                )
            )
        )
        filter_apply_button.click()
        time.sleep(5)
        print("Filter applied.")

        step("Click 'Export to Excel'")
        export_button = wait.until(
            EC.presence_of_element_located((By.XPATH, "//button[span[text()='Export to Excel']]"))
        )
        driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center'});", export_button
        )
        time.sleep(1)
        try:
            export_button.click()
        except ElementClickInterceptedException:
            driver.execute_script("arguments[0].click();", export_button)
        print("Export clicked.")

        step("Wait for the download to complete")
        time.sleep(3)
        downloaded_file_path = wait_for_download(config.download_folder, "jobs-export", timeout=60)
        if downloaded_file_path:
            print("Downloaded to:", downloaded_file_path)
        else:
            print("Download timed out -- nothing to copy.")
            return

        step("Copy the file to yesterday's delivered day folder")
        folder_path = config.yesterday_delivered_day_folder()
        print("Target folder:", folder_path)
        shutil.copy(downloaded_file_path, folder_path)
        print("Copy complete.")

    finally:
        driver.quit()


if __name__ == "__main__":
    main()
