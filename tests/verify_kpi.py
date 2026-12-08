"""tests/verify_kpi.py (LedgerBrain Tools) -- the KPI tool inside the combined app, checked with FastAPI's TestClient.

    python tests/verify_kpi.py

Source of truth: KPI repo deploy/lbtools/verify_kpi.py (copied by deploy/sync_to_lbtools.ps1). Uses a COPY-FREE read of a
real kpi.db (env KPI_TEST_DB, default the KPI repo's kpi_data/kpi.db) because the pages need the full schema; staff data
never leaves this PC and nothing is printed except counts and PASS/FAIL lines. The LedgerBrain users table and the
holders file are throw-away files in a temp folder. Skips (exit 0) when no kpi.db is available.
"""
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KPI_DB = Path(os.environ.get("KPI_TEST_DB", r"D:\Downloads\Software\KPI and KRAs\kpi_data\kpi.db"))
if not KPI_DB.exists():
    print("SKIP: no kpi.db at", KPI_DB)
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix="lbtools_kpi_test_"))
SECRET = "test-secret-not-real"
LB_DB = tmp / "ledgerbrain.db"
DATA_DIR = tmp / "kpi_data"
DATA_DIR.mkdir()

os.environ.update({
    "REVIEW_SECRET_KEY": SECRET, "LEDGERBRAIN_DB": str(LB_DB), "LB_TOOLS_DB": str(tmp / "lb_tools.db"),
    "DISABLE_SCHEDULED_REPORTS": "1", "LB_TOOLS_ROOT_PATH": "/tools",
    "KPI_DB": str(KPI_DB), "KPI_DATA_DIR": str(DATA_DIR),
})

# -- pick people from the real data: a GM, a TL with a downline, a fresher outside that downline ----------------
raw = sqlite3.connect(f"file:{KPI_DB}?mode=ro", uri=True)
persons = {c: (n, r) for c, n, r in raw.execute("SELECT code, name, role FROM person")}
boss = dict(raw.execute("SELECT code, boss_code FROM hier").fetchall())
raw.close()


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()


name_count = {}
for n, _ in persons.values():
    name_count[norm(n)] = name_count.get(norm(n), 0) + 1


def kids(c):
    return [k for k, b in boss.items() if b == c and k in persons]


def down(c):
    out, todo = set(), kids(c)
    while todo:
        k = todo.pop()
        if k not in out:
            out.add(k)
            todo += kids(k)
    return out


def usable(c):
    n = persons[c][0]
    return name_count[norm(n)] == 1 and len(n.split()) >= 2


gm = next(c for c, (n, r) in persons.items() if r == "gm" and usable(c))
tl = next(c for c, (n, r) in persons.items() if r == "tl" and usable(c) and 2 <= len(down(c)) <= 40)
tl_down = down(tl)
outsider = next(c for c, (n, r) in persons.items() if r in ("fresher", "associate") and usable(c) and c not in tl_down and c != tl)
member = next(c for c in sorted(tl_down) if persons[c][0])
csv_target = next(c for c, (n, r) in persons.items() if r == "manager" and c not in (gm, tl))


def split(code):
    n = persons[code][0].split()
    return n[0], " ".join(n[1:])


(DATA_DIR / "kpi_access_holders.txt").write_text(f"# test holders\n{gm}\n{tl}\n{csv_target}\n", encoding="utf-8")
(DATA_DIR / "kpi_access.csv").write_text(f"username,empcode\ncsvuser,{csv_target}\n", encoding="utf-8")

