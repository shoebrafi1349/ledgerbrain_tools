"""
tests/verify_app.py -- end-to-end checks with FastAPI's TestClient.

    python tests/verify_app.py

Builds a throw-away SQLite DB that mimics LedgerBrain's users table, mints
JWTs the same way LedgerBrain's app/auth.py create_access_token does, and
checks the role matrix on every page, the SQL panel (logging + masking), static
files behind the prefix, and the JSON/HTML auth behaviour. Nothing scrapes or
emails (DISABLE_SCHEDULED_REPORTS=1, and no run is triggered).
"""
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp = Path(tempfile.mkdtemp(prefix="lbtools_test_"))
SECRET = "test-secret-not-real"
LB_DB = tmp / "ledgerbrain.db"
TOOLS_DB = tmp / "lb_tools.db"

os.environ.update({
    "REVIEW_SECRET_KEY": SECRET,
    "LEDGERBRAIN_DB": str(LB_DB),
    "LB_TOOLS_DB": str(TOOLS_DB),
    "DISABLE_SCHEDULED_REPORTS": "1",
    "LB_TOOLS_ROOT_PATH": "/tools",
    "LEDGERBRAIN_REPO": os.environ.get("LEDGERBRAIN_REPO", ""),
})

# -- fake LedgerBrain DB (columns as in app/models.py User) --------------------
c = sqlite3.connect(LB_DB)
c.execute("PRAGMA journal_mode=WAL")
c.execute("""CREATE TABLE users (
    id INTEGER PRIMARY KEY, username VARCHAR(64), password_hash VARCHAR(128),
    role VARCHAR(32), is_active BOOLEAN, plain_password VARCHAR(128),
    token_version INTEGER NOT NULL DEFAULT 0, team_id INTEGER,
    first_name VARCHAR(64), last_name VARCHAR(64), created_at DATETIME)""")
users = [
    (1, "adm", "hash-a", "admin", 1, "pw-a", 0, None, "Ada", "Min"),
    (2, "mgr", "hash-m", "manager", 1, "pw-m", 0, None, "Mo", "Nager"),
    (3, "usr", "hash-u", "preparer", 1, "pw-u", 0, None, "Una", "Ser"),
    (4, "off", "hash-o", "manager", 0, "pw-o", 0, None, "Off", "Line"),
    (5, "tv", "hash-t", "manager", 1, "pw-t", 3, None, "Tee", "Vee"),
]
c.executemany("INSERT INTO users (id,username,password_hash,role,is_active,plain_password,"
              "token_version,team_id,first_name,last_name) VALUES (?,?,?,?,?,?,?,?,?,?)", users)
c.execute("CREATE TABLE secrets (id INTEGER PRIMARY KEY, token TEXT, label TEXT)")
c.execute("INSERT INTO secrets VALUES (1, 'super-secret-token', 'visible')")
c.commit()
c.close()

from jose import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def mint(uid, tv=0, hours=9, key=SECRET):
    """Same claims as LedgerBrain's create_access_token: sub, exp, tv; HS256."""
    return jwt.encode({"sub": str(uid), "exp": datetime.now(timezone.utc) + timedelta(hours=hours), "tv": tv},
                      key, algorithm="HS256")


from lb_tools.main import app  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails.append(name)


HTML = {"accept": "text/html"}
JSON = {"accept": "application/json"}

