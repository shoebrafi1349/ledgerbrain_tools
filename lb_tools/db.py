"""
lb_tools/db.py

SQLAlchemy engine + session factory for LedgerBrain Tools' OWN SQLite database
(env LB_TOOLS_DB, default ./lb_tools.db). WAL mode is enabled for safe
concurrent access, same as LedgerBrain's app/database.py.

LedgerBrain's database is a separate file and is NOT reached through this
engine: auth opens it read-only (lb_tools/auth.py) and the admin SQL panel opens
its own read-write connection (lb_tools/admin/sql_panel.py).
"""
import logging
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from lb_tools.config import LB_TOOLS_DB

DATABASE_URL = f"sqlite:///{Path(LB_TOOLS_DB).resolve().as_posix()}"

# check_same_thread=False is required for SQLite with FastAPI (async handlers
# and the background run thread use different threads).
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 30},
    echo=False,
)


@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency: one session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# One-time seed of the Daily Reco email distribution lists, carried over from
# LedgerBrain's app/db_migrations.py so a brand-new DB launches with the same
# lists. Guarded by applied_data_migrations so it only ever runs once -- after
# that admins edit recipients in the UI and the seed must not re-insert rows
# they deleted. If you are migrating existing data with
# migrate_from_ledgerbrain.py, run it BEFORE the first app start (or the script
# will refuse to mix its rows with the seeded ones; see its --help).
SEED_KEY = "mis_report_recipients_seed_20260731"

# (report_kind, role, name, email)
SEED_RECIPIENTS = [
    ("delivered", "to", "Dhaval Patel", "Dhaval.Patel@ascendum.com"),
    ("delivered", "cc", "Rajni Patel",  "Rajni.Patel@ascendum.com"),
    ("incoming", "to", "Dhaval Patel", "Dhaval.Patel@ascendum.com"),
    ("incoming", "cc", "Rajni Patel",  "Rajni.Patel@ascendum.com"),
    # Status ReCo -- recipients not yet decided; carried over as-is so the
    # report keeps working (draft-only) until the list is confirmed.
    ("stats", "to", "Bharti Mohanani",  "Bharti.Mohanani@ascendumkps.net"),
    ("stats", "to", "Smeet Mehta",       "Smeet.Mehta@ascendumkps.net"),
    ("stats", "to", "Ketan Pambhar",     "Ketan.Pambhar@ascendumkps.net"),
    ("stats", "to", "Manish Nakrani",    "Manish.Nakrani@ascendumkps.net"),
    ("stats", "to", "Reena Bhavsar",     "reena.bhavsar@ascendumkps.net"),
    ("stats", "to", "Mohit Soni",        "Mohit.Soni@ascendumkps.net"),
    ("stats", "to", "Satish Chhipa",     "Satish.Chhipa@ascendumkps.net"),
    ("stats", "to", "Mayur Patel",       "mayur.patel@ascendumkps.net"),
    ("stats", "to", "Priyank Bhavsar",   "Priyank.Bhavsar@ascendumkps.net"),
    ("stats", "to", "Rachana Shah",      "Rachana.Shah@ascendumkps.net"),
    ("stats", "to", "Atul Sangani",      "Atul.Sangani@ascendumkps.net"),
    ("stats", "to", "Jigar Patel",       "Jigar.Patel@ascendumkps.net"),
    ("stats", "to", "Jaini Zaveri",      "Jaini.Zaveri@ascendumkps.net"),
    ("stats", "to", "Amit Shingala",     "Amit.Shingala@ascendumkps.net"),
    ("stats", "to", "Bhavin Soni",       "Bhavin.Soni@ascendumkps.net"),
    ("stats", "to", "Karan Patel",       "Karan.Patel@ascendumkps.net"),
    ("stats", "to", "Maunesh Zaveri",    "maunesh.zaveri@ascendumkps.net"),
    ("stats", "to", "Parul Shah",        "parul.shah@ascendumkps.net"),
    ("stats", "to", "Pradeep Nainwani",  "pradeep.nainwani@ascendumkps.net"),
    ("stats", "to", "Biren Mewada",      "Biren.mewada@ascendumkps.net"),
    ("stats", "cc", "Dhaval Patel",      "Dhaval.Patel@ascendum.com"),
    ("stats", "cc", "Dipika Prajapati",  "dipika.prajapati@ascendumkps.net"),
    ("stats", "cc", "Urvish Mistry",     "Urvish.Mistry@ascendumkps.net"),
    ("stats", "cc", "Anil Patel",        "anil.patel@ascendumkps.net"),
    ("stats", "cc", "Dilip Toshniwal",   "Dilip.Toshniwal@ascendumkps.net"),
    ("stats", "cc", "Sanjay Pareek",     "sanjay.pareek@ascendumkps.net"),
    ("stats", "cc", "Rajni Patel",       "rajni.patel@ascendumkps.net"),
    # Missed Delivery -- live distribution list as supplied 2026-07-31.
    ("missed", "to", "Ketan Pambhar",     "ketan.pambhar@ascendumkps.net"),
    ("missed", "to", "Manish Nakrani",    "manish.nakrani@ascendumkps.net"),
    ("missed", "to", "Reena Bhavsar",     "reena.bhavsar@ascendumkps.net"),
    ("missed", "to", "Mohit Soni",        "mohit.soni@ascendumkps.net"),
    ("missed", "to", "Satish Chhipa",     "satish.chhipa@ascendumkps.net"),
    ("missed", "to", "Atul Sangani",      "atul.sangani@ascendumkps.net"),
    ("missed", "to", "Priyank Bhavsar",   "priyank.bhavsar@ascendumkps.net"),
    ("missed", "to", "Amit Shingala",     "amit.shingala@ascendumkps.net"),
    ("missed", "to", "Rachana Shah",      "rachana.shah@ascendumkps.net"),
    ("missed", "to", "Smeet Mehta",       "smeet.mehta@ascendumkps.net"),
    ("missed", "to", "Hiren Patel",       "hiren.patel@ascendumkps.net"),
    ("missed", "to", "Pruthvi Pancholi",  "pruthvi.pancholi@ascendumkps.net"),
    ("missed", "to", "Siddharth Prajapati", "siddharth.prajapati@ascendumkps.net"),
    ("missed", "to", "Parul Shah",        "parul.shah@ascendumkps.net"),
    ("missed", "to", "Pradeep Nainwani",  "pradeep.nainwani@ascendumkps.net"),
    ("missed", "to", "Bhavin Soni",       "bhavin.soni@ascendumkps.net"),
    ("missed", "to", "Karan Patel",       "kdpat@advancetrack.com"),
    ("missed", "to", "Jaini Zaveri",      "jaini.zaveri@ascendumkps.net"),
    ("missed", "cc", "Dhaval Patel",      "dhaval.patel@mail.ascendumkps.net"),
    ("missed", "cc", "Rajni Patel",       "rajni.patel@ascendum.com"),
    ("missed", "cc", "Dipika Prajapati",  "dipika.prajapati@ascendumkps.net"),
    ("missed", "cc", "Anil Patel",        "anil.patel@ascendumkps.net"),
    ("missed", "cc", "Dilip Toshniwal",   "dilip.toshniwal@ascendumkps.net"),
    ("missed", "cc", "Sanjay Pareek",     "sanjay.pareek@ascendumkps.net"),
    ("missed", "cc", "Urvish Mistry",     "urvish.mistry@ascendumkps.net"),
]


