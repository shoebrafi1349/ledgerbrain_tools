import os

from .formatting import format_date_columns, style_table
from .io_utils import (
    date_to_excel_serial,
    find_by_partial,
    load_sheet,
    python_output_path,
)
from .recipients import read_recipients

TO = "Dhaval.Patel@ascendum.com"
CC = "Rajni.Patel@ascendum.com"
SUBJECT = "Pending incoming Jobs"


def build_incoming_reco(config, pending_jobs, exception_ids=None, today=None):
    """Incoming.xlsm::Waat2_0 (pending_jobs=True) / NOWaat (False).

    Waat2_0: drop 'Missed incoming Jobs' rows whose Approved Date is today,
    write the remaining pending jobs, and draft an email with the file
    attached. NOWaat: no file, just a 'no pending jobs' draft.
    """
    import pandas as pd

    exception_ids = exception_ids or set()
    folder = config.today_incoming_day_folder()
    day_name = os.path.basename(folder)
    to, cc = read_recipients("incoming", TO, CC)

    if not pending_jobs:
        return {
            "output_path": None,
            "rows": 0,
            "draft": {
                "to": to,
                "cc": cc,
                "subject": SUBJECT,
                "html_body": (
                    f"Hello Sir,<br><br>No pending jobs found in {day_name} "
                    "Incoming jobs.<br><br>Regards,"
                ),
                "attachment_path": None,
            },
        }

    today_serial = int(
        date_to_excel_serial(pd.Series([pd.Timestamp(today or config.today_date_dt).normalize()]))[0]
    )

    src = find_by_partial(
        folder, "Missed incoming Jobs", exclude=("Pending Incoming jobs",)
    )
    if not src:
        raise FileNotFoundError(f"No 'Missed incoming Jobs' file found in {folder}")

    df = load_sheet(src, 0)
    approved = pd.to_numeric(df["Approved Date"], errors="coerce")
    job_ids = df["Job ID"].astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    kept = df[(approved != today_serial) & (~job_ids.isin(exception_ids))].copy()
    kept = kept.sort_values(by=["Approved Date", "Job ID"], kind="stable")

    out_base = f"Pending Incoming jobs {day_name}.xlsx"
    out_path = python_output_path(folder, out_base)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        kept.to_excel(writer, index=False)
        ws = writer.sheets[writer.book.sheetnames[0]]
        style_table(ws, len(kept) + 1, kept.shape[1])
        format_date_columns(ws, kept)

    # Decided from the real, final row count -- not the pending_jobs input --
    # so a day that ends up with zero pending jobs after filtering (even
    # though the scraper initially saw some) still gets the "none found"
    # email with no attachment, matching build_delivered_reco's pattern.
    has_pending = len(kept) > 0
    if has_pending:
        html = (
            "Hello Sir,<br><br>Please find the attached file containing the "
            "pending incoming jobs on AT portal<br><br>Regards,"
        )
    else:
        html = (
            f"Hello Sir,<br><br>No pending jobs found in {day_name} "
            "Incoming jobs.<br><br>Regards,"
        )

    return {
        "output_path": out_path,
        "rows": len(kept),
        "draft": {
            "to": to,
            "cc": cc,
            "subject": SUBJECT,
            "html_body": html,
            "attachment_path": out_path if has_pending else None,
        },
    }
