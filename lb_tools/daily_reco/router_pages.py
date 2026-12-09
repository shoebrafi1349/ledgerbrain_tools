"""
lb_tools/daily_reco/router_pages.py

HTML page + file-download routes for the Reports (MIS Automation) section.
All routes are gated to admin + manager via require_manager.

Routes:
  GET /reports                              -- landing: trigger panel + run history
  GET /reports/runs                         -- run-log browser: last N days of runs, none pinned open
  GET /reports/runs/{run_id}                -- same browser with one run pinned open (deep link)
  GET /reports/files/{file_id}/download     -- stream a stored workbook (BLOB) from the DB
"""
from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, RedirectResponse
from sqlalchemy import func as _func, or_ as _or
from sqlalchemy.orm import Session

from lb_tools.auth import User, require_manager
from lb_tools.config import ROOT_PATH
from lb_tools.db import get_db
from lb_tools.models import MisReportRun, MisReportFile
from lb_tools.daily_reco.queries import (
    _MONTHS, _day_bounds, _month_bounds, local_dt_display, local_time_display,
    get_running_run, get_latest_successful_run_today, list_job_exceptions,
    list_recipients, REPORT_KINDS, run_username, RUN_LOG_RETENTION_DAYS,
    EMAIL_ONLY_RUN_TYPE,
)
from lb_tools.daily_reco.runner import todays_email_status
from lb_tools.daily_reco.excel_view import (
    todays_files, read_sheet_records, read_team_summary, read_incons,
    monthly_majority_team, range_files, combined_frame, combined_table,
)

# A custom range longer than this is clamped -- guards against a fat-fingered
# date picker (e.g. wrong century) triggering an unbounded query/export.
_MAX_RANGE_DAYS = 366

router = APIRouter()

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_TAB_LABELS = {
    "delivered": "Delivered",
    "stats":     "Status",
    "missed":    "Missed Delivery",
    "incoming":  "Incoming",
    "returned":  "Returned by Customer",
}


def _range_stats(db, start, end) -> dict:
    """Aggregate run count + per-report exception totals for a date window."""
    runs = (
        db.query(_func.count(MisReportRun.id))
        .filter(
            MisReportRun.status == "success",
            MisReportRun.run_type != EMAIL_ONLY_RUN_TYPE,  # a resend is not a run
            MisReportRun.started_at >= start,
            MisReportRun.started_at < end,
        )
        .scalar()
    ) or 0
    rows = dict(
        db.query(MisReportFile.kind, _func.coalesce(_func.sum(MisReportFile.row_count), 0))
        .join(MisReportRun, MisReportFile.run_id == MisReportRun.run_id)
        .filter(MisReportRun.started_at >= start, MisReportRun.started_at < end)
        .group_by(MisReportFile.kind)
        .all()
    )
    return {
        "runs":      int(runs),
        "delivered": int(rows.get("delivered", 0) or 0),
        "stats":     int(rows.get("stats", 0) or 0),
        "missed":    int(rows.get("missed", 0) or 0),
        "incoming":  int(rows.get("incoming", 0) or 0),
        "returned":  int(rows.get("returned", 0) or 0),
    }


def _daily_series(db, start, end) -> list:
    """Per-day exception counts for each report kind within [start, end),
    for successful runs only. Used to draw the multi-line trend charts."""
    rows = (
        db.query(
            _func.date(MisReportRun.started_at).label("day"),
            MisReportFile.kind,
            _func.coalesce(_func.sum(MisReportFile.row_count), 0),
        )
        .join(MisReportFile, MisReportFile.run_id == MisReportRun.run_id)
        .filter(
            MisReportRun.status == "success",
            MisReportRun.started_at >= start,
            MisReportRun.started_at < end,
        )
        .group_by(_func.date(MisReportRun.started_at), MisReportFile.kind)
        .all()
    )
    by_day: dict = {}
    for day, kind, total in rows:
        by_day.setdefault(str(day), {})[kind] = int(total or 0)

    series = []
    n_days = (end - start).days
    for i in range(n_days):
        d = (start + timedelta(days=i)).date()
        if d.weekday() >= 5:  # Sat/Sun -- no reco runs on weekends, skip rather than plot a false 0
            continue
        d_str = d.isoformat()
        vals = by_day.get(d_str, {})
        series.append({
            "date":      d_str,
            "delivered": vals.get("delivered", 0),
            "stats":     vals.get("stats", 0),
            "missed":    vals.get("missed", 0),
            "incoming":  vals.get("incoming", 0),
            "returned":  vals.get("returned", 0),
        })
    return series


