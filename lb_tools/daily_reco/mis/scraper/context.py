from selenium.webdriver.support.ui import WebDriverWait


class TaskContext:
    """Shared state passed between tasks. `state` is a plain dict used the
    same way the original script used bare module-level variables
    (pending_jobs, Missing_folder_path, ...)."""

    def __init__(self, config):
        self.config = config
        self.driver = None
        self.wait = None
        self.state = {}

    def new_wait(self, timeout=60):
        self.wait = WebDriverWait(self.driver, timeout)
        return self.wait
