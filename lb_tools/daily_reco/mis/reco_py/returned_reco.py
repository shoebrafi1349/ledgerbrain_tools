"""Jobs that stay in 'Returned by Customer' status on the AT portal.

The portal does not say when a job entered that status, so the scraper
(scraper/tasks/advancetrack_returned_jobs.py) saves one snapshot of the list
per day. A job is reported when it is on today's list and also on any kept
snapshot that is at least MIN_AGE working days before today. Today counts as
the last day on the list, so a job first seen Thu and still there on Mon has
been on the list for 3 working days (Thu, Fri, Mon) and is reported. Snapshots older than
KEEP_DAYS working days are deleted. Working days are Mon to Fri; public
holidays are not skipped.
"""
import os
import re
from datetime import date, datetime

from .formatting import format_date_columns, style_table
from .io_utils import python_output_path
from .recipients import read_recipients
from .stats_reco import CC, TO

# Same recipients as the Status ReCo email (admin-editable under "stats").
RECIPIENT_KIND = "stats"
SUBJECT = "Jobs Returned by Customer for more than 2 working days"

MIN_AGE = 2    # snapshot at least 2 working days back = 3+ days on the list incl. today
KEEP_DAYS = 4  # working days of snapshots to keep

_SNAPSHOT_PREFIX = "Returned by Customer "
_SNAPSHOT_RE = re.compile(r"^Returned by Customer (\d{2}-\d{2}-\d{4})\.xlsx$")


def _as_date(d):
    return d.date() if isinstance(d, datetime) else d


def working_days_between(start, end):
    """Mon-Fri days in [start, end): Thu -> Mon is 2, Fri -> Mon is 1."""
    import numpy as np
    return int(np.busday_count(_as_date(start), _as_date(end)))


def snapshot_path(config, day):
    name = f"{_SNAPSHOT_PREFIX}{_as_date(day).strftime('%d-%m-%Y')}.xlsx"
    return os.path.join(config.returned_snapshot_folder(), name)


def list_snapshots(config):
    """{date: path} for every snapshot file in the Snapshots folder."""
    folder = config.returned_snapshot_folder()
    out = {}
    if not os.path.isdir(folder):
        return out
    for name in os.listdir(folder):
        m = _SNAPSHOT_RE.match(name)
        if not m:
            continue
        try:
            d = datetime.strptime(m.group(1), "%d-%m-%Y").date()
        except ValueError:
            continue
        out[d] = os.path.join(folder, name)
    return out


def prune_snapshots(config, today):
    """Delete snapshots more than KEEP_DAYS working days old. Returns the
    deleted paths."""
    today = _as_date(today)
    removed = []
    for d, path in list_snapshots(config).items():
        if d < today and working_days_between(d, today) > KEEP_DAYS:
            os.remove(path)
            removed.append(path)
    return removed


def _job_ids(df):
    col = "Job ID" if "Job ID" in df.columns else "JobID"
    return (df[col].astype(str).str.strip()
            .str.replace(r"\.0$", "", regex=True))


def build_returned_reco(config, exception_ids=None, today=None):
    """Returns None when today's snapshot is missing (scraper not run today),
    otherwise the usual {"output_path", "rows", "draft"} dict."""
    import pandas as pd

    exception_ids = exception_ids or set()
    today = _as_date(today or config.today_date_dt)
    snaps = list_snapshots(config)
    if today not in snaps:
        return None

    current = pd.read_excel(snaps[today], sheet_name=0, engine="openpyxl")
    current_ids = _job_ids(current)

    # Earliest old-enough snapshot each job appears on.
    first_seen = {}
    for d in sorted(snaps):
        if d >= today or working_days_between(d, today) < MIN_AGE:
            continue
        old = pd.read_excel(snaps[d], sheet_name=0, engine="openpyxl")
        for jid in _job_ids(old):
            first_seen.setdefault(jid, d)

    mask = current_ids.isin(first_seen) & ~current_ids.isin(exception_ids)
    kept = current[mask.values].copy()
    ids = current_ids[mask.values]
    kept["On list since"] = [first_seen[j].strftime("%d-%m-%Y") for j in ids]
    kept["Working days on list"] = [working_days_between(first_seen[j], today) + 1 for j in ids]
    kept = kept.sort_values(by=["Working days on list", "Job ID" if "Job ID" in kept.columns else "JobID"],
                            ascending=[False, True], kind="stable")

    folder = config.today_returned_day_folder()
    os.makedirs(folder, exist_ok=True)
    out_base = f"Returned by Customer over 2 days {today.strftime('%d-%m-%Y')}.xlsx"
    out_path = python_output_path(folder, out_base)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        kept.to_excel(writer, index=False)
        ws = writer.sheets[writer.book.sheetnames[0]]
        style_table(ws, len(kept) + 1, kept.shape[1])
        format_date_columns(ws, kept)

    to, cc = read_recipients(RECIPIENT_KIND, TO, CC)
    has_rows = len(kept) > 0
    return {
        "output_path": out_path,
        "rows": len(kept),
        "draft": {
            "to": to,
            "cc": cc,
            "subject": SUBJECT,
            "html_body": "",  # filled by run_reco_python._returned_body
            "attachment_path": out_path if has_rows else None,
        },
    }
