"""
lb_tools/daily_reco/excel_view.py

Reads produced MIS workbooks back out of their stored MisReportFile.content
BLOB into display-ready data for the Daily Reco tabs. No new data is captured
at run time -- the per-team breakdowns already live as their own sheet in the
stored workbook (missed_delivery.py writes a "Summary" sheet, stats_reco.py
writes an "Inconsistency Count" sheet), so they can be read straight back with
pandas instead of requiring a runner/DB change.
"""
from __future__ import annotations

import io
import logging
import math

import pandas as pd

from lb_tools.models import MisReportFile, MisReportRun
from lb_tools.daily_reco.queries import _day_bounds, local_date_display
from lb_tools.dates import fmt_date

_log = logging.getLogger(__name__)

_NAN_STRINGS = {"nan", "nat", "none", "null", ""}

# The one "detail" sheet per kind that's meaningful to concatenate across
# several days -- Delivered/Incoming's sheet 0 is already a flat per-job
# list; Missed's is the "Missed" sheet (its other sheet, "Summary", is a
# per-team count, not per-job); Status has no single flat list in the
# original workbook, so "Reconcilation" (the mismatch list) stands in for it
# -- the "Inconsistency Count" team matrix stays today-only (see
# router_pages.py::_build_range_tabs).
_PRIMARY_SHEET = {
    "delivered": 0,
    "incoming":  0,
    "returned":  0,
    "missed":    "Missed",
    "stats":     "Reconcilation",
}


def _format_date_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Formats every datetime64 column as a DD/MM/YYYY string, matching the
    app-wide date convention (see fmt_date). Applied to each file's frame
    individually in combined_frame(), before concatenation -- pd.concat can
    silently degrade a datetime64 column to plain "object" dtype when frames
    from different days disagree on precision (datetime64[us] vs [ns]) or one
    file's column is all-NaT, and once that happens the dtype check below
    stops recognising the column at all, leaking raw ISO timestamps
    ("2026-07-02 00:00:00") into the UI instead of DD/MM/YYYY."""
    df = df.copy()
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].apply(fmt_date)
    return df


def _clean_records(df: pd.DataFrame) -> list[dict]:
    """Format datetime columns as DD/MM/YYYY and blank out NaN-ish values,
    matching the app-wide date convention (see fmt_date)."""
    df = _format_date_columns(df)

    records = []
    for row in df.to_dict("records"):
        cleaned = {}
        for k, v in row.items():
            if v is None:
                cleaned[k] = ""
            elif isinstance(v, float) and math.isnan(v):
                cleaned[k] = ""
            elif str(v).strip().lower() in _NAN_STRINGS:
                cleaned[k] = ""
            else:
                cleaned[k] = v
        records.append(cleaned)
    return records


def read_sheet_records(content: bytes, sheet_name=0, header=0, max_rows=300) -> dict | None:
    """Read one sheet of a stored workbook into {columns, rows, total, truncated}.
    Returns None if the sheet/content can't be read (corrupt file, wrong name)."""
    try:
        df = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name, header=header, engine="openpyxl")
    except Exception as e:
        _log.warning("Could not read sheet %r from stored workbook: %s", sheet_name, e)
        return None

    total = len(df)
    truncated = total > max_rows
    records = _clean_records(df.head(max_rows))
    return {
        "columns":   [str(c) for c in df.columns],
        "rows":      records,
        "total":     total,
        "truncated": truncated,
    }


def read_team_summary(content: bytes) -> list[dict]:
    """Missed Delivery's per-team 'Summary' sheet (Team, No. of Jobs). Header
    sits on Excel row 2 (header=1) because a merged title banner occupies row 1."""
    data = read_sheet_records(content, sheet_name="Summary", header=1, max_rows=1000)
    if not data:
        return []
    rows = data["rows"]
    rows.sort(key=lambda r: -(r.get("No. of Jobs") or 0))
    return rows


def read_incons(content: bytes) -> dict | None:
    """Status's per-team 'Inconsistency Count' matrix. Same header=1 offset
    (a merged title banner occupies row 1) -- last row is the 'Total' footer."""
    return read_sheet_records(content, sheet_name="Inconsistency Count", header=1, max_rows=1000)


def read_team_counts(content: bytes, sheet_name=0, header=0, team_col="Team") -> dict:
    """Generic {team: count} from any stored workbook that has a literal
    Team column -- Delivered and Incoming both carry one directly (Delivered
    from the raw scrape, Incoming resolved at generation time via the
    Responsible/Sections Responsible roster lookup)."""
    try:
        df = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name, header=header, engine="openpyxl")
    except Exception as e:
        _log.warning("Could not read workbook for team counts: %s", e)
        return {}
    if team_col not in df.columns:
        return {}
    s = df[df[team_col].notna()]
    s = s[s[team_col].astype(str).str.strip().str.lower() != "nan"]
    if s.empty:
        return {}
    return s.groupby(s[team_col].astype(str)).size().to_dict()


