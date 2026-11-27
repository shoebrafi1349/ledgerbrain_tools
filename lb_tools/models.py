"""
lb_tools/models.py

Tables owned by LedgerBrain Tools. The four mis_* models are moved from
LedgerBrain's app/models.py. Users live in LedgerBrain's database, so every
user_id / created_by here is a plain Integer with NO foreign key and no
relationship(); usernames are resolved through lb_tools/auth.py's read-only
lookup.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text, text,
)
from sqlalchemy.orm import relationship

from lb_tools.db import Base


def _utcnow():
    return datetime.now(timezone.utc)


class MisReportRun(Base):
    """One triggered run of the MIS Automation pipeline (Daily Reco).

    The pipeline scrapes the Ascendum + AdvanceTrack portals and/or runs the
    pure-Python reconciliation, producing workbooks that are stored as BLOBs in
    MisReportFile. Runs execute in a background thread via a subprocess -- see
    lb_tools/daily_reco/runner.py. Desktop-bound (Selenium/Excel/Outlook), so on a dev
    box a run typically finishes with status="error" and a captured log.
    """
    __tablename__ = "mis_report_runs"

    id           = Column(Integer, primary_key=True, index=True)
    run_id       = Column(String(64), unique=True, index=True, nullable=False)   # uuid4 hex
    # LedgerBrain user id (no FK: users live in LedgerBrain's DB). NULL when unknown.
    user_id      = Column(Integer, nullable=True, index=True)
    run_type     = Column(String(16), nullable=False)   # "reco" | "scraper" | "both" | "email"
    steps        = Column(String(128), nullable=True)   # csv of reco step names, or "" for all
    status       = Column(String(16), nullable=False, default="running")  # running | success | error | cancelled
    started_at   = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    finished_at  = Column(DateTime(timezone=True), nullable=True)
    log_text     = Column(Text, nullable=True)          # captured stdout + stderr
    error        = Column(Text, nullable=True)          # short error message when status="error"
    summary_json = Column(Text, nullable=True)          # {kind: row_count, ...} as JSON

    # Cross-worker state (see lb_tools/daily_reco/runner.py) -- _progress/_procs
    # there are per-process dicts, so a /status poll or /cancel request landing
    # on a different process than the one running the subprocess needs a
    # DB-visible fallback/signal instead.
    progress_pct        = Column(Integer, default=0)
    progress_stage      = Column(String(128), nullable=True)
    cancel_requested_at = Column(DateTime(timezone=True), nullable=True)

    files = relationship(
        "MisReportFile",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="MisReportFile.id",
    )

    def __repr__(self):
        return f"<MisReportRun {self.run_id!r} type={self.run_type!r} status={self.status!r}>"


class MisReportFile(Base):
    """A single workbook produced by a MisReportRun, stored in the DB as a BLOB
    so results persist centrally."""
    __tablename__ = "mis_report_files"

    id         = Column(Integer, primary_key=True, index=True)
    run_id     = Column(String(64), ForeignKey("mis_report_runs.run_id"), nullable=False, index=True)
    kind       = Column(String(32), nullable=False)   # delivered | stats | missed | incoming
    filename   = Column(String(256), nullable=False)
    content    = Column(LargeBinary, nullable=False)  # raw .xlsx bytes
    size_bytes = Column(Integer, nullable=True)
    row_count  = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run = relationship("MisReportRun", back_populates="files")

    def __repr__(self):
        return f"<MisReportFile {self.filename!r} kind={self.kind!r} run={self.run_id!r}>"


class MisJobException(Base):
    """Admin-maintained list of AdvanceTrack Job IDs to exclude from every
    Daily Reco report (Status/Missed Delivery/Incoming). Read by
    lb_tools/daily_reco/runner.py and passed to the MIS reconciliation
    subprocess via the MIS_JOB_EXCEPTIONS env var."""
    __tablename__ = "mis_job_exceptions"

    id         = Column(Integer, primary_key=True, index=True)
    job_id     = Column(String(32), unique=True, nullable=False, index=True)
    note       = Column(String(256), nullable=True)
    created_by = Column(Integer, nullable=True)   # LedgerBrain user id, no FK
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)

    def __repr__(self):
        return f"<MisJobException job_id={self.job_id!r}>"


class MisReportRecipient(Base):
    """Admin-editable To/CC recipient for one of the 4 Daily Reco report emails
    (delivered | stats | missed | incoming). Read by
    lb_tools/daily_reco/runner.py and passed to the reco subprocess via the
    MIS_RECIPIENTS_JSON env var (see lb_tools/daily_reco/mis/reco_py/recipients.py)."""
    __tablename__ = "mis_report_recipients"

    id          = Column(Integer, primary_key=True, index=True)
    report_kind = Column(String(32), nullable=False, index=True)  # delivered | stats | missed | incoming
    role        = Column(String(8), nullable=False)               # "to" | "cc"
    name        = Column(String(128), nullable=True)
    email       = Column(String(256), nullable=False)
    active      = Column(Boolean, nullable=False, default=True)
    created_by  = Column(Integer, nullable=True)                  # LedgerBrain user id, no FK
    created_at  = Column(DateTime(timezone=True), default=_utcnow, nullable=False)

    def __repr__(self):
        return f"<MisReportRecipient {self.email!r} kind={self.report_kind!r} role={self.role!r}>"


class AppliedDataMigration(Base):
    """Marker rows for one-time data seeds (same table shape LedgerBrain uses)."""
    __tablename__ = "applied_data_migrations"

    key        = Column(String, primary_key=True)
    applied_at = Column(DateTime, server_default=text("CURRENT_TIMESTAMP"))


class SqlAuditLog(Base):
    """Append-only log of every statement run from the admin SQL panel
    (UPDATE/DELETE are blocked by triggers created in db.init_db)."""
    __tablename__ = "sql_audit_log"

    id        = Column(Integer, primary_key=True)
    ts        = Column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)
    user_id   = Column(Integer, nullable=True)
    username  = Column(String(64), nullable=False)
    action    = Column(String(32), nullable=False)   # select | wal_checkpoint | vacuum
    statement = Column(Text, nullable=False)
    row_count = Column(Integer, nullable=True)
    error     = Column(Text, nullable=True)
