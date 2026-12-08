"""
lb_tools/main.py

LedgerBrain Tools -- one FastAPI app holding the tools extracted from
LedgerBrain: Daily Reco (the Reports / MIS Automation module) and the admin dev
tools (SQL panel, Code Base, Dev status, Meeting slides), plus the KPI tool
(lb_tools/kpi/, /tools/kpi; its source of truth is the separate KPI repo).

Served behind nginx under a path prefix (env LB_TOOLS_ROOT_PATH, default
/tools). nginx STRIPS the prefix (proxy_pass has a trailing slash) so the
routes here are /daily-reco/... and /admin/...; templates get the prefix as `base`, Python
redirects prepend ROOT_PATH, and a small ASGI wrapper also accepts
requests that still carry the prefix. See README.md for the nginx block.

Run with ONE worker only: the Daily Reco scheduler (_daily_mis_reco_loop) lives
in this process's lifespan and must fire exactly once a day.
"""
import asyncio as _asyncio
import logging
import mimetypes
import os
import traceback
import uuid
from contextlib import asynccontextmanager as _asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from lb_tools import config
from lb_tools.auth import ELEVATED_ROLES, User, get_current_user
from lb_tools.config import LOGIN_PATH, ROOT_PATH
from lb_tools.dates import fmt_date
from lb_tools.db import init_db

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_log = logging.getLogger("lb_tools")


# -- Background loops (moved from LedgerBrain's app/main.py) ---------------------

async def _reports_staleness_sweep_loop():
    """Periodic background task: reconcile MisReportRun rows stuck at
    status='running' for longer than is plausible for a real run.

    reconcile_orphaned_runs() (called once at startup) only catches a run
    orphaned by the *process* restarting -- it cannot catch a run that hangs
    while the hosting process stays up (e.g. the pipe-EOF hang worked around
    in lb_tools/daily_reco/runner.py, or any other silent hang), since nothing
    else ever re-checks it. sweep_stale_running_runs() is idempotent."""
    from lb_tools.daily_reco.runner import sweep_stale_running_runs
    _interval = 1800  # every 30 min
    await _asyncio.sleep(_interval)
    while True:
        try:
            sweep_stale_running_runs()
        except Exception as exc:
            logging.getLogger("lb_tools.reports").warning(
                "Reports staleness sweep error: %s", exc
            )
        await _asyncio.sleep(_interval)