def _team_counts_for_file(f: MisReportFile) -> dict:
    """Per-kind team-count extraction -- each report kind stores its team
    breakdown differently (Missed: a dedicated Summary sheet; Status: the
    Inconsistency Count matrix, one row per team across several category
    columns; Delivered/Incoming: a literal Team column on the detail sheet)."""
    if f.kind == "missed":
        return {
            row["Team"]: row.get("No. of Jobs") or 0
            for row in read_team_summary(f.content)
            if row.get("Team") not in ("", None)
        }
    if f.kind == "stats":
        data = read_incons(f.content)
        if not data:
            return {}
        totals = {}
        for row in data["rows"]:
            team = row.get("Team")
            if not team or str(team).strip().lower() == "total":
                continue
            totals[team] = sum(v for k, v in row.items() if k != "Team" and isinstance(v, (int, float)))
        return totals
    return read_team_counts(f.content, sheet_name=0)


def monthly_majority_team(db, kind: str, start, end) -> str | None:
    """Sums each day's per-team breakdown across the range (see
    _team_counts_for_file) and returns the team with the highest cumulative
    count for that report kind, or None if no team data exists yet."""
    files = (
        db.query(MisReportFile)
        .join(MisReportRun, MisReportFile.run_id == MisReportRun.run_id)
        .filter(
            MisReportFile.kind == kind,
            MisReportRun.status == "success",
            MisReportRun.started_at >= start,
            MisReportRun.started_at < end,
        )
        .all()
    )
    totals: dict = {}
    for f in files:
        for team, count in _team_counts_for_file(f).items():
            totals[team] = totals.get(team, 0) + count
    if not totals:
        return None
    return max(totals.items(), key=lambda kv: kv[1])[0]


def todays_files(db) -> dict:
    """Latest MisReportFile per kind among today's successful runs.
    Returns {kind: MisReportFile|None} for the 4 known kinds."""
    from datetime import datetime, timezone
    today_start, tomorrow_start, _ = _day_bounds(datetime.now(timezone.utc))

    files = (
        db.query(MisReportFile)
        .join(MisReportRun, MisReportFile.run_id == MisReportRun.run_id)
        .filter(
            MisReportRun.status == "success",
            MisReportRun.started_at >= today_start,
            MisReportRun.started_at < tomorrow_start,
        )
        .order_by(MisReportFile.created_at.asc())
        .all()
    )
    latest: dict = {}
    for f in files:
        latest[f.kind] = f  # later files overwrite earlier ones -> latest wins
    return {
        "delivered": latest.get("delivered"),
        "stats":     latest.get("stats"),
        "missed":    latest.get("missed"),
        "incoming":  latest.get("incoming"),
        "returned":  latest.get("returned"),
    }


def range_files(db, kind: str, start, end) -> list[MisReportFile]:
    """Every successful MisReportFile for one report kind within [start, end),
    oldest first -- the building block for browsing/exporting a custom date
    range instead of just today (see router_pages.py::_build_range_tabs)."""
    return (
        db.query(MisReportFile)
        .join(MisReportRun, MisReportFile.run_id == MisReportRun.run_id)
        .filter(
            MisReportFile.kind == kind,
            MisReportRun.status == "success",
            MisReportRun.started_at >= start,
            MisReportRun.started_at < end,
        )
        .order_by(MisReportRun.started_at.asc())
        .all()
    )


def combined_frame(files: list[MisReportFile]):
    """Concatenates each file's canonical detail sheet (_PRIMARY_SHEET) into
    one DataFrame with a leading "Report Date" column, oldest first. Both the
    range tab's table view and its Excel export read through this single
    function so the two always show identical rows. Returns None if none of
    the files could be read."""
    frames = []
    for f in files:
        sheet = _PRIMARY_SHEET.get(f.kind, 0)
        try:
            df = pd.read_excel(io.BytesIO(f.content), sheet_name=sheet, header=0, engine="openpyxl")
        except Exception as e:
            _log.warning("Could not read %r sheet from file %s (kind=%s): %s", sheet, f.id, f.kind, e)
            continue
        # Format dates to DD/MM/YYYY strings per-file, before concatenation
        # -- see _format_date_columns's docstring for why this must happen
        # here and not after pd.concat.
        df = _format_date_columns(df)
        df.insert(0, "Report Date", local_date_display(f.run.started_at) if f.run else "")
        frames.append(df)
    if not frames:
        return None
    return pd.concat(frames, ignore_index=True, sort=False)


def combined_table(files: list[MisReportFile], max_rows=500) -> dict | None:
    """Display-ready {columns, rows, total, truncated} for a combined date
    range -- the range-mode equivalent of read_sheet_records for a single
    day's file."""
    df = combined_frame(files)
    if df is None:
        return None
    total = len(df)
    truncated = total > max_rows
    return {
        "columns":   [str(c) for c in df.columns],
        "rows":      _clean_records(df.head(max_rows)),
        "total":     total,
        "truncated": truncated,
    }
