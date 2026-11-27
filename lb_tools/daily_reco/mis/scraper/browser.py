from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service


def create_driver(driver_path=None, headless=False, download_dir=None, page_load_timeout=300):
    """Build a Chrome driver.

    headless=True runs without a visible window (used when the scrape is
    triggered from the LedgerBrain Reports section on the server). Because the
    scraper downloads report files, headless Chrome needs the download
    directory set explicitly -- both via prefs and a CDP call -- or downloads
    are silently blocked. Pass download_dir (e.g. Config.download_folder) so
    they land in the same place a visible run would use.

    driver_path is optional: leave it unset (None/"") to let Selenium Manager
    (built into selenium>=4.6) auto-download and keep chromedriver up to date
    for the installed Chrome version. Pass a path only to pin a specific
    driver binary instead.
    """
    chrome_options = Options()
    if headless:
        chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("--disable-extensions")
    chrome_options.add_argument("--no-sandbox")

    if download_dir:
        chrome_options.add_experimental_option("prefs", {
            "download.default_directory": download_dir,
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "safebrowsing.enabled": True,
        })

    service = Service(driver_path) if driver_path else Service()
    driver = webdriver.Chrome(service=service, options=chrome_options)
    # Selenium's local HTTP client (talking to chromedriver) defaults to a
    # 120s read timeout, separate from page_load_timeout. Large-payload
    # commands (e.g. reading a <pre> tag with 100k+ JSON rows) can exceed
    # that on a slower host, so raise it well above page_load_timeout.
    driver.command_executor.set_timeout(max(600, page_load_timeout))
    if not headless:
        driver.maximize_window()
    driver.set_page_load_timeout(page_load_timeout)

    # Headless Chrome blocks downloads unless explicitly allowed for the tab.
    if headless and download_dir:
        try:
            driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": download_dir},
            )
        except Exception:
            pass

    return driver
