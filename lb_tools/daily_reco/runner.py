"""
lb_tools/daily_reco/runner.py

Background execution of the MIS Automation pipeline for the Reports section.

A run is triggered from the web UI (admin/manager only) and executes in a
daemon thread that shells out to the copied MIS entry points under
lb_tools/daily_reco/mis/ (subprocess, so the heavy desktop-bound deps -- Selenium,
Excel/VBA, Outlook via win32com -- never load into the FastAPI process and a
crash there cannot take the app down).

Run types:
  "reco"    -- pure-Python reconciliation of already-downloaded reports.
               Produced workbooks are harvested from stdout and stored as BLOBs.
  "scraper" -- Selenium scrape + VBA macro reconciliation. Host-only. Log is
               captured; workbook harvesting is not attempted for this type.
  "both"    -- scraper then reco.

On a dev box (no Chrome/Excel/Outlook) a run typically finishes with
status="error" and a captured log -- this is expected; real runs happen on the
live host once LedgerBrain is deployed there.

Progress: subprocess output streams line-by-line (not batched) so the web UI
can show a real, not-simulated progress bar -- each completed scrape task
("--- Running task: X ---") or reco step ("[kind] N rows -> path") advances a
per-run in-memory counter, read via get_progress(). This is deliberately
lightweight (no DB writes per line) since it's just UI polish, not audit data.
"""
import os
import re
import sys
import json
import time
import uuid
import logging
import subprocess
import threading
from datetime import datetime, timezone, timedelta
from sqlalchemy import text as _sql_text
from lb_tools.db import SessionLocal
from lb_tools.models import MisReportRun, MisReportFile, MisJobException
import shutil
import tempfile
from lb_tools.daily_reco.queries import (
    recipient_strings_by_kind, purge_old_run_logs, _day_bounds, EMAIL_ONLY_RUN_TYPE,
)

_log = logging.getLogger(__name__)

# -- Windows Job Objects: kill a subprocess AND everything it spawned --------
# Selenium's chromedriver.exe (and the chrome.exe tree under it) are
# grandchildren of the run_scraper.py child, not children of our own process.
# proc.terminate()/kill() only signals the direct child; if that child dies
# (crashes) or is killed without its descendants, the grandchildren are
# orphaned and keep holding the write end of our stdout pipe open forever,
# which hangs the line-reading loop below on EOF that never arrives. Windows
# automatically assigns a child process to its parent's Job Object unless the
# child explicitly opts out (Selenium/chromedriver do not), so terminating the
# job kills the whole tree regardless of which of those processes is still
# alive. pywin32 (win32job/win32process/win32api) is already a project
# dependency (used for Outlook draft creation) -- degrade gracefully if it's
# ever unavailable (e.g. a non-Windows dev box) rather than failing to import.
_IS_WINDOWS = sys.platform == "win32"
try:
    import win32job
    import win32process
    import win32con
    import win32api
    _HAVE_WIN32JOB = _IS_WINDOWS
except ImportError:
    _HAVE_WIN32JOB = False


def _new_job_object():
    if not _HAVE_WIN32JOB:
        return None
    try:
        hJob = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(hJob, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(hJob, win32job.JobObjectExtendedLimitInformation, info)
        return hJob
    except Exception:
        _log.warning("Could not create Windows Job Object -- orphaned chromedriver "
                     "trees may survive a kill.", exc_info=True)
        return None


def _assign_to_job(hJob, pid: int) -> None:
    if hJob is None:
        return
    try:
        hProcess = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, pid)
        win32job.AssignProcessToJobObject(hJob, hProcess)
    except Exception:
        _log.warning("Could not assign pid %s to job object -- orphaned chromedriver "
                     "trees may survive a kill.", pid, exc_info=True)


def _kill_job(hJob) -> None:
    """Terminate every process still assigned to the job -- works even if the
    direct child we spawned has already exited, because job membership
    outlives the member process's own lifetime."""
    if hJob is None:
        return
    try:
        win32job.TerminateJobObject(hJob, 1)
    except Exception:
        _log.warning("TerminateJobObject failed", exc_info=True)

_MIS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mis")

# Valid pure-Python reconciliation steps (order matters for the CLI).
VALID_STEPS = ["delivered", "stats", "missed", "incoming", "returned"]
VALID_RUN_TYPES = ("reco", "scraper", "both")

