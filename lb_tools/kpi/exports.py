"""Excel workbooks (openpyxl). Callers pass only codes the viewer may see; nothing here widens the list."""
import io
import re
from datetime import datetime, timedelta, timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from . import data, explain
from .fmt import MONTH, ROLE_LABEL, fmt_value, mlong, mshort

IST = timezone(timedelta(hours=5, minutes=30))
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")


def today():
    return datetime.now(IST).strftime("%d/%m/%Y")


def file_name(scope, month):
    scope = re.sub(r"[^A-Za-z0-9]+", "", scope.title()) or "Scope"
    return f"KPI_{scope}_{MONTH[month[5:]]}{month[:4]}.xlsx"


def _head(ws, row):
    for c in ws[row]:
        if c.value is not None:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = HEAD_FILL
            c.alignment = Alignment(wrap_text=True, vertical="center")


def _title(ws, text):
    ws.append([text])
    ws["A1"].font = Font(bold=True, size=12, color="1F4E78")


def _sheet_name(wb, text):
    base = re.sub(r"[\[\]:*?/\\]", " ", text).strip()[:28] or "Sheet"
    name, i = base, 2
    while name in wb.sheetnames:
        name = f"{base[:25]} {i}"
        i += 1
    return name


def people_sheet(ws, rows, title):
    """One row per person: score, band, status, actual and rating per parameter. rows from data.people()."""
    _title(ws, f"{title}  generated {today()}")
    head = ["Name", "Role", "Work", "Team", "TL", "Manager", "Status", "Score", "Band"]
    for k in explain.ORDER:
        head += [explain.LABEL[k] + " actual", explain.LABEL[k] + " rating"]
    ws.append(head)
    _head(ws, 2)
    for r in rows:
        line = [r["name"], ROLE_LABEL[r["role"]], "Ad hoc" if r["card"] == "adhoc" else "FT", r["team"], r["tl_name"] or "",
                r["mgr_name"] or "", r["status"], round(r["score"], 2) if r["score"] is not None else None, r["band"] or ""]
        for k in explain.ORDER:
            rating, val = r["pvals"].get(k, (None, None))
            line += [fmt_value(k, val) if val is not None else "", round(rating, 2) if rating is not None else None]
        ws.append(line)
    ws.freeze_panes = "B3"
    for i, w in enumerate([26, 13, 9, 10, 22, 22, 12, 8, 18] + [14, 10] * len(explain.ORDER), start=1):
        ws.column_dimensions[ws.cell(row=2, column=i).column_letter].width = w


def _order(rows, codes):
    by = {r["code"]: r for r in rows}
    return [by[c] for c in codes if c in by]


def _save(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def people_workbook(month, codes, title):
    """codes: ordered list, already restricted to visible people."""
    rows, _ = data.people(month, set(codes))
    wb = Workbook()
    ws = wb.active
    ws.title = "People"
    people_sheet(ws, _order(rows, codes), f"KPI scorecards {mlong(month)} ({title})")
    return _save(wb)


def all_months_workbook(months, codes):
    wb = Workbook()
    wb.remove(wb.active)
    for mo in months:
        rows, _ = data.people(mo, set(codes))
        rows.sort(key=lambda r: (r["team"], r["name"]))
        ws = wb.create_sheet(_sheet_name(wb, mshort(mo)))
        people_sheet(ws, rows, f"KPI scorecards {mlong(mo)} (everyone you can see)")
    return _save(wb)


def person_workbook(code, month, meta):
    d = data.person(code)
    p = d["person"]
    cur = next(x for x in d["months"] if x["month"] == month)
    params = sorted(d["params"].get(month, []), key=lambda x: explain.ORDER.index(x["param"]))
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    _title(ws, f"KPI scorecard {p['name']} {mlong(month)}  generated {today()}")
    ws.append(["Role (scored as)", ROLE_LABEL[cur["role"]]])
    ws.append(["Work", "Ad hoc" if cur["card"] == "adhoc" else "FT"])
    ws.append(["Team", cur["team"]])
    ws.append(["Month score (out of 5)", round(cur["score"], 2) if cur["score"] is not None else None])
    ws.append(["Band", cur["band"] or ""])
    ws.append(["Status", cur["status"]])
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=1):
        row[0].font = Font(bold=True)
    ws.append([])
    ws.append(["#", "Parameter", "Weight", "Actual", "Rating", "Rating x weight", "Note"])
    _head(ws, ws.max_row)
    for x in params:
        has = x["rating"] is not None
        ws.append([explain.NUMBER[x["param"]], explain.LABEL[x["param"]], f"{x['weight'] * 100:.0f}%",
                   fmt_value(x["param"], x["value"], x["band_text"]) if has else "",
                   round(x["rating"], 2) if has else None,
                   round(x["contribution"], 2) if x["contribution"] is not None else None,
                   (x["band_text"] or "") if has else (x["why"] or "no data")])
    for col, w in zip("ABCDEFG", [24, 34, 9, 26, 9, 15, 60]):
        ws.column_dimensions[col].width = w
    tr = wb.create_sheet("Trend")
    tr.append(["Month", "Score", "Band", "Status"])
    _head(tr, 1)
    by = {x["month"]: x for x in d["months"]}
    for k in meta["months"]:
        x = by.get(k)
        tr.append([mlong(k), round(x["score"], 2) if x and x["score"] is not None else None,
                   (x["band"] or "") if x else "", x["status"] if x else "No record"])
    for col, w in zip("ABCD", [18, 9, 20, 16]):
        tr.column_dimensions[col].width = w
    for x in params:
        ev = x.get("evidence")
        if not ev or not ev.get("rows"):
            continue
        es = wb.create_sheet(_sheet_name(wb, explain.LABEL[x["param"]]))
        es.append([f"{explain.LABEL[x['param']]} {mlong(month)}: the {len(ev['rows'])} items behind this number"])
        es["A1"].font = Font(bold=True, color="1F4E78")
        es.append(list(ev["cols"]))
        _head(es, 2)
        for r in ev["rows"]:
            es.append(["" if c is None else c for c in r])
        es.freeze_panes = "A3"
        for i in range(1, len(ev["cols"]) + 1):
            es.column_dimensions[es.cell(row=2, column=i).column_letter].width = 18
    return _save(wb)