def init_db(seed: bool = True) -> None:
    """Create the schema (a fresh DB gets the final schema straight from the
    models, so none of LedgerBrain's ALTER TABLE migrations are needed), add the
    append-only triggers on the SQL audit log, and run the idempotent
    recipients seed (pass seed=False to skip it, as the migration script does)."""
    import lb_tools.models  # noqa: F401  (register tables on Base.metadata)
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        # sql_audit_log is append-only: refuse UPDATE and DELETE at the DB level.
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS sql_audit_log_no_update "
            "BEFORE UPDATE ON sql_audit_log "
            "BEGIN SELECT RAISE(ABORT, 'sql_audit_log is append-only'); END"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS sql_audit_log_no_delete "
            "BEFORE DELETE ON sql_audit_log "
            "BEGIN SELECT RAISE(ABORT, 'sql_audit_log is append-only'); END"
        ))

        if not seed:
            return

        # One-time recipients seed (guarded so it never re-inserts deleted rows).
        try:
            already = conn.execute(
                text("SELECT 1 FROM applied_data_migrations WHERE key = :k"), {"k": SEED_KEY}
            ).first()
            if not already:
                for kind, role, name, email in SEED_RECIPIENTS:
                    conn.execute(text(
                        "INSERT INTO mis_report_recipients "
                        "(report_kind, role, name, email, active, created_at) "
                        "VALUES (:kind, :role, :name, :email, 1, CURRENT_TIMESTAMP)"
                    ), {"kind": kind, "role": role, "name": name, "email": email})
                conn.execute(text(
                    "INSERT INTO applied_data_migrations (key) VALUES (:k)"
                ), {"k": SEED_KEY})
                logging.info("Seeded %s Daily Reco email recipient(s)", len(SEED_RECIPIENTS))
        except Exception as exc:
            logging.warning("mis_report_recipients seed skipped: %s", exc)
