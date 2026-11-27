import os


def read_exception_ids() -> set:
    """Reads the admin-maintained Job ID exclusion list, applied across all
    three reports (Status/Missed Delivery/Incoming). Maintained via the
    LedgerBrain UI (Reports page, admin-only) and stored in the
    mis_job_exceptions DB table -- runner.py reads it and passes it to this
    subprocess as the MIS_JOB_EXCEPTIONS env var (comma-separated Job IDs),
    since this process has no DB access of its own by design.

    Replaces the old approach of hand-editing column H of the
    "inconsitancy Reports" sheet in 4 Stats.xlsm."""
    raw = os.environ.get("MIS_JOB_EXCEPTIONS", "")
    return {x.strip() for x in raw.split(",") if x.strip()}