def _build_kpis(db) -> tuple:
    """Build the current-vs-last-month KPI cards. `higher_is_bad` drives the
    delta colour (more exceptions = bad). Every card swaps its "Last month: X"
    sub-line for the month's majority team once that report's stored
    workbooks carry team data -- read straight back, no extra capture needed
    (see lb_tools/daily_reco/excel_view.py::monthly_majority_team)."""
    now = datetime.now(timezone.utc)
    cur_start, next_start, prev_start = _month_bounds(now)
    cur = _range_stats(db, cur_start, next_start)
    prev = _range_stats(db, prev_start, cur_start)

    defs = [
        ("Delivered exceptions", "delivered", True),
        ("Status mismatches",    "stats",     True),
        ("Missed deliveries",    "missed",    True),
        ("Incoming pending",     "incoming",  True),
        ("Returned over 2 days", "returned",  True),
    ]
    kpis = []
    for label, key, higher_is_bad in defs:
        c, p = cur[key], prev[key]
        delta = c - p
        delta_cls = ""
        if delta != 0:
            worse = delta > 0
            delta_cls = "bad" if worse == higher_is_bad else "good"
        majority_team = monthly_majority_team(db, key, cur_start, next_start)
        kpi = {
            "label":         label,
            "cur":           c,
            "prev":          p,
            "delta_txt":     "" if delta == 0 else (f"+{delta}" if delta > 0 else str(delta)),
            "delta_cls":     delta_cls,
            "sub_kind":      "majority" if majority_team else "prev",
            "majority_team": majority_team,
        }
        kpis.append(kpi)
    return kpis, f"{_MONTHS[now.month - 1]} {now.year}"


def _build_today_yesterday_kpis(db) -> list:
    """Today-vs-yesterday KPI row -- one card per report kind, main number is
    today's exception count with yesterday as a colour-coded delta sub-line."""
    now = datetime.now(timezone.utc)
    today_start, tomorrow_start, yesterday_start = _day_bounds(now)
    today = _range_stats(db, today_start, tomorrow_start)
    yesterday = _range_stats(db, yesterday_start, today_start)

    defs = [
        ("Delivered", "delivered", True),
        ("Status",    "stats",     True),
        ("Missed",    "missed",    True),
        ("Incoming",  "incoming",  True),
        ("Returned",   "returned",  True),
    ]
    kpis = []
    for label, key, higher_is_bad in defs:
        c, p = today[key], yesterday[key]
        delta = c - p
        delta_cls = ""
        if delta != 0:
            worse = delta > 0
            delta_cls = "bad" if worse == higher_is_bad else "good"
        kpis.append({
            "label":     label,
            "cur":       c,
            "prev":      p,
            "delta_txt": "" if delta == 0 else (f"+{delta}" if delta > 0 else str(delta)),
            "delta_cls": delta_cls,
        })
    return kpis


def _build_tabs(db) -> dict:
    """Today's per-report tab data, read back from the stored workbook BLOBs.
    Returns {kind: {label, available, ...display data..., file_id, filename, row_count}}."""
    files = todays_files(db)
    tabs = {}
    for kind, label in _TAB_LABELS.items():
        f = files.get(kind)
        tab = {"label": label, "available": f is not None, "file_id": None,
               "filename": None, "row_count": None, "table": None,
               "team_summary": None, "incons": None}
        if f is None:
            tabs[kind] = tab
            continue

        tab["file_id"]   = f.id
        tab["filename"]  = f.filename
        tab["row_count"] = f.row_count

        if kind == "missed":
            tab["team_summary"] = read_team_summary(f.content)
            tab["table"] = read_sheet_records(f.content, sheet_name="Missed")
        elif kind == "stats":
            tab["incons"] = read_incons(f.content)
        else:
            tab["table"] = read_sheet_records(f.content, sheet_name=0)

        tabs[kind] = tab
    return tabs


