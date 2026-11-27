import os

import pandas as pd

from .formatting import format_date_columns, style_table
from .io_utils import (
    find_by_partial,
    is_six_digit_id,
    load_sheet,
    python_output_path,
    row_mask,
)
from .recipients import read_recipients

TO = "Dhaval.Patel@ascendum.com"
CC = "Rajni.Patel@ascendum.com"
SUBJECT = "Account App Delivered ReCo with AT portal"


def _norm_ids(series):
    out = set()
    for v in series.dropna():
        s = str(v).strip()
        if s.endswith(".0"):
            s = s[:-2]
        out.add(s)
    return out


def build_delivered_reco(config, exception_ids=None):
    """Delivered.xlsm::Check_it net result.

    Keeps Delivery-Report rows whose Job ID is NOT present in the partner
    jobs-export, NOT present in the AT Job Ratings report, AND NOT present in
    the direct Waiting Closure Kendo-API pull, restricted to genuine 6-digit
    job ids, excluding the Payroll service, and excluding the standing Job ID
    exclusion list. A leading 'Reconciliation' column is added: each kept
    job's current status from today's My Jobs snapshot when it's found
    there, or 'Not Found' when it isn't in My Jobs at all.

    The partner jobs-export (advancetrack_partner_jobs.py, a UI-driven grid
    export) was found to miss some jobs that are genuinely in Waiting
    Closure status -- advancetrack_waiting_closure_jobs.py pulls the same
    status directly via the Kendo API (like the Incoming Jobs task already
    does for its own status) as a second, independent source, so a job
    dropped by the UI export doesn't turn into a false-positive exception.

    Deduped by Job ID (first occurrence kept) after filtering: the source
    Delivery Report has one row per associate on a job, not one row per job,
    so a single job with multiple associates would otherwise appear as
    multiple exception rows.
    """
    exception_ids = exception_ids or set()
    folder = config.yesterday_delivered_day_folder()

    delivery_path = find_by_partial(folder, "Delivery_Report")
    ratings_path = find_by_partial(folder, "AdvanceTrack Job Ratings")
    export_path = find_by_partial(folder, "jobs-export")
    waiting_closure_path = find_by_partial(folder, "Waiting Closure Jobs")

    if not delivery_path:
        raise FileNotFoundError(f"No Delivery_Report file found in {folder}")

    delivery = load_sheet(delivery_path, "Delivery Report")
    export_ids = _norm_ids(load_sheet(export_path, 0)["Job ID"]) if export_path else set()
    ratings_ids = _norm_ids(load_sheet(ratings_path, 0)["Job ID"]) if ratings_path else set()
    waiting_closure_ids = (
        _norm_ids(load_sheet(waiting_closure_path, 0)["Job ID"]) if waiting_closure_path else set()
    )

    job_col = "Job ID"

    def keep(row):
        raw = row[job_col]
        if not is_six_digit_id(raw):
            return False
        jid = str(raw).strip()
        if jid.endswith(".0"):
            jid = jid[:-2]
        if jid in export_ids or jid in ratings_ids or jid in waiting_closure_ids:
            return False
        if jid in exception_ids:
            return False
        if str(row.get("Service", "")).strip().lower() == "payroll":
            return False
        return True

    kept = delivery[row_mask(delivery, keep)].copy()
    kept = kept.drop_duplicates(subset=[job_col], keep="first")

    # Look up each kept job's current status from today's My Jobs snapshot --
    # this report covers yesterday's deliveries, but "current status" should
    # reflect the live My Jobs list (scraped as part of this same daily run,
    # just filed under the Stats day folder), not a historical one. Reused
    # as the Reconciliation column itself -- no separate column needed.
    myjobs_path = find_by_partial(config.today_stats_day_folder(), "My Jobs")
    status_by_id = {}
    if myjobs_path:
        myjobs = load_sheet(myjobs_path, "Sheet1")
        for _, r in myjobs.iterrows():
            jid = str(r["Job ID"]).strip()
            if jid.endswith(".0"):
                jid = jid[:-2]
            status_by_id.setdefault(jid, r.get("Status"))

    def _reconciliation_value(raw_job_id):
        jid = str(raw_job_id).strip()
        if jid.endswith(".0"):
            jid = jid[:-2]
        status = status_by_id.get(jid)
        if status is None or pd.isna(status) or not str(status).strip():
            return "Not Found"
        return status

    kept.insert(0, "Reconciliation", kept[job_col].apply(_reconciliation_value))

    out_base = f"Account App Delivered ReCo with AT portal {config.yesterday_date_dt.strftime('%d-%m-%Y')}.xlsx"
    out_path = python_output_path(folder, out_base)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        kept.to_excel(writer, index=False, sheet_name="Delivery Report")
        ws = writer.sheets["Delivery Report"]
        style_table(ws, len(kept) + 1, kept.shape[1])
        format_date_columns(ws, kept)

    day_name = os.path.basename(folder)
    conflicts = len(kept) > 0
    to, cc = read_recipients("delivered", TO, CC)
    if conflicts:
        html = (
            "Hello Sir,<br><br>Please find the attached file containing the "
            "undelivered jobs on AT portal<br><br>Regards,"
        )
    else:
        html = (
            f"Hello Sir,<br><br>No conflicts found in {day_name} Delivered jobs."
            "<br><br>Regards,"
        )

    return {
        "output_path": out_path,
        "rows": len(kept),
        "draft": {
            "to": to,
            "cc": cc,
            "subject": SUBJECT,
            "html_body": html,
            "attachment_path": out_path if conflicts else None,
        },
    }
