"""Pure-Python parallel reconciliation entry point.

Reproduces the four .xlsm macro outputs (Delivered ReCo, Status ReCo,
Missed Delivery, Pending Incoming) with pandas, plus the Returned by
Customer report (jobs in that status for more than 2 working days). Emails are drafted via
Outlook (default, for manual review) or actually sent with --send -- sending
goes straight over SMTP (reco_py/smtp_send.py), not through Outlook, since
Outlook COM automation (win32com) proved fragile in production: mail.Send()
needs Outlook running with the right profile/integrity and trips its
programmatic-access security prompt, which blocks forever until a human
clicks Allow.

Assumes the input reports have already been downloaded into the day folders
by the existing scraper/ pipeline. Does not touch scraper/, Scrapping.py, or
the .xlsm files.

--emails-only DIR skips the reconciliation entirely and only sends the
emails, rebuilt from workbooks that were already generated earlier today.
DIR holds one subfolder per report kind (DIR/delivered/<file>.xlsx, ...),
written out from the stored MisReportFile BLOBs by lb_tools/daily_reco/runner.py.
Used when the run itself succeeded but its emails failed (e.g. an expired
SMTP password) -- no scrape, no regeneration.

Examples:
    python run_reco_python.py
    python run_reco_python.py --steps delivered,missed
    python run_reco_python.py --no-email
    python run_reco_python.py --send
    python run_reco_python.py --pending-jobs / --no-pending-jobs
    python run_reco_python.py --emails-only DIR --steps stats,missed
"""
import argparse
import os
import sys

from reco_py.delivered_reco import build_delivered_reco
from reco_py.exceptions import read_exception_ids
from reco_py.html_table import email_body, html_table
from reco_py.incoming_reco import build_incoming_reco
from reco_py.io_utils import to_display_dates
from reco_py.missed_delivery import build_missed_delivery
from reco_py.returned_reco import build_returned_reco
from reco_py.stats_reco import build_status_reco
from scraper.config import Config

ALL_STEPS = ["delivered", "stats", "missed", "incoming", "returned"]


def parse_args():
    p = argparse.ArgumentParser(description="Run the pure-Python reconciliation pipeline.")
    p.add_argument("--steps", help=f"Comma-separated subset of: {', '.join(ALL_STEPS)}")
    p.add_argument("--no-email", action="store_true", help="Build files only, skip Outlook drafts.")
    p.add_argument("--save-drafts", action="store_true",
                   help="Save drafts to the Drafts folder instead of opening a window per email.")
    p.add_argument("--send", action="store_true",
                   help="Actually send the emails over SMTP (see reco_py/smtp_send.py) "
                        "instead of drafting them via Outlook. Overrides --no-email/--save-drafts.")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--pending-jobs", dest="pending_jobs", action="store_true", default=None,
                       help="Force the Incoming step to run Waat2_0 (pending jobs exist).")
    group.add_argument("--no-pending-jobs", dest="pending_jobs", action="store_false",
                       help="Force the Incoming step to run NOWaat (no pending jobs).")
    p.add_argument("--emails-only", dest="emails_only", metavar="DIR",
                   help="Skip the reconciliation; rebuild the emails from the already-generated "
                        "workbooks under DIR/<kind>/ and send them over SMTP.")
    return p.parse_args()


def _make_draft(spec, display):
    from reco_py.outlook_draft import create_draft
    create_draft(
        to=spec["to"], cc=spec["cc"], subject=spec["subject"],
        html_body=spec["html_body"], attachment_path=spec.get("attachment_path"),
        display=display,
    )


# --- Email bodies ---------------------------------------------------------
# Shared by the normal run and --emails-only, so a resend is word-for-word
# the email the run itself would have sent.

def _delivered_body(rows):
    line = ("Please find the attached file containing the undelivered jobs on the AT portal."
            if rows > 0 else "No conflicts were found in the delivered jobs.")
    return email_body("Hello Sir,", [line], sign_off="Regards,")