async def _daily_mis_reco_loop():
    """Fires the Daily Reco pipeline automatically at 13:40 Asia/Kolkata every
    day -- scrape fresh reports, run the pure-Python reconciliation, generate
    the draft emails, and send them, i.e. the same as ticking every box on the
    manual trigger in router_run.py::trigger_run (scrape=True, email=True,
    send=True, headless=True). Skips a fire if a run is already in progress or
    one has already succeeded today, matching the once-a-day lock the manual
    trigger enforces -- the pipeline uses a single shared Chrome/Excel session
    on the host, so it must never overlap itself.

    A dead-man's-switch follow-up runs ~1 hour later (by 2:40pm): if today
    still has no successful run by then (the fire itself errored, got skipped
    for a bad reason, or the run it started failed/hung), it emails an alert
    via SMTP (lb_tools/mailer.py) -- deliberately not via the Outlook COM
    automation this pipeline otherwise uses, since a COM/Session-0 failure is
    one of the things this alert needs to survive in order to report on.
    """
    from zoneinfo import ZoneInfo as _ZI
    from datetime import datetime as _dt, timedelta as _td
    from lb_tools.auth import first_active_admin_id
    from lb_tools.db import SessionLocal as _SL
    from lb_tools.models import MisReportRun as _MRR
    from lb_tools.daily_reco.queries import get_running_run as _grr, has_successful_run_today as _hsr
    from lb_tools.daily_reco.runner import start_run as _start_run
    from lb_tools.mailer import send_plain_email as _send_alert

    _logger = logging.getLogger("lb_tools.reports")
    _tz = _ZI("Asia/Kolkata")
    _HOUR, _MINUTE = 13, 40
    _ALERT_DELAY_SECS = 3600  # check ~1 hour after firing (i.e. by 2:40pm)
    _ALERT_TO = config.ALERT_TO   # env LB_TOOLS_ALERT_TO; empty = no alert mail
    _BASE_URL = config.PUBLIC_BASE_URL

    while True:
        now = _dt.now(_tz)
        target = now.replace(hour=_HOUR, minute=_MINUTE, second=0, microsecond=0)
        if target <= now:
            target += _td(days=1)
        await _asyncio.sleep((target - now).total_seconds())

        try:
            with _SL() as db:
                if _grr(db) is not None:
                    _logger.warning(
                        "Scheduled 1:40pm Daily Reco skipped: a run is already in progress."
                    )
                elif _hsr(db):
                    _logger.info(
                        "Scheduled 1:40pm Daily Reco skipped: today's run already succeeded."
                    )
                else:
                    # Users live in LedgerBrain's DB: read-only lookup.
                    admin_id = first_active_admin_id()
                    if admin_id is None:
                        _logger.error(
                            "Scheduled 1:40pm Daily Reco skipped: no active admin user "
                            "found to attribute the run to."
                        )
                    else:
                        run_id = _start_run(True, True, [], admin_id, headless=True, send=True)
                        _logger.info(
                            "Scheduled 1:40pm Daily Reco started run_id=%s (attributed to admin user_id=%s).",
                            run_id, admin_id,
                        )
        except Exception as exc:
            _logger.warning("Scheduled Daily Reco loop error: %s", exc)

        # -- Dead-man's-switch: confirm today's run actually succeeded ------
        await _asyncio.sleep(_ALERT_DELAY_SECS)
        try:
            with _SL() as db:
                if _hsr(db):
                    continue

                latest = db.query(_MRR).order_by(_MRR.started_at.desc()).first()
                status = latest.status if latest else "never started"
                error = (latest.error if latest else "") or "(none captured)"
                log_tail = "\n".join((latest.log_text or "").splitlines()[-30:]) if latest else "(no log captured)"
                run_link = (f"{_BASE_URL}{ROOT_PATH}/daily-reco/runs/{latest.run_id}"
                            if latest else f"{_BASE_URL}{ROOT_PATH}/daily-reco")

                body = (
                    "The scheduled 1:40pm Daily Reco run did not succeed today.\n\n"
                    f"Status: {status}\n"
                    f"Error: {error}\n\n"
                    f"View the run: {run_link}\n\n"
                    "Last log lines:\n"
                    f"{log_tail}"
                )
                if not _ALERT_TO:
                    _logger.warning("Daily Reco did not succeed today; LB_TOOLS_ALERT_TO is unset so no alert was emailed.")
                    continue
                try:
                    _send_alert(_ALERT_TO, "LedgerBrain Tools: Daily Reco did not complete today", body)
                    _logger.info("Sent Daily Reco failure alert to %s", _ALERT_TO)
                except Exception as mail_exc:
                    _logger.warning("Failed to send Daily Reco failure alert: %s", mail_exc)
        except Exception as exc:
            _logger.warning("Daily Reco failure-check error: %s", exc)


@_asynccontextmanager
async def _lifespan(app):
    init_db()   # create_all + append-only triggers + one-time recipients seed

    from lb_tools.daily_reco.runner import reconcile_orphaned_runs
    n_orphaned = reconcile_orphaned_runs()
    if n_orphaned:
        logging.getLogger("lb_tools.reports").warning(
            "Reconciled %d orphaned MIS report run(s) stuck at status='running' "
            "from a previous process.", n_orphaned,
        )

    _stale_task = _asyncio.create_task(_reports_staleness_sweep_loop())
    _mis_task = None
    if config.DISABLE_SCHEDULED_REPORTS:
        logging.getLogger("lb_tools.reports").info(
            "Scheduled Daily Reco loop disabled (DISABLE_SCHEDULED_REPORTS=1) -- "
            "this instance will not fire the 1:40pm auto-run or its emails."
        )
    else:
        _mis_task = _asyncio.create_task(_daily_mis_reco_loop())
    yield
    _stale_task.cancel()
    if _mis_task:
        _mis_task.cancel()
    for _t in (_stale_task, _mis_task):
        if _t is None:
            continue
        try:
            await _t
        except _asyncio.CancelledError:
            pass


