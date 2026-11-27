"""
lb_tools/daily_reco/queries.py

Shared date-bounds and run-lookup helpers for the Reports (Daily Reco) section.
Kept separate from router_pages.py/router_run.py so both can import them
without a circular import between the two routers.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case

from lb_tools.models import MisReportRun, MisJobException, MisReportRecipient
from lb_tools.auth import lookup_username

_MONTHS = ["January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December"]

# Operators are in India -- display times in local time, not the raw UTC
# value that's stored.
_DISPLAY_TZ = ZoneInfo("Asia/Kolkata")


def local_dt_display(dt: datetime | None) -> str | None:
    """Render a stored UTC datetime as DD/MM/YYYY HH:MM AM/PM in local time."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_DISPLAY_TZ).strftime("%d/%m/%Y %I:%M %p")


def local_time_display(dt: datetime | None) -> str | None:
    """Render a stored UTC datetime as just HH:MM AM/PM in local time (no date) --
    used where the date is already implied, e.g. the "today's status" hero."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_DISPLAY_TZ).strftime("%I:%M %p")


def local_date_display(dt: datetime | None) -> str | None:
    """Render a stored UTC datetime as just DD/MM/YYYY in local time -- used
    as the per-row "Report Date" column when browsing a combined custom date
    range instead of a single day (see excel_view.py::combined_frame)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_DISPLAY_TZ).strftime("%d/%m/%Y")


def _day_bounds(now: datetime):
    """Return (today_start, tomorrow_start, yesterday_start), all UTC midnight."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    yesterday = today - timedelta(days=1)
    return today, tomorrow, yesterday


def _month_bounds(now: datetime):
    """Return (current_month_start, next_month_start, prev_month_start)."""
    cur = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = cur.replace(year=cur.year + 1, month=1) if cur.month == 12 else cur.replace(month=cur.month + 1)
    prev = cur.replace(year=cur.year - 1, month=12) if cur.month == 1 else cur.replace(month=cur.month - 1)
    return cur, nxt, prev


def run_username(db, run: MisReportRun | None) -> str | None:
    """Display name of whoever triggered a MisReportRun -- 'who ran the last
    scraper run' / 'who started the currently-running one' (every run is
    already tagged with user_id at creation time, see runner.py::start_run;
    this just resolves it to a username for display). Returns None if
    `run` itself is None, or "Unknown" if that user has since been deleted."""
    if run is None:
        return None
    # Users live in LedgerBrain's DB, not ours: resolved via the read-only
    # lookup in lb_tools/auth.py (the `db` argument is kept for the callers).
    if run.user_id is None:
        return "Unknown"
    return lookup_username(run.user_id) or "Unknown"


def get_running_run(db) -> MisReportRun | None:
    """Any run currently in progress, regardless of who started it -- the
    scrape/reco pipeline is a single-host process (one Chrome/Excel session at
    a time), so at most one run should ever be "running" concurrently."""
    return (
        db.query(MisReportRun)
        .filter(MisReportRun.status == "running")
        .order_by(MisReportRun.started_at.desc())
        .first()
    )


# run_type of a "Send emails only" run (runner.start_email_run): it resends
# the emails of an earlier run and generates nothing, so it must never count
# as today's reconciliation (once-a-day lock, daily scheduler, KPI run count).
EMAIL_ONLY_RUN_TYPE = "email"


def get_latest_successful_run_today(db) -> MisReportRun | None:
    today_start, tomorrow_start, _ = _day_bounds(datetime.now(timezone.utc))
    return (
        db.query(MisReportRun)
        .filter(
            MisReportRun.status == "success",
            MisReportRun.run_type != EMAIL_ONLY_RUN_TYPE,
            MisReportRun.started_at >= today_start,
            MisReportRun.started_at < tomorrow_start,
        )
        .order_by(MisReportRun.started_at.desc())
        .first()
    )


def has_successful_run_today(db) -> bool:
    return get_latest_successful_run_today(db) is not None


# Run detail page shows a rolling window of recent runs (see router_pages.py
# ::reports_run_detail); the log_text bodies for anything outside that window
# are purged to keep the DB from accumulating unbounded stdout/stderr text --
# the run row and its produced MisReportFile workbooks are kept indefinitely.
RUN_LOG_RETENTION_DAYS = 5


def purge_old_run_logs(db, days: int = RUN_LOG_RETENTION_DAYS) -> int:
    """Clear log_text on runs older than `days` (started_at cutoff). The run
    record and any produced workbooks are left untouched -- only the captured
    stdout/stderr text is dropped. Returns the number of rows cleared."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stale = (
        db.query(MisReportRun)
        .filter(MisReportRun.started_at < cutoff, MisReportRun.log_text.isnot(None))
        .all()
    )
    for run in stale:
        run.log_text = None
    if stale:
        db.commit()
    return len(stale)