with TestClient(app, follow_redirects=False) as cl:
    def get(path, token=None, headers=None, method="GET", **kw):
        cl.cookies.clear()
        if token:
            cl.cookies.set("access_token", token)
        return cl.request(method, path, headers=headers or HTML, **kw)

    tok = {"adm": mint(1), "mgr": mint(2), "usr": mint(3)}

    # -- role matrix: Daily Reco = manager+, admin pages = admin only ----------
    daily = ["/tools/daily-reco", "/tools/daily-reco/runs"]
    admin_pages = ["/tools/admin", "/tools/admin/sql", "/tools/admin/codebase",
                   "/tools/admin/dev-status", "/tools/admin/presentations"]
    for p in daily:
        check(f"{p} admin 200", get(p, tok["adm"]).status_code == 200)
        check(f"{p} manager 200", get(p, tok["mgr"]).status_code == 200)
        check(f"{p} user 403", get(p, tok["usr"]).status_code == 403)
        r = get(p)
        check(f"{p} no cookie 302 /login-page", r.status_code == 302 and r.headers["location"] == "/login-page")
        check(f"{p} no cookie JSON 401", get(p, headers=JSON).status_code == 401)
    for p in admin_pages:
        check(f"{p} admin 200", get(p, tok["adm"]).status_code == 200)
        check(f"{p} manager 403", get(p, tok["mgr"]).status_code == 403)
        check(f"{p} user 403", get(p, tok["usr"]).status_code == 403)
        r = get(p)
        check(f"{p} no cookie 302 /login-page", r.status_code == 302 and r.headers["location"] == "/login-page")
        check(f"{p} no cookie JSON 401", get(p, headers=JSON).status_code == 401)

    # also reachable without the prefix (nginx strips it; direct hits work too)
    check("/daily-reco (stripped) manager 200", get("/daily-reco", tok["mgr"]).status_code == 200)
    check("/admin/sql (stripped) admin 200", get("/admin/sql", tok["adm"]).status_code == 200)

    # JSON endpoints
    for p in ["/tools/admin/codebase/data", "/tools/admin/dev-status/data", "/tools/admin/sql/history"]:
        check(f"{p} admin 200 json", get(p, tok["adm"], JSON).status_code == 200)
        check(f"{p} manager 403", get(p, tok["mgr"], JSON).status_code == 403)
        check(f"{p} no cookie 401", get(p, None, JSON).status_code == 401)
    for p in ["/tools/daily-reco/runs/abc/status"]:
        check(f"{p} manager 200/404 not 401/403", get(p, tok["mgr"], JSON).status_code not in (401, 403))
        check(f"{p} user 403", get(p, tok["usr"], JSON).status_code == 403)
        check(f"{p} no cookie 401 (fetch GET with */*)", get(p, None, {"accept": "*/*"}).status_code == 401)
    # admin-only POSTs: manager 403, no cookie 401. (Never POSTs a run for real.)
    for p in ["/tools/daily-reco/delete-today-all", "/tools/daily-reco/send-emails",
              "/tools/admin/sql/vacuum", "/tools/admin/sql/wal-checkpoint"]:
        check(f"POST {p} manager 403", get(p, tok["mgr"], JSON, method="POST").status_code == 403)
        check(f"POST {p} no cookie 401", get(p, None, JSON, method="POST").status_code == 401)
    check("POST /daily-reco/run user 403", get("/tools/daily-reco/run", tok["usr"], JSON, method="POST").status_code == 403)

    # -- token edge cases ----------------------------------------------------------
    check("bad signature -> 401", get("/tools/daily-reco", mint(2, key="other"), JSON).status_code == 401)
    check("expired -> 401", get("/tools/daily-reco", mint(2, hours=-1), JSON).status_code == 401)
    check("garbage -> 401", get("/tools/daily-reco", "not.a.jwt", JSON).status_code == 401)
    check("disabled user -> 401", get("/tools/daily-reco", mint(4), JSON).status_code == 401)
    check("unknown user -> 401", get("/tools/daily-reco", mint(99), JSON).status_code == 401)
    check("token_version mismatch -> 401", get("/tools/daily-reco", mint(5, tv=0), JSON).status_code == 401)
    check("token_version match -> 200", get("/tools/daily-reco", mint(5, tv=3), JSON).status_code == 200)
    check("/ redirects manager to daily reco", get("/", tok["mgr"]).headers.get("location") == "/tools/daily-reco")

    # -- prefix correctness in rendered pages ---------------------------------------
    import re
    for p in ["/tools/daily-reco", "/tools/daily-reco/runs", "/tools/admin/sql", "/tools/admin/codebase",
              "/tools/admin/dev-status", "/tools/admin/presentations", "/tools/admin"]:
        html = get(p, tok["adm"]).text
        bad = re.findall(r"""(?:href|src|action)=["'](/(?:static|daily-reco|admin)[^"']*)""", html)
        bad += re.findall(r"""fetch\(\s*[`'"](/(?:daily-reco|admin)[^`'"]*)""", html)
        check(f"{p} has no un-prefixed internal URLs", not bad, str(bad[:3]))
        check(f"{p} no external URLs", not re.findall(r"""(?:href|src)=["']https?://""", html))
        check(f"{p} back link to /home", 'href="/home"' in html)
        check(f"{p} title bar", "LedgerBrain Tools" in html)
    check("user nav hides admin for manager", "/tools/admin/sql" not in get("/tools/daily-reco", tok["mgr"]).text)
    check("nav shows admin for admin", "/tools/admin/sql" in get("/tools/daily-reco", tok["adm"]).text)

    # -- SQL panel: SELECT + logging + masking ---------------------------------------
    def sql(q):
        cl.cookies.clear()
        cl.cookies.set("access_token", tok["adm"])
        return cl.post("/tools/admin/sql/execute", data={"query": q}, headers=JSON)

    r = sql("SELECT id, username, plain_password, password_hash FROM users ORDER BY id")
    j = r.json()
    check("sql select ok", j.get("success") and j["row_count"] == 5, str(j)[:200])
    check("sql masks plain_password/password_hash",
          all(row["plain_password"] == "***" and row["password_hash"] == "***" for row in j["rows"]))
    check("sql leaves other columns", j["rows"][0]["username"] == "adm")
    j = sql("SELECT token, label FROM secrets").json()
    check("sql masks token column", j["rows"][0]["token"] == "***" and j["rows"][0]["label"] == "visible")
    j = sql("DELETE FROM users").json()
    check("sql blocks DELETE", not j["success"])
    j = sql("SELECT * FROM nope").json()
    check("sql reports error", not j["success"])
    check("sql refuses stacked statement", not sql("SELECT 1; SELECT 2").json()["success"])
    cl.cookies.clear()
    cl.cookies.set("access_token", tok["adm"])
    check("wal checkpoint ok", cl.post("/tools/admin/sql/wal-checkpoint", headers=JSON).json().get("ok") is True)
    check("vacuum ok", cl.post("/tools/admin/sql/vacuum", headers=JSON).json().get("ok") is True)
    hist = cl.get("/tools/admin/sql/history", headers=JSON).json()["rows"]
    stmts = [h["statement"] for h in hist]
    check("history logged the SELECT", any(s.startswith("SELECT id, username") for s in stmts))
    check("history logged the blocked DELETE with error",
          any(h["statement"] == "DELETE FROM users" and h["error"] for h in hist))
    check("history logged vacuum + checkpoint", "VACUUM" in stmts and "PRAGMA wal_checkpoint(TRUNCATE)" in stmts)
    check("history has admin username + DD/MM/YYYY ts",
          hist[0]["username"] == "adm" and re.match(r"\d\d/\d\d/\d{4} \d\d:\d\d:\d\d$", hist[0]["ts"]) is not None)
    # users table untouched by the blocked DELETE; panel does not write
    n = sqlite3.connect(LB_DB).execute("SELECT COUNT(*) FROM users").fetchone()[0]
    check("LedgerBrain users untouched", n == 5)
    # append-only
    t = sqlite3.connect(TOOLS_DB)
    try:
        t.execute("DELETE FROM sql_audit_log")
        check("sql_audit_log is append-only (DELETE refused)", False)
    except sqlite3.DatabaseError:
        check("sql_audit_log is append-only (DELETE refused)", True)
    t.close()

    # -- read-only auth connection really is read-only ------------------------------------
    from lb_tools.auth import ro_connect
    ro = ro_connect()
    try:
        ro.execute("UPDATE users SET role='admin' WHERE id=3")
        check("auth connection is read-only", False)
    except sqlite3.DatabaseError:
        check("auth connection is read-only", True)
    ro.close()

    # -- static + fonts behind the prefix --------------------------------------------------
    for path, ctype in [("/tools/static/tokens.css", "text/css"), ("/tools/static/fonts.css", "text/css"),
                        ("/tools/static/reports.css", "text/css"),
                        ("/tools/static/vendor/fonts/inter-latin-wght-normal.woff2", "font/woff2"),
                        ("/static/vendor/fonts/inter-latin-wght-normal.woff2", "font/woff2"),
                        ("/tools/static/presentations/ledgerbrain_dev_progress.html", "text/html")]:
        r = cl.get(path)
        check(f"static {path} 200 {ctype}", r.status_code == 200 and r.headers["content-type"].startswith(ctype),
              r.headers.get("content-type", ""))
    css = cl.get("/tools/static/fonts.css").text
    check("fonts.css has no absolute /static or external URLs", "http" not in css and "url(/" not in css)

    # -- recipients seed ran once -------------------------------------------------------------
    t = sqlite3.connect(TOOLS_DB)
    n_rec = t.execute("SELECT COUNT(*) FROM mis_report_recipients").fetchone()[0]
    t.close()
    check("recipients seeded (once)", n_rec > 0)

print()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
