import time

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from ..dom_utils import safe_click
from .base import Task


class AscendumLoginTask(Task):
    name = "ascendum_login"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver
        driver.get(f"{config.ascendum_base_url}/#/authenticate")
        wait = ctx.new_wait(60)
        time.sleep(2)

        safe_click(
            driver, wait,
            (
                By.XPATH,
                "//div/div/div/div/div[2]/form/div[1]/div/mat-form-field/div[1]/div[2]/div",
            ),
        )
        driver.switch_to.active_element.send_keys(config.ascendum_username)
        driver.switch_to.active_element.send_keys(Keys.TAB)
        driver.switch_to.active_element.send_keys(config.ascendum_password)
        driver.switch_to.active_element.send_keys(Keys.TAB)
        driver.switch_to.active_element.send_keys(Keys.ENTER)
        time.sleep(6)