_STAGE_LABELS = {
    "delivered": "Generating Delivered report",
    "stats":     "Generating Status report",
    "missed":    "Generating Missed Delivery report",
    "incoming":  "Generating Incoming report",
    "returned":  "Generating Returned by Customer report",
}

# Human-readable labels for each --scrape-only task, keyed by Task.name (the
# raw identifier printed by scraper/pipeline.py as "--- Running task: X ---").
_SCRAPE_STAGE_LABELS = {
    "cleanup_folders":          "Preparing today's folders",
    "ascendum_login":           "Accessing Ascendum account",
    "ascendum_delivery_report": "Gathering delivery report data",
    "ascendum_track_jobs":      "Gathering job tracking data",
    "ascendum_conversion_jobs": "Gathering conversion job data",
    "ascendum_missing_delivery": "Gathering missing delivery data",
    "advancetrack_login":       "Accessing AdvanceTrack account",
    "advancetrack_my_jobs":     "Gathering AdvanceTrack job data",
    "advancetrack_incoming_jobs": "Gathering incoming job data",
    "advancetrack_partner_jobs": "Gathering partner job data",
    "advancetrack_returned_jobs": "Gathering returned by customer job data",
    "advancetrack_ratings":     "Gathering job ratings data",
    "close_driver":             "Closing browser session",
}

# stdout markers printed by run_reco_python.py, e.g.
#   [delivered] 12 rows -> C:\...\Account App Delivered ReCo with AT portal ....xlsx
#   [stats] {'incons': 3, 'naa': 1} -> C:\...\AT portal Status ReCo with Account App ....xlsx
_LINE_RE = re.compile(r"^\[(?P<kind>[a-z]+)\].*?->\s*(?P<path>.+?)\s*$")
_ROWS_RE = re.compile(r"(\d+)\s+rows")
# One line per report once its email is drafted/sent/failed, e.g.
#   [email] delivered -> sent
#   [email] stats -> FAILED: (-2147418111, 'Call was rejected by callee.', ...)
# A failed email is logged and skipped, never fatal to the run -- see
# run_reco_python.py's best-effort email loop.
_EMAIL_LINE_RE = re.compile(r"^\[email\]\s+(?P<kind>[a-z]+)\s*->\s*(?P<result>\w+)")
_EMAIL_STAGE_LABELS = {
    "sent":   "Sending email",
    "draft":  "Drafting email",
    "FAILED": "Email failed (continuing)",
}
# The stats step reports a distribution dict instead of "N rows", e.g.
#   [stats] {'reconcilation': 47, 'not_in_acc': 81, 'not_in_at': 89} -> path
# Sum every integer in the dict so it still gets a comparable exception count.
_STATS_DICT_RE = re.compile(r"\{[^}]*\}")
_STATS_INT_RE = re.compile(r"(\d+)")
# scraper/pipeline.py prints "--- Running task: <name> ---" per task.
_SCRAPE_TASK_RE = re.compile(r"---\s*Running task:\s*(.+?)\s*---")

# Per-run subprocess wall-clock cap. A real scrape can take a few minutes.
_TIMEOUT_SECS = 1800

# run_id -> {"stage": str, "done": int, "total": int, "pct": int}. In-memory
# only -- UI polish, not audit data (log_text/summary_json in the DB are the
# durable record).
_progress: dict = {}

# run_id -> subprocess.Popen for whichever child (scraper or reco) is
# currently running under that run -- lets cancel_run() terminate the actual
# OS process. run_ids whose cancellation was requested go in _cancel_requested
# so _run_background can tell "the child exited because we killed it" apart
# from "the child crashed on its own".
_procs: dict = {}
# run_id -> Job Object handle for the same child -- see the Windows Job
# Object comment above. Kept separate from _procs because a job can still be
# terminated (killing orphaned grandchildren) even after proc.poll() shows
# the direct child has already exited.
_jobs: dict = {}
_cancel_requested: set = set()


class _RunCancelled(Exception):
    """Raised internally when a subprocess exits because cancel_run() killed
    it, so _run_background's except block can record status="cancelled"
    instead of status="error"."""


