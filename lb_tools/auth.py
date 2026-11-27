"""
lb_tools/auth.py

Shared auth with LedgerBrain. There is NO login page here: LedgerBrain issues
the `access_token` cookie (HS256 JWT) and this app only verifies it.

Mirrors LedgerBrain's app/auth.py:
  - cookie name `access_token`, read as-is (LedgerBrain stores the bare JWT,
    there is no "Bearer " prefix handling in its decoder, so none here)
  - decode HS256 with REVIEW_SECRET_KEY (shared secret), `sub` = user id,
    `tv` = token_version
  - the user is looked up on EVERY request and must exist, be active, and have
    a token_version equal to the token's `tv` (so disabling a user or
    invalidating sessions in LedgerBrain takes effect here immediately)
  - require_manager passes ELEVATED_ROLES, require_admin passes role "admin"

The lookup goes to LedgerBrain's SQLite DB (env LEDGERBRAIN_DB) over a SEPARATE
READ-ONLY connection (sqlite URI mode=ro). This app never writes to it through
this module. (Only the admin SQL panel opens that DB read-write, separately.)
"""
import logging
import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from jose import ExpiredSignatureError, JWTError, jwt
from pydantic import BaseModel

from lb_tools.config import ALGORITHM, LEDGERBRAIN_DB, SECRET_KEY

_log = logging.getLogger(__name__)

# Roles that can access elevated features. Copied from LedgerBrain's
# app/auth.py ELEVATED_ROLES -- keep in sync if LedgerBrain's set changes.
ELEVATED_ROLES = {"admin", "senior_manager", "manager", "team_leader", "team_coach"}


class User(BaseModel):
    id:         int
    username:   str
    role:       str
    team_id:    Optional[int] = None
    first_name: Optional[str] = None
    last_name:  Optional[str] = None
    token_version: int = 0


# -- Read-only access to LedgerBrain's DB ----------------------------------

def ro_connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Open LedgerBrain's DB read-only (mode=ro). Raises if LEDGERBRAIN_DB is
    unset or the file is missing -- mode=ro never creates a database."""
    path = db_path or LEDGERBRAIN_DB
    if not path:
        raise RuntimeError("LEDGERBRAIN_DB is not set")
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    # Belt and braces on top of mode=ro: refuse writes on this connection.
    conn.execute("PRAGMA query_only=ON")
    return conn


def _fetch_user_row(user_id: int, active_only: bool = True):
    conn = ro_connect()
    try:
        sql = ("SELECT id, username, role, is_active, token_version, team_id, "
               "first_name, last_name FROM users WHERE id = ?")
        if active_only:
            sql += " AND is_active = 1"
        return conn.execute(sql, (user_id,)).fetchone()
    finally:
        conn.close()


def lookup_username(user_id: int) -> Optional[str]:
    """Username for a LedgerBrain user id (any state), or None if not found or
    LedgerBrain's DB is unreachable. Used where templates show who ran what."""
    try:
        row = _fetch_user_row(user_id, active_only=False)
        return row["username"] if row else None
    except Exception as exc:
        _log.warning("username lookup failed: %s", exc)
        return None


def first_active_admin_id() -> Optional[int]:
    """Lowest-id active admin in LedgerBrain -- the scheduled run is attributed
    to this user. None if there is none or the DB is unreachable."""
    try:
        conn = ro_connect()
        try:
            row = conn.execute(
                "SELECT id FROM users WHERE role = 'admin' AND is_active = 1 "
                "ORDER BY id LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        return row["id"] if row else None
    except Exception as exc:
        _log.warning("admin lookup failed: %s", exc)
        return None


# -- Token + user dependencies ---------------------------------------------

def decode_token(token: str) -> dict:
    """Decode and return the JWT payload. Raises HTTP 401 on any failure."""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired -- please log in again",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(request: Request) -> User:
    """FastAPI dependency. Reads LedgerBrain's JWT from the access_token cookie,
    verifies it, then fetches the user (read-only) from LedgerBrain's database.
    The per-request DB lookup is intentional: disabling a user in LedgerBrain
    takes effect immediately, even if their token has not expired."""
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    payload = decode_token(token)
    user_id = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )

    try:
        row = _fetch_user_row(uid)
    except Exception as exc:
        # Fail closed: if LedgerBrain's DB cannot be read, nobody gets in.
        _log.error("auth lookup failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication database unavailable",
        )

    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account disabled",
        )

    if payload.get("tv", 0) != (row["token_version"] or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated -- please log in again",
        )

    return User(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        team_id=row["team_id"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        token_version=row["token_version"] or 0,
    )


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user


def require_manager(user: User = Depends(get_current_user)) -> User:
    if user.role not in ELEVATED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access restricted",
        )
    return user
