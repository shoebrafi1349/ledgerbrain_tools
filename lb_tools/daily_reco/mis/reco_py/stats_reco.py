import os

import pandas as pd

from .formatting import (
    BORDER,
    CENTER,
    HEADER_FILL,
    HEADER_FONT,
    TOTAL_FILL,
    TOTAL_FONT,
    autofit,
    format_date_columns,
    merge_title,
    style_table,
)
from .io_utils import find_by_partial, load_sheet, python_output_path, row_mask
from .recipients import read_recipients

TO = (
    "Bharti.Mohanani@ascendumkps.net; Smeet.Mehta@ascendumkps.net; "
    "Ketan.Pambhar@ascendumkps.net; Manish.Nakrani@ascendumkps.net; "
    "reena.bhavsar@ascendumkps.net; Mohit.Soni@ascendumkps.net; "
    "Satish.Chhipa@ascendumkps.net; mayur.patel@ascendumkps.net; "
    "Priyank.Bhavsar@ascendumkps.net; Rachana.Shah@ascendumkps.net; "
    "Atul.Sangani@ascendumkps.net; Jigar.Patel@ascendumkps.net; "
    "Jaini.Zaveri@ascendumkps.net; Amit.Shingala@ascendumkps.net; "
    "Bhavin.Soni@ascendumkps.net; Karan.Patel@ascendumkps.net; "
    "maunesh.zaveri@ascendumkps.net; parul.shah@ascendumkps.net; "
    "pradeep.nainwani@ascendumkps.net; Biren.mewada@ascendumkps.net"
)
CC = (
    "Dhaval.Patel@ascendum.com; dipika.prajapati@ascendumkps.net; "
    "Urvish.Mistry@ascendumkps.net; anil.patel@ascendumkps.net; "
    "Dilip.Toshniwal@ascendumkps.net; sanjay.pareek@ascendumkps.net; "
    "rajni.patel@ascendumkps.net"
)
SUBJECT = "AT portal Status ReCo with Account App"

# Account-app status -> set of AT portal statuses that count as a mismatch.
STATUS_MISMATCH_PAIRS = {
    "in progress": {"rework hold", "hold"},
    "on hold": {"assigned", "unassigned", "in progress", "under review", "under re qc"},
    "pending allocation": {"rework hold", "hold", "in progress", "under re qc", "under review"},
    "outgoing": {"assigned", "rework hold", "hold", "unassigned", "in progress", "under review", "under re qc"},
    "returned from hold": {"rework hold", "hold", "unassigned"},
}

AT_COLS = [
    "Team", "JobId", "Incoming Date", "Service", "Status", "Hours", "Client Name",
    "Firm", "Schedule Date", "Due Date", "Associate", "First Reviewer", "Final Reviewer", "Payslip",
]

MYJOBS_COLS = [
    "Job ID", "Job", "Approved Date", "Required Date", "Budget", "Job Type", "Customer",
    "Department", "Customer Responsible", "Client", "Status", "Responsible",
    "Sections Responsible", "Recurring",
]


def _norm_id(v):
    s = str(v).strip()
    return s[:-2] if s.endswith(".0") else s


def _is_six_digit(jid):
    return len(jid) == 6 and jid.isdigit()


