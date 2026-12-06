(function(){
  let watchlist = [];
  let currentData = null;
  let activeTab = "overview";
  let thesisState = {notes: {}};
  let selectedPeers = new Set();

  const toastEl = document.getElementById("toast");
  let toastT = null;
  function toast(msg){
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastT);
    toastT = setTimeout(() => toastEl.classList.remove("show"), 3200);
  }
  function esc(s){
    return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }
  // Links come from NSE/BSE/Screener responses: only allow http(s) URLs into href attributes
  function safeUrl(u){
    const s = String(u == null ? "" : u).trim();
    return /^https?:\/\//i.test(s) ? s : "#";
  }
  function fmt(n, d=2){
    if(n == null || !isFinite(n)) return "—";
    return Number(n).toLocaleString("en-IN", {minimumFractionDigits:d, maximumFractionDigits:d});
  }

  function sevCls(sev){ return ({g: "g", a: "a", r: "r"})[sev] || "a"; }
  function gradeCls(grade, score){
    const m = {"Strong": "g", "Solid": "g", "Caution": "a", "Weak": "r", "Insufficient Data": "a"};
    if(grade && m[grade]) return m[grade];
    return score >= 78 ? "g" : (score >= 60 ? "g" : (score >= 45 ? "a" : "r"));
  }

  // ---- Static (GitHub Pages) mode: same UI, data read from pre-built JSON files ----
  // window.FIN_STATIC is injected by `python -m fin_terminal.publish`; absent when served by the local app.
  const STATIC = window.FIN_STATIC || null;
  const NOTES_KEY = "fin_terminal_notes_v1";

  async function fetchJson(path){
    const r = await fetch(path, {cache: "no-cache"});
    if(!r.ok) throw Object.assign(new Error("HTTP " + r.status), {status: r.status});
    return r.json();
  }

  function addStockHint(sym){
    return sym + " is not on this site yet. Add it to site/watchlist.txt in the repository" +
      (STATIC && STATIC.repo ? " (or run the \"Publish site\" workflow with symbols=" + sym + ")" : "") +
      "; it appears after the next publish.";
  }

  async function staticApi(url, opts){
    const u = new URL(url, location.href);
    const method = ((opts && opts.method) || "GET").toUpperCase();
    const sym = String(u.searchParams.get("symbol") || "").toUpperCase().replace(/[^A-Z0-9&_-]/g, "");
    if(u.pathname.endsWith("/api/watchlist")) return fetchJson("data/index.json");
    if(u.pathname.endsWith("/api/analyze")){
      if(!sym) throw new Error("Symbol is required.");
      try { return await fetchJson("data/companies/" + encodeURIComponent(sym) + ".json"); }
      catch(e){ throw new Error(e.status === 404 ? addStockHint(sym) : "Could not load " + sym + ": " + e.message); }
    }
    if(u.pathname.endsWith("/api/thesis")){
      if(method === "POST"){
        localStorage.setItem(NOTES_KEY, opts.body);
        return {ok: true};
      }
      try { return JSON.parse(localStorage.getItem(NOTES_KEY) || '{"notes":{}}'); } catch(e){ return {notes: {}}; }
    }
    throw new Error("Not available on the website version — run Fin Terminal locally for this.");
  }

  async function api(url, opts){
    if(STATIC) return staticApi(url, opts);
    const r = await fetch(url, opts);
    let data;
    try { data = await r.json(); } catch(e){ throw new Error("Server returned an invalid response (" + r.status + ")"); }
    if(!r.ok) throw new Error(data.error || "Request failed");
    return data;
  }

  async function loadWatchlist(){
    watchlist = await api("/api/watchlist");
    document.getElementById("wlCount").textContent = String(watchlist.length);
    const box = document.getElementById("watchlistBox");
    if(!watchlist.length){
      box.innerHTML = '<div class="mu" style="padding:10px;font-size:11.5px">No stocks cached yet.</div>';
      if(typeof renderS07Pills === "function") renderS07Pills();
      return;
    }
    box.innerHTML = watchlist.map(w => {
      const cls = gradeCls(w.grade, w.score);
      const act = currentData && currentData.symbol === w.symbol ? " active" : "";
      return (
        '<div class="wl-item' + act + '" data-sym="' + esc(w.symbol) + '">' +
          '<div><div class="wl-sym">' + esc(w.symbol) + '</div><div class="wl-sub">' + esc(w.sector || w.name) + '</div></div>' +
          '<div class="wl-right">' +
            '<span class="tag ' + cls + ' wl-sc" title="' + esc(w.grade) + '">' + (w.grade === "Insufficient Data" ? "?" : w.score) + '</span>' +
            '<button type="button" class="wl-del" data-sym="' + esc(w.symbol) + '" title="Remove ' + esc(w.symbol) + ' from the cache">×</button>' +
          '</div>' +
        '</div>'
      );
    }).join("");
    box.querySelectorAll(".wl-item").forEach(el => {
      el.addEventListener("click", () => analyzeSymbol(el.dataset.sym, false, "auto"));
    });
    box.querySelectorAll(".wl-del").forEach(el => {
      el.addEventListener("click", ev => {
        ev.stopPropagation();
        removeCached(el.dataset.sym);
      });
    });
    if(typeof renderS07Pills === "function") renderS07Pills();
  }

  const emptyHeroHtml = document.getElementById("mainWrap").innerHTML;

  async function removeCached(sym){
    if(!confirm("Remove " + sym + " from the cached watchlist? (Your notes for it are kept.)")) return;
    try {
      await api("/api/company?symbol=" + encodeURIComponent(sym), {method: "DELETE"});
      selectedPeers.delete(sym);
      if(currentData && currentData.symbol === sym){
        currentData = null;
        document.getElementById("tabBar").style.display = "none";
        document.getElementById("refreshBtn").style.display = "none";
        document.getElementById("sourceLink").style.display = "none";
        document.getElementById("topBadge").style.display = "none";
        document.getElementById("topTitle").textContent = "Fin Terminal — Fundamental Analysis";
        document.getElementById("mainWrap").innerHTML = emptyHeroHtml;
      }
      await loadWatchlist();
      if(currentData && activeTab === "peers") renderCurrent();
      toast("Removed " + sym + " from the cache");
    } catch(err){ toast("Remove failed: " + err.message); }
  }

  // source: "nse" / "screener" = fetch from that source unless already cached from it;
  //         "auto" = use the cached copy whatever its source (refresh keeps its source),
  //                  and only fetch (from the dropdown source) when nothing is cached.
  async function analyzeSymbol(sym, force=false, source=null){
    sym = String(sym || "").trim().toUpperCase();
    if(!sym) return;
    const btn = document.getElementById("analyzeBtn");
    const rbtn = document.getElementById("refreshBtn");
    btn.disabled = true; rbtn.disabled = true;
    toast((force ? "Refreshing " : "Loading ") + sym + "...");
    try {
      const dropSrc = (document.getElementById("srcSelect") || {}).value || "nse";
      const srcMode = source || dropSrc;
      currentData = await api("/api/analyze?symbol=" + encodeURIComponent(sym) + "&source=" + encodeURIComponent(srcMode) + "&fallback=" + encodeURIComponent(dropSrc) + (force ? "&force=1" : ""));
      selectedPeers.add(currentData.symbol);
      await loadWatchlist();
      renderCurrent();
      toast("Loaded " + currentData.symbol + " (" + currentData.source_mode + ")");
    } catch(err){
      toast(err.message);
    } finally {
      btn.disabled = false; rbtn.disabled = false;
    }
  }

  function barChartSvg(labels, s1, s2, c1="#3b82f6", c2="#10b981", lbl1="Sales", lbl2="Net Profit"){
    if(!labels || !labels.length) return '<div class="mu">No chart data available.</div>';
    const w = 520, h = 165, padL = 44, padB = 22, padT = 14;
    s1 = s1 || [];
    const allv = s1.concat(s2 || []).filter(x => x != null).map(Number).filter(isFinite);
    const maxV = Math.max(1, ...allv.map(Math.abs));
    const step = (w - padL - 10) / labels.length;
    const bw = s2 ? Math.max(6, step * 0.32) : Math.max(10, step * 0.52);
    const baseY = h - padB;
    const usableH = baseY - padT;
    let parts = '<line x1="' + padL + '" y1="' + baseY + '" x2="' + (w - 6) + '" y2="' + baseY + '" stroke="#2c2c34"/>';
    labels.forEach((lb, i) => {
      const x0 = padL + i * step + (step - (s2 ? bw * 2 + 2 : bw)) / 2;
      const v1 = Number(s1[i] || 0);
      const h1 = Math.max(1, Math.abs(v1) / maxV * usableH);
      if(s1[i] != null) parts += '<rect x="' + x0.toFixed(1) + '" y="' + (baseY - h1).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h1.toFixed(1) + '" fill="' + (v1 < 0 ? "#ef4444" : c1) + '" rx="2"><title>' + esc(lb + " " + lbl1 + ": " + fmt(v1, 0)) + '</title></rect>';
      if(s2){
        const v2 = Number(s2[i] || 0);
        const h2 = Math.max(1, Math.abs(v2) / maxV * usableH);
        if(s2[i] != null) parts += '<rect x="' + (x0 + bw + 2).toFixed(1) + '" y="' + (baseY - h2).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h2.toFixed(1) + '" fill="' + (v2 < 0 ? "#ef4444" : c2) + '" rx="2"><title>' + esc(lb + " " + lbl2 + ": " + fmt(v2, 0)) + '</title></rect>';
      }
      parts += '<text x="' + (padL + i * step + step / 2).toFixed(1) + '" y="' + (h - 6) + '" fill="#71717a" font-size="9.5" text-anchor="middle">' + esc(lb.replace("Mar ", "")) + '</text>';
    });
    return '<svg viewBox="0 0 ' + w + ' ' + h + '" style="width:100%;height:auto;display:block">' + parts + '</svg>';
  }


  function extractTableSeries(tbl, skipTtm=true, maxPts=8){
    if(!tbl || !tbl.headers || !tbl.rows) return {labels: [], rows: {}};
    const rawH = tbl.headers.slice(1);
    const keepIdx = [];
    const labels = [];
    rawH.forEach((h, idx) => {
      const s = String(h || "").trim();
      if(!s) return;
      if(skipTtm && /ttm/i.test(s)) return;
      keepIdx.push(idx + 1);
      labels.push(s);
    });
    const sliceStart = Math.max(0, labels.length - maxPts);
    const finalLabels = labels.slice(sliceStart);
    const finalIdx = keepIdx.slice(sliceStart);
    const rows = {};
    tbl.rows.forEach(r => {
      if(!r || !r.length) return;
      const key = String(r[0] || "").trim().toLowerCase();
      rows[key] = finalIdx.map(ci => {
        const raw = String(r[ci] || "").replace(/[,₹%]/g, "").trim();
        const v = parseFloat(raw);
        return isFinite(v) ? v : null;
      });
    });
    return {labels: finalLabels, rows};
  }

  function findSeries(seriesObj, kws){
    const keys = Object.keys((seriesObj && seriesObj.rows) || {});
    for(const kw of kws){
      const hit = keys.find(k => k.includes(kw));
      if(hit) return seriesObj.rows[hit];
    }
    return [];
  }

  function growthChartCard(title, labels, s1, s2, c1, c2, lbl1, lbl2, periodTag, isPctSeries=false){
    if(!labels || !labels.length || !s1 || !s1.length){
      return '<b style="display:block;margin-bottom:6px">' + esc(title) + '</b><div class="mu">Chart data unavailable.</div>';
    }
    const lastIdx = s1.length - 1;
    const prevIdx = lastIdx - 1;
    const vNow = s1[lastIdx], vPrev = prevIdx >= 0 ? s1[prevIdx] : null;
    let g1Txt = "";
    if(vNow != null && vPrev != null && Math.abs(vPrev) > 1e-6){
      const diff = isPctSeries ? (vNow - vPrev) : ((vNow - vPrev) / Math.abs(vPrev) * 100);
      const cls = diff >= 0 ? "g" : "r";
      g1Txt = '<span class="tag ' + cls + '">' + esc(lbl1) + ' ' + periodTag + ': ' + (diff >= 0 ? "+" : "") + diff.toFixed(1) + (isPctSeries ? ' pts' : '%') + '</span>';
    }
    let g2Txt = "";
    if(s2 && s2.length > lastIdx && s2[lastIdx] != null && prevIdx >= 0 && s2[prevIdx] != null && Math.abs(s2[prevIdx]) > 1e-6){
      const isSecondPct = lbl2.includes("%");
      const diff2 = isSecondPct ? (s2[lastIdx] - s2[prevIdx]) : ((s2[lastIdx] - s2[prevIdx]) / Math.abs(s2[prevIdx]) * 100);
      const cls2 = diff2 >= 0 ? "g" : "r";
      g2Txt = '<span class="tag ' + cls2 + '">' + esc(lbl2) + ' ' + periodTag + ': ' + (diff2 >= 0 ? "+" : "") + diff2.toFixed(1) + (isSecondPct ? ' pts' : '%') + '</span>';
    }
    const header =
      '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px">' +
        '<div><b>' + esc(title) + '</b>' +
        '<div style="display:flex;gap:10px;font-size:11px;margin-top:2px">' +
          '<span style="color:' + c1 + '">■ ' + esc(lbl1) + '</span>' +
          (s2 && s2.length ? '<span style="color:' + c2 + '">■ ' + esc(lbl2) + '</span>' : '') +
        '</div></div>' +
        '<div style="display:flex;gap:5px;flex-wrap:wrap">' + g1Txt + g2Txt + '</div>' +
      '</div>';

    // Build SVG with YoY/QoQ % growth badges plotted above each bar
    const w = 540, h = 188, padL = 44, padB = 24, padT = 24;
    const useDual = s2 && s2.length && lbl2.includes("%");
    const v1Nums = s1.map(x => Number(x || 0));
    const v2Nums = (s2 && s2.length && !useDual) ? s2.map(x => Number(x || 0)) : [];
    const maxV = Math.max(1, ...v1Nums.concat(v2Nums).map(Math.abs));
    const step = (w - padL - 12) / labels.length;
    const hasTwoBars = (s2 && s2.length && !useDual);
    const bw = hasTwoBars ? Math.max(8, step * 0.32) : Math.max(12, step * 0.48);
    const baseY = h - padB;
    const usableH = baseY - padT;

    let parts = '<line x1="' + padL + '" y1="' + baseY + '" x2="' + (w - 6) + '" y2="' + baseY + '" stroke="#2c2c34"/>';
    parts += '<line x1="' + padL + '" y1="' + padT + '" x2="' + (w - 6) + '" y2="' + padT + '" stroke="#1d1d22" stroke-dasharray="3,3"/>';
    parts += '<text x="' + (padL - 5) + '" y="' + (padT + 4) + '" fill="#71717a" font-size="9" text-anchor="end">' + fmt(maxV, 0) + '</text>';
    parts += '<text x="' + (padL - 5) + '" y="' + baseY + '" fill="#71717a" font-size="9" text-anchor="end">0</text>';

    let linePts = [];
    labels.forEach((lb, i) => {
      const xCenter = padL + i * step + step / 2;
      const x0 = padL + i * step + (step - (hasTwoBars ? bw * 2 + 3 : bw)) / 2;
      const v1 = s1[i];
      if(v1 != null && isFinite(v1)){
        const h1 = Math.max(2, Math.abs(v1) / maxV * usableH);
        const y1 = baseY - h1;
        parts += '<rect x="' + x0.toFixed(1) + '" y="' + y1.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h1.toFixed(1) + '" fill="' + (v1 < 0 ? "#ef4444" : c1) + '" rx="2.5"><title>' + esc(lb + " " + lbl1 + ": " + fmt(v1, isPctSeries?1:0)) + '</title></rect>';
        // Growth % label above primary bar
        if(i > 0 && s1[i-1] != null && Math.abs(s1[i-1]) > 1e-6){
          const gp = isPctSeries ? (v1 - s1[i-1]) : ((v1 - s1[i-1]) / Math.abs(s1[i-1]) * 100);
          const gCol = gp >= 0 ? "#34d399" : "#f87171";
          const gStr = (gp >= 0 ? "+" : "") + gp.toFixed(0) + "%";
          parts += '<text x="' + (x0 + bw/2).toFixed(1) + '" y="' + Math.max(11, y1 - 4).toFixed(1) + '" fill="' + gCol + '" font-size="8.5" font-weight="700" text-anchor="middle">' + gStr + '</text>';
        }
      }
      if(hasTwoBars){
        const v2 = s2[i];
        if(v2 != null && isFinite(v2)){
          const h2 = Math.max(2, Math.abs(v2) / maxV * usableH);
          const y2 = baseY - h2;
          parts += '<rect x="' + (x0 + bw + 3).toFixed(1) + '" y="' + y2.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h2.toFixed(1) + '" fill="' + (v2 < 0 ? "#ef4444" : c2) + '" rx="2.5"><title>' + esc(lb + " " + lbl2 + ": " + fmt(v2, 0)) + '</title></rect>';
        }
      } else if(useDual && s2[i] != null && isFinite(s2[i])){
        const maxPct = Math.max(25, ...s2.filter(x => x != null).map(Math.abs));
        const py = baseY - (Math.max(0, s2[i]) / maxPct * usableH);
        linePts.push([xCenter, py, s2[i]]);
      }
      parts += '<text x="' + xCenter.toFixed(1) + '" y="' + (h - 6) + '" fill="#a1a1aa" font-size="9.5" text-anchor="middle">' + esc(lb.replace("Mar ", "")) + '</text>';
    });

    if(linePts.length >= 2){
      const poly = linePts.map(p => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
      parts += '<polyline fill="none" stroke="' + c2 + '" stroke-width="2" points="' + poly + '"/>';
      linePts.forEach(p => {
        parts += '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="3" fill="' + c2 + '"><title>' + esc(lbl2 + ": " + p[2].toFixed(1) + "%") + '</title></circle>';
      });
    }

    return header + '<svg viewBox="0 0 ' + w + ' ' + h + '" style="width:100%;height:auto;display:block">' + parts + '</svg>';
  }

  function renderTableHtml(tbl){
    if(!tbl || !tbl.rows || !tbl.rows.length) return '<div class="mu">Table unavailable.</div>';
    const ths = (tbl.headers || []).map(h => '<th>' + esc(h) + '</th>').join("");
    const trs = tbl.rows.map(r => '<tr>' + r.map(c => '<td>' + esc(c) + '</td>').join("") + '</tr>').join("");
    return '<div class="scroll"><table><thead><tr>' + ths + '</tr></thead><tbody>' + trs + '</tbody></table></div>';
  }

  function renderCurrent(){
    if(!currentData) return;
    document.getElementById("tabBar").style.display = "flex";
    document.getElementById("refreshBtn").style.display = "inline-flex";
    const srcA = document.getElementById("sourceLink");
    if(srcA && currentData.source_url){
      srcA.href = safeUrl(currentData.source_url);
      srcA.textContent = (String(currentData.source_mode || "").toLowerCase().includes("nse") ? "Official NSE XBRL ↗" : "Source: Screener.in ↗");
      srcA.style.display = "inline-flex";
    }
    const r = currentData.ratios || {};
    const an = currentData.analysis || {};
    const an0 = currentData.analysis || {};
    const isFinSector = !!an0.is_financial;
    const finBannerHtml = isFinSector
      ? '<div class="rf-item a" style="margin-bottom:12px"><b>Banks / NBFCs / Financials</b><span>Lender detected: Piotroski, cash-flow DCF, Debt/Equity and CFO checks are switched off because they do not fit lenders. Scoring uses ROE, ROA and P/B; also check CAR, GNPA/NNPA, NIM and credit costs in the investor presentation.</span></div>'
      : '';
    document.getElementById("topTitle").textContent = currentData.symbol + " — " + currentData.name;
    const tb = document.getElementById("topBadge");
    tb.style.display = "inline-block";
    tb.className = "tag " + (an.grade_sev || gradeCls(an.grade, an.score));
    tb.textContent = an.grade === "Insufficient Data"
      ? "Health Score: Insufficient Data (" + (an.pillars_with_data || 0) + "/5 pillars)"
      : "Health Score: " + an.score + "/100 (" + an.grade + ")";

    const wrap = document.getElementById("mainWrap");
    if(activeTab === "overview"){
      const ch = an.charts || {};
      wrap.innerHTML =
        finBannerHtml +
        '<div class="kp">' +
          '<div class="kcard"><small>Current Price</small><b>₹' + fmt(r["Current Price"]) + '</b><span>52W: ' + fmt(r["52W Low"],0) + ' – ' + fmt(r["52W High"],0) + '</span></div>' +
          '<div class="kcard"><small>Market Cap</small><b>₹' + fmt(r["Market Cap"], 0) + ' Cr</b><span>' + esc(currentData.sector) + '</span></div>' +
          '<div class="kcard" title="' + esc(currentData.pe_basis || "") + '"><small>Stock P/E' + (currentData.pe_basis && /not TTM/.test(currentData.pe_basis) ? " (FY EPS)" : "") + '</small><b>' + fmt(r["Stock P/E"], 1) + 'x</b><span>Book Val: ₹' + fmt(r["Book Value"], 0) + '</span></div>' +
          '<div class="kcard"><small>ROCE</small><b class="' + ((r["ROCE"]||0)>=15?"up":"am") + '">' + fmt(r["ROCE"], 1) + '%</b><span>Div Yield: ' + fmt(r["Dividend Yield"], 2) + '%</span></div>' +
          '<div class="kcard"><small>ROE</small><b class="' + ((r["ROE"]||0)>=15?"up":"am") + '">' + fmt(r["ROE"], 1) + '%</b><span>Face Val: ₹' + fmt(r["Face Value"], 0) + '</span></div>' +
          '<div class="kcard"><small>Health Score</small><b class="' + ({g:"up",a:"am",r:"dn"}[an.grade_sev || gradeCls(an.grade, an.score)] || "am") + '">' + (an.grade === "Insufficient Data" ? "N/A" : an.score + ' / 100') + '</b><span>' + esc(an.grade) + ' · ' + esc(an.sector_profile_label || "") + ' · ' + (an.pillars_with_data || 0) + '/5 pillars</span></div>' +
        '</div>' +
        '<div class="pillars">' + (an.pillars || []).map(p =>
          '<div class="pcard ' + esc(p.status) + '"' + (p.has_data === false ? ' style="opacity:.6" title="No data — excluded from the score"' : '') + '><small><span>' + esc(p.name) + '</span><span>' + (p.has_data === false ? 'N/A' : p.score + '/20') + '</span></small><b>' + esc(p.headline) + '</b></div>'
        ).join("") + '</div>' +
        '<div class="grid2">' +
          '<div class="panel"><b style="display:block;margin-bottom:8px">Annual Revenue (Blue) vs Net Profit (Green) — ₹ Cr</b>' +
            barChartSvg(ch.labels, ch.sales, ch.pat, "#3b82f6", "#10b981", "Sales", "Net Profit") +
          '</div>' +
          '<div class="panel"><b style="display:block;margin-bottom:8px">Operating Cash Flow (Blue) vs Net Profit (Green) — ₹ Cr</b>' +
            barChartSvg(ch.labels, ch.cfo, ch.pat, "#60a5fa", "#10b981", "CFO", "Net Profit") +
          '</div>' +
        '</div>' +
        '<div class="panel"><b style="display:block;margin-bottom:8px">Automated Red-Flag Scanner</b>' +
          (an.red_flags || []).map(f => '<div class="rf-item ' + esc(f.sev) + '"><b>' + esc(f.title) + '</b><span>' + esc(f.detail) + '</span></div>').join("") +
          ((an.data_notes || []).length ? '<div class="mu" style="font-size:11.5px;margin-top:8px">' + an.data_notes.map(n => '• ' + esc(n)).join("<br>") + '</div>' : '') +
        '</div>' +
        (currentData.annual_reports && currentData.annual_reports.length
          ? '<div class="panel"><b style="display:block;margin-bottom:8px">Official NSE Annual Reports (PDF / ZIP)</b><div style="display:flex;flex-wrap:wrap;gap:8px">' +
            currentData.annual_reports.map(ar => '<a class="btn pri" href="' + esc(safeUrl(ar.url)) + '" target="_blank" rel="noopener" style="text-decoration:none">' + esc(ar.fy) + ' Annual Report ↗</a>').join("") +
            '</div></div>'
          : '') +
        '<div class="panel"><b style="display:block;margin-bottom:6px">Company Overview</b><span class="mu" style="font-size:12.5px">' + esc(currentData.about) + '</span></div>';
    }
    else if(activeTab === "fscore"){
      const pf = an.piotroski || {score: 0, tested: 0, verdict: "N/A", checks: []};
      const pfApplicable = pf.applicable !== false;
      const dp = an.dupont || {latest: {}, history: [], driver: ""};
      const pRatio = pf.tested ? pf.score / pf.tested : 0;
      const pCls = !pfApplicable || pf.tested < 6 ? "a" : (pRatio >= 0.78 ? "g" : (pRatio >= 0.44 ? "a" : "r"));
      const lt = dp.latest || {};
      wrap.innerHTML = finBannerHtml +
        '<div class="panel">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">' +
            '<div><b style="font-size:15px">Piotroski F-Score (9-Point Fundamental Strength)</b><div class="mu" style="font-size:11.5px">Measures profitability, leverage/liquidity, and operating efficiency year-over-year.</div></div>' +
            '<span class="tag ' + pCls + '" style="font-size:12.5px;padding:4px 12px">' + (pfApplicable ? 'Score: ' + pf.score + ' / ' + (pf.tested || 9) + ' tested — ' : '') + esc(pf.verdict) + '</span>' +
          '</div>' +
          '<div class="scroll"><table><thead><tr><th>Category</th><th>Criterion</th><th>Formula</th><th>Actual Calculation</th><th>Result</th></tr></thead><tbody>' +
            (pfApplicable ? "" : '<tr><td colspan="5" class="mu" style="text-align:left">Piotroski F-Score is designed for non-financial companies. For lenders use ROA, ROE, P/B, capital adequacy and asset quality.</td></tr>') +
            (pf.checks || []).map(c =>
              '<tr><td class="mu">' + esc(c.cat) + '</td><td style="text-align:left"><b>' + esc(c.name) + '</b></td>' +
              '<td class="mu" style="text-align:left">' + esc(c.formula) + '</td><td style="text-align:left">' + esc(c.calc) + '</td>' +
              '<td><span class="tag ' + (c.pass == null ? "a" : (c.pass ? "g" : "r")) + '">' + (c.pass == null ? "N/A (no data)" : (c.pass ? "PASS (+1)" : "FAIL (0)")) + '</span></td></tr>'
            ).join("") +
          '</tbody></table></div>' +
        '</div>' +
        '<div class="panel">' +
          '<b style="font-size:15px;display:block">DuPont ROE Breakdown (3-Step Decomposition)</b>' +
          '<div class="mu" style="font-size:12px;margin-top:2px">' + esc(dp.driver || "") + '</div>' +
          '<div class="dp-eq">' +
            '<div class="dp-box"><small>Net Profit Margin</small><b class="up">' + fmt(lt.npm, 2) + '%</b></div>' +
            '<div class="dp-op">×</div>' +
            '<div class="dp-box"><small>Asset Turnover</small><b style="color:#60a5fa">' + fmt(lt.at, 2) + 'x</b></div>' +
            '<div class="dp-op">×</div>' +
            '<div class="dp-box"><small>Equity Multiplier</small><b class="am">' + fmt(lt.em, 2) + 'x</b></div>' +
            '<div class="dp-op">=</div>' +
            '<div class="dp-box"><small>DuPont ROE</small><b class="up">' + fmt(lt.roe, 2) + '%</b></div>' +
          '</div>' +
          '<div class="scroll"><table><thead><tr><th>Fiscal Year</th><th>Net Profit Margin (PAT ÷ Sales)</th><th>Asset Turnover (Sales ÷ Assets)</th><th>Equity Multiplier (Assets ÷ Equity)</th><th>Debt / Equity</th><th>DuPont ROE (%)</th></tr></thead><tbody>' +
            (dp.history || []).map(h =>
              '<tr><td><b>' + esc(h.year) + '</b></td><td>' + fmt(h.npm, 2) + '%</td><td>' + fmt(h.at, 2) + 'x</td><td>' + fmt(h.em, 2) + 'x</td><td>' + fmt(h.de, 2) + 'x</td><td class="up"><b>' + fmt(h.roe, 2) + '%</b></td></tr>'
            ).join("") +
          '</tbody></table></div>' +
        '</div>';
    }
    else if(activeTab === "finratios"){
      const dr = an.detailed_ratios || [];
      const srcUrl = currentData.source_url || ("https://www.screener.in/company/" + encodeURIComponent(currentData.symbol) + "/");
      wrap.innerHTML =
        '<div class="panel">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">' +
            '<div><b style="font-size:15px">Complete Financial Ratios — Definition, Formula, Calculation &amp; Interpretation</b>' +
            '<div class="mu" style="font-size:12px">Computed from ' + esc(currentData.symbol) + '&#39;s latest fiscal year (all items for the same year; values in ₹ Cr). Benchmarks: ' + esc(an.sector_profile_label || "General") + '.</div></div>' +
            '<a class="btn pri" href="' + esc(safeUrl(srcUrl)) + '" target="_blank" rel="noopener" style="text-decoration:none">' + (String(currentData.source_mode || "").toLowerCase().includes("nse") ? "Verify Official NSE XBRL ↗" : "Verify Source Data on Screener.in ↗") + '</a>' +
          '</div>' +
          '<div class="scroll"><table><thead><tr><th>Category</th><th style="text-align:left">Ratio</th><th>Value</th><th style="text-align:left">Definition</th><th style="text-align:left">Formula</th><th style="text-align:left">Actual Calculation</th><th style="text-align:left">Interpretation</th></tr></thead><tbody>' +
            dr.map(x =>
              '<tr><td class="mu">' + esc(x.cat) + '</td><td style="text-align:left"><b>' + esc(x.name) + '</b></td>' +
              '<td><span class="tag ' + esc(x.sev) + '">' + esc(x.val) + '</span></td>' +
              '<td style="text-align:left;white-space:normal;min-width:210px;color:var(--ink2)">' + esc(x.defn || "") + '</td>' +
              '<td class="mu" style="text-align:left;white-space:normal;min-width:160px">' + esc(x.formula) + '</td>' +
              '<td style="text-align:left;white-space:normal;min-width:185px">' + esc(x.calc) + '</td>' +
              '<td style="text-align:left;white-space:normal;min-width:210px;color:var(--ink2)">' + esc(x.interp) + '</td></tr>'
            ).join("") +
          '</tbody></table></div>' +
        '</div>';
    }
    else if(activeTab === "valuation"){
      const vd = an.valuation_defaults || {};
      const srcUrl = currentData.source_url || ("https://www.screener.in/company/" + encodeURIComponent(currentData.symbol) + "/");
      const srcBtn = '<a class="btn pri" href="' + esc(safeUrl(srcUrl)) + '" target="_blank" rel="noopener" style="text-decoration:none">' + (String(currentData.source_mode || "").toLowerCase().includes("nse") ? "Source Data (NSE XBRL) ↗" : "Source Data (Screener.in) ↗") + '</a>';

      if(an.is_financial){
        // ---- Lenders: justified Price-to-Book = (ROE - g) / (r - g) ----
        const bvps = Number(vd.book_value || 0);
        const price = Number(vd.price || 0);
        const roe0 = vd.roe != null ? Number(vd.roe) : 14;
        wrap.innerHTML = finBannerHtml +
          '<div class="panel">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">' +
              '<div><b style="font-size:15px">Lender Valuation — Justified Price-to-Book</b>' +
              '<div class="mu" style="font-size:12px">A cash-flow DCF does not work for banks/NBFCs. Fair P/B = (Sustainable ROE − g) ÷ (Cost of Equity − g); Fair Price = Fair P/B × Book Value per Share.</div></div>' + srcBtn +
            '</div>' +
            '<div class="slider-row"><label>Sustainable ROE %</label><input id="fRoe" type="range" min="0" max="30" step="0.5" value="' + Math.max(0, Math.min(30, roe0)).toFixed(1) + '"><b id="vfRoe"></b></div>' +
            '<div class="slider-row"><label>Long-term Growth % (g)</label><input id="fG" type="range" min="0" max="10" step="0.5" value="' + Number(vd.fin_growth || 6).toFixed(1) + '"><b id="vfG"></b></div>' +
            '<div class="slider-row"><label>Cost of Equity % (r)</label><input id="fR" type="range" min="9" max="20" step="0.5" value="' + Number(vd.fin_coe || 13).toFixed(1) + '"><b id="vfR"></b></div>' +
            '<div class="val-out">' +
              '<div class="val-box"><small>Book Value / Share</small><b>₹' + fmt(bvps, 1) + '</b></div>' +
              '<div class="val-box"><small>Justified P/B</small><b id="fPb">—</b></div>' +
              '<div class="val-box"><small>Fair Value / Share</small><b id="fFair">—</b></div>' +
              '<div class="val-box"><small>Margin of Safety vs ₹' + fmt(price) + '</small><b id="fMos">—</b></div>' +
            '</div>' +
            '<div class="mu" style="font-size:11.5px;margin-top:8px">Use a ROE the bank can sustain through a credit cycle, not just the latest year. Book value is not adjusted for bad loans — adjust it down if net NPAs are significant.</div>' +
          '</div>';
        const frecalc = () => {
          const roeV = parseFloat(document.getElementById("fRoe").value) / 100;
          const gV = parseFloat(document.getElementById("fG").value) / 100;
          const rV = parseFloat(document.getElementById("fR").value) / 100;
          document.getElementById("vfRoe").textContent = (roeV * 100).toFixed(1) + "%";
          document.getElementById("vfG").textContent = (gV * 100).toFixed(1) + "%";
          document.getElementById("vfR").textContent = (rV * 100).toFixed(1) + "%";
          const pbEl = document.getElementById("fPb"), fvEl = document.getElementById("fFair"), mEl = document.getElementById("fMos");
          if(rV - gV < 0.02 || bvps <= 0){
            pbEl.textContent = "N/A"; fvEl.textContent = "N/A";
            mEl.textContent = bvps <= 0 ? "No book value" : "r must exceed g by ≥ 2 pts";
            mEl.className = "am";
            return;
          }
          const jpb = (roeV - gV) / (rV - gV);
          const fair = jpb * bvps;
          pbEl.textContent = jpb.toFixed(2) + "x";
          fvEl.textContent = "₹" + fmt(fair, 0);
          const mos = fair > 0 && price > 0 ? ((fair - price) / fair * 100) : null;
          mEl.textContent = mos == null ? "N/A" : (mos >= 0 ? "+" : "") + mos.toFixed(1) + "%";
          mEl.className = mos == null ? "am" : (mos >= 15 ? "up" : (mos >= 0 ? "am" : "dn"));
        };
        ["fRoe", "fG", "fR"].forEach(id => document.getElementById(id).addEventListener("input", frecalc));
        frecalc();
      } else {
      // ---- Non-financials: 5-year DCF on FREE cash flow (CFO - capex) ----
      const hasFcf = vd.avg_3y_fcf != null && isFinite(vd.avg_3y_fcf);
      const fcf3 = vd.fcf_last3 || [];
      const cfo3 = vd.cfo_last3 || [];
      const breakdown = (arr, avg) => arr.length
        ? arr.map(x => esc(x.year) + ": <b>₹" + fmt(x.val, 0) + " Cr</b>").join(" &nbsp;+&nbsp; ") +
          " &nbsp;÷&nbsp; " + arr.length + " &nbsp;=&nbsp; <b class=\"up\">₹" + fmt(avg, 2) + " Cr</b>"
        : "Data unavailable.";
      const hg = vd.hist_growth || {};
      const pills = [
        {lbl: "3Y Sales CAGR", v: hg.sales_3y},
        {lbl: (hg.sales_span || "5Y") + " Sales CAGR", v: hg.sales_5y},
        {lbl: "3Y PAT CAGR", v: hg.pat_3y},
        {lbl: (hg.pat_span || "5Y") + " PAT CAGR", v: hg.pat_5y},
        {lbl: "3Y CFO CAGR", v: hg.cfo_3y},
        {lbl: (hg.cfo_span || "5Y") + " CFO CAGR", v: hg.cfo_5y}
      ].filter((x, i, arr) => x.v != null && isFinite(x.v) && arr.findIndex(y => y.lbl === x.lbl) === i);
      const pillsHtml = pills.length
        ? '<div class="rf-item" style="margin-bottom:14px"><b>Historical Growth Reference (click a rate to apply it to the growth slider)</b>' +
            '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">' +
            pills.map(p => '<button type="button" class="btn pri hist-g-btn" data-g="' + Math.max(0, Math.min(35, p.v)).toFixed(1) + '">' + esc(p.lbl) + ': <b>' + Number(p.v).toFixed(1) + '%</b></button>').join("") +
            '</div></div>'
        : '';

      wrap.innerHTML = finBannerHtml +
        '<div class="panel">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">' +
            '<div><b style="font-size:15px">DCF Intrinsic Valuation (3-Year Average Free Cash Flow)</b>' +
            '<div class="mu" style="font-size:12px">5-year discounted free cash flow + Gordon Growth terminal value. Equity Value = EV − Debt + Cash − Minority Interest (₹ Cr).</div></div>' + srcBtn +
          '</div>' +
          '<div class="slider-row"><label>Cash-flow base</label><select id="baseSel" class="btn" style="height:28px">' +
            '<option value="fcf"' + (hasFcf ? " selected" : " disabled") + '>Free Cash Flow (CFO − capex)' + (hasFcf ? "" : " — unavailable") + '</option>' +
            '<option value="cfo"' + (hasFcf ? "" : " selected") + '>Operating Cash Flow (ignores capex — overstates value)</option>' +
          '</select><b></b></div>' +
          '<div class="rf-item g" style="margin-bottom:6px" id="baseExplain"></div>' +
          pillsHtml +
          '<div class="slider-row"><label>Expected 5Y Cash-Flow Growth %</label><input id="slGr" type="range" min="0" max="35" step="0.5" value="' + Number(vd.growth || 8).toFixed(1) + '"><b id="vGr"></b></div>' +
          '<div class="slider-row"><label>Terminal Growth Rate % (g)</label><input id="slTg" type="range" min="1" max="6" step="0.5" value="' + Math.min(6, Number(vd.terminal_growth || 4)).toFixed(1) + '"><b id="vTg"></b></div>' +
          '<div class="slider-row"><label>Discount Rate / WACC % (r)</label><input id="slDr" type="range" min="8" max="22" step="0.5" value="' + Number(vd.discount || 12).toFixed(1) + '"><b id="vDr"></b></div>' +
          '<div style="display:flex;gap:12px;flex-wrap:wrap;margin:8px 0">' +
            '<label class="mu" style="font-size:11.5px">Cash &amp; liquid investments (₹ Cr)<br><input id="inCash" class="num-in" type="number" step="1" value="' + Number(vd.cash || 0).toFixed(0) + '"></label>' +
            '<label class="mu" style="font-size:11.5px">Minority interest (₹ Cr)<br><input id="inMin" class="num-in" type="number" step="1" value="' + Number(vd.minority || 0).toFixed(0) + '"></label>' +
          '</div>' +
          ((!vd.cash_known || !vd.minority_known) ? '<div class="mu" style="font-size:11px;margin-bottom:8px">' +
            (!vd.cash_known ? 'Cash is not broken out in this data source — enter cash + liquid investments from the latest balance sheet. ' : '') +
            (!vd.minority_known ? 'Minority interest not available — enter it for groups with partly-owned subsidiaries.' : '') + '</div>' : '') +
          '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:10px 0 8px">' +
            '<span class="mu" style="font-size:11.5px;font-weight:700">Scenario Presets:</span>' +
            '<button type="button" class="btn" id="preBearBtn">Bear (Conservative)</button>' +
            '<button type="button" class="btn pri" id="preBaseBtn">Base (Default)</button>' +
            '<button type="button" class="btn ok" id="preBullBtn">Bull (Optimistic)</button>' +
          '</div>' +
          '<div class="val-out">' +
            '<div class="val-box"><small>3Y Avg Base Cash Flow</small><b id="outBase">—</b></div>' +
            '<div class="val-box"><small>Enterprise Value (DCF)</small><b id="outEv">—</b></div>' +
            '<div class="val-box"><small>Intrinsic Value / Share</small><b id="outFair">—</b></div>' +
            '<div class="val-box"><small>Margin of Safety vs ₹' + fmt(vd.price) + '</small><b id="outMos">—</b></div>' +
          '</div>' +
          '<div id="dcfSensBox" style="margin-top:12px"></div>' +
        '</div>' +
        '<div class="grid2">' +
          '<div class="panel"><b style="display:block;margin-bottom:8px">Year-by-Year DCF Cash Flow Schedule (₹ Cr)</b><div id="dcfTableBox"></div></div>' +
          '<div class="panel"><b style="display:block;margin-bottom:8px">Enterprise Value to Equity Value Bridge</b><div id="dcfBridgeBox"></div></div>' +
        '</div>';

      const defGr = Number(vd.growth || 8);
      const defTg = Math.min(6, Number(vd.terminal_growth || 4));
      const defDr = Number(vd.discount || 12);
      const MIN_SPREAD = 0.03;  // WACC must exceed terminal growth by at least 3 percentage points

      const getBase = () => {
        const sel = document.getElementById("baseSel").value;
        return sel === "fcf" ? Number(vd.avg_3y_fcf) : Number(vd.avg_3y_cfo || 0);
      };
      const getNum = (id) => { const v = parseFloat(document.getElementById(id).value); return isFinite(v) ? v : 0; };

      const dcfCore = (base, gRate, tgRate, drRate) => {
        let sumPv = 0, lastCf = base;
        const rows = [];
        for(let yr = 1; yr <= 5; yr++){
          lastCf = lastCf * (1 + gRate);
          const df = Math.pow(1 + drRate, yr);
          const pv = lastCf / df;
          sumPv += pv;
          rows.push([yr, lastCf, df, pv]);
        }
        const tv = (lastCf * (1 + tgRate)) / (drRate - tgRate);
        const pvTv = tv / Math.pow(1 + drRate, 5);
        return {sumPv, tv, pvTv, ev: sumPv + pvTv, rows};
      };

      const calcShareFair = (gRate, tgRate, drRate) => {
        const base = getBase();
        const sharesCr = Number(vd.shares_cr || 0);
        if(!(base > 0) || sharesCr <= 0 || (drRate - tgRate) < MIN_SPREAD - 1e-9) return null;
        const d = dcfCore(base, gRate, tgRate, drRate);
        const eqVal = d.ev - Number(vd.borrowings || 0) + getNum("inCash") - getNum("inMin");
        return eqVal / sharesCr;
      };

      const recalc = () => {
        const g = parseFloat(document.getElementById("slGr").value) / 100;
        const tg = parseFloat(document.getElementById("slTg").value) / 100;
        const dr = parseFloat(document.getElementById("slDr").value) / 100;
        document.getElementById("vGr").textContent = (g * 100).toFixed(1) + "%";
        document.getElementById("vTg").textContent = (tg * 100).toFixed(1) + "%";
        document.getElementById("vDr").textContent = (dr * 100).toFixed(1) + "%";

        const useFcf = document.getElementById("baseSel").value === "fcf";
        document.getElementById("baseExplain").className = "rf-item " + (useFcf ? "g" : "a");
        document.getElementById("baseExplain").innerHTML = useFcf
          ? '<b>Base = 3-year average Free Cash Flow</b><span>' + breakdown(fcf3, vd.avg_3y_fcf) + '<br><span class="mu">' + esc(vd.fcf_method || "") + '</span></span>'
          : '<b>Base = 3-year average Operating Cash Flow — capex NOT deducted</b><span>' + breakdown(cfo3, vd.avg_3y_cfo) + '<br><span class="mu">This overstates value, badly so for capital-intensive businesses. Use only as an upper bound.</span></span>';

        const base = getBase();
        const debt = Number(vd.borrowings || 0);
        const cash = getNum("inCash");
        const minority = getNum("inMin");
        const sharesCr = Number(vd.shares_cr || 0);
        const price = Number(vd.price || 0);
        document.getElementById("outBase").textContent = isFinite(base) ? "₹" + fmt(base, 1) + " Cr" : "N/A";

        const spreadOk = (dr - tg) >= MIN_SPREAD - 1e-9;
        if(!(base > 0) || sharesCr <= 0 || !spreadOk){
          document.getElementById("outEv").textContent = "N/A";
          document.getElementById("outFair").textContent = "N/A";
          const mosEl0 = document.getElementById("outMos");
          mosEl0.className = "am";
          mosEl0.textContent = !spreadOk ? "WACC − g < 3 pts" : (!(base > 0) ? "N/A (cash flow ≤ 0)" : "N/A (no share count)");
          document.getElementById("dcfTableBox").innerHTML = '<div class="mu">' +
            (!spreadOk ? "WACC must exceed terminal growth by at least 3 percentage points; otherwise the terminal value explodes." :
             (!(base > 0) ? "The average cash-flow base is zero or negative, so a DCF cannot value this company. Look at asset value or a turnaround scenario instead." :
              "Share count unavailable (needs market cap and price).")) + '</div>';
          document.getElementById("dcfBridgeBox").innerHTML = '<div class="mu">Unavailable.</div>';
          const sb = document.getElementById("dcfSensBox"); if(sb) sb.innerHTML = "";
          return;
        }

        const d = dcfCore(base, g, tg, dr);
        const eqVal = d.ev - debt + cash - minority;
        const fairShare = eqVal / sharesCr;
        const tvPct = d.ev > 0 ? (d.pvTv / d.ev * 100) : 0;
        document.getElementById("outEv").innerHTML = "₹" + fmt(d.ev, 0) + " Cr <span class=\"" + (tvPct > 75 ? "am" : "mu") + "\" style=\"display:block;font-size:11px;font-weight:500\">Terminal value share: " + tvPct.toFixed(0) + "%" + (tvPct > 75 ? " (high — very assumption-sensitive)" : "") + "</span>";
        const fairEl = document.getElementById("outFair");
        const mosEl = document.getElementById("outMos");
        if(eqVal <= 0){
          fairEl.innerHTML = "<span class=\"dn\">₹" + fmt(fairShare, 0) + "</span> <span class=\"dn\" style=\"display:block;font-size:11px;font-weight:600\">Debt exceeds enterprise value</span>";
          mosEl.textContent = "Negative equity value";
          mosEl.className = "dn";
        } else {
          const mos = price > 0 ? ((fairShare - price) / fairShare * 100) : null;
          fairEl.innerHTML = "₹" + fmt(fairShare, 0) + " <span class=\"mu\" style=\"display:block;font-size:11px;font-weight:500\">Model sensitivity output</span>";
          mosEl.textContent = mos == null ? "N/A" : (mos >= 0 ? "+" : "") + mos.toFixed(1) + "%";
          mosEl.className = mos == null ? "am" : (mos >= 15 ? "up" : (mos >= 0 ? "am" : "dn"));
        }

        let rowsHtml = d.rows.map(([yr, cf, df, pv]) =>
          '<tr><td><b>Year ' + yr + '</b></td><td>₹' + fmt(cf, 1) + '</td><td class="mu">' + df.toFixed(3) + 'x</td><td class="up"><b>₹' + fmt(pv, 1) + '</b></td></tr>').join("");
        rowsHtml += '<tr><td><b>Terminal Value</b></td><td>₹' + fmt(d.tv, 0) + '</td><td class="mu">' + Math.pow(1 + dr, 5).toFixed(3) + 'x</td><td class="up"><b>₹' + fmt(d.pvTv, 0) + '</b></td></tr>';
        document.getElementById("dcfTableBox").innerHTML =
          '<div class="scroll"><table style="min-width:420px"><thead><tr><th>Period</th><th>Projected ' + (useFcf ? "FCF" : "CFO") + '</th><th>Discount Factor</th><th>Present Value</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';

        document.getElementById("dcfBridgeBox").innerHTML =
          '<div class="scroll"><table style="min-width:380px"><thead><tr><th>Component</th><th>Formula / Basis</th><th>Value</th></tr></thead><tbody>' +
          '<tr><td>PV of 5Y Cash Flows</td><td class="mu">Sum(PV Year 1 to 5)</td><td>₹' + fmt(d.sumPv, 1) + ' Cr</td></tr>' +
          '<tr><td>PV of Terminal Value</td><td class="mu">[CF₅×(1+g)/(r−g)] ÷ (1+r)⁵</td><td>₹' + fmt(d.pvTv, 1) + ' Cr</td></tr>' +
          '<tr><td><b>Enterprise Value (EV)</b></td><td class="mu">PV(5Y CF) + PV(TV)</td><td><b>₹' + fmt(d.ev, 1) + ' Cr</b></td></tr>' +
          '<tr><td>Less: Total Borrowings</td><td class="mu">Latest balance sheet debt</td><td class="dn">−₹' + fmt(debt, 1) + ' Cr</td></tr>' +
          '<tr><td>Add: Cash &amp; Liquid Investments</td><td class="mu">' + (vd.cash_known ? "Latest balance sheet" : "Entered manually") + '</td><td class="up">+₹' + fmt(cash, 1) + ' Cr</td></tr>' +
          '<tr><td>Less: Minority Interest</td><td class="mu">Share of subsidiaries owned by others</td><td class="dn">−₹' + fmt(minority, 1) + ' Cr</td></tr>' +
          '<tr><td><b>Implied Equity Value</b></td><td class="mu">EV − Debt + Cash − Minority</td><td class="' + (eqVal > 0 ? "up" : "dn") + '"><b>₹' + fmt(eqVal, 1) + ' Cr</b></td></tr>' +
          '<tr><td>Implied Shares</td><td class="mu">Market Cap ÷ Current Price</td><td>' + fmt(sharesCr, 2) + ' Cr</td></tr>' +
          '<tr><td><b>Intrinsic Value / Share</b></td><td class="mu">Equity Value ÷ Shares</td><td class="' + (eqVal > 0 ? "up" : "dn") + '"><b>₹' + fmt(fairShare, 2) + '</b></td></tr>' +
          '</tbody></table></div>';

        const sensBox = document.getElementById("dcfSensBox");
        if(sensBox){
          const gSteps = [Math.max(0, g - 0.04), g, Math.min(0.35, g + 0.04)];
          const rSteps = [Math.max(0.08, dr - 0.015), dr, Math.min(0.22, dr + 0.015)];
          let sRows = "";
          gSteps.forEach(gv => {
            const cells = rSteps.map(rv => {
              const fv = calcShareFair(gv, tg, rv);
              if(fv == null) return '<td class="mu">—</td>';
              const cls = fv <= 0 ? "dn" : ((price > 0 && fv >= price * 1.1) ? "up" : ((price > 0 && fv < price * 0.9) ? "dn" : ""));
              return '<td class="' + cls + '"><b>₹' + fmt(fv, 0) + '</b></td>';
            }).join("");
            sRows += '<tr><td><b>Growth ' + (gv * 100).toFixed(1) + '%</b></td>' + cells + '</tr>';
          });
          sensBox.innerHTML =
            '<b style="display:block;margin-bottom:6px">Intrinsic Value Sensitivity Matrix (Growth × Discount Rate)</b>' +
            '<div class="scroll"><table style="min-width:420px"><thead><tr><th>5Y Growth</th><th>WACC ' + (rSteps[0]*100).toFixed(1) + '%</th><th>WACC ' + (rSteps[1]*100).toFixed(1) + '%</th><th>WACC ' + (rSteps[2]*100).toFixed(1) + '%</th></tr></thead><tbody>' + sRows + '</tbody></table></div>';
        }
      };

      const applyPreset = (mode) => {
        const slGr = document.getElementById("slGr");
        const slTg = document.getElementById("slTg");
        const slDr = document.getElementById("slDr");
        if(mode === "bear"){
          slGr.value = Math.max(0, defGr * 0.65).toFixed(1);
          slTg.value = Math.max(1, defTg - 1.0).toFixed(1);
          slDr.value = Math.min(22, defDr + 2.0).toFixed(1);
        } else if(mode === "bull"){
          slGr.value = Math.min(35, defGr * 1.25).toFixed(1);
          slTg.value = Math.min(6, defTg + 0.5).toFixed(1);
          slDr.value = Math.max(8, defDr - 1.5).toFixed(1);
        } else {
          slGr.value = defGr.toFixed(1);
          slTg.value = defTg.toFixed(1);
          slDr.value = defDr.toFixed(1);
        }
        recalc();
        toast("Applied " + mode.toUpperCase() + " DCF scenario");
      };
      document.getElementById("preBearBtn").addEventListener("click", () => applyPreset("bear"));
      document.getElementById("preBaseBtn").addEventListener("click", () => applyPreset("base"));
      document.getElementById("preBullBtn").addEventListener("click", () => applyPreset("bull"));
      ["slGr", "slTg", "slDr", "inCash", "inMin"].forEach(id => document.getElementById(id).addEventListener("input", recalc));
      document.getElementById("baseSel").addEventListener("change", recalc);
      wrap.querySelectorAll(".hist-g-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          document.getElementById("slGr").value = btn.dataset.g;
          recalc();
          toast("Applied historical growth rate (" + btn.dataset.g + "%) to DCF model");
        });
      });
      recalc();
      }
    }
    else if(activeTab === "quarters"){
      const qSeries = extractTableSeries(currentData.tables.quarters, false, 8);
      const qSales = findSeries(qSeries, ["sales", "revenue"]);
      const qPat = findSeries(qSeries, ["net profit"]);
      const qOpm = findSeries(qSeries, ["opm %", "financing margin"]);
      wrap.innerHTML =
        '<div class="grid2">' +
          '<div class="panel">' + growthChartCard("Quarterly Sales & Net Profit — QoQ Growth %", qSeries.labels, qSales, qPat, "#3b82f6", "#10b981", "Sales", "Net Profit", "QoQ") + '</div>' +
          '<div class="panel">' + growthChartCard("Quarterly Operating Profit Margin (OPM %) — QoQ", qSeries.labels, qOpm, null, "#f59e0b", "", "OPM %", "", "QoQ", true) + '</div>' +
        '</div>' +
        '<div class="panel"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">' +
          '<b>Quarterly Results (₹ Cr)</b>' +
          '<span class="tag g">Source Priority (NSE → BSE → Screener): ' + esc(currentData.quarterly_source || currentData.source_mode || "Official XBRL") + '</span>' +
        '</div>' + renderTableHtml(currentData.tables.quarters) + '</div>';
    }
    else if(activeTab === "pl"){
      const plSeries = extractTableSeries(currentData.tables.profit_loss, true, 8);
      const pSales = findSeries(plSeries, ["sales", "revenue"]);
      const pPat = findSeries(plSeries, ["net profit"]);
      const pOp = findSeries(plSeries, ["operating profit", "financing profit"]);
      const pOpm = findSeries(plSeries, ["opm %", "financing margin"]);
      wrap.innerHTML =
        '<div class="grid2">' +
          '<div class="panel">' + growthChartCard("Annual Sales & Net Profit — YoY Growth %", plSeries.labels, pSales, pPat, "#3b82f6", "#10b981", "Sales", "Net Profit", "YoY") + '</div>' +
          '<div class="panel">' + growthChartCard("Annual Operating Profit (₹ Cr) & OPM % — YoY", plSeries.labels, pOp, pOpm, "#60a5fa", "#f59e0b", "Op. Profit", "OPM %", "YoY") + '</div>' +
        '</div>' +
        '<div class="panel"><b style="display:block;margin-bottom:10px">Annual Profit &amp; Loss (₹ Cr)</b>' + renderTableHtml(currentData.tables.profit_loss) + '</div>';
    }
    else if(activeTab === "bs"){
      const bsSeries = extractTableSeries(currentData.tables.balance_sheet, true, 8);
      const cfSeries = extractTableSeries(currentData.tables.cash_flow, true, 8);
      const bEq = findSeries(bsSeries, ["equity capital"]);
      const bRes = findSeries(bsSeries, ["reserves"]);
      const bNw = bEq.map((v, i) => (v != null && bRes[i] != null) ? (v + bRes[i]) : null);
      const bDebt = findSeries(bsSeries, ["borrowings"]);
      const bAssets = findSeries(bsSeries, ["total assets"]);
      const cCfo = findSeries(cfSeries, ["cash from operating activity"]);
      const cCfi = findSeries(cfSeries, ["cash from investing activity"]);
      wrap.innerHTML =
        '<div class="grid2">' +
          '<div class="panel">' + growthChartCard("Net Worth vs Total Borrowings — YoY Growth %", bsSeries.labels, bNw, bDebt, "#10b981", "#ef4444", "Net Worth", "Borrowings", "YoY") + '</div>' +
          '<div class="panel">' + growthChartCard("Operating Cash Flow (CFO) vs Investing Cash Flow — YoY", cfSeries.labels, cCfo, cCfi, "#3b82f6", "#f59e0b", "CFO", "Investing CF", "YoY") + '</div>' +
        '</div>' +
        '<div class="panel"><b style="display:block;margin-bottom:10px">Balance Sheet (₹ Cr)</b>' + renderTableHtml(currentData.tables.balance_sheet) + '</div>' +
        '<div class="panel"><b style="display:block;margin-bottom:10px">Cash Flow Statement (₹ Cr)</b>' + renderTableHtml(currentData.tables.cash_flow) + '</div>';
    }
    else if(activeTab === "ratios"){
      wrap.innerHTML =
        '<div class="panel"><b style="display:block;margin-bottom:10px">Efficiency &amp; Working Capital Ratios</b>' + renderTableHtml(currentData.tables.ratios_table) + '</div>' +
        '<div class="panel"><b style="display:block;margin-bottom:10px">Shareholding Pattern (%)</b>' + renderTableHtml(currentData.tables.shareholding) + '</div>';
    }
    else if(activeTab === "announcements"){
      const anns = currentData.announcements || [];
      const aSrc = currentData.announcements_source || "NSE → BSE";
      const cats = ["All", ...Array.from(new Set(anns.map(x => x.category).filter(Boolean)))];
      let selCat = "All";

      const annRow = a =>
          '<tr>' +
            '<td class="mu" style="text-align:left">' + esc(a.date || "—") + '</td>' +
            '<td style="text-align:left"><span class="tag ' + (a.source === "NSE" ? "g" : "a") + '">' + esc(a.source || "NSE") + '</span></td>' +
            '<td style="text-align:left"><span class="tag ' + sevCls(a.sev) + '">' + esc(a.category || "Disclosure") + '</span></td>' +
            '<td style="text-align:left;white-space:normal;min-width:260px"><b>' + esc(a.subject || "") + '</b><div class="mu" style="font-size:11.5px;margin-top:2px">' + esc(a.summary || "") + '</div></td>' +
            '<td style="text-align:left;white-space:normal;min-width:240px;color:var(--ink2)">' + esc(a.fy_impact || "") + '</td>' +
            '<td style="text-align:right">' + (a.url ? '<a class="btn pri" href="' + esc(safeUrl(a.url)) + '" target="_blank" rel="noopener" style="text-decoration:none">Filing ↗</a>' : '<span class="mu">—</span>') + '</td>' +
          '</tr>';

      const renderAnnTable = () => {
        const filtered = selCat === "All" ? anns : anns.filter(x => x.category === selCat);
        const rowsHtml = filtered.length ? filtered.map(a => annRow(a)
        ).join("") : '<tr><td colspan="6" class="mu" style="text-align:left">No announcements matching filter "' + esc(selCat) + '".</td></tr>';
        const tbEl = document.getElementById("annTbody");
        if(tbEl) tbEl.innerHTML = rowsHtml;
      };

      const filterBarHtml =
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">' +
          cats.map(c => '<button type="button" class="btn ann-cat-btn ' + (c === selCat ? "pri" : "") + '" data-cat="' + esc(c) + '">' + esc(c) + '</button>').join("") +
        '</div>';

      const initialRows = anns.length ? anns.map(a => annRow(a)
      ).join("") : '<tr><td colspan="6" class="mu" style="text-align:left">No recent announcements cached yet. Click <b>Refresh Data</b> to fetch latest NSE / BSE announcements.</td></tr>';

      wrap.innerHTML =
        '<div class="panel">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">' +
            '<div><b style="font-size:15px">Corporate Announcements — Category &amp; Typical Impact</b>' +
            '<div class="mu" style="font-size:11.5px">Categories and impact notes are keyword-based guidance from the filing title, not an analysis of the document. Order sizes are compared with last FY revenue when the title states an amount.</div>' +
            '<div class="mu" style="font-size:12px">Automatically refreshed whenever a stock report is scanned or <b>Refresh Data</b> is clicked (1st Preference: NSE · 2nd Preference: BSE).</div></div>' +
            '<span class="tag g">' + esc(aSrc) + ' (' + anns.length + ')</span>' +
          '</div>' +
          filterBarHtml +
          '<div class="scroll"><table><thead><tr>' +
            '<th style="text-align:left">Date</th>' +
            '<th style="text-align:left">Exchange</th>' +
            '<th style="text-align:left">Type</th>' +
            '<th style="text-align:left">Announcement &amp; Summary</th>' +
            '<th style="text-align:left">Typical Impact (generic guidance)</th>' +
            '<th style="text-align:right">Document</th>' +
          '</tr></thead><tbody id="annTbody">' + initialRows + '</tbody></table></div>' +
        '</div>';

      wrap.querySelectorAll(".ann-cat-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          selCat = btn.dataset.cat;
          wrap.querySelectorAll(".ann-cat-btn").forEach(b => b.classList.remove("pri"));
          btn.classList.add("pri");
          renderAnnTable();
        });
      });
    }
    else if(activeTab === "peers"){
      const checks = watchlist.map(w =>
        '<label style="display:inline-flex;align-items:center;gap:5px;margin-right:12px;cursor:pointer">' +
        '<input type="checkbox" class="peer-chk" value="' + esc(w.symbol) + '"' + (selectedPeers.has(w.symbol) ? " checked" : "") + '> ' + esc(w.symbol) + '</label>'
      ).join("");
      const selRows = watchlist.filter(w => selectedPeers.has(w.symbol));
      const srcKind = w => /nse xbrl/i.test(String(w.source_mode || "")) ? "NSE XBRL" : "Screener.in";
      const mixedSrc = new Set(selRows.map(srcKind)).size > 1;
      const rows = selRows.map(w => {
        const m = w.metrics || {};
        return '<tr><td><b>' + esc(w.symbol) + '</b></td><td class="mu">' + esc(srcKind(w)) + '<br><span style="font-size:10.5px">' + esc(w.fetched_at || "") + '</span></td><td>' + fmt(w.mcap, 0) + '</td><td>' + fmt(w.pe, 1) + '</td>' +
          '<td class="up">' + fmt(w.roce, 1) + '%</td><td>' + fmt(w.roe, 1) + '%</td>' +
          '<td>' + fmt(m.sales_3y, 1) + '%</td><td>' + fmt(m.pat_3y, 1) + '%</td>' +
          '<td>' + fmt(m.opm, 1) + '%</td><td>' + fmt(m.debt_eq, 2) + '</td><td>' + fmt(m.cfo_pat, 1) + '%</td><td><span class="tag ' + gradeCls(w.grade, w.score) + '">' + (w.grade === "Insufficient Data" ? "N/A" : w.score) + '</span></td></tr>';
      }).join("");
      wrap.innerHTML =
        '<div class="panel"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">' +
          '<b>Select Cached Stocks to Compare</b>' +
          '<div style="display:flex;gap:6px"><button type="button" class="btn pri" id="peerAllBtn">Select All</button><button type="button" class="btn" id="peerClrBtn">Clear</button></div>' +
        '</div><div style="margin-bottom:12px">' + checks + '</div>' +
        (mixedSrc ? '<div class="rf-item a" style="margin-bottom:10px"><b>Mixed data sources</b><span>Some selected stocks come from NSE XBRL and others from Screener.in. ROCE, ROE and P/E are calculated slightly differently by each source, and prices are as of each stock&#39;s fetch date. Refresh them from the same source for a like-for-like comparison.</span></div>' : '') +
        '<div class="scroll"><table><thead><tr><th>Symbol</th><th>Source / Fetched</th><th>MCap (Cr)</th><th>P/E</th><th>ROCE</th><th>ROE</th><th>3Y Sales</th><th>3Y PAT</th><th>OPM %</th><th>D/E</th><th>3Y CFO/PAT</th><th>Score</th></tr></thead><tbody>' +
        (rows || '<tr><td colspan="12" class="mu">Select at least 1 stock above.</td></tr>') + '</tbody></table></div></div>';
      const pAll = document.getElementById("peerAllBtn");
      const pClr = document.getElementById("peerClrBtn");
      if(pAll) pAll.addEventListener("click", () => { selectedPeers = new Set(watchlist.map(x => x.symbol)); renderCurrent(); });
      if(pClr) pClr.addEventListener("click", () => { selectedPeers = new Set(); renderCurrent(); });
      wrap.querySelectorAll(".peer-chk").forEach(ch => {
        ch.addEventListener("change", () => {
          if(ch.checked) selectedPeers.add(ch.value); else selectedPeers.delete(ch.value);
          renderCurrent();
        });
      });
    }
    else if(activeTab === "crosscheck"){
      wrap.innerHTML =
        '<div class="panel">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">' +
            '<div><b style="font-size:15px">Official NSE XBRL vs. Screener.in — Live Data Audit (' + esc(currentData.symbol) + ')</b>' +
            '<div class="mu" style="font-size:12px">Cross-checks Official NSE XBRL filings against Screener.in line-by-line and flags any variance.</div></div>' +
            '<button id="runCcBtn" class="btn ok" type="button">Run Live Cross-Check</button>' +
          '</div>' +
          '<div id="ccResultBox"><div class="mu">Click <b>Run Live Cross-Check</b> to fetch and compare Official NSE XBRL vs. Screener.in for ' + esc(currentData.symbol) + '.</div></div>' +
        '</div>';
      document.getElementById("runCcBtn").addEventListener("click", async () => {
        const b = document.getElementById("runCcBtn");
        const box = document.getElementById("ccResultBox");
        b.disabled = true; b.textContent = "Auditing...";
        box.innerHTML = '<div class="mu">Fetching live NSE XBRL &amp; Screener.in data for ' + esc(currentData.symbol) + '... (takes ~5-10 seconds)</div>';
        try {
          const cc = await api("/api/crosscheck?symbol=" + encodeURIComponent(currentData.symbol));
          const rowsHtml = (cc.rows || []).map(x =>
            '<tr><td style="text-align:left"><b>' + esc(x.metric) + '</b></td>' +
            '<td>' + (x.nse != null ? fmt(x.nse, 2) : "—") + '</td>' +
            '<td>' + (x.screener != null ? fmt(x.screener, 2) : "—") + '</td>' +
            '<td class="' + (x.sev === "g" ? "up" : (x.sev === "r" ? "dn" : "am")) + '">' + (x.var_pct != null ? (x.var_pct >= 0 ? "+" : "") + x.var_pct.toFixed(2) + "%" : "—") + '</td>' +
            '<td><span class="tag ' + esc(x.sev) + '">' + esc(x.status) + '</span></td>' +
            '<td class="mu" style="text-align:left;white-space:normal;min-width:210px">' + esc(x.note || "") + '</td></tr>'
          ).join("");
          box.innerHTML =
            '<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px">' +
              '<span class="tag g">Matched: ' + cc.matches + ' / ' + cc.compared + ' metrics</span>' +
              '<span class="mu" style="font-size:11.5px">' + esc(cc.period_note || "") + ' NSE (' + esc(cc.nse_mode) + ') vs Screener (' + esc(cc.screener_mode) + ')</span>' +
              '<a class="btn pri" href="' + esc(safeUrl(cc.nse_url)) + '" target="_blank" rel="noopener" style="text-decoration:none;margin-left:auto">Open NSE XBRL ↗</a>' +
              '<a class="btn" href="' + esc(safeUrl(cc.screener_url)) + '" target="_blank" rel="noopener" style="text-decoration:none">Open Screener.in ↗</a>' +
            '</div>' +
            '<div class="scroll"><table><thead><tr><th style="text-align:left">Metric</th><th>Official NSE XBRL</th><th>Screener.in</th><th>Variance %</th><th>Audit Status</th><th style="text-align:left">Accounting / Basis Note</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
          toast("Cross-check completed: " + cc.matches + "/" + cc.compared + " matched");
        } catch(err){
          box.innerHTML = '<div class="rf-item r"><b>Cross-Check Error</b><span>' + esc(err.message) + '</span></div>';
        } finally {
          b.disabled = false; b.textContent = "Run Live Cross-Check";
        }
      });
    }
    else if(activeTab === "notes"){
      const note = (thesisState.notes && thesisState.notes[currentData.symbol]) || {tag: "Watch", buyBelow: "", text: ""};
      wrap.innerHTML =
        '<div class="panel"><b style="display:block;margin-bottom:10px">Private Research Notes — ' + esc(currentData.symbol) + '</b>' +
        '<div class="notes-grid"><div>' +
          '<div class="field"><label>Conviction Tag</label><select id="nTag">' +
            ["Core", "Watch", "Avoid"].map(t => '<option value="' + t + '"' + (note.tag === t ? " selected" : "") + '>' + t + '</option>').join("") +
          '</select></div>' +
          '<div class="field"><label>Buy-Below Fair Price (₹)</label><input id="nBuy" type="number" step="1" value="' + esc(note.buyBelow || "") + '" placeholder="e.g. 1250"></div>' +
          '<button id="saveNoteBtn" class="btn ok" type="button" style="width:100%">Save Notes</button>' +
        '</div><div class="field"><label>Investment Thesis &amp; Key Risks</label><textarea id="nText" placeholder="Write your moat, triggers, and key risks here...">' + esc(note.text || "") + '</textarea></div></div></div>';
      document.getElementById("saveNoteBtn").addEventListener("click", async () => {
        const sym = currentData.symbol;
        const prevNotes = Object.assign({}, thesisState.notes || {});
        const next = Object.assign({}, thesisState, {notes: Object.assign({}, prevNotes)});
        next.notes[sym] = {
          tag: document.getElementById("nTag").value,
          buyBelow: document.getElementById("nBuy").value,
          text: document.getElementById("nText").value,
          updated: new Date().toISOString()
        };
        try {
          await api("/api/thesis", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(next)});
          thesisState = next;
          toast("Saved thesis notes for " + sym);
        } catch(err){
          toast("NOT saved: " + err.message + " — your text is still on screen; try again.");
        }
      });
    }
  }

  document.querySelectorAll(".tab").forEach(t => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
      t.classList.add("active");
      activeTab = t.dataset.tab;
      renderCurrent();
    });
  });

  document.getElementById("analyzeBtn").addEventListener("click", () => analyzeSymbol(document.getElementById("symInput").value, false));
  document.getElementById("symInput").addEventListener("keydown", e => { if(e.key === "Enter") analyzeSymbol(e.target.value, false); });
  document.getElementById("refreshBtn").addEventListener("click", () => currentData && analyzeSymbol(currentData.symbol, true, "auto"));

  let s07Symbols = [];
  function renderS07Pills(){
    const box = document.getElementById("s07Box");
    const pills = document.getElementById("s07Pills");
    const title = document.getElementById("s07Title");
    if(!s07Symbols.length){ box.style.display = "none"; return; }
    box.style.display = "block";
    title.textContent = "Scan 007 Picks (" + s07Symbols.length + ")";
    const cachedSet = new Set(watchlist.map(w => w.symbol));
    pills.innerHTML = s07Symbols.map(s =>
      '<span class="s07-pill' + (cachedSet.has(s) ? ' done' : '') + '" data-sym="' + esc(s) + '" title="Click to analyze ' + esc(s) + '">' + esc(s) + '</span>'
    ).join("");
    pills.querySelectorAll(".s07-pill").forEach(el => {
      el.addEventListener("click", () => {
        document.getElementById("symInput").value = el.dataset.sym;
        analyzeSymbol(el.dataset.sym, false, "auto");
      });
    });
  }

  // Website version: parse the user's own signal_history.csv in the browser (never uploaded)
  function parseCsv(text){
    const rows = []; let row = [], cell = "", q = false;
    text = String(text || "").replace(/^\ufeff/, "");
    for(let i = 0; i < text.length; i++){
      const c = text[i];
      if(q){
        if(c === '"' && text[i + 1] === '"'){ cell += '"'; i++; }
        else if(c === '"'){ q = false; }
        else cell += c;
      } else if(c === '"'){ q = true; }
      else if(c === ","){ row.push(cell); cell = ""; }
      else if(c === "\n" || c === "\r"){
        if(c === "\r" && text[i + 1] === "\n") i++;
        row.push(cell); rows.push(row); row = []; cell = "";
      } else cell += c;
    }
    if(cell !== "" || row.length){ row.push(cell); rows.push(row); }
    return rows.filter(r => r.some(x => String(x).trim()));
  }
  function activePicksFromCsv(text){
    const rows = parseCsv(text);
    if(rows.length < 2) return [];
    const hdr = rows[0].map(h => h.trim().toLowerCase());
    const si = hdr.indexOf("symbol") >= 0 ? hdr.indexOf("symbol") : 0;
    const ti = hdr.indexOf("status");
    const out = [];
    rows.slice(1).forEach(r => {
      if(ti >= 0 && String(r[ti] || "").trim().toUpperCase() !== "ACTIVE") return;
      const sym = String(r[si] || "").trim().toUpperCase();
      if(sym && !out.includes(sym)) out.push(sym);
    });
    return out;
  }
  if(STATIC){
    const picker = document.createElement("input");
    picker.type = "file"; picker.accept = ".csv,text/csv"; picker.style.display = "none";
    document.body.appendChild(picker);
    picker.addEventListener("change", () => {
      const f = picker.files && picker.files[0];
      if(!f) return;
      const rd = new FileReader();
      rd.onload = () => {
        s07Symbols = activePicksFromCsv(rd.result);
        picker.value = "";
        if(!s07Symbols.length){ toast("No ACTIVE picks found in that file."); return; }
        renderS07Pills();
        const have = new Set(watchlist.map(w => w.symbol));
        const missing = s07Symbols.filter(x => !have.has(x));
        toast("Loaded " + s07Symbols.length + " picks (" + (s07Symbols.length - missing.length) + " published on this site)." +
          (missing.length ? " Not yet published: " + missing.join(", ") : ""));
      };
      rd.readAsText(f);
    });
    document.getElementById("importBtn").textContent = "Import Scan 007 Picks (CSV)";
    document.getElementById("importBtn").title = "Choose your signal_history.csv — it is read in this browser and never uploaded";
    document.getElementById("importBtn").addEventListener("click", () => picker.click());
  }

  if(!STATIC) document.getElementById("importBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/import_scan007");
      if(!res.symbols || !res.symbols.length){
        const dirs = ((res.status || {}).search_dirs || []).join("  |  ");
        toast("No ACTIVE picks found in signal_history.csv. Looked in: " + (dirs || "(no folder configured)") + ". Set --scan007-dir or FIN_TERMINAL_SCAN007_DIR.");
        return;
      }
      s07Symbols = res.symbols;
      renderS07Pills();
      toast("Loaded " + s07Symbols.length + " Scan 007 picks! Click any stock or press Fetch All.");
    } catch(err){ toast(err.message); }
  });

  document.getElementById("fetchAllS07Btn").addEventListener("click", async () => {
    if(!s07Symbols.length) return;
    const btn = document.getElementById("fetchAllS07Btn");
    btn.disabled = true;
    const cachedSet = new Set(watchlist.map(w => w.symbol));
    const toFetch = s07Symbols.filter(s => !cachedSet.has(s));
    if(!toFetch.length){
      toast("All " + s07Symbols.length + " Scan 007 stocks are already cached!");
      btn.disabled = false;
      return;
    }
    for(let i = 0; i < toFetch.length; i++){
      btn.textContent = (i + 1) + "/" + toFetch.length;
      await analyzeSymbol(toFetch[i], false, "auto");
      renderS07Pills();
      if(i < toFetch.length - 1) await new Promise(r => setTimeout(r, 1200));
    }
    btn.textContent = "Fetch All";
    btn.disabled = false;
    toast("Finished fetching all Scan 007 picks!");
  });

  document.getElementById("backupBtn").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(thesisState, null, 2)], {type: "application/json"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "fin_terminal_notes_backup.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast("Backup downloaded");
  });
  document.getElementById("restoreBtn").addEventListener("click", () => document.getElementById("restoreFile").click());
  document.getElementById("restoreFile").addEventListener("change", ev => {
    const input = ev.target;
    const f = input.files && input.files[0];
    if(!f) return;
    const rd = new FileReader();
    rd.onload = async () => {
      let d;
      try {
        d = JSON.parse(String(rd.result || "{}"));
      } catch(e){ toast("Invalid JSON backup file"); input.value = ""; return; }
      if(!d || typeof d !== "object" || Array.isArray(d) || (d.notes != null && (typeof d.notes !== "object" || Array.isArray(d.notes)))){
        toast("Not a Fin Terminal notes backup (expected an object with a 'notes' object)");
        input.value = "";
        return;
      }
      if(d.notes == null) d.notes = {};
      const n = Object.keys(d.notes).length;
      if(!confirm("Replace ALL current notes with this backup (" + n + " stock(s))?")){ input.value = ""; return; }
      try {
        await api("/api/thesis", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(d)});
        thesisState = d;
        renderCurrent();
        toast("Notes restored successfully (" + n + " stocks)");
      } catch(e){ toast("Restore failed: " + e.message); }
      input.value = "";
    };
    rd.readAsText(f);
  });

  async function initStaticSite(){
    document.body.classList.add("static-site");
    const box = document.getElementById("siteInfo");
    const wfUrl = STATIC.repo ? "https://github.com/" + STATIC.repo + "/actions/workflows/publish-site.yml" : "";
    let st = {};
    try { st = await fetchJson("data/status.json"); } catch(e){}
    const failed = Object.keys(st.errors || {});
    box.innerHTML =
      '<div>Published data · ' + esc(st.generated_at || "unknown date") + '</div>' +
      '<div>Notes are saved in this browser only — use Backup Notes.</div>' +
      (failed.length ? '<div class="am">Last refresh failed for: ' + esc(failed.join(", ")) + '</div>' : '') +
      (wfUrl ? '<a href="' + esc(safeUrl(wfUrl)) + '" target="_blank" rel="noopener">Add stocks / refresh ↗</a>' : '');
    box.style.display = "block";
  }

  (async () => {
    if(STATIC) await initStaticSite();
    try { thesisState = await api("/api/thesis"); } catch(e){}
    await loadWatchlist();
    if(watchlist.length) analyzeSymbol(watchlist[0].symbol, false, "auto");
  })();
})();
