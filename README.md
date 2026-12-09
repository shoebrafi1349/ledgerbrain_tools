# LedgerBrain Tools

One standalone FastAPI app that holds the tools extracted from LedgerBrain, plus the KPI tool:

- **Daily Reco** (the old "Reports / MIS Automation" module): scrape the Ascendum and
  AdvanceTrack portals, run the pure-Python reconciliation, store the 5 workbooks, send the
  report emails. Manager and above. The 5th report, Returned by Customer, lists jobs that have
  been in that status for more than 2 working days. Each run saves a daily snapshot under
  `Files\App to Portal ReCo\Returned by Customer\Snapshots` (kept for 4 working days) and the
  report compares today's list with those snapshots. Its email goes to the Status recipients.
- **Admin dev tools**: SQL Panel, Code Base, Dev Status (Git / GitNexus / latest code review),
  Meeting Slides. Admin only.

- **KPI tool** (added 08/12/2026): per-person monthly KPI scorecards, read-only on its own `kpi.db`. KPI holders and admins.
  See "KPI tool" below. Source of truth is the separate KPI repo.

One app, one service, one auth module, one DB, one base template. Payroll to Excel is NOT here
(it stays in LedgerBrain).

## Layout

```
lb_tools/
  main.py            app, lifespan, scheduler loops, error handling, URL-prefix wrapper
  config.py          every env var (fails closed without REVIEW_SECRET_KEY)
  auth.py            shared auth: verifies LedgerBrain's login cookie, read-only user lookup
  db.py              own SQLite DB (WAL), schema init, one-time recipients seed
  models.py          MisReportRun/File/JobException/Recipient, SqlAuditLog
  mailer.py          send_plain_email (failure alert)
  dates.py           fmt_date (DD/MM/YYYY)
  daily_reco/        runner, queries, excel_view, routers, mis/ (scraper/, reco_py/, run_*.py)
  admin/             router.py, sql_panel.py
  kpi/               KPI tool (copied from the KPI repo by its deploy\sync_to_lbtools.ps1; do not edit here)
templates/           base.html, error.html, daily_reco/, admin/, kpi/
static/              css, fonts.css + vendor/fonts (local Inter), presentations/, kpi/
migrate_from_ledgerbrain.py   one-off data copy out of LedgerBrain's DB
tests/verify_app.py           role matrix / SQL panel / static checks (TestClient)
tests/verify_kpi.py           KPI tool inside this app (copied from the KPI repo)
```

## URLs and the prefix

nginx serves the app under `/tools/` and **strips the prefix** (`proxy_pass` with a trailing
slash). The app therefore sees `/daily-reco/...` and `/admin/...`; the browser sees
`/tools/daily-reco/...`.

- Templates get the prefix as `{{ base }}` (from `LB_TOOLS_ROOT_PATH`, default `/tools`); every
  link, form action, static URL and `fetch()` uses it.
- Python redirects prepend `ROOT_PATH`.
- A small ASGI wrapper also accepts requests that still carry the prefix, so a direct hit
  that bypasses nginx works too. FastAPI's `root_path` is deliberately not used (it breaks the
  static mount when the proxy strips the prefix).
- LedgerBrain's own URLs (`/home`, `/login-page`) are absolute and NOT prefixed.

| Tool | URL |
|---|---|
| Daily Reco | `/tools/daily-reco`, `/tools/daily-reco/runs`, `/tools/daily-reco/runs/{id}` |
| SQL Panel | `/tools/admin/sql` |
| Code Base | `/tools/admin/codebase` |
| Dev Status | `/tools/admin/dev-status` |
| Meeting Slides | `/tools/admin/presentations` |
| KPI tool | `/tools/kpi`, `/tools/kpi/person/{code}`, `/tools/kpi/spread`, `/tools/kpi/rules`, exports under `/tools/kpi/export...` |

## Auth (no login page)

LedgerBrain issues the `access_token` cookie. This app only verifies it:

