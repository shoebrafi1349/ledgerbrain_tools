"""
lb_tools/daily_reco/router_run.py

Trigger + status-polling routes for the Reports (MIS Automation) section.
Gated to admin + manager via require_manager.

Routes:
  POST /reports/run                       -- trigger a run; returns {"run_id": ...}
  GET  /reports/runs/{run_id}/status      -- poll JSON status (+ live progress) for the running-banner
  POST /reports/send-emails               -- admin-only: resend today's report emails from the stored
                                              workbooks (no scrape, no regeneration)
  POST /reports/runs/{run_id}/cancel      -- terminate an in-progress run's subprocess
  POST /reports/delete-today-all          -- admin-only: delete today's run(s) + files completely
  POST /reports/delete-today-files        -- admin-only: delete only today's produced workbooks,
                                              keeping the run record (and the once-a-day lock) intact
  POST /reports/exceptions/add            -- admin-only: add a Job ID to the exclusion list
  POST /reports/exceptions/{id}/delete    -- admin-only: remove a Job ID from the exclusion list
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from lb_tools.auth import User, require_admin, require_manager
from lb_tools.db import get_db
from lb_tools.models import MisReportRun, MisReportFile
from lb_tools.daily_reco.queries import (
    _day_bounds, get_running_run, has_successful_run_today,
    add_job_exception, remove_job_exception, bulk_add_job_exceptions,
    add_recipient, remove_recipient, REPORT_KINDS,
)
from lb_tools.daily_reco.runner import (
    get_progress, start_run, start_email_run, todays_email_status, cancel_run, VALID_STEPS,
)

router = APIRouter()


def _as_bool(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "on", "yes") if not isinstance(v, bool) else v


@router.post("/daily-reco/run")
async def trigger_run(
    request: Request,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Always runs the pure-Python reconciliation. Optional flags (form or JSON):
    scrape (download fresh reports first, headless) and email (open Outlook
    drafts, admin-only). steps is an optional subset of the reconciliation steps.

    Once-a-day lock, enforced server-side (not just hidden in the UI): a
    non-admin cannot trigger a run once a successful run already exists today,
    and nobody can trigger a run while one is already in progress (the
    pipeline uses a single shared Chrome/Excel session on the host)."""
    if get_running_run(db) is not None:
        return JSONResponse(
            {"detail": "A reconciliation is already running -- wait for it to finish."},
            status_code=409,
        )
    if current_user.role != "admin" and has_successful_run_today(db):
        return JSONResponse(
            {"detail": "Today's reconciliation has already run. Only an admin can rerun it."},
            status_code=403,
        )

    scrape = False
    email = False
    headless = True
    send = False
    steps: list = []

    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        body = await request.json()
        scrape = _as_bool(body.get("scrape"))
        email = _as_bool(body.get("email"))
        send = _as_bool(body.get("send"))
        if "headless" in body:
            headless = _as_bool(body.get("headless"))
        raw_steps = body.get("steps") or []
        steps = raw_steps.split(",") if isinstance(raw_steps, str) else list(raw_steps)
    else:
        form = await request.form()
        scrape = _as_bool(form.get("scrape"))
        email = _as_bool(form.get("email"))
        send = _as_bool(form.get("send"))
        if form.get("headless") is not None:
            headless = _as_bool(form.get("headless"))
        steps = form.getlist("steps") if hasattr(form, "getlist") else []

    steps = [s.strip() for s in steps if s.strip() in VALID_STEPS]
    if current_user.role != "admin":
        email = False      # "Generate draft emails" is an admin-only option
        send = False       # "Send emails automatically" is an admin-only option
        headless = True    # "Run headless" toggle is an admin-only option

    try:
        run_id = start_run(scrape, email, steps, current_user.id, headless=headless, send=send)
    except RuntimeError as exc:
        # The get_running_run() check above is only a fast pre-check; start_run()
        # itself makes the insert atomic (see runner.py), so this is the real
        # guard against two near-simultaneous triggers (e.g. the daily
        # scheduler firing on more than one uvicorn worker) both starting a run.
        return JSONResponse({"detail": str(exc)}, status_code=409)
    return JSONResponse({"run_id": run_id}, status_code=202)