def _stats_body(incons, naa):
    return email_body(
        "Hi,",
        [
            "The job current status on the AdvanceTrack portal and the status on the "
            "account app are inconsistent (not the same). Please look into the following "
            "and resolve this as a priority.",
            "Below is the distribution of inconsistencies by team. This data will be "
            "considered towards performance.",
            html_table(incons),
            "Please find the attached file for more detailed information. The table below "
            "lists jobs not available in the Account App; please do the needful to resolve this.",
            html_table(to_display_dates(naa)),
        ],
    )


def _missed_body(summary):
    return email_body(
        "Hi,",
        [
            "These jobs have not been delivered on their respective dates. Please look "
            "into the following and resolve this as a priority.",
            "Below is the distribution of missed deliveries by team. This data will "
            "highly impact performance.",
            html_table(summary),
            "Please find the attached file for more detailed information. For any queries "
            "please contact me.",
        ],
    )


def _incoming_body(rows):
    line = ("Please find the attached file containing the pending incoming jobs on the AT portal."
            if rows > 0 else "No pending jobs were found in the incoming jobs.")
    return email_body("Hello Sir,", [line], sign_off="Regards,")


def _returned_body(rows):
    line = ("Please find the attached file containing the jobs that have stayed in "
            "Returned by Customer status on the AT portal for more than 2 working days."
            if rows > 0 else
            "No jobs have stayed in Returned by Customer status for more than 2 working days.")
    return email_body("Hello Sir,", [line], sign_off="Regards,")


def _send_all(drafts, send, save_drafts=False):
    """Best-effort email loop. A report's email failing must never take down
    the others (or, in a normal run, the run itself -- the reconciliation
    files are already written and are the primary deliverable). Each attempt
    prints its own [email] stdout marker so runner.py can tick per-report
    progress and later tell which reports' emails actually went out.
    Returns the list of kinds that failed."""
    ok, failed = 0, []
    for kind, spec in drafts:
        try:
            if send:
                from reco_py.smtp_send import send_email
                send_email(spec["to"], spec["cc"], spec["subject"],
                           spec["html_body"], spec.get("attachment_path"))
            else:
                _make_draft(spec, display=not save_drafts)
            ok += 1
            print(f"[email] {kind} -> {'sent' if send else 'draft'}")
        except Exception as e:
            failed.append(kind)
            print(f"[email] {kind} -> FAILED: {e}")
    verb = "Sent" if send else "Created"
    summary = f"{verb} {ok}/{len(drafts)} email(s)."
    if failed:
        summary += f" Failed: {', '.join(failed)}."
    print(summary)
    return failed


# --- --emails-only -------------------------------------------------------

def _int_like(df):
    """A workbook read back with pandas turns an integer column holding a
    blank into floats (123456 -> 123456.0). Restore those so a resent
    email's tables look like the originals."""
    import pandas as pd
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if pd.api.types.is_float_dtype(s):
            nonnull = s.dropna()
            if len(nonnull) and (nonnull == nonnull.round()).all():
                out[col] = s.astype("Int64")
    return out


def _first_workbook(folder):
    if not os.path.isdir(folder):
        return None
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith((".xlsx", ".xlsm")):
            return os.path.join(folder, name)
    return None


