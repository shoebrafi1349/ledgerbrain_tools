"""KPI tool routes, mounted by lb_tools/main.py under /kpi (browser URL /tools/kpi; nginx strips /tools).

Part of LedgerBrain Tools since 08/12/2026 (one app, one service). Read-only: data comes from kpi.db (env KPI_DB), built
by scripts/load_kpi_db.py in the KPI repo. Source of truth is the KPI repo (kpi_app/); deploy/sync_to_lbtools.ps1 copies it
into lb_tools/kpi/, templates/kpi/ and static/kpi/. Templates build every URL from {{ kpi }} (= <LB_TOOLS_ROOT_PATH>/kpi)
and {{ base }}, never url_for and never root_path.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from lb_tools.config import ROOT_PATH

from . import access, config, data, exports, explain
from .fmt import LONG, MONTH, ROLE_LABEL, ROLE_ORDER, fmt_value, mlong, mshort

router = APIRouter(prefix="/kpi")
KPI_URL = ROOT_PATH + "/kpi"   # what the browser sees, for links, forms and fetch() in templates


def _tpl(request):
    return request.app.state.templates


def band_cls(band):
    return {"Exceptional": "b5", "Exceeds": "b4", "Meets": "b3", "Needs Improvement": "b2", "Unsatisfactory": "b1"}.get(band, "b0")


def asof(meta):
    """Data as-of date: the date part (DD/MM/YYYY) of the generated stamp."""
    return ((meta or {}).get("generated") or "").split(" ")[0]


def register_templates(templates):
    """Called once by lb_tools/main.py: adds the KPI template helpers and the {{ kpi }} URL prefix to its Jinja environment."""
    templates.env.globals.update(asof=asof, mshort=mshort, mlong=mlong, fmt_value=fmt_value, band_cls=band_cls,
                                 ROLE_LABEL=ROLE_LABEL, explain=explain, kpi=KPI_URL, kpi_nav_visible=access.nav_visible)


def _forbid(request, v):
    return _tpl(request).TemplateResponse(request, "kpi/error.html", {"user": hdr(v), "title": "No access",
                                                              "message": "You can only open people who report to you."},
                                      status_code=403)


def hdr(v):
    """Header info: name, level label and how many people the viewer can see."""
    lv = "Admin" if v["level_key"] == "admin" else ROLE_LABEL.get(v["level_key"], v["level_key"])
    return {**v, "level_label": lv, "count": len(v["visible"])}


def _hint(r):
    """One plain line for the list: the lowest-rated parameter, or a short reason there is none."""
    rated = [(rt, explain.ORDER.index(k), k) for k, (rt, val) in r["pvals"].items()
             if rt is not None and k in explain.ORDER and not (val is None and k in ("pic", "sla"))]
    if not rated:
        return "Not enough data this month"
    rt, _, k = min(rated)
    if rt >= 4:
        return "Nothing needs attention"
    return f"Focus: {explain.LABEL[k]} (rating {int(round(rt))} of 5)"


def _focus_lists(params, cur):
    """(well, focus): up to 2 parameters each, as dicts, for the one-to-one sheet."""
    rated = [p for p in params if p["rating"] is not None and (p["weight"] or 0) > 0
             and not (p["value"] is None and p["param"] in ("pic", "sla"))]
    asc = sorted(rated, key=lambda p: (p["rating"], -(p["weight"] or 0), explain.ORDER.index(p["param"])))
    focus = [p for p in asc if p["rating"] <= 3][:2]
    taken = {p["param"] for p in focus}
    desc = sorted(rated, key=lambda p: (-p["rating"], -(p["weight"] or 0), explain.ORDER.index(p["param"])))
    well = [p for p in desc if p["rating"] >= 3 and p["param"] not in taken][:2]
    return well, focus


@router.get("", response_class=HTMLResponse, include_in_schema=False)
@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index(request: Request, month: str = "", v=Depends(access.viewer)):
    user = hdr(v)
    m = data.meta()
    months = m["months"]
    month = month if month in months else months[-1]
    rows, trend = data.people(month, v["visible"])
    for r in rows:
        r["trend"] = [trend.get(r["code"], {}).get(k) for k in months]
    rows.sort(key=lambda r: (ROLE_ORDER.index(r["role"]), r["team"], r["name"]))
    for r in rows:
        r["hint"] = _hint(r)
    teams = sorted({r["team"] for r in rows}, key=lambda t: (len(t), t))
    status_order = ["Official", "Provisional", "Not scored"]
    band_order = ["Exceptional", "Exceeds", "Meets", "Needs Improvement", "Unsatisfactory"]
    present = {k: {r[k] for r in rows} for k in ("role", "status", "band")}
    hh = data.hier()
    team_leads = []   # visible people who have a downline: (code, name, team size including them)
    for c in v["visible"]:
        n = len(data.downline(c, hh) & v["visible"])
        if n:
            team_leads.append((c, v["persons"][c]["name"], n + 1))
    team_leads.sort(key=lambda t: t[1])
    return _tpl(request).TemplateResponse(request, "kpi/index.html", {
        "user": user, "meta": m, "months": months, "month": month, "rows": rows, "teams": teams, "team_leads": team_leads,
        "notes": m["notes"].get(month, []), "roles": ROLE_ORDER, "status_order": status_order, "band_order": band_order,
        "roles_present": [(r, ROLE_LABEL[r]) for r in ROLE_ORDER if r in present["role"]],
        "teams_present": [(x, x) for x in teams],
        "tls_present": [(x, x) for x in sorted({r["tl_name"] for r in rows if r["tl_name"]})],
        "mgrs_present": [(x, x) for x in sorted({r["mgr_name"] for r in rows if r["mgr_name"]})],
        "low_opts": [("any", "Any parameter rated 1 or 2"), ("iq", "Internal Quality 1-2"), ("cq", "Client Quality 1-2"),
                     ("prod", "Productivity 1-2"), ("otd", "On-Time 1-2"), ("jkq", "JKQ 1-2")],
        "statuses_present": [(x, x) for x in status_order if x in present["status"]],
        "bands_present": [(x, x) for x in band_order if x in present["band"]] + [("No band", "No band (not official)")]})


@router.get("/person/{code}", response_class=HTMLResponse)
async def person(request: Request, code: str, month: str = "", v=Depends(access.viewer)):
    user = hdr(v)
    if code not in v["visible"]:
        return _forbid(request, v)
    d = data.person(code)
    if not d:
        return _tpl(request).TemplateResponse(request, "kpi/error.html", {"user": user, "title": "Not found",
                                                                  "message": "No KPI record for this person."}, status_code=404)
    m = data.meta()
    have = [x["month"] for x in d["months"]]
    month = month if month in have else have[-1]
    cur = next(x for x in d["months"] if x["month"] == month)
    params = sorted(d["params"].get(month, []), key=lambda p: explain.ORDER.index(p["param"]))
    rec = m["rec"]

    def bands(p):
        key = "iq_fresher" if p["param"] == "iq" and cur["role"] == "fresher" else p["param"]
        return rec.get(key), None

    for p in params:
        p["rec"], p["plan"] = bands(p)[0], None     # plan bands are internal, never shown
    # trend chart points (score 1..5), one per month in the window
    pts = []
    for i, k in enumerate(m["months"]):
        x = next((r for r in d["months"] if r["month"] == k), None)
        pts.append({"month": k, "score": x["score"] if x else None, "status": x["status"] if x else "", "band": x["band"] if x else ""})
    well, focus = _focus_lists(params, cur)
    boss_code = data.hier().get(code)
    boss = v["persons"].get(boss_code, {}).get("name", "") if boss_code else ""
    return _tpl(request).TemplateResponse(request, "kpi/person.html", {
        "user": user, "meta": m, "p": d["person"], "months": d["months"], "month": month, "cur": cur, "params": params,
        "pts": pts, "notes": m["notes"].get(month, []), "well": well, "focus": focus, "boss": boss})


@router.get("/rules", response_class=HTMLResponse)
async def rules(request: Request, v=Depends(access.viewer)):
    user = hdr(v)
    m = data.meta()
    return _tpl(request).TemplateResponse(request, "kpi/rules.html", {"user": user, "meta": m, "roles": ROLE_ORDER})


def _xlsx(content, name):
    return Response(content, media_type=exports.XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _month(m, month):
    return month if month in m["months"] else m["months"][-1]


@router.post("/export")
async def export(request: Request, v=Depends(access.viewer)):
    """Excel of the filtered People list (form: month, codes) or, with scope=all, every visible person, one sheet per month.
    Codes sent by the browser are only a selection: anything the viewer may not see is dropped."""
    from urllib.parse import parse_qs
    qs = parse_qs((await request.body()).decode("utf-8", "replace"))   # urlencoded form; avoids python-multipart
    form = {k: x[0] for k, x in qs.items()}
    m = data.meta()
    month = _month(m, str(form.get("month", "")))
    if form.get("scope") == "all":
        codes = sorted(v["visible"], key=lambda c: (v["persons"][c]["team"], v["persons"][c]["name"]))
        return _xlsx(exports.all_months_workbook(m["months"], codes), exports.file_name("AllVisible", month))
    codes = [c for c in str(form.get("codes", "")).split(",") if c in v["visible"]]
    return _xlsx(exports.people_workbook(month, codes, "filtered list"), exports.file_name("Filtered", month))


@router.get("/export/person/{code}")
async def export_person(request: Request, code: str, month: str = "", v=Depends(access.viewer)):
    if code not in v["visible"]:
        return _forbid(request, v)
    m = data.meta()
    d = data.person(code)
    have = [x["month"] for x in d["months"]]
    month = month if month in have else have[-1]
    return _xlsx(exports.person_workbook(code, month, m), exports.file_name(d["person"]["name"], month))


@router.get("/export/team")
async def export_team(request: Request, code: str = "", month: str = "", v=Depends(access.viewer)):
    """A person's team: that person plus everyone who reports to them (all inside the viewer's own visible set)."""
    if code not in v["visible"]:
        return _forbid(request, v)
    m = data.meta()
    month = _month(m, month)
    team = (data.downline(code) | {code}) & v["visible"]
    codes = sorted(team, key=lambda c: (c != code, v["persons"][c]["team"], v["persons"][c]["name"]))
    name = v["persons"][code]["name"]
    return _xlsx(exports.people_workbook(month, codes, f"team of {name}"), exports.file_name("Team " + name, month))