@router.post("/daily-reco/send-emails")
async def send_emails_only(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only "Send emails only": resend today's report emails from the
    workbooks already stored by today's run, without scraping or regenerating.
    Only available once a successful run exists today. Sends every report
    that has a stored workbook today, including ones already emailed, since
    the admin explicitly asked for a resend."""
    if get_running_run(db) is not None:
        return JSONResponse(
            {"detail": "A reconciliation is already running -- wait for it to finish."},
            status_code=409,
        )
    if not has_successful_run_today(db):
        return JSONResponse(
            {"detail": "There is no run today to send emails for. Use Run now first."},
            status_code=409,
        )
    kinds = todays_email_status(db)["kinds"]
    if not kinds:
        return JSONResponse(
            {"detail": "Today's run has no stored reports to email."}, status_code=409,
        )
    try:
        run_id = start_email_run(kinds, current_user.id)
    except RuntimeError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    return JSONResponse({"run_id": run_id}, status_code=202)


@router.post("/daily-reco/runs/{run_id}/cancel")
async def cancel_run_route(
    run_id: str,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Terminate the subprocess behind an in-progress run. Any manager/admin
    who can see the run can cancel it -- same permission level as triggering
    one; cancelling your own stuck run shouldn't require an admin.

    cancel_run() always sets the run's cancel_requested_at column regardless
    of whether *this* uvicorn worker happens to be the one holding the actual
    subprocess -- the owning worker's watchdog thread polls that column and
    self-terminates within a second or two, so a False return here does not
    mean the cancel failed, just that it wasn't resolved synchronously."""
    run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
    if not run:
        return JSONResponse({"detail": "Run not found"}, status_code=404)
    if run.status != "running":
        return JSONResponse({"detail": "This run has already finished."}, status_code=409)

    cancel_run(run_id)
    return JSONResponse({"cancelling": True})


def _todays_non_running_runs(db):
    today_start, tomorrow_start, _ = _day_bounds(datetime.now(timezone.utc))
    return (
        db.query(MisReportRun)
        .filter(
            MisReportRun.status != "running",
            MisReportRun.started_at >= today_start,
            MisReportRun.started_at < tomorrow_start,
        )
        .all()
    )


@router.post("/daily-reco/delete-today-all")
async def delete_today_all(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: delete today's run(s) and their stored workbooks completely,
    resetting the once-a-day lock. Skips any run still 'running' -- an
    in-progress run's background thread is still writing to it."""
    runs = _todays_non_running_runs(db)
    for run in runs:
        db.delete(run)  # cascades to MisReportFile (see models.py relationship)
    db.commit()
    return JSONResponse({"deleted": len(runs)})


@router.post("/daily-reco/delete-today-files")
async def delete_today_files(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: delete only today's produced workbooks (MisReportFile rows),
    keeping the MisReportRun record(s) -- the run history/log and the
    once-a-day lock stay in place; only the generated reports are cleared."""
    run_ids = [r.run_id for r in _todays_non_running_runs(db)]
    deleted = 0
    if run_ids:
        deleted = (
            db.query(MisReportFile)
            .filter(MisReportFile.run_id.in_(run_ids))
            .delete(synchronize_session=False)
        )
        db.commit()
    return JSONResponse({"deleted": deleted})


@router.get("/daily-reco/runs/{run_id}/status")
async def run_status(
    run_id: str,
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
    if not run:
        return JSONResponse({"detail": "not found"}, status_code=404)

    try:
        summary = json.loads(run.summary_json) if run.summary_json else {}
    except (ValueError, TypeError):
        summary = {}

    progress = get_progress(run_id)
    if run.status == "running" and progress.get("pct", 0) == 0 and not progress.get("stage"):
        # This worker's in-memory _progress dict has nothing for this run_id
        # -- the background thread is executing on the other uvicorn worker
        # (--workers 2 in production). Fall back to the DB columns runner.py
        # writes on every throttled log flush so the progress bar isn't just
        # blank for whichever tab happens to poll the wrong process.
        progress = {
            "stage": run.progress_stage or "Starting...",
            "done":  run.progress_pct or 0,
            "total": 100,
            "pct":   run.progress_pct or 0,
        }

    return JSONResponse({
        "run_id":   run.run_id,
        "status":   run.status,
        "log_text": run.log_text or "",
        "error":    run.error or "",
        "summary":  summary,
        "progress": progress,
        "files": [
            {"id": f.id, "kind": f.kind, "filename": f.filename, "row_count": f.row_count}
            for f in run.files
        ],
    })


@router.post("/daily-reco/exceptions/add")
async def add_exception_route(
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: add a Job ID to the standing exclusion list applied to
    every report (Status/Missed Delivery/Incoming). Replaces the old xlsm
    column H approach -- see lb_tools/daily_reco/mis/reco_py/exceptions.py."""
    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        body = await request.json()
        job_id = str(body.get("job_id", "")).strip()
        note = body.get("note")
    else:
        form = await request.form()
        job_id = str(form.get("job_id", "")).strip()
        note = form.get("note")

    if not job_id:
        return JSONResponse({"detail": "Job ID is required."}, status_code=400)

    rec = add_job_exception(db, job_id, note, current_user.id)
    return JSONResponse({
        "id": rec.id, "job_id": rec.job_id, "note": rec.note or "",
    }, status_code=201)


@router.post("/daily-reco/exceptions/bulk-add")
async def bulk_add_exception_route(
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: add many Job IDs at once, pasted as newline-separated
    'job_id' or 'job_id,note' lines (e.g. straight out of Excel/CSV)."""
    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        body = await request.json()
        text = str(body.get("text", ""))
    else:
        form = await request.form()
        text = str(form.get("text", ""))

    if not text.strip():
        return JSONResponse({"detail": "Paste at least one Job ID."}, status_code=400)

    result = bulk_add_job_exceptions(db, text, current_user.id)
    return JSONResponse({
        "added": [
            {"id": rec.id, "job_id": rec.job_id, "note": rec.note or ""}
            for rec in result["added"]
        ],
        "skipped_blank": result["skipped_blank"],
    }, status_code=201)


@router.post("/daily-reco/exceptions/{exception_id}/delete")
async def delete_exception_route(
    exception_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: remove a Job ID from the exclusion list."""
    if not remove_job_exception(db, exception_id):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return JSONResponse({"deleted": True})


@router.post("/daily-reco/recipients/add")
async def add_recipient_route(
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: add a To/CC recipient for one of the 4 report emails.
    Replaces the hardcoded TO/CC constants in reco_py/*.py -- see
    lb_tools/daily_reco/queries.py::recipient_strings_by_kind."""
    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        body = await request.json()
        report_kind = str(body.get("report_kind", "")).strip()
        role = str(body.get("role", "")).strip().lower()
        name = body.get("name")
        email = str(body.get("email", "")).strip()
    else:
        form = await request.form()
        report_kind = str(form.get("report_kind", "")).strip()
        role = str(form.get("role", "")).strip().lower()
        name = form.get("name")
        email = str(form.get("email", "")).strip()

    if report_kind not in REPORT_KINDS:
        return JSONResponse({"detail": f"report_kind must be one of {', '.join(REPORT_KINDS)}."}, status_code=400)
    if role not in ("to", "cc"):
        return JSONResponse({"detail": "role must be 'to' or 'cc'."}, status_code=400)
    if not email:
        return JSONResponse({"detail": "Email is required."}, status_code=400)

    rec = add_recipient(db, report_kind, role, name, email, current_user.id)
    return JSONResponse({
        "id": rec.id, "report_kind": rec.report_kind, "role": rec.role,
        "name": rec.name or "", "email": rec.email,
    }, status_code=201)


@router.post("/daily-reco/recipients/{recipient_id}/delete")
async def delete_recipient_route(
    recipient_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-only: remove a recipient from a report's To/CC list."""
    if not remove_recipient(db, recipient_id):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return JSONResponse({"deleted": True})