def cancel_run(run_id: str) -> bool:
    """Terminate the subprocess (and its whole process tree) backing an
    in-progress run, if this worker process is tracking one.

    Also sets the run's DB-visible cancel_requested_at column (via a fresh
    session, not the caller's) so a request that lands on a *different*
    uvicorn worker than the one running the subprocess still resolves --
    that worker's watchdog thread (see _run_subprocess_streaming) polls this
    column and self-terminates. Returns whether *this* process found and
    killed a live job/proc locally; callers should not treat False as
    failure -- the DB flag guarantees eventual cancellation regardless."""
    try:
        db = SessionLocal()
        try:
            run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
            if run:
                run.cancel_requested_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()
    except Exception:
        _log.warning("cancel_run: could not set cancel_requested_at for run %s", run_id, exc_info=True)

    proc = _procs.get(run_id)
    hJob = _jobs.get(run_id)
    if proc is None and hJob is None:
        return False
    _cancel_requested.add(run_id)
    try:
        if hJob is not None:
            _kill_job(hJob)
        elif proc is not None:
            # No job object (pywin32 unavailable) -- best effort, direct
            # child only; a Selenium grandchild could still be orphaned.
            proc.terminate()
    except Exception:
        _log.warning("cancel_run: kill failed for run %s", run_id, exc_info=True)
        _cancel_requested.discard(run_id)
        return False
    return True


def _run_is_cancel_requested_in_db(run_id: str) -> bool:
    """Polled by the watchdog thread (see _run_subprocess_streaming) so a
    cancel request that arrived on a different uvicorn worker still reaches
    the process actually holding the subprocess."""
    db = SessionLocal()
    try:
        run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
        return bool(run and run.cancel_requested_at is not None)
    except Exception:
        return False
    finally:
        db.close()


def reconcile_orphaned_runs() -> int:
    """Called once at app startup. A MisReportRun row can only ever be moved
    out of status="running" by the background thread that created it (see the
    success/error paths in _run_background below) -- if the process hosting
    that thread was killed (crash, force-restart) rather than exiting
    normally, the row is stuck at "running" forever, permanently blocking the
    once-a-day lock and any new trigger. Since this runs before any run
    thread of the *current* process could have started, every row still
    "running" at this point is necessarily orphaned from a previous process.
    Returns the number of rows reconciled."""
    db = SessionLocal()
    try:
        stuck = db.query(MisReportRun).filter(MisReportRun.status == "running").all()
        for run in stuck:
            run.status = "error"
            run.finished_at = datetime.now(timezone.utc)
            run.error = "Interrupted -- server restarted while this run was in progress."
        if stuck:
            db.commit()
        return len(stuck)
    finally:
        db.close()


# A run stuck at status="running" while the hosting process stays up (e.g.
# the pipe-EOF hang this module now guards against, or any other silent
# hang) is never caught by reconcile_orphaned_runs() -- that only fires once,
# at startup. Call this periodically (see app/main.py's lifespan) to catch
# the case where the process never restarts.
STALE_RUN_MAX_AGE_HOURS = 6


