// People list: multi-select filters, score range, parameter rating, both-cards, search, totals, export, per-column sort.
// Filter and sort state lives in the URL hash so it survives a month change and can be shared. No libraries.
(function () {
  var table = document.getElementById("people");
  if (!table) return;
  var tbody = table.tBodies[0];
  if (!tbody) return;
  var rows = Array.prototype.slice.call(tbody.rows);
  var filterbar = document.getElementById("filterbar");
  var q = document.getElementById("q");
  var smin = document.getElementById("smin");
  var smax = document.getElementById("smax");
  var pr = document.getElementById("pr");
  var prVal = document.getElementById("pr-val");
  var prList = document.getElementById("pr-list");
  var prAdd = document.getElementById("pr-add");
  var both = document.getElementById("both");
  var bothLbl = document.getElementById("both-lbl");
  var count = document.getElementById("count");
  var chips = document.getElementById("chips");
  var totPeople = document.getElementById("tot-people");
  var totOfficial = document.getElementById("tot-official");
  var totAvg = document.getElementById("tot-avg");
  var totProv = document.getElementById("tot-prov");
  var filtersBtn = document.getElementById("filters-btn");
  var filtersPanel = document.getElementById("filters");
  var filtersN = document.getElementById("filters-n");
  var sortSel = document.getElementById("sortsel");
  var emptyMsg = document.getElementById("empty");
  var dlMenu = document.getElementById("dl-menu");
  var exportBtn = document.getElementById("export-btn");
  var exportForm = document.getElementById("export-form");
  var exportMonth = exportForm ? exportForm.querySelector('input[name="month"]') : null;
  var exportCodes = exportForm ? exportForm.querySelector('input[name="codes"]') : null;
  var groups = Array.prototype.slice.call(document.querySelectorAll("details.ms[data-key]"));
  var sort = { key: "", dir: 1 };

  var PR_MAX = 3;
  var PR_PARAMS = [
    { value: "iq", label: "Internal Quality" },
    { value: "tciq", label: "Internal Quality (review effectiveness)" },
    { value: "cq", label: "Client Quality" },
    { value: "prod", label: "Productivity" },
    { value: "otd", label: "On-Time Delivery" },
    { value: "pic", label: "Process & Instruction Compliance" },
    { value: "sla", label: "SLA" },
    { value: "fth", label: "FT Hours" },
    { value: "jkq", label: "JKQ" },
    { value: "tfm", label: "Team Feedback Meetings" }
  ];
  var PR_LABELS = {};
  for (var pi = 0; pi < PR_PARAMS.length; pi++) {
    PR_LABELS[PR_PARAMS[pi].value] = PR_PARAMS[pi].label;
  }
  var OLD_LOW_PARAMS = { iq: 1, cq: 1, prod: 1, otd: 1, jkq: 1 };
  var spreadTable = document.getElementById("spread-table");
  var spreadEmpty = document.getElementById("spread-empty");
  var SPREAD_PARAMS = ["iq", "cq", "prod", "otd", "sla", "fth", "jkq", "tfm"];
  var SPREAD_BAND_MAP = {
    "Exceptional": 5,
    "Exceeds": 4,
    "Meets": 3,
    "Needs Improvement": 2,
    "Unsatisfactory": 1
  };

  var bandEls = {};
  Array.prototype.forEach.call(document.querySelectorAll("[data-band-cnt]"), function (el) {
    bandEls[el.getAttribute("data-band-cnt")] = el;
  });

  // Cache lowercase row text once since table cell text does not change after load.
  rows.forEach(function (tr) {
    tr._lc = tr.textContent.toLowerCase();
  });

  function boxes(g) {
    return Array.prototype.slice.call(g.querySelectorAll('input[type="checkbox"]'));
  }

  function selected(g) {
    return boxes(g).filter(function (i) { return i.checked; }).map(function (i) { return i.value; });
  }

  function findBox(g, v) {
    var list = boxes(g);
    for (var i = 0; i < list.length; i++) {
      if (list[i].value === v) return list[i];
    }
    return null;
  }

  function labelFor(g, v) {
    var box = findBox(g, v);
    if (!box) return v;
    var t = box.parentNode.querySelector(".ms-t");
    return t ? t.textContent.trim() : box.parentNode.textContent.trim();
  }

  function parseBound(el) {
    if (!el) return null;
    var raw = el.value.trim();
    if (raw === "") return null;
    var num = parseFloat(raw);
    return isNaN(num) ? null : { raw: raw, num: num };
  }

  function safeDecode(s) {
    try { return decodeURIComponent(s); } catch (e) { return s; }
  }

  function prCondBlocks() {
    return prList ? Array.prototype.slice.call(prList.querySelectorAll(".pr-cond")) : [];
  }

  function refreshPrUi() {
    var blocks = prCondBlocks();
    for (var i = 0; i < blocks.length; i++) {
      var rm = blocks[i].querySelector(".pr-rm");
      if (rm) rm.hidden = (i === 0);
    }
    if (prAdd) prAdd.hidden = (blocks.length >= PR_MAX);
  }

  function nextUnusedParam() {
    var used = {};
    prCondBlocks().forEach(function (b) {
      var sel = b.querySelector(".pr-param");
      if (sel && sel.value) used[sel.value] = 1;
    });
    for (var i = 0; i < PR_PARAMS.length; i++) {
      if (!used[PR_PARAMS[i].value]) return PR_PARAMS[i].value;
    }
    return PR_PARAMS[0].value;
  }

  function addCondBlock(param, ratings, nd) {
    if (!prList || prCondBlocks().length >= PR_MAX) return null;
    var block = document.createElement("div");
    block.className = "pr-cond";

    var head = document.createElement("div");
    head.className = "pr-head";

    var sel = document.createElement("select");
    sel.className = "pr-param";
    sel.setAttribute("aria-label", "Parameter");
    for (var i = 0; i < PR_PARAMS.length; i++) {
      var opt = document.createElement("option");
      opt.value = PR_PARAMS[i].value;
      opt.textContent = PR_PARAMS[i].label;
      sel.appendChild(opt);
    }
    sel.value = (param && Object.prototype.hasOwnProperty.call(PR_LABELS, param)) ? param : PR_PARAMS[0].value;
    sel.addEventListener("change", apply);
    head.appendChild(sel);

    var rm = document.createElement("button");
    rm.type = "button";
    rm.className = "linkbtn pr-rm";
    rm.textContent = "Remove";
    rm.addEventListener("click", function (e) {
      e.stopPropagation();
      if (block.parentNode === prList) prList.removeChild(block);
      refreshPrUi();
      apply();
    });
    head.appendChild(rm);
    block.appendChild(head);

    var rWrap = document.createElement("div");
    rWrap.className = "pr-ratings";
    var ticked = {};
    if (ratings && ratings.length) {
      for (var ri = 0; ri < ratings.length; ri++) ticked[String(ratings[ri])] = 1;
    }
    for (var r = 5; r >= 1; r--) {
      var lbl = document.createElement("label");
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = String(r);
      cb.checked = !!ticked[String(r)];
      cb.addEventListener("change", apply);
      var sp = document.createElement("span");
      sp.textContent = String(r);
      lbl.appendChild(cb);
      lbl.appendChild(sp);
      rWrap.appendChild(lbl);
    }
    var ndLbl = document.createElement("label");
    var ndCb = document.createElement("input");
    ndCb.type = "checkbox";
    ndCb.value = "nd";
    ndCb.checked = !!nd;
    ndCb.addEventListener("change", apply);
    var ndSp = document.createElement("span");
    ndSp.textContent = "No data";
    ndLbl.appendChild(ndCb);
    ndLbl.appendChild(ndSp);
    rWrap.appendChild(ndLbl);
    block.appendChild(rWrap);
    prList.appendChild(block);
    refreshPrUi();
    return block;
  }

  function resetCondBlock(block) {
    if (!block || !prList) return;
    if (prCondBlocks().length > 1) {
      if (block.parentNode === prList) prList.removeChild(block);
    } else {
      var sel = block.querySelector(".pr-param");
      if (sel && PR_PARAMS.length) sel.value = PR_PARAMS[0].value;
      Array.prototype.forEach.call(block.querySelectorAll('input[type="checkbox"]'), function (cb) {
        cb.checked = false;
      });
    }
    refreshPrUi();
  }

  function resetPr() {
    if (!prList) return;
    prList.innerHTML = "";
    addCondBlock(PR_PARAMS[0].value, []);
    refreshPrUi();
  }

  function readPrConds() {
    var out = [];
    prCondBlocks().forEach(function (block) {
      var sel = block.querySelector(".pr-param");
      var param = sel ? sel.value : "";
      if (!param || !Object.prototype.hasOwnProperty.call(PR_LABELS, param)) return;
      var ratings = [];
      var nd = false;
      Array.prototype.forEach.call(block.querySelectorAll('input[type="checkbox"]'), function (cb) {
        if (cb.checked && cb.value === "nd") { nd = true; return; }
        if (cb.checked) {
          var n = parseInt(cb.value, 10);
          if (!isNaN(n) && n >= 1 && n <= 5) ratings.push(n);
        }
      });
      if (!ratings.length && !nd) return;
      ratings.sort(function (a, b) { return a - b; });
      out.push({ param: param, ratings: ratings, nd: nd, block: block });
    });
    return out;
  }

  function matchesPrConds(tr, conds) {
    for (var i = 0; i < conds.length; i++) {
      var c = conds[i];
      if (c.nd && tr.getAttribute("data-nd-" + c.param) === "1") continue;
      var raw = tr.getAttribute("data-r-" + c.param);
      if (raw === null || raw === "") return false;
      var num = parseFloat(raw);
      if (isNaN(num)) return false;
      var rating = Math.round(num);
      if (rating < 1) rating = 1;
      if (rating > 5) rating = 5;
      if (c.ratings.indexOf(rating) < 0) return false;
    }
    return true;
  }

  function readState() {
    return {
      text: q && q.value ? q.value.toLowerCase() : "",
      minB: parseBound(smin),
      maxB: parseBound(smax),
      prConds: readPrConds(),
      bothOn: !!(both && both.checked),
      active: groups.map(function (g) { return { key: g.dataset.key, vals: selected(g), g: g }; })
    };
  }

  function rowMatches(tr, st, skipKey) {
    if (st.text && tr._lc.indexOf(st.text) < 0) return false;
    if (st.minB || st.maxB) {
      var scRaw = tr.dataset.score;
      if (scRaw === undefined || scRaw === "") return false;
      var sc = parseFloat(scRaw);
      if (isNaN(sc)) return false;
      if (st.minB && sc < st.minB.num) return false;
      if (st.maxB && sc > st.maxB.num) return false;
    }
    if (st.prConds.length && !matchesPrConds(tr, st.prConds)) return false;
    if (st.bothOn && tr.dataset.both !== "1") return false;
    for (var i = 0; i < st.active.length; i++) {
      var a = st.active[i];
      if (a.key !== skipKey && a.vals.length && a.vals.indexOf(tr.dataset[a.key]) < 0) return false;
    }
    return true;
  }

  function addChip(label, onRemove) {
    var c = document.createElement("button");
    c.type = "button";
    c.className = "chip";
    c.textContent = label + "  x";
    c.addEventListener("click", onRemove);
    chips.appendChild(c);
  }

  function syncBarHeight() {
    if (filterbar) {
      document.documentElement.style.setProperty("--fbh", filterbar.offsetHeight + "px");
    }
  }

  function positionPop(g) {
    var pop = g.querySelector(".ms-pop");
    if (!pop) return;
    if (g.open && window.innerWidth < 700) {
      var rect = g.querySelector("summary").getBoundingClientRect();
      pop.style.top = Math.max(8, Math.min(window.innerHeight - 160, rect.bottom + 4)) + "px";
    } else {
      pop.style.top = "";
    }
  }

  function filterOptions(g) {
    var search = g.querySelector(".ms-search");
    var qText = search ? search.value.trim().toLowerCase() : "";
    Array.prototype.forEach.call(g.querySelectorAll(".ms-pop label"), function (lbl) {
      var t = lbl.querySelector(".ms-t");
      var txt = (t ? t.textContent : lbl.textContent).toLowerCase();
      lbl.style.display = (!qText || txt.indexOf(qText) >= 0) ? "" : "none";
    });
  }

  function spreadUpdate() {
    if (!spreadTable) return;
    var bandCounts = [0, 0, 0, 0, 0, 0];
    var bandTotal = 0;
    var paramCounts = {};
    var paramTotals = {};
    var i, p;

    for (i = 0; i < SPREAD_PARAMS.length; i++) {
      p = SPREAD_PARAMS[i];
      paramCounts[p] = [0, 0, 0, 0, 0, 0];
      paramTotals[p] = 0;
    }

    rows.forEach(function (tr) {
      if (tr.style.display === "none") return;
      var bName = tr.dataset.band || "";
      if (Object.prototype.hasOwnProperty.call(SPREAD_BAND_MAP, bName)) {
        bandCounts[SPREAD_BAND_MAP[bName]]++;
        bandTotal++;
      }
      for (var j = 0; j < SPREAD_PARAMS.length; j++) {
        var key = SPREAD_PARAMS[j];
        var raw = tr.getAttribute("data-r-" + key);
        if (raw === null || raw === "") continue;
        var num = parseFloat(raw);
        if (isNaN(num)) continue;
        var rating = Math.round(num);
        if (rating < 1) rating = 1;
        if (rating > 5) rating = 5;
        paramCounts[key][rating]++;
        paramTotals[key]++;
      }
    });

    var anyShown = false;
    var sRows = spreadTable.tBodies[0] ? spreadTable.tBodies[0].rows : [];
    for (i = 0; i < sRows.length; i++) {
      var sr = sRows[i];
      var param = sr.getAttribute("data-param");
      var counts = (param === "band") ? bandCounts : paramCounts[param];
      var total = (param === "band") ? bandTotal : (paramTotals[param] || 0);
      if (!total || !counts) {
        sr.style.display = "none";
        continue;
      }
      sr.style.display = "";
      anyShown = true;
      for (var col = 5; col >= 1; col--) {
        var cell = sr.querySelector('[data-col="' + col + '"]');
        if (cell) cell.textContent = counts[col] ? Math.round(counts[col] * 100 / total) + "%" : "-";
      }
      var nCell = sr.querySelector('[data-col="n"]');
      if (nCell) nCell.textContent = total;
    }

    spreadTable.hidden = !anyShown;
    if (spreadEmpty) spreadEmpty.hidden = anyShown;
  }

  function apply() {
    var st = readState();
    var shown = 0, offCount = 0, provCount = 0, offSum = 0, offNum = 0;
    var bCounts = {};

    rows.forEach(function (tr) {
      var ok = rowMatches(tr, st, null);
      tr.style.display = ok ? "" : "none";
      if (ok) {
        shown++;
        if (tr.dataset.status !== "Official") provCount++;
        if (tr.dataset.status === "Official") {
          offCount++;
          if (tr.dataset.score !== "") {
            var sc = parseFloat(tr.dataset.score);
            if (!isNaN(sc)) { offSum += sc; offNum++; }
          }
        }
        var b = tr.dataset.band || "";
        if (b) bCounts[b] = (bCounts[b] || 0) + 1;
      }
    });

    if (count) count.textContent = shown + " of " + rows.length + " people";
    if (exportBtn) exportBtn.disabled = (shown === 0);

    if (totPeople) totPeople.textContent = shown;
    if (totOfficial) totOfficial.textContent = offCount;
    if (totProv) totProv.textContent = provCount;
    if (emptyMsg) emptyMsg.hidden = shown !== 0;
    if (totAvg) totAvg.textContent = offNum ? (offSum / offNum).toFixed(2) : "-";
    for (var bName in bandEls) {
      if (Object.prototype.hasOwnProperty.call(bandEls, bName)) {
        bandEls[bName].textContent = bCounts[bName] || 0;
      }
    }

    // Recompute per-option counts (against all other filters), summary text, active highlights, and chips.
    if (chips) chips.innerHTML = "";
    st.active.forEach(function (a) {
      var counts = {};
      rows.forEach(function (tr) {
        if (rowMatches(tr, st, a.key)) {
          var v = tr.dataset[a.key];
          if (v !== undefined && v !== "") counts[v] = (counts[v] || 0) + 1;
        }
      });
      Array.prototype.forEach.call(a.g.querySelectorAll(".ms-pop label"), function (lbl) {
        var cb = lbl.querySelector('input[type="checkbox"]');
        if (!cb) return;
        var n = counts[cb.value] || 0;
        var nSpan = lbl.querySelector(".ms-n");
        if (nSpan) nSpan.textContent = n;
        lbl.classList.toggle("zero", n === 0 && !cb.checked);
      });

      var val = a.g.querySelector(".ms-val");
      if (val) val.textContent = !a.vals.length ? "All" : a.vals.length === 1 ? labelFor(a.g, a.vals[0]) : a.vals.length + " selected";
      a.g.classList.toggle("on", a.vals.length > 0);
      if (chips) {
        var lblPrefix = a.g.querySelector(".ms-label").textContent + ": ";
        a.vals.forEach(function (v) {
          addChip(lblPrefix + labelFor(a.g, v), function () {
            var box = findBox(a.g, v);
            if (box) box.checked = false;
            apply();
          });
        });
      }
    });

    if (smin) smin.classList.toggle("on", !!st.minB);
    if (smax) smax.classList.toggle("on", !!st.maxB);
    if (chips && (st.minB || st.maxB)) {
      var sTxt = (st.minB && st.maxB)
        ? "Score: " + st.minB.raw + " to " + st.maxB.raw
        : st.minB ? "Score: >= " + st.minB.raw : "Score: <= " + st.maxB.raw;
      addChip(sTxt, function () {
        if (smin) smin.value = "";
        if (smax) smax.value = "";
        apply();
      });
    }

    if (pr) pr.classList.toggle("on", st.prConds.length > 0);
    if (prVal) prVal.textContent = st.prConds.length ? st.prConds.length + " active" : "Any";
    if (chips) {
      st.prConds.forEach(function (cond) {
        addChip((PR_LABELS[cond.param] || cond.param) + ": " + cond.ratings.concat(cond.nd ? ["No data"] : []).join(", "), function () {
          resetCondBlock(cond.block);
          apply();
        });
      });
    }

    if (bothLbl) bothLbl.classList.toggle("on", st.bothOn);
    if (chips && st.bothOn) {
      addChip("Ad hoc and FT both", function () {
        if (both) both.checked = false;
        apply();
      });
    }

    if (filtersN) {
      var nAct = chips ? chips.children.length : 0;
      filtersN.textContent = nAct;
      filtersN.hidden = nAct === 0;
    }
    syncBarHeight();
    save();
    spreadUpdate();
  }

  function sortBy(key, dir) {
    var th = table.querySelector('th[data-sort="' + key + '"]');
    if (!th) return;
    var num = th.dataset.type === "num";
    sort = { key: key, dir: dir };
    rows.sort(function (a, b) {
      var x = a.dataset[key] || "", y = b.dataset[key] || "";
      // blanks always last, whatever the direction
      if (x === "" && y === "") return 0;
      if (x === "") return 1;
      if (y === "") return -1;
      if (num) return (parseFloat(x) - parseFloat(y)) * dir;
      return x.localeCompare(y) * dir;
    });
    rows.forEach(function (tr) { tbody.appendChild(tr); });
    Array.prototype.forEach.call(table.querySelectorAll("th[data-sort]"), function (h) {
      h.classList.remove("asc", "desc");
      if (h.dataset.sort === key) h.classList.add(dir === 1 ? "asc" : "desc");
    });
    if (sortSel) {
      var sv = key + ":" + (dir === 1 ? "asc" : "desc");
      for (var oi = 0; oi < sortSel.options.length; oi++) if (sortSel.options[oi].value === sv) sortSel.value = sv;
    }
    save();
  }

  function save() {
    var parts = [];
    groups.forEach(function (g) { var v = selected(g); if (v.length) parts.push(g.dataset.key + "=" + v.map(encodeURIComponent).join(",")); });
    if (q && q.value) parts.push("q=" + encodeURIComponent(q.value));
    if (smin && smin.value.trim() !== "") parts.push("smin=" + encodeURIComponent(smin.value.trim()));
    if (smax && smax.value.trim() !== "") parts.push("smax=" + encodeURIComponent(smax.value.trim()));
    var prConds = readPrConds();
    if (prConds.length) {
      parts.push("pr=" + prConds.map(function (c) { return c.param + ":" + c.ratings.concat(c.nd ? ["nd"] : []).join(","); }).join(";"));
    }
    if (both && both.checked) parts.push("both=1");
    if (sort.key) parts.push("sort=" + sort.key + ":" + (sort.dir === 1 ? "asc" : "desc"));
    var h = parts.join("&");
    if (("#" + h) !== location.hash) history.replaceState(null, "", h ? "#" + h : location.pathname + location.search);
  }

  function parsePrHash(raw) {
    var res = [];
    var segs = safeDecode(raw).split(";");
    for (var i = 0; i < segs.length && res.length < PR_MAX; i++) {
      var seg = segs[i].trim();
      if (!seg) continue;
      var colon = seg.indexOf(":");
      if (colon < 0) continue;
      var param = seg.slice(0, colon).trim();
      if (!Object.prototype.hasOwnProperty.call(PR_LABELS, param)) continue;
      var rParts = seg.slice(colon + 1).split(",");
      var seen = {};
      var ratings = [];
      var nd = false;
      for (var j = 0; j < rParts.length; j++) {
        if (rParts[j].trim() === "nd") { nd = true; continue; }
        var r = parseInt(rParts[j].trim(), 10);
        if (!isNaN(r) && r >= 1 && r <= 5 && !seen[r]) {
          seen[r] = 1;
          ratings.push(r);
        }
      }
      if (!ratings.length && !nd) continue;
      ratings.sort(function (a, b) { return a - b; });
      res.push({ param: param, ratings: ratings, nd: nd });
    }
    return res;
  }

  function load() {
    var h = location.hash.replace(/^#/, "");
    var loadedPr = [];
    var loadedLow = null;
    if (h) {
      h.split("&").forEach(function (kv) {
        var i = kv.indexOf("=");
        if (i < 0) return;
        var k = kv.slice(0, i), v = kv.slice(i + 1);
        if (k === "q") { if (q) q.value = safeDecode(v); return; }
        if (k === "smin") { if (smin) smin.value = safeDecode(v); return; }
        if (k === "smax") { if (smax) smax.value = safeDecode(v); return; }
        if (k === "pr") { loadedPr = parsePrHash(v); return; }
        if (k === "low") {
          var lv = safeDecode(v).trim();
          if (lv && lv !== "any" && Object.prototype.hasOwnProperty.call(OLD_LOW_PARAMS, lv)) {
            loadedLow = { param: lv, ratings: [1, 2] };
          }
          return;
        }
        if (k === "both") { if (both) both.checked = (v === "1" || v === "true"); return; }
        if (k === "sort") { var s = v.split(":"); sort = { key: s[0], dir: s[1] === "desc" ? -1 : 1 }; return; }
        var g = groups.filter(function (x) { return x.dataset.key === k; })[0];
        if (!g) return;
        v.split(",").map(safeDecode).forEach(function (val) {
          var box = findBox(g, val);
          if (box) box.checked = true;
        });
      });
    }
    if (prList) {
      prList.innerHTML = "";
      var initConds = loadedPr.length ? loadedPr : (loadedLow ? [loadedLow] : []);
      if (initConds.length) {
        for (var ci = 0; ci < initConds.length; ci++) {
          addCondBlock(initConds[ci].param, initConds[ci].ratings, initConds[ci].nd);
        }
      } else {
        addCondBlock(PR_PARAMS[0].value, []);
      }
      refreshPrUi();
    }
  }

  // events
  if (q) q.addEventListener("input", apply);
  if (smin) smin.addEventListener("input", apply);
  if (smax) smax.addEventListener("input", apply);
  if (both) both.addEventListener("change", apply);
  if (pr) pr.addEventListener("toggle", function () { positionPop(pr); });
  if (prAdd) {
    prAdd.addEventListener("click", function (e) {
      e.stopPropagation();
      addCondBlock(nextUnusedParam(), []);
      if (pr) positionPop(pr);
    });
  }

  groups.forEach(function (g) {
    g.addEventListener("change", function (e) {
      if (e.target && e.target.type === "checkbox") apply();
    });
    g.addEventListener("toggle", function () { positionPop(g); });
    var search = g.querySelector(".ms-search");
    if (search) {
      search.addEventListener("input", function () { filterOptions(g); });
    }
    g.querySelector('[data-act="all"]').addEventListener("click", function () {
      var hasSearch = !!(search && search.value.trim() !== "");
      Array.prototype.forEach.call(g.querySelectorAll(".ms-pop label"), function (lbl) {
        if (!hasSearch || lbl.style.display !== "none") {
          var cb = lbl.querySelector('input[type="checkbox"]');
          if (cb) cb.checked = true;
        }
      });
      apply();
    });
    g.querySelector('[data-act="none"]').addEventListener("click", function () {
      var hasSearch = !!(search && search.value.trim() !== "");
      Array.prototype.forEach.call(g.querySelectorAll(".ms-pop label"), function (lbl) {
        if (!hasSearch || lbl.style.display !== "none") {
          var cb = lbl.querySelector('input[type="checkbox"]');
          if (cb) cb.checked = false;
        }
      });
      apply();
    });
  });

  document.addEventListener("click", function (e) {   // close open dropdowns when clicking elsewhere
    groups.forEach(function (g) { if (g.open && !g.contains(e.target)) g.open = false; });
    if (pr && pr.open && !pr.contains(e.target)) pr.open = false;
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      groups.forEach(function (g) { g.open = false; });
      if (pr) pr.open = false;
    }
  });

  if (filtersBtn && filtersPanel) {
    filtersBtn.addEventListener("click", function () {
      var open = filtersPanel.hidden;
      filtersPanel.hidden = !open;
      filtersBtn.setAttribute("aria-expanded", open ? "true" : "false");
      filtersBtn.classList.toggle("on", open);
      syncBarHeight();
    });
  }
  if (sortSel) {
    sortSel.addEventListener("change", function () {
      var sp = sortSel.value.split(":");
      sortBy(sp[0], sp[1] === "desc" ? -1 : 1);
    });
  }
  document.addEventListener("click", function (e) {
    if (dlMenu && dlMenu.open && !dlMenu.contains(e.target)) dlMenu.open = false;
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && dlMenu) dlMenu.open = false;
  });

  var clearAllBtn = document.getElementById("clear-all");
  if (clearAllBtn) {
    clearAllBtn.addEventListener("click", function () {
      groups.forEach(function (g) {
        boxes(g).forEach(function (i) { i.checked = false; });
        var search = g.querySelector(".ms-search");
        if (search) {
          search.value = "";
          filterOptions(g);
        }
      });
      if (q) q.value = "";
      if (smin) smin.value = "";
      if (smax) smax.value = "";
      resetPr();
      if (both) both.checked = false;
      apply();
    });
  }

  var month = document.getElementById("month");
  if (month) month.addEventListener("change", function () {
    location.href = location.pathname + "?month=" + encodeURIComponent(month.value) + location.hash;
  });

  if (exportBtn && exportForm && exportCodes) {
    exportBtn.addEventListener("click", function () {
      var codes = [];
      Array.prototype.forEach.call(tbody.rows, function (tr) {
        if (tr.style.display !== "none" && tr.dataset.code) codes.push(tr.dataset.code);
      });
      if (!codes.length) return;
      if (month && exportMonth) exportMonth.value = month.value;
      exportCodes.value = codes.join(",");
      exportForm.submit();
    });
  }

  Array.prototype.forEach.call(table.querySelectorAll("th[data-sort]"), function (th) {
    th.addEventListener("click", function () {
      var dir = sort.key === th.dataset.sort ? -sort.dir : (th.dataset.type === "num" && th.dataset.sort !== "teamnum"
                                                             && th.dataset.sort !== "roleord" && th.dataset.sort !== "statusord"
                                                             && th.dataset.sort !== "bandord" ? -1 : 1);
      sortBy(th.dataset.sort, dir);
    });
  });

  rows.forEach(function (tr) {
    tr.addEventListener("click", function (e) { if (e.target.tagName !== "A") window.location = tr.dataset.href + location.hash; });
  });

  window.addEventListener("resize", function () {
    syncBarHeight();
    groups.forEach(function (g) { if (g.open) positionPop(g); });
    if (pr && pr.open) positionPop(pr);
  });
  if (filterbar) {
    filterbar.addEventListener("scroll", function () {
      groups.forEach(function (g) { if (g.open) positionPop(g); });
      if (pr && pr.open) positionPop(pr);
    });
  }

  load();
  if (!sort.key) sort = { key: "score", dir: 1 };   // default: lowest score first
  sortBy(sort.key, sort.dir);
  apply();
})();

// One-to-one sheet: Print button. With the checkbox ticked, every "Show how this was worked out" is expanded in print.
(function () {
  var btn = document.getElementById("print-btn");
  if (!btn) return;
  var chk = document.getElementById("print-ev");
  var opened = [];
  btn.addEventListener("click", function () {
    var menu = btn.closest("details");
    if (menu) menu.open = false;
    window.print();
  });
  // close the Print menu when clicking elsewhere
  document.addEventListener("click", function (e) {
    var menu = btn.closest("details");
    if (menu && menu.open && !menu.contains(e.target)) menu.open = false;
  });
  window.addEventListener("beforeprint", function () {
    opened = [];
    if (!chk || !chk.checked) return;
    Array.prototype.forEach.call(document.querySelectorAll("details.how"), function (d) {
      if (!d.open) { d.open = true; opened.push(d); }
    });
  });
  window.addEventListener("afterprint", function () {
    opened.forEach(function (d) { d.open = false; });
    opened = [];
  });
})();
