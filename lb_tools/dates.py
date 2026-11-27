"""
lb_tools/dates.py

Date formatting helper. All user-facing dates display as DD/MM/YYYY -- never
ISO. Copied from LedgerBrain's app/utils/dataframe_utils.py (fmt_date only).
"""
import pandas as pd


def fmt_date(value) -> str:
    """
    Format any date/datetime value as DD/MM/YYYY.
    Returns empty string for null/invalid values.
    Never returns ISO format strings.
    Handles: None, pd.NaT, pd.Timestamp, numpy datetime64,
             Python datetime/date, ISO strings, and other pd-parseable strings.
    """
    if value is None:
        return ""
    import numpy as np
    from datetime import datetime, date as _date

    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass

    try:
        if isinstance(value, np.datetime64):
            ts = pd.Timestamp(value)
            return "" if pd.isna(ts) else ts.strftime("%d/%m/%Y")

        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped.lower() in ("nan", "nat", "none"):
                return ""
            parsed = pd.to_datetime(stripped, errors="coerce")
            return "" if pd.isna(parsed) else parsed.strftime("%d/%m/%Y")

        if isinstance(value, (datetime, _date)):
            return value.strftime("%d/%m/%Y")

        parsed = pd.to_datetime(value, errors="coerce")
        if pd.isna(parsed):
            return ""
        return parsed.strftime("%d/%m/%Y")
    except Exception:
        return ""