def _parse_range_dates(from_date: str | None, to_date: str | None):
    """Parses two YYYY-MM-DD query params (as sent by <input type="date">)
    into UTC [start, end) bounds covering whole calendar days inclusive of
    both ends. Returns None if either is missing/invalid or from > to --
    the caller just falls back to the normal "today" view in that case."""
    if not from_date or not to_date:
        return None
    try:
        d_from = datetime.strptime(from_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        d_to = datetime.strptime(to_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if d_from > d_to:
        return None
    if (d_to - d_from).days > _MAX_RANGE_DAYS:
        d_to = d_from + timedelta(days=_MAX_RANGE_DAYS)
    return d_from, d_to + timedelta(days=1)


def _build_range_tabs(db, start, end) -> dict:
    """Range-mode equivalent of _build_tabs -- concatenates every successful
    file for each kind across the whole [start, end) window instead of just
    today's single file. Status shows the Reconcilation mismatch list rather
    than the per-team Inconsistency Count matrix (see excel_view.py's
    _PRIMARY_SHEET) -- a flat detail list per job reads better when
    browsing/exporting several days at once than a pre-aggregated matrix."""
    tabs = {}
    for kind, label in _TAB_LABELS.items():
        files = range_files(db, kind, start, end)
        table = combined_table(files) if files else None
        tabs[kind] = {
            "label":     label,
            "available": bool(table),
            "table":     table,
            "row_count": table["total"] if table else 0,
        }
    return tabs


def _range_kpis(db, start, end) -> list:
    """Range-mode equivalent of _build_today_yesterday_kpis -- range totals
    vs an equal-length preceding period (e.g. a 6-day range compares against
    the 6 days immediately before it, not a fixed "yesterday")."""
    cur = _range_stats(db, start, end)
    span = end - start
    prev = _range_stats(db, start - span, start)

    defs = [
        ("Delivered", "delivered", True),
        ("Status",    "stats",     True),
        ("Missed",    "missed",    True),
        ("Incoming",  "incoming",  True),
        ("Returned",   "returned",  True),
    ]
    kpis = []
    for label, key, higher_is_bad in defs:
        c, p = cur[key], prev[key]
        delta = c - p
        delta_cls = ""
        if delta != 0:
            worse = delta > 0
            delta_cls = "bad" if worse == higher_is_bad else "good"
        kpis.append({
            "label":     label,
            "cur":       c,
            "prev":      p,
            "delta_txt": "" if delta == 0 else (f"+{delta}" if delta > 0 else str(delta)),
            "delta_cls": delta_cls,
        })
    return kpis


@router.get("/daily-reco", response_class=HTMLResponse)
async def reports_home(
    request: Request,
    from_date: str | None = None,
    to_date: str | None = None,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    templates = request.app.state.templates

    # -- Trigger lock state ----------------------------------------------
    is_admin = current_user.role == "admin"
    in_progress_run = get_running_run(db)
    latest_run_today = get_latest_successful_run_today(db)
    has_run_today = latest_run_today is not None
    show_trigger = (in_progress_run is None) and (not has_run_today or is_admin)
    in_progress_run_user = run_username(db, in_progress_run)
    latest_run_today_user = run_username(db, latest_run_today)
    # "Send emails only" (admin-only): resend today's emails from the stored
    # workbooks without regenerating them. Shown only once a run exists today.
    email_status = todays_email_status(db) if (is_admin and has_run_today) else None

    # -- KPIs + trend charts ----------------------------------------------
    kpis, current_month = _build_kpis(db)
    day_kpis = _build_today_yesterday_kpis(db)

    now = datetime.now(timezone.utc)
    cur_start, next_start, prev_start = _month_bounds(now)
    current_series = _daily_series(db, cur_start, next_start)
    last_series    = _daily_series(db, prev_start, cur_start)
    last_month_label = _MONTHS[prev_start.month - 1] + " " + str(prev_start.year)

    # -- Today's report tabs ----------------------------------------------
    tabs = _build_tabs(db)

    # -- Custom date range (managers browsing/exporting older data) -------
    range_bounds = _parse_range_dates(from_date, to_date)
    range_mode = range_bounds is not None
    range_tabs = range_series = range_kpis_data = range_label = None
    display_tabs = tabs
    if range_mode:
        r_start, r_end = range_bounds
        range_tabs = _build_range_tabs(db, r_start, r_end)
        range_kpis_data = _range_kpis(db, r_start, r_end)
        range_series = _daily_series(db, r_start, r_end)
        range_label = f"{r_start.strftime('%d %b %Y')} - {(r_end - timedelta(days=1)).strftime('%d %b %Y')}"
        display_tabs = range_tabs

    # -- Job exclusion list (admin-only management UI) --------------------
    job_exceptions = [
        {
            "id": exc.id, "job_id": exc.job_id, "note": exc.note or "",
            "created_display": local_dt_display(exc.created_at),
        }
        for exc in (list_job_exceptions(db) if is_admin else [])
    ]

    # -- Email recipients, grouped by report kind (admin-only management UI) --
    recipients_by_kind = {}
    if is_admin:
        for kind in REPORT_KINDS:
            recipients_by_kind[kind] = [
                {"id": r.id, "name": r.name or "", "email": r.email, "role": r.role}
                for r in list_recipients(db, kind)
            ]

    return templates.TemplateResponse(
        "daily_reco/reports.html",
        {
            "request":          request,
            "user":             current_user,
            "current_user":     current_user,
            "active_page":      "daily_reco",
            "is_admin":         is_admin,
            "show_trigger":     show_trigger,
            "in_progress_run":  in_progress_run,
            "in_progress_run_user": in_progress_run_user,
            "latest_run_today": latest_run_today,
            "latest_run_today_display": local_dt_display(latest_run_today.started_at) if latest_run_today else None,
            "latest_run_today_time":    local_time_display(latest_run_today.started_at) if latest_run_today else None,
            "latest_run_today_user":    latest_run_today_user,
            "email_status":    email_status,
            "kpis":            kpis,
            "day_kpis":        day_kpis,
            "current_month":   current_month,
            "last_month":      last_month_label,
            "current_series":  current_series,
            "last_series":     last_series,
            "tabs":            tabs,
            "job_exceptions":  job_exceptions,
            "recipients_by_kind": recipients_by_kind,
            "range_mode":      range_mode,
            "range_tabs":      range_tabs,
            "range_series":    range_series,
            "range_kpis":      range_kpis_data,
            "range_label":     range_label,
            "display_tabs":    display_tabs,
            "from_date":       from_date or "",
            "to_date":         to_date or "",
        },
    )


def _run_view(db, run: MisReportRun) -> dict:
    try:
        summary = json.loads(run.summary_json) if run.summary_json else {}
    except (ValueError, TypeError):
        summary = {}
    files = [
        {
            "id":        f.id,
            "kind":      f.kind,
            "filename":  f.filename,
            "row_count": f.row_count,
            "size_kb":   round((f.size_bytes or 0) / 1024, 1),
        }
        for f in run.files
    ]
    return {
        "run":              run,
        "started_display":  local_dt_display(run.started_at) or "--",
        "finished_display": local_dt_display(run.finished_at) or "--",
        "started_by":       run_username(db, run),
        "summary":          summary,
        "files":            files,
    }


def _render_run_list(request, current_user, db, selected_run_id: str | None):
    """Shared by both run-list routes below -- the only difference is whether
    a specific run_id is pinned open and force-included even if it's aged out
    of the retention window (a direct/bookmarked link to one run)."""
    templates = request.app.state.templates
    cutoff = datetime.now(timezone.utc) - timedelta(days=RUN_LOG_RETENTION_DAYS)
    if selected_run_id:
        window = _or(MisReportRun.started_at >= cutoff, MisReportRun.run_id == selected_run_id)
    else:
        window = MisReportRun.started_at >= cutoff
    runs = db.query(MisReportRun).filter(window).order_by(MisReportRun.started_at.desc()).all()

    run_views = [_run_view(db, r) for r in runs]
    return templates.TemplateResponse(
        "daily_reco/reports_run.html",
        {
            "request":            request,
            "user":               current_user,
            "current_user":       current_user,
            "active_page":        "daily_reco",
            "selected_run_id":    selected_run_id,
            "retention_days":     RUN_LOG_RETENTION_DAYS,
            "run_views":          run_views,
        },
    )


@router.get("/daily-reco/runs", response_class=HTMLResponse)
async def reports_run_list(
    request: Request,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Landing page for browsing run logs without needing a specific run_id --
    linked from the admin-only "View run logs" button on /reports."""
    return _render_run_list(request, current_user, db, selected_run_id=None)


@router.get("/daily-reco/runs/{run_id}", response_class=HTMLResponse)
async def reports_run_detail(
    run_id: str,
    request: Request,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    selected = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
    if not selected:
        return RedirectResponse(f"{ROOT_PATH}/daily-reco", status_code=302)
    # If the requested run has aged out of the retention window (a
    # bookmarked/shared link), it's still force-included so the link keeps
    # working -- its log_text will already be null by then, purged on the
    # next triggered run (see runner.py::start_run -> queries.purge_old_run_logs).
    return _render_run_list(request, current_user, db, selected_run_id=run_id)


@router.get("/daily-reco/files/{file_id}/download")
async def reports_download_file(
    file_id: int,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    rec = db.query(MisReportFile).filter(MisReportFile.id == file_id).first()
    if not rec or rec.content is None:
        raise HTTPException(status_code=404, detail="File not found")
    headers = {"Content-Disposition": f'attachment; filename="{rec.filename}"'}
    return StreamingResponse(io.BytesIO(rec.content), media_type=_XLSX_MIME, headers=headers)


@router.get("/daily-reco/export-range")
async def export_range(
    kind: str,
    from_date: str,
    to_date: str,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Combined Excel export for one report kind across a custom date range
    -- reads through the same excel_view.py::combined_frame the range tab's
    table view uses, so the download always matches what's on screen."""
    if kind not in _TAB_LABELS:
        raise HTTPException(status_code=400, detail="Unknown report kind")
    bounds = _parse_range_dates(from_date, to_date)
    if not bounds:
        raise HTTPException(status_code=400, detail="Invalid date range")
    start, end = bounds

    files = range_files(db, kind, start, end)
    df = combined_frame(files)
    if df is None:
        raise HTTPException(status_code=404, detail="No data found in that date range")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=_TAB_LABELS[kind][:31])
    buf.seek(0)

    filename = f"{_TAB_LABELS[kind]} {from_date}_to_{to_date}.xlsx"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(buf, media_type=_XLSX_MIME, headers=headers)
