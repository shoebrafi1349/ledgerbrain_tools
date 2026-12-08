"""Login for the KPI tool: the LedgerBrain cookie, verified by lb_tools.auth.get_current_user (HS256 JWT, user looked up
read-only in LedgerBrain's users table on every request, so disabled users and invalidated sessions are refused at once).
This module only turns that user into the plain dict the KPI access layer uses.
"""
from fastapi import Depends

from . import config

try:
    from lb_tools.auth import get_current_user as _lb_user
except ImportError:      # scripts that import kpi_app outside lbtools (e.g. scripts/check_access_coverage.py)
    _lb_user = None


def to_user(lb):
    """KPI user dict from an lb_tools User."""
    full = " ".join(x for x in (lb.first_name, lb.last_name) if x)
    return {"username": lb.username, "role": lb.role, "name": full or lb.username, "fullname": full,
            "admin": lb.role in config.ADMIN_ROLES}


def current_user(lb=Depends(_lb_user)):
    return to_user(lb)