def sweep_stale_running_runs(max_age_hours: int = STALE_RUN_MAX_AGE_HOURS) -> int:
    """Mark any run still status='running' older than max_age_hours as
    'error'. Also best-effort kills any job/proc this process happens to be
    tracking for it (harmless no-op if the run belongs to another worker or
    already died on its own). Returns the number of rows reconciled."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    db = SessionLocal()
    try:
        stale = (
            db.query(MisReportRun)
            .filter(MisReportRun.status == "running", MisReportRun.started_at < cutoff)
            .all()
        )
        for run in stale:
            hJob = _jobs.get(run.run_id)
            if hJob is not None:
                _kill_job(hJob)
            elif run.run_id in _procs:
                try:
                    _procs[run.run_id].terminate()
                except Exception:
                    pass
            run.status = "error"
            run.finished_at = datetime.now(timezone.utc)
            run.error = (run.error or "") + f" [Auto-reconciled: stuck at 'running' past {max_age_hours}h]"
        if stale:
            db.commit()
            _log.warning("sweep_stale_running_runs: reconciled %d run(s) stuck past %dh", len(stale), max_age_hours)
        return len(stale)
    finally:
        db.close()


def get_progress(run_id: str) -> dict:
    return _progress.get(run_id, {"stage": "", "done": 0, "total": 1, "pct": 0})


def _set_progress(run_id: str, stage: str, done: int, total: int) -> None:
    pct = round(done / total * 100) if total else 100
    _progress[run_id] = {"stage": stage, "done": done, "total": max(total, 1), "pct": min(pct, 99)}


def _finish_progress(run_id: str) -> None:
    p = _progress.get(run_id, {"total": 1})
    _progress[run_id] = {"stage": "Complete", "done": p.get("total", 1), "total": p.get("total", 1), "pct": 100}


def _fail_progress(run_id: str) -> None:
    """Mark progress as stopped without claiming completion -- the frontend
    reloads on any non-running status anyway, but the stage label shouldn't
    falsely say 'Complete' when the run actually errored."""
    p = _progress.get(run_id, {"stage": "", "done": 0, "total": 1, "pct": 0})
    _progress[run_id] = {**p, "stage": "Failed"}


def start_run(scrape: bool, email: bool, steps, user_id: int, headless: bool = True, send: bool = False) -> str:
    """Create the run record and kick off the background thread. Returns run_id.

    The web UI always runs the pure-Python reconciliation on all 4 steps.
    `scrape` optionally downloads fresh reports first; `headless` controls
    whether that scrape runs with a visible Chrome window (useful for
    diagnosing a portal-automation failure -- defaults to headless for normal
    use). `email` optionally opens Outlook draft emails (host-only). `send`
    (admin-only, separate from `email`) actually sends those emails via
    Outlook instead of drafting them -- see reco_py/outlook_draft.py."""
    scrape = bool(scrape)
    email = bool(email)
    headless = bool(headless)
    send = bool(send)
    steps = [s for s in (steps or []) if s in VALID_STEPS]
    run_type = "both" if scrape else "reco"

    run_id = _insert_running_run(user_id, run_type, steps)
    threading.Thread(
        target=_run_background, args=(run_id, scrape, email, steps, headless, send), daemon=True
    ).start()
    return run_id


def _insert_running_run(user_id: int, run_type: str, steps) -> str:
    """Insert a MisReportRun(status="running") and return its run_id, or raise
    RuntimeError if another run is already running. Shared by start_run and
    start_email_run so both go through the same single-run guard."""
    run_id = uuid.uuid4().hex
    db = SessionLocal()
    try:
        purge_old_run_logs(db)
        # Atomic check-and-insert: a plain get_running_run() check followed by
        # a separate INSERT (the previous behaviour, still done by the caller
        # in router_run.py::trigger_run for the fast 409 response) leaves a
        # race window where two callers can both pass the check and both
        # insert -- exactly what happened with the daily scheduler firing
        # once per uvicorn worker (--workers 2) at the same instant every
        # day. Folding the check into the INSERT itself makes SQLite's write
        # serialization the actual guard: only one of two simultaneous calls
        # can ever see rowcount=1.
        result = db.execute(
            _sql_text("""
                INSERT INTO mis_report_runs (run_id, user_id, run_type, steps, status, started_at)
                SELECT :run_id, :user_id, :run_type, :steps, 'running', :started_at
                WHERE NOT EXISTS (SELECT 1 FROM mis_report_runs WHERE status = 'running')
            """),
            {
                "run_id": run_id,
                "user_id": user_id,
                "run_type": run_type,
                "steps": ",".join(steps),
                "started_at": datetime.now(timezone.utc),
            },
        )
        db.commit()
        if result.rowcount == 0:
            raise RuntimeError("A reconciliation is already running -- wait for it to finish.")
    finally:
        db.close()
    return run_id


def _child_env(extra: dict | None = None) -> dict:
    """Environment for the subprocess -- inherits the server env (which carries
    MIS_ROOT_DIR and the portal credentials on the host) plus a forced UTF-8
    stdout so captured logs are clean on Windows. `extra` overlays additional
    vars, e.g. MIS_JOB_EXCEPTIONS (the admin-maintained exclusion list, read
    from the DB by _run_background -- see reconcile_orphaned_runs's sibling
    concerns in queries.py)."""
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONUNBUFFERED", "1")
    if extra:
        env.update(extra)
    return env


def _run_subprocess(argv, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    """Run one MIS entry point to completion, capturing combined output.
    Used for quick metadata calls (e.g. --list) where streaming isn't needed."""
    return subprocess.run(
        [sys.executable, *argv],
        cwd=_MIS_DIR,
        env=_child_env(extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT_SECS,
    )


def _run_subprocess_streaming(argv, on_line, run_id=None, timeout=_TIMEOUT_SECS, extra_env=None) -> tuple:
    """Run one MIS entry point, calling on_line(line) as each line of its
    (stdout+stderr, merged) output arrives -- real-time, not buffered until
    exit. Returns (returncode, full_output_text).

    The -u flag is required, not optional: when a child's stdout is a pipe
    (not a terminal), CPython fully block-buffers it by default, so without
    -u every print() sits in the child's internal buffer and only reaches us
    in one burst at exit -- which is exactly what made the live progress bar
    look frozen at "Starting... 0%" for the whole run.

    If run_id is given, the Popen handle is tracked in _procs so cancel_run()
    can terminate it while this loop is blocked reading stdout.

    Timeout and cancellation are enforced from a separate watchdog thread,
    not from inside the `for raw_line in proc.stdout` loop below: that loop
    blocks on the pipe's readline() until either a line arrives or the pipe's
    write end closes (EOF). A grandchild the direct child spawned (Selenium's
    chromedriver.exe, and the chrome.exe tree under it) inherits that same
    write end -- if the direct child dies or hangs while the grandchild is
    still alive, EOF never arrives and the in-loop timeout check is simply
    never reached, because control never returns to the loop body. The
    watchdog kills the whole process tree via a Windows Job Object (see
    above) so every handle on the pipe's write end closes, which is what
    finally unblocks the reader."""
    proc = subprocess.Popen(
        [sys.executable, "-u", *argv],
        cwd=_MIS_DIR,
        env=_child_env(extra_env),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    hJob = _new_job_object()
    _assign_to_job(hJob, proc.pid)
    if run_id:
        _procs[run_id] = proc
        _jobs[run_id] = hJob

    timed_out = [False]
    stop_watchdog = threading.Event()

    def _watchdog():
        deadline = time.time() + timeout
        while not stop_watchdog.is_set():
            if proc.poll() is not None:
                return  # process (or its whole tree) has already exited
            if run_id and (run_id in _cancel_requested or _run_is_cancel_requested_in_db(run_id)):
                _cancel_requested.add(run_id)
                _kill_job(hJob)
                return
            if time.time() >= deadline:
                timed_out[0] = True
                _kill_job(hJob)
                return
            stop_watchdog.wait(1.0)

    watchdog = threading.Thread(target=_watchdog, daemon=True)
    watchdog.start()

    lines: list = []
    try:
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\n")
            lines.append(line)
            on_line(line)
    finally:
        stop_watchdog.set()
        proc.stdout.close()
        if run_id:
            _procs.pop(run_id, None)
            _jobs.pop(run_id, None)
    returncode = proc.wait()
    if timed_out[0]:
        raise TimeoutError(f"{argv[0]} exceeded {timeout}s (process tree killed)")
    return returncode, "\n".join(lines)


def _harvest_reco_files(db, run_id: str, stdout: str) -> dict:
    """Parse the reco stdout for produced workbooks, read their bytes, and store
    them as MisReportFile BLOBs. Returns {kind: row_count} for the summary."""
    summary: dict = {}
    for line in stdout.splitlines():
        m = _LINE_RE.match(line.strip())
        if not m:
            continue
        kind = m.group("kind")
        path = m.group("path").strip().strip('"')
        if kind not in VALID_STEPS or not path.lower().endswith((".xlsx", ".xlsm")):
            continue
        if not os.path.exists(path):
            _log.warning("MIS reco output not found on disk: %s", path)
            continue
        rows_m = _ROWS_RE.search(line)
        if rows_m:
            row_count = int(rows_m.group(1))
        else:
            dict_m = _STATS_DICT_RE.search(line)
            row_count = sum(int(n) for n in _STATS_INT_RE.findall(dict_m.group(0))) if dict_m else None
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as e:
            _log.warning("Could not read MIS output %s: %s", path, e)
            continue
        db.add(MisReportFile(
            run_id=run_id,
            kind=kind,
            filename=os.path.basename(path),
            content=data,
            size_bytes=len(data),
            row_count=row_count,
        ))
        summary[kind] = row_count
    return summary


_LOG_FLUSH_INTERVAL_SECS = 3


def _run_background(run_id: str, scrape: bool, email: bool, steps, headless: bool = True, send: bool = False) -> None:
    db = SessionLocal()
    logs: list = []
    done = 0
    _last_flush = [0.0]

    def _flush_log(force: bool = False) -> None:
        """Periodically persist the log so a killed process still leaves a
        partial, readable log_text instead of NULL for the whole run. Also
        mirrors the in-memory progress (_progress dict) into the DB row --
        the /status route falls back to these columns when its own worker's
        _progress dict is empty because the run's background thread is
        executing on a *different* uvicorn worker (--workers 2)."""
        now = time.monotonic()
        if not force and now - _last_flush[0] < _LOG_FLUSH_INTERVAL_SECS:
            return
        _last_flush[0] = now
        try:
            run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
            if run:
                run.log_text = "\n".join(logs).strip()
                p = _progress.get(run_id)
                if p:
                    run.progress_pct = p.get("pct", 0)
                    run.progress_stage = p.get("stage", "")
                db.commit()
        except Exception:
            db.rollback()

    try:
        # Admin-maintained Job ID exclusion list (see lb_tools/daily_reco/queries.py)
        # -- passed to the subprocess via env var since it's a separate,
        # deliberately isolated process with no DB access of its own.
        job_exceptions = [e.job_id for e in db.query(MisJobException).all()]
        extra_env = {}
        if job_exceptions:
            extra_env["MIS_JOB_EXCEPTIONS"] = ",".join(job_exceptions)

        # Admin-editable To/CC recipients per report kind (see
        # lb_tools/daily_reco/queries.py::recipient_strings_by_kind) -- same
        # env-overlay pattern as MIS_JOB_EXCEPTIONS since the subprocess has
        # no DB access of its own.
        recipients = recipient_strings_by_kind(db)
        if recipients:
            extra_env["MIS_RECIPIENTS_JSON"] = json.dumps(recipients)
        extra_env = extra_env or None

        reco_steps = steps or VALID_STEPS
        total = len(reco_steps)
        if email or send:
            total += len(reco_steps)  # one extra tick per report's email

        scrape_task_count = 0
        if scrape:
            # Discover today's scrape-only task count up front so the scrape
            # phase gets real (not guessed) progress ticks too.
            cp = _run_subprocess(["run_scraper.py", "--scrape-only", "--list"])
            scrape_task_count = len([l for l in (cp.stdout or "").splitlines() if l.strip()]) or 1
            total += scrape_task_count

        _set_progress(run_id, "Starting...", 0, total)

        # 1. Optional: scrape fresh reports first (headless Chrome) --------
        #    --scrape-only skips the Excel/VBA reconciliation tasks; the
        #    pure-Python reco below does that work instead.
        if scrape:
            argv = ["run_scraper.py", "--scrape-only"]
            if headless:
                argv.append("--headless")
            logs.append("$ python " + " ".join(argv))

            def _on_scrape_line(line):
                nonlocal done
                logs.append(line)
                m = _SCRAPE_TASK_RE.search(line)
                if m:
                    done += 1
                    task_name = m.group(1)
                    stage = _SCRAPE_STAGE_LABELS.get(task_name, f"Running: {task_name}")
                    _set_progress(run_id, stage, done, total)
                _flush_log()

            rc, _out = _run_subprocess_streaming(argv, _on_scrape_line, run_id=run_id)
            if rc != 0:
                if run_id in _cancel_requested:
                    raise _RunCancelled("Cancelled by user during scrape.")
                raise RuntimeError(f"run_scraper.py exited {rc}")

        # 2. Pure-Python reconciliation (always) --------------------------
        argv = ["run_reco_python.py"]
        if send:
            argv.append("--send")         # actually send, overrides --no-email
        elif not email:
            argv.append("--no-email")     # skip Outlook drafts by default
        if steps:
            argv += ["--steps", ",".join(steps)]
        logs.append("$ python " + " ".join(argv))

        reco_output: list = []

        def _on_reco_line(line):
            nonlocal done
            logs.append(line)
            reco_output.append(line)
            stripped = line.strip()
            m = _LINE_RE.match(stripped)
            if m and m.group("kind") in VALID_STEPS:
                done += 1
                _set_progress(run_id, _STAGE_LABELS.get(m.group("kind"), "Reconciling..."), done, total)
            else:
                em = _EMAIL_LINE_RE.match(stripped)
                if em:
                    done += 1
                    result = em.group("result")
                    stage = _EMAIL_STAGE_LABELS.get(result, "Processing email")
                    _set_progress(run_id, f"{stage}: {em.group('kind')}", done, total)
            _flush_log()

        rc, _out = _run_subprocess_streaming(argv, _on_reco_line, run_id=run_id, extra_env=extra_env)
        if rc != 0:
            if run_id in _cancel_requested:
                raise _RunCancelled("Cancelled by user during reconciliation.")
            raise RuntimeError(f"run_reco_python.py exited {rc}")
        summary = _harvest_reco_files(db, run_id, "\n".join(reco_output))

        # 3. Mark success -------------------------------------------------
        run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
        if run:
            run.status = "success"
            run.finished_at = datetime.now(timezone.utc)
            run.log_text = "\n".join(logs).strip()
            run.summary_json = json.dumps(summary)
        db.commit()
        _finish_progress(run_id)

    except _RunCancelled as e:
        _log.info("MIS report run %s cancelled by user", run_id)
        db.rollback()
        try:
            run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
            if run:
                run.status = "cancelled"
                run.finished_at = datetime.now(timezone.utc)
                run.log_text = "\n".join(logs).strip()
                run.error = str(e)
            db.commit()
        except Exception:
            db.rollback()
        _fail_progress(run_id)
    except Exception as e:
        _log.error("MIS report run %s failed: %s", run_id, e, exc_info=True)
        db.rollback()
        try:
            run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
            if run:
                run.status = "error"
                run.finished_at = datetime.now(timezone.utc)
                run.log_text = "\n".join(logs).strip()
                run.error = str(e)
            db.commit()
        except Exception:
            db.rollback()
        _fail_progress(run_id)
    finally:
        _cancel_requested.discard(run_id)
        db.close()


# -- "Send emails only" ------------------------------------------------------
# Resends today's report emails from the workbooks an earlier run already
# stored, without scraping or regenerating anything. For the case where the
# run itself succeeded but its emails failed (e.g. an expired SMTP password).
# Recorded as its own MisReportRun (run_type=EMAIL_ONLY_RUN_TYPE) so it gets
# the same progress bar, live log, cancel button and single-run guard as a
# normal run; queries.get_latest_successful_run_today ignores that run_type,
# so a resend never counts as "today's reconciliation".

def todays_email_status(db) -> dict:
    """Which of today's stored reports could be emailed, and which of those
    already went out. `kinds` = report kinds with a stored workbook today (in
    pipeline order); `sent` = kinds whose email a log line shows as sent by
    the run that produced that workbook or any run after it; `pending` = the
    rest. Logs are the only record of email outcomes, and both workers can
    read them from the DB, so this is safe under --workers 2."""
    from lb_tools.daily_reco.excel_view import todays_files

    files = {k: f for k, f in todays_files(db).items() if f is not None}
    kinds = [k for k in VALID_STEPS if k in files]
    if not kinds:
        return {"kinds": [], "pending": [], "sent": []}

    today_start, tomorrow_start, _ = _day_bounds(datetime.now(timezone.utc))
    runs = (
        db.query(MisReportRun.run_id, MisReportRun.started_at, MisReportRun.log_text)
        .filter(MisReportRun.started_at >= today_start, MisReportRun.started_at < tomorrow_start)
        .all()
    )
    started = {r.run_id: r.started_at for r in runs}
    sent = []
    for kind in kinds:
        source_start = started.get(files[kind].run_id)
        pattern = re.compile(rf"^\[email\]\s+{kind}\s*->\s*sent\b", re.MULTILINE)
        for r in runs:
            if source_start is not None and r.started_at < source_start:
                continue  # an email sent before this workbook existed was for an older one
            if r.log_text and pattern.search(r.log_text):
                sent.append(kind)
                break
    return {"kinds": kinds, "pending": [k for k in kinds if k not in sent], "sent": sent}


def start_email_run(kinds, user_id: int) -> str:
    """Create an email-only run record and send the given report kinds'
    emails in a background thread. Returns run_id. Raises RuntimeError if a
    run is already in progress (shared guard with start_run)."""
    kinds = [k for k in VALID_STEPS if k in (kinds or [])]
    run_id = _insert_running_run(user_id, EMAIL_ONLY_RUN_TYPE, kinds)
    threading.Thread(target=_email_background, args=(run_id, kinds), daemon=True).start()
    return run_id


def _email_background(run_id: str, kinds) -> None:
    from lb_tools.daily_reco.excel_view import todays_files

    db = SessionLocal()
    logs: list = []
    workdir = None
    _last_flush = [0.0]

    def _flush_log(force: bool = False) -> None:
        # Same cross-worker progress mirror as _run_background's _flush_log.
        now = time.monotonic()
        if not force and now - _last_flush[0] < _LOG_FLUSH_INTERVAL_SECS:
            return
        _last_flush[0] = now
        try:
            run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
            if run:
                run.log_text = "\n".join(logs).strip()
                p = _progress.get(run_id)
                if p:
                    run.progress_pct = p.get("pct", 0)
                    run.progress_stage = p.get("stage", "")
                db.commit()
        except Exception:
            db.rollback()

    def _finish(status: str, error: str | None = None) -> None:
        run = db.query(MisReportRun).filter(MisReportRun.run_id == run_id).first()
        if run:
            run.status = status
            run.finished_at = datetime.now(timezone.utc)
            run.log_text = "\n".join(logs).strip()
            run.error = error
        db.commit()

    try:
        total = len(kinds) or 1
        _set_progress(run_id, "Preparing emails...", 0, total)

        # Write the stored workbooks out for the subprocess (it has no DB
        # access by design), one folder per kind so the attachment keeps its
        # original file name.
        workdir = tempfile.mkdtemp(prefix="mis_emails_")
        files = todays_files(db)
        for kind in kinds:
            f = files.get(kind)
            if f is None:
                logs.append(f"[skip] {kind}: no stored workbook today.")
                continue
            kind_dir = os.path.join(workdir, kind)
            os.makedirs(kind_dir, exist_ok=True)
            with open(os.path.join(kind_dir, os.path.basename(f.filename)), "wb") as fh:
                fh.write(f.content)

        extra_env = {}
        recipients = recipient_strings_by_kind(db)
        if recipients:
            extra_env["MIS_RECIPIENTS_JSON"] = json.dumps(recipients)

        argv = ["run_reco_python.py", "--emails-only", workdir, "--steps", ",".join(kinds)]
        logs.append("$ python " + " ".join(argv))
        done = 0
        failed: list = []

        def _on_line(line):
            nonlocal done
            logs.append(line)
            em = _EMAIL_LINE_RE.match(line.strip())
            if em:
                done += 1
                if em.group("result") != "sent":
                    failed.append(em.group("kind"))
                stage = _EMAIL_STAGE_LABELS.get(em.group("result"), "Processing email")
                _set_progress(run_id, f"{stage}: {em.group('kind')}", done, total)
            _flush_log()

        rc, _out = _run_subprocess_streaming(argv, _on_line, run_id=run_id, extra_env=extra_env or None)
        if rc != 0 and run_id in _cancel_requested:
            raise _RunCancelled("Cancelled by user while sending emails.")
        if rc != 0 or failed:
            raise RuntimeError(
                f"Email failed for: {', '.join(failed)}." if failed
                else f"run_reco_python.py --emails-only exited {rc}"
            )

        _finish("success")
        _finish_progress(run_id)

    except _RunCancelled as e:
        db.rollback()
        try:
            _finish("cancelled", str(e))
        except Exception:
            db.rollback()
        _fail_progress(run_id)
    except Exception as e:
        _log.error("MIS email-only run %s failed: %s", run_id, e, exc_info=True)
        db.rollback()
        try:
            _finish("error", str(e))
        except Exception:
            db.rollback()
        _fail_progress(run_id)
    finally:
        _cancel_requested.discard(run_id)
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        db.close()
