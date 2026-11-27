"""
lb_tools/config.py

All environment-driven settings in one place. Credentials are env-only; nothing
secret ships in the repo (see .env.example for placeholders).

A local .env file (next to run_app.py) is loaded if python-dotenv is installed
and the file exists. Real environment variables always win over the file.
"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
except Exception:
    pass  # .env is optional -- the NSSM service sets real env vars

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _clean(value: str) -> str:
    """Strip whitespace and stray quotes (same cleanup LedgerBrain applies to
    REVIEW_SECRET_KEY, so a quoted value in a .env file still matches)."""
    return (value or "").strip().strip('"').strip("'")


# -- URL prefix ---------------------------------------------------------------
# nginx STRIPS the prefix (proxy_pass has a trailing slash), so the app sees
# /daily-reco/... while the browser sees /tools/daily-reco/.... FastAPI is told
# the prefix via root_path so generated URLs carry it. Templates get it as the
# `base` variable; Python redirects use ROOT_PATH directly.
_rp = _clean(os.environ.get("LB_TOOLS_ROOT_PATH", "/tools")).rstrip("/")
ROOT_PATH: str = ("/" + _rp.lstrip("/")) if _rp else ""

# -- Shared auth --------------------------------------------------------------
# Must be the same secret LedgerBrain signs its access_token cookie with.
# Fail closed: no insecure fallback key, the app refuses to start without it.
SECRET_KEY: str = _clean(os.environ.get("REVIEW_SECRET_KEY", ""))
if not SECRET_KEY:
    raise RuntimeError(
        "REVIEW_SECRET_KEY is not set. LedgerBrain Tools verifies LedgerBrain's "
        "login cookie and must use the same secret LedgerBrain signs it with."
    )
ALGORITHM = "HS256"
LOGIN_PATH = "/login-page"   # LedgerBrain's login, same domain (not under the prefix)
HOME_PATH = "/home"          # LedgerBrain home

# -- Databases ----------------------------------------------------------------
# This app's own DB (Daily Reco tables + SQL audit log).
LB_TOOLS_DB: str = _clean(os.environ.get("LB_TOOLS_DB", "")) or str(PROJECT_ROOT / "lb_tools.db")
# LedgerBrain's DB: opened read-only for auth, read-write only by the admin SQL panel.
LEDGERBRAIN_DB: str = _clean(os.environ.get("LEDGERBRAIN_DB", ""))
# Path to the LedgerBrain checkout (Code Base / Dev status pages).
LEDGERBRAIN_REPO: str = _clean(os.environ.get("LEDGERBRAIN_REPO", ""))

# -- Scheduler / Daily Reco ---------------------------------------------------
# Set to "1" to stop the 1:40pm auto-run and its emails (dev boxes, tests).
DISABLE_SCHEDULED_REPORTS: bool = os.environ.get("DISABLE_SCHEDULED_REPORTS") == "1"
# Where the dead-man's-switch alert goes when the scheduled run did not succeed.
ALERT_TO: str = _clean(os.environ.get("LB_TOOLS_ALERT_TO", ""))
# Public base URL used in alert emails to link back to a run.
PUBLIC_BASE_URL: str = _clean(os.environ.get("LEDGERBRAIN_BASE_URL", "")).rstrip("/")

# -- SMTP for app-level alert mail (mailer.py) --------------------------------
SMTP_HOST: str = os.getenv("SMTP_HOST", "")
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = os.getenv("SMTP_USER", "")
SMTP_PASS: str = os.getenv("SMTP_PASS", "")
SMTP_FROM: str = os.getenv("SMTP_FROM", SMTP_USER)
SMTP_ENABLED: bool = bool(SMTP_HOST)

# Environment variables below are NOT read here: they are read by the reco and
# scraper subprocesses (lb_tools/daily_reco/mis/) which inherit this process's
# environment. Listed in .env.example: MIS_ROOT_DIR, MIS_DOWNLOAD_FOLDER,
# MIS_CHROMEDRIVER_PATH, ASCENDUM_USERNAME/PASSWORD, ADVANCETRACK_USERNAME/PASSWORD,
# MIS_SMTP_HOST/PORT/USER/PASSWORD/FROM/STARTTLS.
