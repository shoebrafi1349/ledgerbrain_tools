import pandas as pd

from .formatting import (
    BORDER,
    CENTER,
    HEADER_FILL,
    HEADER_FONT,
    autofit,
    format_date_columns,
    merge_title,
    style_table,
)
from .io_utils import find_by_partial, load_sheet, python_output_path, row_mask
from .recipients import read_recipients

TO = (
    "Bharti.Mohanani@ascendumkps.net; Smeet.Mehta@ascendumkps.net; "
    "Ketan.Pambhar@ascendumkps.net; Manish.Nakrani@ascendumkps.net; "
    "reena.bhavsar@ascendumkps.net; Mohit.Soni@ascendumkps.net; "
    "Satish.Chhipa@ascendumkps.net; mayur.patel@ascendumkps.net; "
    "Priyank.Bhavsar@ascendumkps.net; Rachana.Shah@ascendumkps.net; "
    "Atul.Sangani@ascendumkps.net; Jigar.Patel@ascendumkps.net; "
    "Jaini.Zaveri@ascendumkps.net; Amit.Shingala@ascendumkps.net; "
    "Bhavin.Soni@ascendumkps.net; Karan.Patel@ascendumkps.net; "
    "maunesh.zaveri@ascendumkps.net; parul.shah@ascendumkps.net; "
    "pradeep.nainwani@ascendumkps.net; Biren.mewada@ascendumkps.net"
)
CC = (
    "Dhaval.Patel@ascendum.com; dipika.prajapati@ascendumkps.net; "
    "Urvish.Mistry@ascendumkps.net; anil.patel@ascendumkps.net; "
    "Dilip.Toshniwal@ascendumkps.net; sanjay.pareek@ascendumkps.net; "
    "rajni.patel@ascendum.com"
)
SUBJECT = "Missed Delivery of Jobs"

JOB_COL = "Job ID"
STATUS_COL = "Status"
DATE_COL = "Released Date"


def _add_working_days(start, n):
    """Adds n working days (Mon-Fri) to start, skipping weekends entirely."""
    d = pd.Timestamp(start).normalize()
    added = 0
    while added < n:
        d += pd.Timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


def _is_overdue_keep(released, today):
    """Returns True to KEEP the row (job is missed), False to drop it.

    A job with no Released Date has never come off hold, so it's always
    kept regardless of date. Otherwise it's overdue once Released Date + 2
    working days falls on or before today."""
    if pd.isna(released):
        return True
    due = _add_working_days(released, 2)
    return due <= today


def build_missed_delivery(config, exception_ids=None, today=None):
    """Due Date ReCo.xlsm::Waat net result: Missed-delivery rows that are
    genuinely overdue -- Released Date + 2 working days falls on or before
    today, or Released Date is blank (job never came off hold) -- excluding
    Rework statuses, Job IDs containing 'D', and the standing exception ids;
    plus a per-team Summary sheet."""
    exception_ids = exception_ids or set()
    today = pd.Timestamp(today or config.today_date_dt).normalize()

    folder = config.today_missing_delivery_day_folder()
    # 'Miss' also matches the generated 'Missed Delivery of Jobs ...' output,
    # so exclude those and the python output suffix.
    missed_path = find_by_partial(
        folder, "Miss", exclude=("Missed Delivery of Jobs",)
    )
    if not missed_path:
        raise FileNotFoundError(f"No Missed delivery file found in {folder}")

    df = load_sheet(missed_path, "Sheet1")

    def keep(row):
        jid = str(row[JOB_COL]).strip()
        if jid.endswith(".0"):
            jid = jid[:-2]
        if "d" in jid.lower():
            return False
        if jid in exception_ids:
            return False
        if "rework" in str(row.get(STATUS_COL, "")).lower():
            return False
        return _is_overdue_keep(row.get(DATE_COL), today)

    kept = df[row_mask(df, keep)].copy()
    kept = kept.sort_values(by="Team", kind="stable")

    # Column header stays "Team"; the merged banner above it carries the
    # "Missed Delivery of Jobs" title, so the two no longer duplicate.
    summary = (
        kept.groupby("Team", dropna=True)
        .size()
        .reset_index(name="No. of Jobs")
    )

    out_base = f"Missed Delivery of Jobs {today.strftime('%d-%m-%Y')}.xlsx"
    out_path = python_output_path(folder, out_base)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        summary.to_excel(writer, index=False, startrow=1, sheet_name="Summary")
        kept.to_excel(writer, index=False, sheet_name="Missed")

        sm = writer.sheets["Summary"]
        merge_title(sm, 1, summary.shape[1], 1, "Missed Delivery of Jobs")
        # Header now on row 2, data below; style with a one-row offset.
        for c in range(1, summary.shape[1] + 1):
            cell = sm.cell(row=2, column=c)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = CENTER
        for r in range(2, len(summary) + 3):
            for c in range(1, summary.shape[1] + 1):
                sm.cell(row=r, column=c).border = BORDER
        sm.freeze_panes = "A3"
        autofit(sm)

        ms = writer.sheets["Missed"]
        style_table(ms, len(kept) + 1, kept.shape[1])
        format_date_columns(ms, kept)

    to, cc = read_recipients("missed", TO, CC)
    return {
        "output_path": out_path,
        "rows": len(kept),
        "summary": summary,
        "draft": {
            "to": to,
            "cc": cc,
            "subject": SUBJECT,
            "html_body": None,  # filled by the entry point using html_table(summary)
            "attachment_path": out_path,
        },
    }