def _emails_only(root, steps):
    """Rebuild each report's email from its stored workbook and send it over
    SMTP. Returns a process exit code: non-zero only when nothing was sent."""
    import pandas as pd
    from reco_py import delivered_reco, incoming_reco, missed_delivery, returned_reco, stats_reco
    from reco_py.recipients import read_recipients

    modules = {
        "delivered": delivered_reco, "stats": stats_reco,
        "missed": missed_delivery, "incoming": incoming_reco,
        "returned": returned_reco,
    }
    drafts = []
    for kind in steps:
        path = _first_workbook(os.path.join(root, kind))
        if not path:
            print(f"[skip] {kind}: no workbook from today's run, email not sent.")
            continue
        mod = modules[kind]
        to, cc = read_recipients(getattr(mod, "RECIPIENT_KIND", kind), mod.TO, mod.CC)
        attach = path
        if kind == "delivered":
            rows = len(pd.read_excel(path, sheet_name="Delivery Report", engine="openpyxl"))
            body = _delivered_body(rows)
            attach = path if rows > 0 else None
        elif kind == "stats":
            # Title banner on row 1, header on row 2 (stats_reco._style_incons).
            incons = _int_like(pd.read_excel(path, sheet_name="Inconsistency Count",
                                             header=1, engine="openpyxl"))
            naa = _int_like(pd.read_excel(path, sheet_name="Not available in Acc app",
                                          engine="openpyxl"))
            body = _stats_body(incons, naa)
        elif kind == "missed":
            # Title banner on row 1, header on row 2 (build_missed_delivery).
            summary = _int_like(pd.read_excel(path, sheet_name="Summary",
                                              header=1, engine="openpyxl"))
            body = _missed_body(summary)
        elif kind == "returned":
            rows = len(pd.read_excel(path, sheet_name=0, engine="openpyxl"))
            body = _returned_body(rows)
            attach = path if rows > 0 else None
        else:  # incoming
            rows = len(pd.read_excel(path, sheet_name=0, engine="openpyxl"))
            body = _incoming_body(rows)
            attach = path if rows > 0 else None
        print(f"[prepared] {kind} <- {os.path.basename(path)}")
        drafts.append((kind, {
            "to": to, "cc": cc, "subject": mod.SUBJECT,
            "html_body": body, "attachment_path": attach,
        }))

    if not drafts:
        print("No workbooks found, nothing to send.")
        return 1
    failed = _send_all(drafts, send=True)
    return 1 if len(failed) == len(drafts) else 0


def main():
    args = parse_args()
    steps = [s.strip() for s in args.steps.split(",")] if args.steps else ALL_STEPS
    if args.emails_only:
        return _emails_only(args.emails_only, steps)

    config = Config()
    job_exceptions = read_exception_ids()
    drafts = []

    if "delivered" in steps:
        res = build_delivered_reco(config, exception_ids=job_exceptions)
        print(f"[delivered] {res['rows']} rows -> {res['output_path']}")
        spec = res["draft"]
        spec["html_body"] = _delivered_body(res["rows"])
        drafts.append(("delivered", spec))

    if "stats" in steps:
        res = build_status_reco(config, exception_ids=job_exceptions)
        print(f"[stats] {res['counts']} -> {res['output_path']}")
        spec = res["draft"]
        spec["html_body"] = _stats_body(res["incons"], res["naa"])
        drafts.append(("stats", spec))

    if "missed" in steps:
        res = build_missed_delivery(config, exception_ids=job_exceptions)
        print(f"[missed] {res['rows']} rows -> {res['output_path']}")
        spec = res["draft"]
        spec["html_body"] = _missed_body(res["summary"])
        drafts.append(("missed", spec))

    if "incoming" in steps:
        pending = args.pending_jobs if args.pending_jobs is not None else True
        res = build_incoming_reco(config, pending_jobs=pending, exception_ids=job_exceptions)
        print(f"[incoming] pending={pending} {res['rows']} rows -> {res['output_path']}")
        spec = res["draft"]
        # Decided from the real row count, not the pending_jobs input flag --
        # see build_incoming_reco's own docstring/comment for why that flag
        # can't be trusted for this (it never reflects the actual post-filter
        # result on the web-triggered path).
        spec["html_body"] = _incoming_body(res["rows"])
        drafts.append(("incoming", spec))

    if "returned" in steps:
        res = build_returned_reco(config, exception_ids=job_exceptions)
        if res is None:
            # No [returned] marker line: runner.py just skips this report.
            print("[skip] returned: no Returned by Customer snapshot for today "
                  "(scrape not run today), report not built.")
        else:
            print(f"[returned] {res['rows']} rows -> {res['output_path']}")
            spec = res["draft"]
            spec["html_body"] = _returned_body(res["rows"])
            drafts.append(("returned", spec))

    if args.send or not args.no_email:
        _send_all(drafts, send=args.send, save_drafts=args.save_drafts)
    else:
        print("Skipped Outlook drafts (--no-email).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