# -- Job-ID exception list (admin-maintained, replaces the old xlsm column) --

def list_job_exceptions(db) -> list[MisJobException]:
    return db.query(MisJobException).order_by(MisJobException.job_id).all()


def add_job_exception(db, job_id: str, note: str | None, user_id: int) -> MisJobException:
    """Idempotent: adding an already-listed Job ID just returns the existing row."""
    job_id = str(job_id).strip()
    existing = db.query(MisJobException).filter(MisJobException.job_id == job_id).first()
    if existing:
        return existing
    rec = MisJobException(job_id=job_id, note=(note or "").strip() or None, created_by=user_id)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def bulk_add_job_exceptions(db, raw_text: str, user_id: int) -> dict:
    """Parses newline-separated 'job_id' or 'job_id,note' lines (e.g. pasted
    straight from Excel/CSV) and adds each via add_job_exception -- already
    idempotent per-line, so a line for an already-excluded Job ID is a
    no-op, not a duplicate. Returns {"added": [MisJobException, ...],
    "skipped_blank": N} for the caller to report back to the admin."""
    added = []
    skipped_blank = 0
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            skipped_blank += 1
            continue
        job_id, _, note = line.partition(",")
        job_id = job_id.strip()
        note = note.strip() or None
        if not job_id:
            skipped_blank += 1
            continue
        added.append(add_job_exception(db, job_id, note, user_id))
    return {"added": added, "skipped_blank": skipped_blank}


def remove_job_exception(db, exception_id: int) -> bool:
    rec = db.query(MisJobException).filter(MisJobException.id == exception_id).first()
    if not rec:
        return False
    db.delete(rec)
    db.commit()
    return True


# -- Email recipients (admin-maintained, per report kind) --------------------
# Editable replacement for the hardcoded TO/CC constants in
# lb_tools/daily_reco/mis/reco_py/*.py. Read by lb_tools/daily_reco/runner.py and passed to
# the reco subprocess via the MIS_RECIPIENTS_JSON env var (the subprocess has
# no DB access of its own -- see docs/claude/REPORTS.md).

REPORT_KINDS = ("delivered", "stats", "missed", "incoming")


def list_recipients(db, report_kind: str | None = None) -> list[MisReportRecipient]:
    q = db.query(MisReportRecipient)
    if report_kind:
        q = q.filter(MisReportRecipient.report_kind == report_kind)
    # "to" recipients before "cc" -- alphabetical would put cc first, which
    # reads backwards next to a form whose role select defaults to To.
    role_order = case((MisReportRecipient.role == "to", 0), else_=1)
    return q.order_by(MisReportRecipient.report_kind, role_order, MisReportRecipient.name).all()


def add_recipient(db, report_kind: str, role: str, name: str | None, email: str, user_id: int) -> MisReportRecipient:
    rec = MisReportRecipient(
        report_kind=report_kind, role=role,
        name=(name or "").strip() or None, email=email.strip(),
        active=True, created_by=user_id,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def remove_recipient(db, recipient_id: int) -> bool:
    rec = db.query(MisReportRecipient).filter(MisReportRecipient.id == recipient_id).first()
    if not rec:
        return False
    db.delete(rec)
    db.commit()
    return True


def recipient_strings_by_kind(db) -> dict:
    """{kind: {"to": "a@x.com; b@x.com", "cc": "..."}} for every active
    recipient, grouped by report kind -- the shape passed to the reco
    subprocess as MIS_RECIPIENTS_JSON."""
    out: dict = {}
    for rec in db.query(MisReportRecipient).filter(MisReportRecipient.active.is_(True)).all():
        bucket = out.setdefault(rec.report_kind, {"to": [], "cc": []})
        bucket.setdefault(rec.role, []).append(rec.email)
    return {kind: {role: "; ".join(emails) for role, emails in roles.items()} for kind, roles in out.items()}
