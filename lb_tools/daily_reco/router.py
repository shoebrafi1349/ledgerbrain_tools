"""
lb_tools/daily_reco/router.py

Composition module -- assembles the Daily Reco (MIS Automation) router from
sub-modules. Registered in lb_tools/main.py.

Routes registered (all under the app root path, e.g. /tools):
  GET  /daily-reco
  GET  /daily-reco/runs
  GET  /daily-reco/runs/{run_id}
  GET  /daily-reco/files/{file_id}/download
  GET  /daily-reco/export-range
  POST /daily-reco/run
  GET  /daily-reco/runs/{run_id}/status
  ... (see router_pages.py and router_run.py)

The Payroll to Excel converter stays in LedgerBrain and is not part of this app.
"""
from fastapi import APIRouter

from lb_tools.daily_reco.router_pages import router as _pages_router
from lb_tools.daily_reco.router_run import router as _run_router

router = APIRouter()
router.include_router(_pages_router)
router.include_router(_run_router)