def build_status_reco(config, exception_ids=None, today=None):
    """4 Stats.xlsm::Check_it net result: a 4-sheet workbook
    (Reconcilation, Not available in Acc app, Not available in AT Portal,
    Inconsistency Count).

    The original VBA had a column-alignment quirk that made Conversion-job
    rows never match the AT (My Jobs) lookup, so every clean Conversion job
    counted as "not available in AT Portal" regardless of whether it
    actually was -- ~78 of 91 rows on a typical day were false positives.
    That quirk was deliberately reproduced here at first for VBA parity, but
    it manufactures real false positives daily, so nat_keep now runs the
    same myjobs_ids lookup for Conversion rows as it does for Track rows.
    """
    exception_ids = exception_ids or set()
    today = pd.Timestamp(today or config.today_date_dt).normalize()

    folder = config.today_stats_day_folder()

    myjobs = load_sheet(find_by_partial(folder, "My Jobs"), "Sheet1")
    track = load_sheet(find_by_partial(folder, "Track"), "Tracker Job")
    conv = load_sheet(find_by_partial(folder, "Conversion"), "Conversion Job")
    user_list = load_sheet(find_by_partial(folder, "User_List"), "Miles-Behaviour Report")

    name_team = dict(zip(user_list["Name"].astype(str).str.strip(), user_list["Team"]))

    # --- Pre-filter My Jobs: drop Recurring/Dedicated job types & exceptions.
    myjobs = myjobs.copy()
    myjobs["jid"] = myjobs["Job ID"].map(_norm_id)

    def mj_keep(r):
        jt = str(r["Job Type"])
        typ = jt.split(" ")[0] if " " in jt else jt
        if "recurring" in jt.lower():
            return False
        if typ == "Dedicated":
            return False
        if r["jid"] in exception_ids:
            return False
        return True

    myjobs = myjobs[row_mask(myjobs, mj_keep)].copy()

    # --- AT status/membership from TRACK ONLY (Conversion never matches).
    track = track.copy()
    track["jid"] = track["JobId"].map(_norm_id)
    at_status, at_team = {}, {}
    for _, r in track.iterrows():
        j = r["jid"]
        if j not in at_status:
            at_status[j] = r["Status"]
            at_team[j] = r["Team"]

    myjobs["AT"] = myjobs["jid"].map(at_status)
    myjobs_ids = set(myjobs["jid"])

    def team_for_responsible(resp, sections):
        t = name_team.get(str(resp).strip())
        if t is not None and str(t) != "nan":
            return t
        t2 = name_team.get(str(sections).strip())
        if t2 is not None and str(t2) != "nan":
            return t2
        return "N/A"

    # ================= Reconcilation =================
    def is_mismatch(r):
        at_s = r["AT"]
        if pd.isna(at_s):
            return False
        acc = str(r["Status"]).strip().lower()
        return acc in STATUS_MISMATCH_PAIRS and str(at_s).strip().lower() in STATUS_MISMATCH_PAIRS[acc]

    recon_src = myjobs[row_mask(myjobs, is_mismatch)].copy()

    def recon_team(r):
        t = at_team.get(r["jid"])
        if pd.notna(t) and str(t).strip():
            return t
        return name_team.get(str(r["Responsible"]).strip(), "N/A")

    recon = pd.DataFrame()
    recon["Teams"] = recon_src.apply(recon_team, axis=1)
    for c in [c for c in MYJOBS_COLS if c != "Status"]:
        recon[c] = recon_src[c].values
    recon["AT Portal Status"] = recon_src["AT"].values
    recon["Account app status"] = recon_src["Status"].values

    # ================= Not available in Acc app =================
    # My Jobs rows not in AT (Track), approved on/before today-2-WK. Conversion
    # jobs are excluded here too: the "AT" column only ever comes from Track
    # (conversion jobs are never in it by design -- see "Not available in AT
    # Portal" above), so a My Jobs row that's actually a conversion job would
    # always show AT=NaN and get flagged here regardless of its real status.
    wk = 2 if today.weekday() == 0 else 0  # Monday == 0
    cutoff_serial = int(
        (today - pd.Timedelta(days=2 + wk) - pd.Timestamp("1899-12-30")) // pd.Timedelta("1D")
    )
    conv_ids = set(conv["JobID"].map(_norm_id))
    naa_src = myjobs[myjobs["AT"].isna() & ~myjobs["jid"].isin(conv_ids)].copy()
    naa_src = naa_src[pd.to_numeric(naa_src["Approved Date"], errors="coerce") <= cutoff_serial]

    naa = pd.DataFrame()
    naa["Teams"] = naa_src.apply(
        lambda r: team_for_responsible(r["Responsible"], r["Sections Responsible"]), axis=1
    )
    for c in MYJOBS_COLS:
        naa[c] = naa_src[c].values

    # ================= Not available in AT Portal =================
    conv2 = conv.rename(columns={"JobID": "JobId", "Schedule date": "Schedule Date"})
    for c in AT_COLS:
        if c not in conv2.columns:
            conv2[c] = pd.NA
    at = pd.concat([track[AT_COLS], conv2[AT_COLS]], ignore_index=True)
    at["jid"] = at["JobId"].map(_norm_id)

    def nat_keep(r):
        j = r["jid"]
        if j in myjobs_ids:
            return False
        if any(ch in j for ch in ("-", "_", "/")):
            return False
        if "p" in j.lower():
            return False
        if not _is_six_digit(j):
            return False
        firm = str(r["Firm"])
        if "SSL Group (UK) Limited" in firm:
            return False
        if "hold" in str(r["Status"]).lower() and "Factotum" in firm:
            return False
        return True

    nat_src = at[row_mask(at, nat_keep)].drop_duplicates(subset=["jid"]).copy()
    nat = pd.DataFrame()
    nat["Priority"] = [pd.NA] * len(nat_src)
    for c in AT_COLS:
        nat[c] = nat_src[c].values

    # ================= Inconsistency Count =================
    delivered_counts = _delivered_team_counts(config)
    incons = _build_incons_count(recon, naa, nat, delivered_counts, today)

    # --- Write workbook ---
    out_base = f"AT portal Status ReCo with Account App {os.path.basename(folder)}.xlsx"
    out_path = python_output_path(folder, out_base)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        incons.to_excel(writer, index=False, sheet_name="Inconsistency Count")
        nat.to_excel(writer, index=False, sheet_name="Not available in AT Portal")
        naa.to_excel(writer, index=False, sheet_name="Not available in Acc app")
        recon.to_excel(writer, index=False, sheet_name="Reconcilation")

        sheets = writer.sheets
        style_table(sheets["Reconcilation"], len(recon) + 1, recon.shape[1])
        style_table(sheets["Not available in Acc app"], len(naa) + 1, naa.shape[1])
        style_table(sheets["Not available in AT Portal"], len(nat) + 1, nat.shape[1])
        _style_incons(sheets["Inconsistency Count"], incons)

        format_date_columns(sheets["Reconcilation"], recon)
        format_date_columns(sheets["Not available in Acc app"], naa)
        format_date_columns(sheets["Not available in AT Portal"], nat)

    to, cc = read_recipients("stats", TO, CC)
    return {
        "output_path": out_path,
        "counts": {"reconcilation": len(recon), "not_in_acc": len(naa), "not_in_at": len(nat)},
        "incons": incons,
        "naa": naa,
        "draft": {
            "to": to,
            "cc": cc,
            "subject": SUBJECT,
            "html_body": None,  # filled by entry point using html_table(incons) + html_table(naa)
            "attachment_path": out_path,
        },
    }


