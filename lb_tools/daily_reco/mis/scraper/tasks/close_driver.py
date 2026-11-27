from .base import Task


class CloseDriverTask(Task):
    name = "close_driver"

    def run(self, ctx):
        ctx.driver.quit()