# Interactive docs/openapi are off: they would list every route to anyone.
class _StripPrefix:
    """Tolerate being reached WITH the URL prefix (a direct hit that bypassed
    nginx, or an nginx block without the trailing-slash strip): drop ROOT_PATH
    from the request path so the same routes match either way.

    FastAPI's own root_path is deliberately NOT used: with a stripped path and
    root_path set, Starlette's Mount (the /static files) fails to match. All
    URL generation is explicit instead (the `base` template variable and
    ROOT_PATH in Python redirects), so nothing needs root_path."""

    def __init__(self, asgi_app, prefix: str):
        self.app = asgi_app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if self.prefix and scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == self.prefix or path.startswith(self.prefix + "/"):
                scope = dict(scope)
                scope["path"] = path[len(self.prefix):] or "/"
                raw = scope.get("raw_path")
                if raw and raw.startswith(self.prefix.encode()):
                    scope["raw_path"] = raw[len(self.prefix):] or b"/"
        await self.app(scope, receive, send)


# Interactive docs/openapi are off: they would list every route to anyone.
app = FastAPI(
    title="LedgerBrain Tools", lifespan=_lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)

# Windows has no registry entry for .woff2, so StaticFiles would serve the
# bundled fonts (static/vendor/fonts) as text/plain.
mimetypes.add_type("font/woff2", ".woff2")
app.mount("/static", StaticFiles(directory=str(_PROJECT_ROOT / "static")), name="static")

templates = Jinja2Templates(directory=str(_PROJECT_ROOT / "templates"))
templates.env.filters["fmt_date"] = fmt_date
templates.env.globals["base"] = ROOT_PATH   # URL prefix for every link/fetch in templates
app.state.templates = templates

from lb_tools.kpi.router import register_templates as _register_kpi_templates  # noqa: E402
_register_kpi_templates(templates)   # KPI helpers, {{ kpi }} prefix and kpi_nav_visible() for the nav


# -- Error handling ------------------------------------------------------------

def _wants_html(request: Request) -> bool:
    """A browser page navigation: GET that accepts text/html. Everything else
    (fetch() polling, POSTs, curl) gets JSON status codes instead of redirects,
    so a script never silently follows a redirect to the login page."""
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


def _error_id() -> str:
    return uuid.uuid4().hex[:10].upper()


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    eid = _error_id()
    logging.error("ERR-%s  %s %s\n%s", eid, request.method, request.url, traceback.format_exc())
    if not _wants_html(request):
        return JSONResponse({"detail": "Internal server error", "error_id": eid}, status_code=500)
    return templates.TemplateResponse(
        request, "error.html",
        {"message": "Internal server error", "error_id": eid, "status_code": 500, "active_page": ""},
        status_code=500,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 401 and _wants_html(request):
        # No (or invalid) LedgerBrain login: send the browser to LedgerBrain's
        # login page on the same domain (not under the /tools prefix).
        return RedirectResponse(LOGIN_PATH, status_code=302)
    if not _wants_html(request):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))
    eid = _error_id()
    logging.log(logging.ERROR if exc.status_code >= 500 else logging.INFO,
                "ERR-%s  HTTP %s  %s %s", eid, exc.status_code, request.method, request.url)
    return templates.TemplateResponse(
        request, "error.html",
        {"message": exc.detail, "error_id": eid, "status_code": exc.status_code, "active_page": ""},
        status_code=exc.status_code,
    )


# -- Routes --------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def index(user: User = Depends(get_current_user)):
    """Send each user to the tool they can use."""
    if user.role == "admin" or user.role in ELEVATED_ROLES:
        return RedirectResponse(f"{ROOT_PATH}/daily-reco", status_code=302)
    from lb_tools.kpi.access import nav_visible as _kpi_ok
    if _kpi_ok(user):   # a KPI holder with no other tool
        return RedirectResponse(f"{ROOT_PATH}/kpi", status_code=302)
    raise HTTPException(status_code=403, detail="Access restricted")


@app.get("/healthz", include_in_schema=False)
async def healthz():
    """Unauthenticated liveness probe for nginx / the service wrapper."""
    return {"ok": True}


from lb_tools.daily_reco.router import router as daily_reco_router  # noqa: E402
from lb_tools.admin.router import router as admin_router            # noqa: E402

app.include_router(daily_reco_router)
app.include_router(admin_router)

from lb_tools.kpi.router import router as kpi_router                # noqa: E402
app.include_router(kpi_router)

# Outermost wrapper so lb_tools.main:app (what uvicorn imports) strips the prefix
# first. The FastAPI instance stays reachable as app.app for tests/tools.
_fastapi_app = app
app = _StripPrefix(_fastapi_app, ROOT_PATH)
app.state = _fastapi_app.state
app.routes = _fastapi_app.routes
