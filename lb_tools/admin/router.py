"""
lb_tools/admin/router.py

Admin dev tools, moved out of LedgerBrain's app/admin.py. Every route is
admin-only (require_admin).

Routes (under the app root path, e.g. /tools):
  GET  /admin                     -- index of the tools below
  GET  /admin/sql                 -- SQL Panel page
  POST /admin/sql/execute         -- run a SELECT against LedgerBrain's DB (logged, masked)
  GET  /admin/sql/history         -- last 100 logged statements (JSON)
  POST /admin/sql/wal-checkpoint  -- PRAGMA wal_checkpoint(TRUNCATE) on LedgerBrain's DB
  POST /admin/sql/vacuum          -- VACUUM LedgerBrain's DB
  GET  /admin/codebase            -- Code Base page
  GET  /admin/codebase/data       -- Code Base JSON
  GET  /admin/dev-status          -- Dev status page (Git, GitNexus, latest code review)
  GET  /admin/dev-status/data     -- Dev status JSON
  GET  /admin/presentations       -- Meeting slides listing
"""
import json as _json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse

from lb_tools.admin import sql_panel
from lb_tools.auth import User, require_admin, ro_connect
from lb_tools.config import LEDGERBRAIN_REPO, ROOT_PATH

router = APIRouter(prefix="/admin", tags=["admin"])


def _page(request: Request, template: str, admin: User, active: str = "admin", **ctx):
    tmpl = request.app.state.templates
    return tmpl.TemplateResponse(
        request, template,
        {"user": admin, "current_user": admin, "active_page": active, **ctx},
    )


@router.get("", response_class=HTMLResponse)
async def admin_home(request: Request, admin: User = Depends(require_admin)):
    return _page(request, "admin/index.html", admin)


# -- SQL Panel ---------------------------------------------------------------

@router.get("/sql", response_class=HTMLResponse)
async def sql_panel_page(request: Request, admin: User = Depends(require_admin)):
    """Admin SQL query interface -- read-only SELECT queries only."""
    return _page(request, "admin/sql.html", admin)


@router.post("/sql/execute")
async def execute_sql(request: Request, admin: User = Depends(require_admin)):
    """Execute a read-only SELECT query against LedgerBrain's DB. Every
    statement (including rejected ones) is logged to sql_audit_log."""
    form = await request.form()
    query = (form.get("query") or "").strip()

    if not query:
        return JSONResponse({"success": False, "error": "No query provided."})

    blocked = sql_panel.validate_select(query)
    if blocked:
        sql_panel.log_statement(admin.id, admin.username, "select", query, None, f"blocked: {blocked}")
        return JSONResponse({"success": False, "error": blocked})

    try:
        result = sql_panel.run_select(query)
    except Exception as exc:
        sql_panel.log_statement(admin.id, admin.username, "select", query, None, str(exc))
        return JSONResponse({"success": False, "error": str(exc)})

    sql_panel.log_statement(admin.id, admin.username, "select", query, result["row_count"], None)
    return JSONResponse(result)


@router.get("/sql/history")
async def sql_history(admin: User = Depends(require_admin)):
    return JSONResponse({"rows": sql_panel.recent_statements()})


@router.post("/sql/wal-checkpoint")
async def wal_checkpoint(admin: User = Depends(require_admin)):
    """Truncate the SQLite WAL file of LedgerBrain's DB, recovering disk space."""
    stmt = "PRAGMA wal_checkpoint(TRUNCATE)"
    try:
        result = sql_panel.wal_checkpoint()
        sql_panel.log_statement(admin.id, admin.username, "wal_checkpoint", stmt, None, None)
        return JSONResponse(result)
    except Exception as exc:
        sql_panel.log_statement(admin.id, admin.username, "wal_checkpoint", stmt, None, str(exc))
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)


@router.post("/sql/vacuum")
async def vacuum_db(admin: User = Depends(require_admin)):
    """VACUUM LedgerBrain's DB to compact the file."""
    try:
        result = sql_panel.vacuum()
        sql_panel.log_statement(admin.id, admin.username, "vacuum", "VACUUM", None, None)
        return JSONResponse(result)
    except Exception as exc:
        sql_panel.log_statement(admin.id, admin.username, "vacuum", "VACUUM", None, str(exc))
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)


# -- Code Base ---------------------------------------------------------------

def _repo() -> Path:
    """LedgerBrain checkout (env LEDGERBRAIN_REPO). Empty path -> a Path that
    does not exist, so every probe below degrades to zero/empty."""
    return Path(LEDGERBRAIN_REPO) if LEDGERBRAIN_REPO else Path("")


def _count_py(d: Path) -> int:
    try:
        return sum(
            1 for p in d.rglob("*.py")
            if "venv" not in p.parts and "__pycache__" not in p.parts
        )
    except Exception:
        return 0


@router.get("/codebase", response_class=HTMLResponse)
async def codebase_page(request: Request, admin: User = Depends(require_admin)):
    return _page(request, "admin/codebase.html", admin, active="admin")