c = sqlite3.connect(LB_DB)
c.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(64), password_hash VARCHAR(128), role VARCHAR(32),
    is_active BOOLEAN, plain_password VARCHAR(128), token_version INTEGER NOT NULL DEFAULT 0, team_id INTEGER,
    first_name VARCHAR(64), last_name VARCHAR(64), created_at DATETIME)""")
rows = [
    (1, "adm", "admin", "Ada", "Min"),                                  # admin, not a KPI person
    (2, "tluser", "team_leader", *split(tl)),                           # TL holder
    (3, "gmuser", "senior_manager", *split(gm)),                        # GM holder
    (4, "nohold", "preparer", *split(outsider)),                        # mapped person, NOT in holders file
    (5, "stranger", "manager", "Zed", "Nobody"),                        # elevated lbtools role, no KPI person
    (6, "csvuser", "preparer", "Not", "Matching"),                      # mapped by kpi_access.csv only
    (7, "tlprep", "preparer", *split(tl)),                              # holder with a non-elevated lbtools role
]
c.executemany("INSERT INTO users (id,username,password_hash,role,is_active,plain_password,token_version,first_name,last_name)"
              " VALUES (?,?,'h',?,1,'p',0,?,?)", rows)
c.commit()
c.close()

from jose import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def mint(uid):
    return jwt.encode({"sub": str(uid), "exp": datetime.now(timezone.utc) + timedelta(hours=9), "tv": 0}, SECRET, algorithm="HS256")


from lb_tools.main import app  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails.append(name)


HTML = {"accept": "text/html"}
JSON = {"accept": "application/json"}
CODE = re.compile(r'data-href="/tools/kpi/person/([^"?]+)\?')

with TestClient(app, follow_redirects=False) as cl:
    def get(path, who=None, headers=None, method="GET", **kw):
        cl.cookies.clear()
        if who:
            cl.cookies.set("access_token", mint(who))
        return cl.request(method, path, headers=headers or HTML, **kw)

    ADM, TL, GM, NOH, STR, CSV, TLP = 1, 2, 3, 4, 5, 6, 7

    # -- login and the 403 / 302 matrix -----------------------------------------------------------------------
    for p in ["/tools/kpi", "/tools/kpi/", "/tools/kpi/rules", f"/tools/kpi/person/{tl}"]:
        r = get(p)
        check(f"{p} no cookie 302 /login-page", r.status_code == 302 and r.headers["location"] == "/login-page")
        check(f"{p} no cookie JSON 401", get(p, headers=JSON).status_code == 401)
    check("/kpi (stripped) admin 200", get("/kpi", ADM).status_code == 200)
    check("/tools/kpi admin 200", get("/tools/kpi", ADM).status_code == 200)
    check("/tools/kpi/ admin 200 (no redirect)", get("/tools/kpi/", ADM).status_code == 200)
    r = get("/tools/kpi", NOH)
    check("non-holder (mapped person, not in holders file) 403", r.status_code == 403)
    check("non-holder 403 message is plain", "do not have access" in r.text)
    check("unmapped elevated lbtools user 403", get("/tools/kpi", STR).status_code == 403)
    check("non-holder JSON 403", get("/tools/kpi", NOH, JSON).status_code == 403)
    check("csv-mapped holder 200", get("/tools/kpi", CSV).status_code == 200)
    check("holder with a non-elevated lbtools role 200", get("/tools/kpi", TLP).status_code == 200)

    # -- who sees whom -----------------------------------------------------------------------------------------
    allowed = tl_down | {tl}
    seen = set(CODE.findall(get("/tools/kpi", TL).text))
    check("TL home lists only own downline + self", seen and seen <= allowed, f"{len(seen)} shown")
    check("TL home shows own line", tl in seen)
    n_adm = len(set(CODE.findall(get("/tools/kpi", ADM).text)))
    n_gm = len(set(CODE.findall(get("/tools/kpi", GM).text)))
    _r = sqlite3.connect(f"file:{KPI_DB}?mode=ro", uri=True)
    n_month = _r.execute("SELECT COUNT(*) FROM person_month WHERE month = (SELECT MAX(month) FROM person_month)").fetchone()[0]
    _r.close()
    check("admin sees everyone in the month", n_adm == n_month > n_gm > len(seen), f"{n_adm}/{n_month}/{n_gm}")
    check("TL own person page 200", get(f"/tools/kpi/person/{tl}", TL).status_code == 200)
    check("TL downline person page 200", get(f"/tools/kpi/person/{member}", TL).status_code == 200)
    check("TL outsider person page 403", get(f"/tools/kpi/person/{outsider}", TL).status_code == 403)
    check("admin outsider person page 200", get(f"/tools/kpi/person/{outsider}", ADM).status_code == 200)
    check("unknown person code is refused (403) even for admin", get("/tools/kpi/person/NOSUCH", ADM).status_code == 403)

    # -- spread is internal only, not shipped ---------------------------------------------------------------------
    check("spread page gone 404", get("/tools/kpi/spread", ADM).status_code == 404)
    check("spread/data gone 404", get("/tools/kpi/spread/data", ADM, JSON).status_code == 404)
    check("nav has no Spread pill", "/tools/kpi/spread" not in get("/tools/kpi", ADM).text)

    # -- exports ------------------------------------------------------------------------------------------------
    XL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = get(f"/tools/kpi/export/person/{tl}", TL)
    check("export person TL 200 xlsx", r.status_code == 200 and r.headers["content-type"].startswith(XL) and r.content[:2] == b"PK")
    check("export person outsider 403", get(f"/tools/kpi/export/person/{outsider}", TL).status_code == 403)
    r = get(f"/tools/kpi/export/team?code={tl}", TL)
    check("export team TL 200 xlsx", r.status_code == 200 and r.content[:2] == b"PK")
    check("export team outsider code 403", get(f"/tools/kpi/export/team?code={outsider}", TL).status_code == 403)
    form = {"Content-Type": "application/x-www-form-urlencoded", "accept": "*/*"}
    r = get("/tools/kpi/export", TL, form, "POST", content=f"month=&scope=all&codes={outsider}")
    check("export all TL 200 xlsx", r.status_code == 200 and r.content[:2] == b"PK")
    check("export no cookie 401", get("/tools/kpi/export", None, form, "POST", content="scope=all").status_code == 401)
    check("export non-holder 403", get("/tools/kpi/export", NOH, form, "POST", content="scope=all").status_code == 403)

    # -- prefix correctness and static files ---------------------------------------------------------------------
    for who, p in [(ADM, "/tools/kpi"), (ADM, f"/tools/kpi/person/{tl}"), (ADM, "/tools/kpi/rules"),
                   (NOH, "/tools/kpi")]:
        html = get(p, who).text
        bad = re.findall(r"""(?:href|src|action|data-href|data-url)=["'](/(?:static|kpi|daily-reco|admin|person|export)[^"']*)""", html)
        check(f"{p} has no un-prefixed internal URLs", not bad, str(bad[:3]))
        check(f"{p} no external URLs", not re.findall(r"""(?:href|src)=["']https?://""", html))
        if who == ADM:
            check(f"{p} loads prefixed kpi css+js", "/tools/static/kpi/kpi.css" in html and "/tools/static/kpi/kpi.js" in html)
            check(f"{p} back link to /home", 'href="/home"' in html)
    for path, ctype in [("/tools/static/kpi/kpi.css", "text/css"), ("/tools/static/kpi/kpi.js", "text/javascript"),
                        ("/static/kpi/kpi.css", "text/css")]:
        r = cl.get(path)
        check(f"static {path} 200 {ctype}", r.status_code == 200 and ctype in r.headers["content-type"].replace("application/javascript", "text/javascript"),
              r.headers.get("content-type", ""))
    css = cl.get("/tools/static/kpi/kpi.css").text
    check("kpi.css is fully scoped under .kpi-app", not re.search(r"(?m)^(body|main|a|h1|h2|p|\*|:root)\b", css.split("@media print")[0]))

    # -- nav entry ------------------------------------------------------------------------------------------------
    check("nav: KPI link for admin on Daily Reco", 'href="/tools/kpi"' in get("/tools/daily-reco", ADM).text)
    check("nav: KPI link for TL holder on Daily Reco", 'href="/tools/kpi"' in get("/tools/daily-reco", TL).text)
    check("nav: no KPI link for non-holder manager", 'href="/tools/kpi"' not in get("/tools/daily-reco", STR).text)
    check("nav: KPI link active on KPI page", re.search(r'href="/tools/kpi" class="top-nav-link active"', get("/tools/kpi", TL).text) is not None)
    check("/ sends a KPI-only holder to /tools/kpi", get("/", TLP).headers.get("location") == "/tools/kpi")
    check("/ still 403 for a non-holder", get("/", NOH).status_code == 403)
    check("/ still sends manager to daily reco", get("/", STR).headers.get("location") == "/tools/daily-reco")

    # -- kpi.db is read-only -------------------------------------------------------------------------------------
    from lb_tools.kpi import data
    con = data._con()
    try:
        con.execute("CREATE TABLE x (a)")
        check("kpi.db connection is read-only", False)
    except sqlite3.DatabaseError:
        check("kpi.db connection is read-only", True)
    con.close()

print()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
