"""Read-only access to kpi_data/kpi.db (written by scripts/load_kpi_db.py). No in-process caching."""
import json
import sqlite3
from contextlib import closing

from . import config


def _con():
    con = sqlite3.connect(f"file:{config.KPI_DB}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def meta():
    with closing(_con()) as con:
        m = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}
    for k in ("months", "notes", "rec", "plan", "w_adhoc", "w_ft", "factors"):
        if k in m:
            m[k] = json.loads(m[k])
    return m


def people(month, codes=None):
    with closing(_con()) as con:
        rows = con.execute("""SELECT p.code, p.name, pm.* FROM person_month pm JOIN person p ON p.code = pm.code
                              WHERE pm.month = ? ORDER BY pm.team, p.name""", (month,)).fetchall()
        trend = {}
        for r in con.execute("SELECT code, month, score, status FROM person_month"):
            trend.setdefault(r["code"], {})[r["month"]] = (r["score"], r["status"])
        pr = {}
        nd = {}
        for r in con.execute("SELECT code, param, rating, value, weight FROM param WHERE month = ?", (month,)):
            pr.setdefault(r["code"], {})[r["param"]] = (r["rating"], r["value"])
            if r["rating"] is None and (r["weight"] or 0) > 0:
                nd.setdefault(r["code"], set()).add(r["param"])
    out = []
    for r in rows:
        if codes is not None and r["code"] not in codes:
            continue
        d = dict(r)
        d["ratings"] = {k: v[0] for k, v in pr.get(d["code"], {}).items()}
        d["pvals"] = pr.get(d["code"], {})
        d["nodata"] = nd.get(d["code"], set())
        out.append(d)
    if codes is not None:
        trend = {c: t for c, t in trend.items() if c in codes}
    return out, trend


def person(code):
    with closing(_con()) as con:
        p = con.execute("SELECT * FROM person WHERE code = ?", (code,)).fetchone()
        if not p:
            return None
        months = [dict(r) for r in con.execute("SELECT * FROM person_month WHERE code = ? ORDER BY month", (code,))]
        params = {}
        for r in con.execute("SELECT * FROM param WHERE code = ?", (code,)):
            d = dict(r)
            d["evidence"] = json.loads(d["evidence"]) if d["evidence"] else None
            params.setdefault(r["month"], []).append(d)
    return {"person": dict(p), "months": months, "params": params}


# ---- Spread page: distribution of achieved percentages per role and parameter, all months pooled ----
SPREAD_ROLES = ["fresher", "associate", "sr_associate", "qa", "tc", "tl", "manager", "gm", "director"]
NOT_RECORDED = {"pic": "Not recorded yet: every person gets the full score as a stand-in, so there is nothing to spread.",
                "sla": "Not recorded yet: every person gets the full score as a stand-in, so there is nothing to spread.",
                "tciq": "Not recorded yet: review effectiveness has no data source.",
                "pd": "Not recorded yet: People Development has no data source.",
                "tm": "Not recorded yet: Training Milestones has no data source."}
_FB_MAP = [(1, 50.0), (2, 70.0), (3, 80.0), (4, 90.0), (5, 100.0)]


def _fb_pct(score):
    score = min(5.0, max(1.0, score))
    for (x0, y0), (x1, y1) in zip(_FB_MAP, _FB_MAP[1:]):
        if score <= x1:
            return y0 + (y1 - y0) * (score - x0) / (x1 - x0)
    return 100.0


def _quant(sv, q):
    if not sv:
        return None
    k = (len(sv) - 1) * q
    f = int(k)
    c = min(f + 1, len(sv) - 1)
    return sv[f] + (sv[c] - sv[f]) * (k - f)


