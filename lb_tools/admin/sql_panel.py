"""
lb_tools/admin/sql_panel.py

Logic behind the admin SQL panel, kept out of the router so it is testable.

The panel runs against LedgerBrain's database (env LEDGERBRAIN_DB) over its OWN
connection. That connection is read-write (WAL checkpoint and VACUUM need it),
unlike the read-only one in lb_tools/auth.py. SELECT statements are
additionally run with PRAGMA query_only=ON, so even a query that slipped past
the keyword filter cannot write.

Every statement the panel handles is written to sql_audit_log (append-only, in
LB_TOOLS_DB). LedgerBrain's own version claimed to log to its audit_log but its
_audit helper silently dropped the statement text; this one actually records it.
"""
import sqlite3
from datetime import timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from lb_tools.config import LEDGERBRAIN_DB
from lb_tools.db import SessionLocal
from lb_tools.models import SqlAuditLog

ROW_LIMIT = 1000
HISTORY_LIMIT = 100

# Same safeguards LedgerBrain's panel has today (SELECT only + substring keyword
# deny-list). NOTE: this is a blunt filter: a column such as created_at or
# updated_at contains CREATE/UPDATE and is rejected too. Kept deliberately so
# behaviour matches LedgerBrain's panel.
FORBIDDEN_KEYWORDS = [
    "DROP", "DELETE", "UPDATE", "INSERT", "TRUNCATE",
    "ALTER", "CREATE", "EXEC", "EXECUTE", "ATTACH", "DETACH",
    "OUTFILE", "LOAD_FILE",
]

# Result columns whose values are never sent to the browser. Compared
# case-insensitively against the column name as returned by SQLite. The first
# three are the required set; the last two are the other secret columns in
# LedgerBrain's users / user_sessions tables.
MASKED_COLUMNS = {"plain_password", "hashed_password", "token", "password_hash", "session_token"}
MASK = "***"

_IST = ZoneInfo("Asia/Kolkata")


def connect_rw() -> sqlite3.Connection:
    """Read-write connection to LedgerBrain's DB (never creates the file)."""
    if not LEDGERBRAIN_DB:
        raise RuntimeError("LEDGERBRAIN_DB is not set")
    path = Path(LEDGERBRAIN_DB).resolve()
    if not path.exists():
        raise RuntimeError("LedgerBrain database file not found")
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=30, isolation_level=None)
    return conn


def log_statement(user_id: Optional[int], username: str, action: str, statement: str,
                  row_count: Optional[int] = None, error: Optional[str] = None) -> None:
    """Append one row to sql_audit_log. A logging failure must be loud in the
    server log but never mask the query result for the admin."""
    import logging
    try:
        with SessionLocal() as db:
            db.add(SqlAuditLog(
                user_id=user_id, username=username, action=action,
                statement=statement, row_count=row_count, error=error,
            ))
            db.commit()
    except Exception:
        logging.getLogger(__name__).exception("could not write sql_audit_log")


def validate_select(query: str) -> Optional[str]:
    """Return an error message if the statement is not allowed, else None."""
    q_upper = query.upper()
    if not q_upper.startswith("SELECT"):
        return "Only SELECT queries are allowed."
    for kw in FORBIDDEN_KEYWORDS:
        if kw in q_upper:
            return f"Forbidden keyword: {kw}"
    return None


def _cell(value):
    """JSON-safe cell: dates as DD/MM/YYYY, BLOBs summarised."""
    if hasattr(value, "strftime"):
        return value.strftime("%d/%m/%Y %H:%M") if hasattr(value, "hour") else value.strftime("%d/%m/%Y")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    return value


def run_select(query: str) -> dict:
    """Execute a validated SELECT (LIMIT 1000 appended) and return the same JSON
    shape LedgerBrain's panel returns, with sensitive columns masked."""
    conn = connect_rw()
    try:
        conn.execute("PRAGMA query_only=ON")
        cur = conn.execute(f"{query.rstrip(';')} LIMIT {ROW_LIMIT}")
        columns = [d[0] for d in cur.description or []]
        masked_idx = {i for i, c in enumerate(columns) if c.lower() in MASKED_COLUMNS}
        rows = []
        for raw in cur.fetchall():
            rows.append({
                col: (MASK if i in masked_idx and raw[i] is not None else _cell(raw[i]))
                for i, col in enumerate(columns)
            })
        return {"success": True, "columns": columns, "rows": rows, "row_count": len(rows)}
    finally:
        conn.close()


def wal_checkpoint() -> dict:
    conn = connect_rw()
    try:
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        busy, log, checkpointed = (row[0], row[1], row[2]) if row else (0, 0, 0)
        return {"ok": True, "busy": busy, "log": log, "checkpointed": checkpointed}
    finally:
        conn.close()


def vacuum() -> dict:
    conn = connect_rw()   # autocommit (isolation_level=None): VACUUM cannot run in a transaction
    try:
        conn.execute("VACUUM")
        return {"ok": True}
    finally:
        conn.close()


def recent_statements(limit: int = HISTORY_LIMIT) -> list:
    """Last `limit` logged statements, newest first, timestamps shown in IST as
    DD/MM/YYYY HH:MM:SS (the operator's timezone)."""
    with SessionLocal() as db:
        rows = db.query(SqlAuditLog).order_by(SqlAuditLog.id.desc()).limit(limit).all()
        out = []
        for r in rows:
            ts = r.ts
            if ts is not None and ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            out.append({
                "id": r.id,
                "ts": ts.astimezone(_IST).strftime("%d/%m/%Y %H:%M:%S") if ts else "",
                "username": r.username,
                "action": r.action,
                "statement": r.statement,
                "row_count": r.row_count,
                "error": r.error,
            })
        return out