@router.get("/codebase/data")
async def codebase_data(request: Request, admin: User = Depends(require_admin)):
    base = _repo()
    now = datetime.now(timezone.utc)

    # 1. Codebase structure (counts files in the LedgerBrain checkout)
    app_dir = base / "app"
    structure = {
        "app_total":          _count_py(app_dir),
        "rules":              (sum(1 for _ in (app_dir / "rules").glob("rule_*.py"))
                               if (app_dir / "rules").is_dir() else 0),
        "bookkeeping_review": _count_py(app_dir / "bookkeeping_review"),
        "estimator":          _count_py(app_dir / "estimator"),
        "services":           _count_py(app_dir / "services"),
        "utils":              _count_py(app_dir / "utils"),
        "templates":          (sum(1 for _ in (base / "templates").glob("*.html"))
                               if (base / "templates").is_dir() else 0),
        "css_files":          (sum(1 for _ in (base / "static").glob("*.css"))
                               if (base / "static").is_dir() else 0),
    }

    # 2. Route health -- of THIS app (LedgerBrain's routes are not importable here)
    route_paths = [r for r in request.app.routes if hasattr(r, "path") and hasattr(r, "methods")]
    routes_info = {"total": len(route_paths)}

    # 3-5. LedgerBrain DB stats + review activity + active users (read-only)
    def _bytes(p: Path) -> int:
        try:
            return p.stat().st_size
        except Exception:
            return 0

    from lb_tools.config import LEDGERBRAIN_DB
    db_file = Path(LEDGERBRAIN_DB) if LEDGERBRAIN_DB else Path("")
    wal_file = Path(str(db_file) + "-wal")

    db_stats = {
        "db_size_bytes": _bytes(db_file), "wal_size_bytes": _bytes(wal_file),
        "review_sessions": -1, "review_exceptions": -1, "users": -1,
        "estimator_sessions": -1, "audit_log": -1, "bk_review_sessions": -1,
    }
    activity = {"total": 0, "last_7d": 0, "last_30d": 0, "last_review": None}
    active_users_info = {"count": 0, "names": []}

    try:
        conn = ro_connect()
    except Exception:
        conn = None
    if conn is not None:
        try:
            def _cnt(table: str) -> int:
                try:
                    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] or 0
                except Exception:
                    return -1

            db_stats.update({
                "review_sessions":    _cnt("review_sessions"),
                "review_exceptions":  _cnt("review_exceptions"),
                "users":              _cnt("users"),
                "estimator_sessions": _cnt("estimator_sessions"),
                "audit_log":          _cnt("audit_log"),
                "bk_review_sessions": _cnt("bookkeeping_review_sessions"),
            })
            try:
                d7 = (now - timedelta(days=7)).isoformat()
                d30 = (now - timedelta(days=30)).isoformat()
                last_row = conn.execute(
                    "SELECT client_name, completed_at FROM review_sessions "
                    "ORDER BY completed_at DESC LIMIT 1").fetchone()
                from lb_tools.dates import fmt_date
                activity = {
                    "total": db_stats["review_sessions"] if db_stats["review_sessions"] >= 0 else 0,
                    "last_7d": conn.execute(
                        "SELECT COUNT(*) FROM review_sessions WHERE completed_at >= ?", (d7,)).fetchone()[0] or 0,
                    "last_30d": conn.execute(
                        "SELECT COUNT(*) FROM review_sessions WHERE completed_at >= ?", (d30,)).fetchone()[0] or 0,
                    "last_review": ({"company": last_row[0], "date": fmt_date(last_row[1])}
                                    if last_row else None),
                }
            except Exception:
                pass
            try:
                # user_sessions.last_activity (LedgerBrain's column name)
                cutoff15 = (now - timedelta(minutes=15)).isoformat()
                rows = conn.execute(
                    "SELECT DISTINCT u.username FROM user_sessions s "
                    "JOIN users u ON u.id = s.user_id WHERE s.last_activity >= ?",
                    (cutoff15,)).fetchall()
                active_users_info = {"count": len(rows), "names": [r[0] for r in rows]}
            except Exception:
                pass
        finally:
            conn.close()

    return JSONResponse({
        "structure": structure, "routes": routes_info, "db": db_stats,
        "activity": activity, "active_users": active_users_info,
        "generated_at": now.isoformat(),
    })


# -- Dev status (Git, GitNexus index, latest code review) ----------------------

@router.get("/dev-status", response_class=HTMLResponse)
async def dev_status_page(request: Request, admin: User = Depends(require_admin)):
    return _page(request, "admin/dev_status.html", admin, active="admin")


