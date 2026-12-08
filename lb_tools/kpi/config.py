"""Settings for the KPI tool when it runs INSIDE LedgerBrain Tools (lb_tools). Environment variables only.

Login, URL prefix and the LedgerBrain users table come from lb_tools (lb_tools/config.py, lb_tools/auth.py);
this module only knows where the KPI data lives and who counts as an admin.
"""
import os
from pathlib import Path


def _env(name, default=""):
    return os.environ.get(name, default).strip().strip('"').strip("'")


# Folder on the server that holds kpi.db, kpi_access_holders.txt and kpi_access.csv (never in git, never in the repo tree)
DATA_DIR = Path(_env("KPI_DATA_DIR", r"C:\lbtools\kpi_data"))
KPI_DB = Path(_env("KPI_DB", str(DATA_DIR / "kpi.db")))               # opened read-only (mode=ro)
# Optional username -> empcode overrides (columns: username,empcode)
ACCESS_CSV = DATA_DIR / "kpi_access.csv"
# Only these employee codes (one per line, # comments) may use the KPI tool; admins excepted. Missing file = nobody.
ACCESS_HOLDERS = DATA_DIR / "kpi_access_holders.txt"
# Optional extra gate on LedgerBrain roles; empty (default) = any role, access is decided by the reporting line instead
ALLOWED_ROLES = {r.strip() for r in _env("KPI_ALLOWED_ROLES", "").split(",") if r.strip()}
# LedgerBrain roles that see everyone
ADMIN_ROLES = {r.strip() for r in _env("KPI_ADMIN_ROLES", "admin").split(",") if r.strip()}
