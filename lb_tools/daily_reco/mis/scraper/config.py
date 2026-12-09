import os
import logging
from datetime import datetime, timedelta
from pathlib import Path

_log = logging.getLogger(__name__)

# review_automation_poc/ repo root, derived from this file's location so the
# fallback defaults below don't hardcode a specific machine's drive/username.
_REPO_ROOT = Path(__file__).resolve().parents[4]


def _required_env(name: str) -> str:
    """Read a credential from the environment. Returns "" (and warns) if
    unset -- the copied-into-LedgerBrain build never ships plaintext
    passwords, so the scrape steps only work once these are set on the host.
    The pure-Python reconciliation of already-downloaded reports does not
    need them."""
    val = os.environ.get(name, "")
    if not val:
        _log.warning("MIS credential env var %s is not set -- scrape steps will fail until it is.", name)
    return val


class Config:
    """Central place for every path, URL, credential and date value the
    scraper needs. Values can be overridden via environment variables
    without changing any code.

    SECURITY: credentials are read from the environment ONLY. Unlike the
    original standalone script, this copy carries no hardcoded passwords --
    set ASCENDUM_USERNAME/PASSWORD and ADVANCETRACK_USERNAME/PASSWORD (and
    MIS_ROOT_DIR) on the host."""

    def __init__(self):
        self.root_dir = os.environ.get(
            "MIS_ROOT_DIR", str(_REPO_ROOT.parent / "MIS Automation")
        )
        # No default path: Selenium Manager (built into selenium>=4.6) auto-downloads
        # and updates the chromedriver matching the installed Chrome version. Set
        # MIS_CHROMEDRIVER_PATH only to pin a specific driver binary instead.
        self.driver_path = os.environ.get("MIS_CHROMEDRIVER_PATH", "")
        self.download_folder = os.environ.get(
            "MIS_DOWNLOAD_FOLDER", str(Path.home() / "Downloads")
        )

        self.today_date_dt = datetime.now()
        self.yesterday_date_dt = self.today_date_dt - timedelta(days=1)
        self.today_date = self.today_date_dt.strftime("%d-%m-%Y")
        self.today_month_name = self.today_date_dt.strftime("%B")
        self.yesterday_month_name = self.yesterday_date_dt.strftime("%B")

        # Original script hardcoded the "2026" folder segment. Deriving it
        # from the real date keeps this working across a year boundary.
        self.today_year = str(self.today_date_dt.year)
        self.yesterday_year = str(self.yesterday_date_dt.year)

        weekday = self.yesterday_date_dt.weekday()
        self.back_date_days = 2 if weekday > 4 else 0

        # Ascendum "AccountDirect" portal ----------------------------------
        self.ascendum_base_url = "https://accountdirectuk.ascendum.live"
        self.ascendum_username = _required_env("ASCENDUM_USERNAME")
        self.ascendum_password = _required_env("ASCENDUM_PASSWORD")

        # AdvanceTrack team portal ------------------------------------------
        self.advancetrack_base_url = "https://team.advancetrack.net"
        self.advancetrack_username = _required_env("ADVANCETRACK_USERNAME")
        self.advancetrack_password = _required_env("ADVANCETRACK_PASSWORD")

    # -- Folder helpers -----------------------------------------------------
    def path(self, *parts):
        return os.path.join(self.root_dir, *parts)

    def delivered_folder(self, year=None):
        return self.path(
            "Files", "App to Portal ReCo", "Delivered", year or self.yesterday_year
        )

    def stats_folder(self, year=None):
        return self.path("Files", "App to Portal ReCo", "4 Stats", year or self.today_year)

    def incoming_folder(self, year=None):
        return self.path(
            "Files", "App to Portal ReCo", "Incoming", year or self.today_year
        )

    def missing_delivery_folder(self, year=None):
        return self.path("Files", "Missed Delivery", year or self.today_year)

    def returned_root(self):
        return self.path("Files", "App to Portal ReCo", "Returned by Customer")

    def returned_snapshot_folder(self):
        # One flat folder (not per year/month) so the 2-working-day lookback
        # works across a month or year boundary.
        return os.path.join(self.returned_root(), "Snapshots")

    def today_returned_day_folder(self):
        return os.path.join(
            self.returned_root(), self.today_year, self.today_month_name, self.today_date
        )

    def yesterday_delivered_day_folder(self):
        return os.path.join(
            self.delivered_folder(),
            self.yesterday_month_name,
            self.yesterday_date_dt.strftime("%d-%m-%Y"),
        )

    def today_stats_day_folder(self):
        return os.path.join(self.stats_folder(), self.today_month_name, self.today_date)

    def today_incoming_day_folder(self):
        return os.path.join(self.incoming_folder(), self.today_month_name, self.today_date)

    def today_missing_delivery_day_folder(self):
        return os.path.join(
            self.missing_delivery_folder(), self.today_month_name, self.today_date
        )

    # -- Shared template ----------------------------------------------------
    # Lives directly under Files\ (maintained by hand, updated monthly) and is
    # copied into today's Stats day folder before the stats reco runs -- the
    # pure-Python stats reco reads the roster out of it.
    def user_list_template(self):
        return self.path("Files", "User_List.xlsx")
