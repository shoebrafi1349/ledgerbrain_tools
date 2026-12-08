"""Who may see whom. A viewer sees themself plus everyone who reports to them (directly or indirectly).

LedgerBrain user -> KPI person: KPI_DATA_DIR/kpi_access.csv (username,empcode) first, then first + last name matched to the
person's name. Admins (LedgerBrain roles in KPI_ADMIN_ROLES, default admin) see everyone. Everyone else must be mapped to a person
whose employee code is listed in KPI_DATA_DIR/kpi_access_holders.txt (decided by Shoeb); anyone else gets the No access
page, even with a downline. A holder sees themself plus their downline only. Nothing is cached in-process
(multi-worker safe: the file is read on every request).
"""
import csv
import re

from fastapi import Depends
from starlette.exceptions import HTTPException

from . import auth, config, data

SPREAD_LEVELS = {"manager", "gm", "director"}


class NoAccess(HTTPException):
    """403 with a plain message; lb_tools' HTTP error handler shows it on its error page."""

    def __init__(self, user, message):
        super().__init__(403, message)
        self.user = user
        self.message = message


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()


def _override(username, fullname=""):
    """kpi_access.csv: the 'username' column holds a LedgerBrain username OR the LedgerBrain display name
    (compared without case, spaces or emoji), so a row can be added without knowing the username."""
    u, fn = (username or "").strip().lower(), norm(fullname)
    try:
        with open(config.ACCESS_CSV, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                key = (row.get("username") or "").strip()
                if key and (row.get("empcode") or "").strip() and (key.lower() == u or (fn and norm(key) == fn)):
                    return row["empcode"].strip()
    except OSError:
        pass
    return None


def holders():
    """Set of employee codes allowed to use the tool (file read each time)."""
    out = set()
    try:
        with open(config.ACCESS_HOLDERS, encoding="utf-8-sig") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line:
                    out.add(line)
    except OSError:
        pass
    return out


def map_user(user, persons):
    """empcode of the KPI person this login is, or None."""
    code = user.get("empcode") or _override(user.get("username"), user.get("fullname") or "")
    if code:
        return code if code in persons else None
    full = norm(user.get("fullname") or "")
    if not full:
        return None
    hits = [c for c, p in persons.items() if norm(p["name"]) == full]
    if len(hits) == 1:
        return hits[0]
    # HR names carry middle names ("Smeet Deepak Mehta") while LedgerBrain has "Smeet Mehta": match first and last word,
    # among access holders only, and only when exactly one holder fits
    t = full.split()
    if len(t) >= 2:
        hs = holders()
        hits = [c for c, p in persons.items() if c in hs and (lambda n: len(n) >= 2 and n[0] == t[0] and n[-1] == t[-1])(norm(p["name"]).split())]
        if len(hits) == 1:
            return hits[0]
    return None


def build_viewer(user):
    if config.ALLOWED_ROLES and user["role"] not in config.ALLOWED_ROLES and not user.get("admin"):
        raise NoAccess(user, "Your LedgerBrain account does not have access to the KPI tool. Ask an admin to grant it.")
    persons = data.all_persons()
    # kpi_access.csv row with empcode "admin" gives a non-admin LedgerBrain login the KPI admin view (sees everyone)
    if not user.get("admin") and (_override(user.get("username"), user.get("fullname") or "") or "").lower() == "admin":
        user = {**user, "admin": True}
    if user.get("admin"):
        return {**user, "code": None, "level": "admin", "level_key": "admin", "visible": set(persons), "persons": persons}
    code = map_user(user, persons)
    if not code:
        raise NoAccess(user, "Your login is not linked to a person in the KPI tool. Ask Shoeb or an admin for access.")
    if code not in holders():
        raise NoAccess(user, "You do not have access to the KPI tool. Ask Shoeb or an admin if you need it.")
    down = data.downline(code) & set(persons)
    role = persons[code]["role"]
    return {**user, "code": code, "level": role, "level_key": role, "visible": down | {code}, "persons": persons,
            "downline": down}


def viewer(user=Depends(auth.current_user)):
    return build_viewer(user)


def can_spread(v):
    return v["level_key"] == "admin" or v["level_key"] in SPREAD_LEVELS


def nav_visible(lb_user):
    """Show the KPI entry in the LedgerBrain Tools nav: admins, or a login mapped to a person listed in the holders file.
    Never raises (a missing kpi.db just hides the link)."""
    try:
        if isinstance(lb_user, dict):   # a KPI page: the viewer dict, access was already checked
            return True
        u = auth.to_user(lb_user)
        if u["admin"] or (_override(u.get("username"), u.get("fullname") or "") or "").lower() == "admin":
            return True
        persons = data.all_persons()
        code = map_user(u, persons)
        return bool(code) and code in holders()
    except Exception:
        return False
