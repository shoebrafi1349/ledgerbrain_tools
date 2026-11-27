import os
import shutil
import time

from selenium.webdriver.common.by import By

from ..dom_utils import safe_click
from ..file_utils import wait_for_download
from .base import Task


class AscendumMissingDeliveryTask(Task):
    name = "ascendum_missing_delivery"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        wait = ctx.new_wait(60)

        driver.get(f"{config.ascendum_base_url}/#/report/missingDeliveryreport")
        time.sleep(4)

        safe_click(driver, wait, (By.XPATH, "//button[text()='Export']"))
        time.sleep(2)

        latest_file = wait_for_download(config.download_folder, "Missing", timeout=10)
        print(latest_file)

        folder_path = config.today_missing_delivery_day_folder()
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"Folder created at: {folder_path}")
        else:
            print(f"Folder already exists at: {folder_path}")

        shutil.copy(latest_file, folder_path)
        time.sleep(5)