def spread(codes=None):
    """{roles: {role: {param: {...stats...}}}, not_recorded: {...}, months: [...]} for the Spread page."""
    m = meta()
    rec, plan = m["rec"], m["plan"]
    acc = {}      # (role, param) -> {"vals": [], "ratings": [], "weighted": bool, "fb": bool}
    with closing(_con()) as con:
        for r in con.execute("""SELECT pm.code, pm.role, pm.card, p.param, p.rating, p.value, p.weight, p.band_text
                                FROM param p JOIN person_month pm ON pm.code = p.code AND pm.month = p.month"""):
            if codes is not None and r["code"] not in codes:
                continue
            a = acc.setdefault((r["role"], r["param"]), {"vals": [], "ratings": [], "weighted": False, "fb": False})
            if (r["weight"] or 0) > 0:
                a["weighted"] = True
            if r["rating"] is None or r["value"] is None:
                continue
            fb = "client feedback rating" in (r["band_text"] or "").lower()
            if fb:
                a["fb"] = True
                pct = _fb_pct(r["value"])
            else:
                pct = min(100.0, max(0.0, r["value"] * 100.0))
            a["vals"].append(round(pct, 3))
            a["ratings"].append(int(round(r["rating"])))
    roles = {}
    not_rec = {}
    for (role, param), a in acc.items():
        if not a["weighted"]:
            continue
        if not a["vals"]:
            not_rec.setdefault(role, {})[param] = NOT_RECORDED.get(param, "Not recorded yet: no ratings exist for this parameter.")
            continue
        if param in ("pic", "sla"):      # full-score stand-in: rating exists but no measured value
            continue
        key = "iq_fresher" if param == "iq" and role == "fresher" else param
        sv = sorted(a["vals"])
        n = len(sv)
        counts = {str(k): sum(1 for x in a["ratings"] if max(1, min(5, x)) == k) for k in (5, 4, 3, 2, 1)}
        roles.setdefault(role, {})[param] = {
            "n": n, "mean": sum(sv) / n, "median": _quant(sv, .5), "p10": _quant(sv, .1), "p90": _quant(sv, .9),
            "values": sv, "feedback": a["fb"],
            "rec": [x * 100 for x in rec[key][1:]] if key in rec else None,
            "counts": counts, "pcts": {k: 100.0 * v / n for k, v in counts.items()}}
    for role, d in list(not_rec.items()):
        for p in list(d):
            if p in roles.get(role, {}):
                del d[p]
    return {"months": m["months"], "roles": roles, "not_recorded": not_rec, "records": _spread_records(codes),
            "rec": {k: [x * 100 for x in v[1:]] for k, v in rec.items()}}


def _spread_records(codes=None):
    """Anonymous Official person-months for the what-if slab calculator: no names, codes or ids."""
    out = {}
    with closing(_con()) as con:
        for r in con.execute("""SELECT pm.code AS c, pm.month AS mo, pm.role, pm.score, pm.band, pm.status
                                FROM person_month pm WHERE pm.status = 'Official' AND pm.score IS NOT NULL"""):
            if codes is not None and r["c"] not in codes:
                continue
            out[(r["c"], r["mo"])] = {"role": r["role"], "score": r["score"], "band": r["band"], "p": []}
        for r in con.execute("""SELECT code, month, param, weight, rating, value, band_text, cap_note FROM param
                                WHERE rating IS NOT NULL"""):
            rec_ = out.get((r["code"], r["month"]))
            if rec_ is None:
                continue
            fb = "client feedback rating" in (r["band_text"] or "").lower()
            v = r["value"]
            if v is not None:
                v = round(_fb_pct(v) if fb else min(100.0, max(0.0, v * 100.0)), 3)
            key = "iq_fresher" if r["param"] == "iq" and rec_["role"] == "fresher" else r["param"]
            rec_["p"].append({"param": r["param"], "key": key, "w": r["weight"] or 0, "v": v, "r": r["rating"],
                              "cap": 1 if (r["cap_note"] or "").strip() else 0})
    return list(out.values())


# ---- Reporting chain (table hier: code -> boss_code) ----
def _left_before(leave, first_day):
    """True if a DD/MM/YYYY leave date is before first_day (a (y, m, d) tuple)."""
    try:
        d, mo, y = (int(x) for x in leave.split("/"))
    except (ValueError, AttributeError):
        return False
    return (y, mo, d) < first_day


def hier():
    """code -> boss_code. A boss who left before the latest month starts is skipped: their reports attach to the
    boss's own boss (walks up past every leaver)."""
    with closing(_con()) as con:
        h = {r["code"]: r["boss_code"] for r in con.execute("SELECT code, boss_code FROM hier")}
        leave = {r["code"]: r["leave_date"] for r in con.execute("SELECT code, leave_date FROM person WHERE leave_date <> ''")}
        mo = con.execute("SELECT value FROM meta WHERE key = 'months'").fetchone()
    try:
        last = json.loads(mo["value"])[-1]
        first = (int(last[:4]), int(last[5:7]), 1)
    except (TypeError, ValueError, IndexError):
        return h
    gone = {c for c, lv in leave.items() if _left_before(lv, first)}
    if not gone:
        return h
    out = {}
    for c, b in h.items():
        hops = 0
        while b and b in gone and hops < 12:
            b = h.get(b)
            hops += 1
        out[c] = "" if (b in gone) else b
    return out


def downline(code, h=None):
    """Everyone who reports to `code` directly or indirectly (not `code` itself)."""
    h = h if h is not None else hier()
    kids = {}
    for c, b in h.items():
        if b:
            kids.setdefault(b, []).append(c)
    seen, stack = set(), list(kids.get(code, []))
    while stack:
        x = stack.pop()
        if x in seen or x == code:
            continue
        seen.add(x)
        stack.extend(kids.get(x, []))
    return seen


def all_persons():
    """code -> {name, role, team} from the person table (latest month data)."""
    with closing(_con()) as con:
        return {r["code"]: dict(r) for r in con.execute("SELECT code, name, role, team FROM person")}