1. Read the `access_token` cookie (bare JWT, no `Bearer ` prefix: LedgerBrain stores it bare).
2. Decode HS256 with `REVIEW_SECRET_KEY` (must equal LedgerBrain's). Claims: `sub` = user id,
   `tv` = token version, `exp`.
3. Look the user up on every request in LedgerBrain's SQLite DB (`LEDGERBRAIN_DB`) over a
   separate **read-only** connection (URI `mode=ro` plus `PRAGMA query_only`). The user must
   exist, be `is_active`, and have `token_version` equal to the token's `tv`.
4. `require_manager`: role in `admin, senior_manager, manager, team_leader, team_coach`.
   `require_admin`: role `admin`. Copied from LedgerBrain's `ELEVATED_ROLES`; keep in sync.

Outcomes: no/invalid cookie on a browser page navigation (GET accepting `text/html`) is a 302 to
`/login-page`; for fetch/POST/curl it is a JSON 401 (so scripts never follow a redirect).
Wrong role is 403. If LedgerBrain's DB cannot be read the app answers 503 (fail closed). The app
refuses to start if `REVIEW_SECRET_KEY` is unset.

## Environment

See `.env.example` for every variable with placeholders. Secrets are env-only. Required:
`REVIEW_SECRET_KEY`, `LEDGERBRAIN_DB`. Optional: `LB_TOOLS_DB`, `LB_TOOLS_ROOT_PATH`,
`LEDGERBRAIN_REPO`, `DISABLE_SCHEDULED_REPORTS`, `LB_TOOLS_ALERT_TO`, `LEDGERBRAIN_BASE_URL`,
`SMTP_*`, and the pipeline's `MIS_*`, `ASCENDUM_*`, `ADVANCETRACK_*` variables.

## Local dev

```
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # fill REVIEW_SECRET_KEY + LEDGERBRAIN_DB, set DISABLE_SCHEDULED_REPORTS=1
python run_app.py           # http://127.0.0.1:8001/daily-reco
python tests/verify_app.py
```

Without nginx you reach the app at `http://127.0.0.1:8001/daily-reco` (or with the `/tools`
prefix). A LedgerBrain login cookie must reach it, so for real use go through the shared domain.

## Deploy (mirrors LedgerBrain's docs/DEPLOY.md)

Runs on the same host as LedgerBrain, next to it. Both services are managed by NSSM.

### 1. Install

```
cd C:\
git clone <repo-url> C:\lbtools
cd C:\lbtools
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
mkdir logs
copy .env.example .env     # then edit: real values stay on the host, never in git
```

### 2. Migrate Daily Reco data out of LedgerBrain (once, BEFORE first start)

```
.venv\Scripts\python migrate_from_ledgerbrain.py --src C:\ledgerbrain\accounting_review.db --dest C:\lbtools\lb_tools.db
```

Copies `mis_report_runs`, `mis_report_files` (workbook BLOBs included), `mis_job_exceptions` and
`mis_report_recipients`, preserving ids. Idempotent (existing ids are skipped), opens the source
read-only, prints per-table counts before/after and checks BLOB bytes match. If the app was
started first, the recipients table already holds the default seed; add
`--replace-seeded-recipients` to swap it for LedgerBrain's list.

### 3. Register the service (NSSM)

```
C:\ledgerbrain\nssm.exe install lbtools "C:\lbtools\.venv\Scripts\uvicorn.exe"
C:\ledgerbrain\nssm.exe set lbtools AppParameters "lb_tools.main:app --host 127.0.0.1 --port 8001 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1"
C:\ledgerbrain\nssm.exe set lbtools AppDirectory "C:\lbtools"
C:\ledgerbrain\nssm.exe set lbtools AppEnvironmentExtra "REVIEW_SECRET_KEY=<same-as-ledgerbrain>" "LEDGERBRAIN_DB=C:\ledgerbrain\accounting_review.db" "LEDGERBRAIN_REPO=C:\ledgerbrain" "LB_TOOLS_ROOT_PATH=/tools" "MIS_ROOT_DIR=C:\MIS Automation" "MIS_SMTP_HOST=<host>" "MIS_SMTP_PORT=25" "MIS_SMTP_STARTTLS=1" "MIS_SMTP_USER=<bare-username>" "MIS_SMTP_PASSWORD=<pass>" "MIS_SMTP_FROM=<user>@<domain>" "ASCENDUM_USERNAME=<u>" "ASCENDUM_PASSWORD=<p>" "ADVANCETRACK_USERNAME=<u>" "ADVANCETRACK_PASSWORD=<p>" "LB_TOOLS_ALERT_TO=<who gets the failure alert>"
C:\ledgerbrain\nssm.exe set lbtools AppStdout "C:\lbtools\logs\stdout.log"
C:\ledgerbrain\nssm.exe set lbtools AppStderr "C:\lbtools\logs\stderr.log"
C:\ledgerbrain\nssm.exe set lbtools AppRotateFiles 1
C:\ledgerbrain\nssm.exe set lbtools AppRotateBytes 10485760
C:\ledgerbrain\nssm.exe set lbtools Start SERVICE_AUTO_START
C:\ledgerbrain\nssm.exe start lbtools
```

**`--workers 1` is deliberate.** The Daily Reco scheduler (1:40pm Asia/Kolkata auto-run plus the
failure alert) and the stale-run sweep live in this process's lifespan; with two workers the
scheduler would fire twice. The run lock also assumes one Chrome/Excel session on the host. Do not
raise it. (LedgerBrain itself still runs 2 workers; this app is a separate service.)

The service account needs: read access to `LEDGERBRAIN_DB` (and its `-wal`/`-shm` files: SQLite
needs them to read a WAL database), read-write on that DB for the SQL panel's checkpoint/VACUUM,
read access to the `LEDGERBRAIN_REPO` checkout, and the same desktop prerequisites LedgerBrain
had for the pipeline (Chrome, Outlook profile for draft mode, `MIS_ROOT_DIR`).

### 4. nginx

Add inside the existing HTTPS `server { ... }` block of `C:\nginx\conf\nginx.conf`, ABOVE
`location / { ... }`. Same proxy headers as LedgerBrain's `deploy/nginx.conf`. The trailing slashes
on both `location /tools/` and `proxy_pass .../;` make nginx strip the `/tools` prefix.

```nginx
        # LedgerBrain Tools (Daily Reco + admin dev tools + KPI) -- prefix is stripped
        location /tools/ {
            proxy_pass         http://127.0.0.1:8001/;
            proxy_http_version 1.1;

            proxy_set_header   Host              $host;
            proxy_set_header   X-Real-IP         $remote_addr;
            proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
            proxy_set_header   X-Forwarded-Proto https;

            # WebSocket support (for any future live updates)
            proxy_set_header   Upgrade           $http_upgrade;
            proxy_set_header   Connection        "upgrade";
        }
```

Then `C:\nginx\nginx.exe -t` and reload nginx. LedgerBrain must keep the `access_token` cookie at
`path=/` (it does) so the browser sends it to `/tools/` as well.

### 5. Update

RDP to the host, `cd C:\lbtools`, `git pull`, `.venv\Scripts\pip install -r requirements.txt` if
`requirements.txt` changed, then restart the `lbtools` service.

## KPI tool

URL `/tools/kpi` (nginx strips `/tools`, so the app sees `/kpi`; all links use `{{ base }}` plus `{{ kpi }}` = `<prefix>/kpi`).
Code lives in `lb_tools/kpi/`, `templates/kpi/`, `static/kpi/`; its CSS is scoped under `.kpi-app`. Edit it in the KPI repo
and copy it here with that repo's `deploy\sync_to_lbtools.ps1`. No nginx change and no extra service: it rides on the
existing `lbtools` service (still `--workers 1`).

- **Auth**: the same LedgerBrain cookie check as every other page (`lb_tools.auth.get_current_user`), then the KPI access
  layer: admins (LedgerBrain role in `KPI_ADMIN_ROLES`, default `admin`) see everyone; anyone else must map to a KPI person
  (`kpi_access.csv`, else first + last name) whose employee code is in `kpi_access_holders.txt`, and sees only themselves
  and their reporting downline. Others get a 403 page. The "KPI" link in the top bar shows only to admins and holders.
- **Data**: read-only SQLite `kpi.db`, opened `mode=ro` per request, built by the KPI repo and published with its
  `deploy\publish_kpi_data.ps1` (atomic swap, no restart). It holds staff data: never commit it.
- **Env** (on the service, all optional): `KPI_DATA_DIR` (default `C:\lbtools\kpi_data`; holds `kpi.db`,
  `kpi_access_holders.txt`, `kpi_access.csv`), `KPI_DB` (default `<KPI_DATA_DIR>\kpi.db`), `KPI_ADMIN_ROLES`, `KPI_ALLOWED_ROLES`.
- **Requirements**: nothing new (`openpyxl`, `python-jose`, `fastapi`, `Jinja2` are already pinned).
- **Tests**: `python tests/verify_kpi.py` (needs a `kpi.db`; env `KPI_TEST_DB`, skips if none). It prints counts only.

## SQL Panel notes

Runs against `LEDGERBRAIN_DB` with LedgerBrain's old safeguards (SELECT only, substring
keyword deny-list, `LIMIT 1000`). Because the deny-list is substring based, column names
containing `CREATE`/`UPDATE`/`DELETE` (for example `created_at`) are rejected; that is how the
original behaved. Every statement, including rejected ones, is written to `sql_audit_log` in
`LB_TOOLS_DB` (append-only: UPDATE and DELETE are refused by triggers) and the last 100 show on the
page (times in IST). Values in `plain_password`, `hashed_password`, `token`, `password_hash` and
`session_token` result columns are replaced by `***`. Masking is by result column name, so an alias
(`SELECT plain_password AS x`) defeats it; treat the panel as admin-trusted.

## What still depends on LedgerBrain

LedgerBrain's login cookie and secret, its `users` table (read-only), `/home` and `/login-page`,
and (for the Code Base / Dev Status pages) its checkout and DB file.
