import os

import pandas as pd


def find_by_partial(folder, partial, extensions=(".xlsx", ".xlsm"), exclude=()):
    """Returns the newest file in `folder` whose name contains `partial`
    (case-insensitive) and contains none of the `exclude` substrings.
    Files are located, never renamed, so the VBA pipeline's own in-place
    renames are left undisturbed. Returns None if nothing matches.

    `exclude` keeps generated output files (which often share a partial
    with their input, e.g. 'Miss') from being picked up as inputs."""
    if not os.path.isdir(folder):
        return None
    partial_low = partial.lower()
    exclude_low = [e.lower() for e in exclude]
    matches = []
    for name in os.listdir(folder):
        low = name.lower()
        if not low.endswith(tuple(extensions)):
            continue
        if partial_low not in low:
            continue
        if any(e in low for e in exclude_low):
            continue
        matches.append(os.path.join(folder, name))
    if not matches:
        return None
    matches.sort(key=os.path.getmtime)
    return matches[-1]


def load_sheet(path, sheet_name=0):
    return pd.read_excel(path, sheet_name=sheet_name)


def python_output_path(folder, base_name):
    r"""Builds `<folder>\<base_name>`. Used to previously insert a
    " (python)" suffix to keep these outputs from colliding with the old
    VBA-macro pipeline's own workbooks in the same folder; that pipeline has
    since been fully retired (see docs/claude/REPORTS.md), so the suffix no
    longer serves a purpose."""
    return os.path.join(folder, base_name)


def excel_serial_to_date(series):
    """Excel serial date -> pandas datetime. Excel epoch is 1899-12-30
    (accounting for Excel's fictitious 1900 leap year)."""
    return pd.Timestamp("1899-12-30") + pd.to_timedelta(
        pd.to_numeric(series, errors="coerce"), unit="D"
    )


def date_to_excel_serial(series):
    dt = pd.to_datetime(series, errors="coerce")
    return (dt - pd.Timestamp("1899-12-30")) // pd.Timedelta("1D")


def to_display_dates(df, serial_cols=("Approved Date", "Required Date")):
    """Returns a copy of `df` with date columns rendered as DD-MM-YYYY
    strings for email display: datetime columns are strftime'd, and the
    known serial-date columns are converted from Excel serials first."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%d-%m-%Y")
        elif col in serial_cols:
            out[col] = excel_serial_to_date(out[col]).dt.strftime("%d-%m-%Y")
    return out


def is_six_digit_id(value):
    """True when value is a plain 6-character job id with no separator
    characters - mirrors the VBA len=6 / no -,_,D,P,/ exclusions."""
    if value is None:
        return False
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return len(s) == 6 and s.isdigit()


def row_mask(df, predicate):
    """Boolean row mask from a per-row `predicate`, safe on an empty frame.

    `df[df.apply(predicate, axis=1)]` is a trap: on a zero-row frame pandas
    cannot infer a dtype from an empty apply result and hands back an
    object-dtype Series, so the subsequent `df[mask]` is read as *column*
    selection rather than row filtering and collapses the frame to 0 rows by
    0 columns -- every later `frame["Some Column"]` then raises KeyError.
    That is a real failure mode here, not a theoretical one: a Delivery
    Report for a non-working day loads with headers and no rows.

    Always returns a bool-dtype Series aligned to `df.index`, so an empty
    input yields an empty frame that keeps its columns.
    """
    if df.empty:
        return pd.Series([], dtype=bool, index=df.index)
    return df.apply(predicate, axis=1).astype(bool)