def _style_incons(ws, incons):
    """Styles the tidy Inconsistency Count matrix: a merged title banner,
    the standard header, and an emphasized Total footer row."""
    n_cols = incons.shape[1]
    n_rows = len(incons)

    # Insert a merged title banner above the header.
    ws.insert_rows(1)
    merge_title(ws, 1, n_cols, 1, "Inconsistency Count by Team")

    # Header is now row 2; style header + borders over the whole matrix.
    for c in range(1, n_cols + 1):
        cell = ws.cell(row=2, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
    for r in range(2, n_rows + 3):  # header + data + total
        for c in range(1, n_cols + 1):
            ws.cell(row=r, column=c).border = BORDER

    # Emphasize the Total footer row (last data row).
    total_row = n_rows + 2
    for c in range(1, n_cols + 1):
        cell = ws.cell(row=total_row, column=c)
        cell.fill = TOTAL_FILL
        cell.font = TOTAL_FONT

    ws.freeze_panes = "A3"
    autofit(ws)


def _delivered_team_counts(config):
    """Per-team counts from the Delivered ReCo output, if present (prefers
    the python output, falls back to the VBA output). Returns {} if none."""
    folder = config.yesterday_delivered_day_folder()
    path = find_by_partial(
        folder, "Account App Delivered ReCo",
    )
    if not path:
        return {}
    df = load_sheet(path, "Delivery Report")
    if "Team" not in df.columns:
        return {}
    return df.dropna(subset=["Team"]).groupby("Team").size().to_dict()


def _team_counts(df, team_col):
    s = df.dropna(subset=[team_col]).copy()
    s = s[s[team_col].astype(str).str.strip() != ""]
    return s.groupby(s[team_col].astype(str)).size().to_dict()


def _team_sort_key(team):
    """Natural order: 'Team 9' -> 9, 'Team 16' -> 16, others last."""
    s = str(team)
    digits = "".join(ch for ch in s if ch.isdigit())
    return (0, int(digits)) if digits else (1, s)


def _build_incons_count(recon, naa, nat, delivered_counts, today):
    """Tidy per-team inconsistency matrix (one row per team, one column per
    category, plus Total). Cleaner than the VBA's side-by-side blocks while
    carrying the same counts."""
    categories = {
        "Not available in AT Portal": _team_counts(nat, "Team"),
        "Status Reconciliation": _team_counts(recon, "Teams"),
        "Delivered": {str(k): v for k, v in delivered_counts.items()},
        "Not available in Acc app": _team_counts(naa, "Teams"),
    }

    all_teams = set()
    for m in categories.values():
        all_teams.update(m.keys())
    teams = sorted(all_teams, key=_team_sort_key)

    rows = []
    for t in teams:
        row = {"Team": t}
        total = 0
        for cat, m in categories.items():
            v = int(m.get(t, 0))
            row[cat] = v
            total += v
        row["Total Inconsistencies"] = total
        rows.append(row)

    out = pd.DataFrame(rows, columns=[
        "Team", "Not available in AT Portal", "Status Reconciliation",
        "Delivered", "Not available in Acc app", "Total Inconsistencies",
    ])

    # Grand-total footer row.
    if not out.empty:
        totals = {"Team": "Total"}
        for cat in ["Not available in AT Portal", "Status Reconciliation",
                    "Delivered", "Not available in Acc app", "Total Inconsistencies"]:
            totals[cat] = int(out[cat].sum())
        out = pd.concat([out, pd.DataFrame([totals])], ignore_index=True)

    return out