@router.get("/dev-status/data")
async def dev_status_data(admin: User = Depends(require_admin)):
    base = _repo()
    now = datetime.now(timezone.utc)

    # Git status of the LedgerBrain checkout. safe.directory lets the service
    # account read a checkout owned by another Windows user.
    def _git(*args) -> str:
        try:
            res = subprocess.run(
                ["git", "-c", f"safe.directory={base.as_posix()}"] + list(args),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                cwd=str(base), timeout=5,
            )
            return res.stdout.strip()
        except Exception:
            return ""

    git_info = {}
    if LEDGERBRAIN_REPO and base.is_dir():
        lp = _git("log", "-1", "--format=%H|%s|%an|%as").split("|", 3)
        raw_date = lp[3] if len(lp) > 3 else ""
        try:
            nice_date = datetime.strptime(raw_date, "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            nice_date = raw_date
        git_info = {
            "hash":        lp[0][:8] if lp and lp[0] else "",
            "message":     lp[1] if len(lp) > 1 else "",
            "author":      lp[2] if len(lp) > 2 else "",
            "date":        nice_date,
            "branch":      _git("rev-parse", "--abbrev-ref", "HEAD"),
            "uncommitted": len([ln for ln in _git("status", "--short").splitlines() if ln.strip()]),
        }

    # GitNexus index
    gn_path = base / ".gitnexus" / "meta.json"
    gitnexus: dict = {}
    if LEDGERBRAIN_REPO and gn_path.exists():
        try:
            meta = _json.loads(gn_path.read_text(encoding="utf-8"))
            stats = meta.get("stats", {})
            ana = meta.get("analyzedAt") or meta.get("lastAnalyzed") or meta.get("indexedAt") or ""
            gitnexus = {
                "analyzed_at":   ana,
                "symbols":       stats.get("symbols", stats.get("nodes", 0)),
                "relationships": stats.get("relationships", stats.get("edges", 0)),
                "embeddings":    stats.get("embeddings", 0),
            }
            if ana:
                try:
                    dt = datetime.fromisoformat(ana.replace("Z", "+00:00"))
                    age_h = (now - dt.astimezone(timezone.utc)).total_seconds() / 3600
                    gitnexus["stale"] = age_h > 24
                    gitnexus["age_h"] = round(age_h, 1)
                    gitnexus["analyzed_at"] = dt.strftime("%d/%m/%Y")
                except Exception:
                    gitnexus["stale"] = False
        except Exception:
            pass

    # Latest code review report
    reviews_dir = base / "docs" / "reviews"
    latest_review_info: dict = {}
    if LEDGERBRAIN_REPO and reviews_dir.exists():
        candidates = sorted(reviews_dir.glob("*comprehensive*.md"), reverse=True)
        if not candidates:
            candidates = sorted(reviews_dir.glob("*.md"), reverse=True)
        if candidates:
            f = candidates[0]
            latest_review_info["filename"] = f.name
            raw = f.name[:10] if len(f.name) >= 10 else ""
            try:
                latest_review_info["date"] = datetime.strptime(raw, "%Y-%m-%d").strftime("%d/%m/%Y")
            except ValueError:
                latest_review_info["date"] = raw
            try:
                bullets: list = []
                for line in f.read_text(encoding="utf-8").splitlines():
                    if line.startswith("### C") or line.startswith("### B"):
                        bullets.append(line.lstrip("#").strip())
                    if len(bullets) >= 3:
                        break
                latest_review_info["bullets"] = bullets
            except Exception:
                latest_review_info["bullets"] = []

    return JSONResponse({
        "git": git_info, "gitnexus": gitnexus, "latest_review": latest_review_info,
        "generated_at": now.isoformat(),
    })


# -- Meeting slides / presentations ------------------------------------------

# Decks live in static/presentations/. URLs include the root path so they work
# behind the nginx /tools prefix.
_PRESENTATIONS = [
    {
        "title": "Development Progress -- 27 Apr to 1 Jun 2026",
        "date": "1 June 2026",
        "description": "18 releases (v1.1.31-v1.1.49+): Full VAT Reconciliation module (HMRC upload, GL vs filed returns, turnover bridge, VAT T-account verified against reference workbook); BK Estimator materiality + P&L/BS upload + 48-account AA mapping; 2 new rules; Excel crash fix; XSS patch; accounting accuracy pass (GL sign convention, period filter, cache hash). Codebase: 82,893 lines (+71% in 5 weeks).",
        "file": "ledgerbrain_dev_progress.html",
    },
    {
        "title": "Development Progress -- 11 May 2026 (archived)",
        "date": "11 May 2026",
        "description": "Archived deck covering 13 Apr - 11 May 2026: Account Analysis, 4 new rules, 88% false positive reduction, BK Review Suite launch, My Team dashboard.",
        "file": "ledgerbrain_11may2026.html",
    },
]


@router.get("/presentations", response_class=HTMLResponse)
async def presentations_page(request: Request, admin: User = Depends(require_admin)):
    decks = [
        {**p, "url": f"{ROOT_PATH}/static/presentations/{p['file']}"}
        for p in _PRESENTATIONS
    ]
    return _page(request, "admin/presentations.html", admin, presentations=decks)
