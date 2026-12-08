"""Display helpers shared by the pages and the Excel exports."""


ROLE_LABEL = {"fresher": "New Joinee", "associate": "Associate", "sr_associate": "Sr Associate", "qa": "QA", "tc": "TC",
              "tl": "TL", "manager": "Manager", "gm": "GM", "director": "Director"}
ROLE_ORDER = list(ROLE_LABEL)
MONTH = {"01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr", "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
         "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec"}
LONG = {"01": "January", "02": "February", "03": "March", "04": "April", "05": "May", "06": "June", "07": "July",
        "08": "August", "09": "September", "10": "October", "11": "November", "12": "December"}


def mshort(key):
    return f"{MONTH[key[5:]]} {key[2:4]}"


def mlong(key):
    return f"{LONG[key[5:]]} {key[:4]}"


def fmt_value(param, v, note=""):
    if v is None:
        return "Full score (no record yet)" if param in ("pic", "sla") else ""
    note_l = (note or "").lower()
    if param == "cq" and "feedback" in note_l and "blended" not in note_l:
        return f"{v:.1f} of 5 (client feedback)"
    return f"{v * 100:.1f}%"
