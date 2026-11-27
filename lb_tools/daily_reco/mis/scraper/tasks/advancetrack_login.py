import time

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from ..dom_utils import safe_click
from .base import Task


class AdvanceTrackLoginTask(Task):
    name = "advancetrack_login"

    def run(self, ctx):
        config = ctx.config
        driver = ctx.driver

        driver.get(f"{config.advancetrack_base_url}")
        wait = ctx.new_wait(60)
        time.sleep(2)

        safe_click(driver, wait, (By.XPATH, '//button[contains(@class,"btn-login-password")]'))

        email_field = safe_click(driver, wait, (By.XPATH, '//input[@inputmode="email"]'))
        email_field.send_keys(config.advancetrack_username)
        email_field.send_keys(Keys.TAB)

        password_field = driver.find_element(By.XPATH, '//input[@id="password"]')
        password_field.send_keys(config.advancetrack_password)
        password_field.send_keys(Keys.TAB)
        password_field.send_keys(Keys.ENTER)

        ctx.new_wait(60)
        time.sleep(2)
