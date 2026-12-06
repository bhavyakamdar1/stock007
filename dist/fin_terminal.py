"""
Fin Terminal v2.0.0 — Standalone Fundamental & Financial Analysis Terminal (single-file edition).
Isolated companion to Scan 007 (runs on 127.0.0.1:8708 with its own SQLite DB).

Drop-in replacement for the original fin_terminal.py: keep it in the same folder and your
cache (fin_analysis.db), notes (fin_thesis_state.json) and ARCHIVE backups are used as before.

Run:      python fin_terminal.py            (needs:  pip install requests)
Options:  --port 8710   --data-dir PATH   --scan007-dir "D:/STOCK PIC"   --no-browser
          (also FIN_TERMINAL_PORT / FIN_TERMINAL_DATA_DIR / FIN_TERMINAL_SCAN007_DIR,
           or fin_terminal_config.json next to this file: {"port": 8708, "scan007_dir": "../STOCK PIC"})

Features:
  1. On-Demand NSE Stock Fundamental Analyzer (NSE XBRL -> BSE XBRL -> Screener.in)
  2. 5-Pillar Fundamental Health Scorecard (Growth, Profitability, Cash Quality, Balance Sheet, Valuation)
  3. Automated Red-Flag Scanner, Piotroski F-Score, DuPont, Detailed Ratio Library
  4. Interactive Intrinsic Value Sandbox (DCF with sensitivity matrix; justified P/B for lenders)
  5. Quarterly, Annual P&L, Balance Sheet, Cash Flow, Ratios & Shareholding Tables + SVG Charts
  6. Corporate Announcements, Peer Comparison, NSE vs Screener Audit
  7. Private Research Notes, 1-Click Scan 007 Import, JSON Backup/Restore

Generated from the fin_terminal package in github.com/bhavyakamdar1/stock007.
Not investment advice. For personal financial research only.
"""
import datetime as dt
import html as _html
import math
import os
from pathlib import Path
import re
from dataclasses import dataclass, field
import json
import sqlite3
import threading
import csv
from contextlib import closing
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
import requests
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import argparse
import shutil
import subprocess
import sys
import webbrowser

__version__ = '2.0.0'

# ==================== embedded dashboard (HTML / CSS / JS) ====================
_STATIC_INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fin Terminal — Fundamental Analysis</title>
<link rel="stylesheet" href="/static/app.css">
</head>
<body>
<div class="app-shell">
  <aside class="sidebar">
    <div class="sb-brand">
      <div class="logo">FT</div>
      <div><div class="sb-title">Fin Terminal</div><div class="sb-sub">Fundamental Engine</div></div>
    </div>
    <div class="sb-search">
      <div class="sb-search-row">
        <input id="symInput" type="text" placeholder="NSE Symbol (e.g. TECHM)">
        <button id="analyzeBtn" class="btn pri" type="button">Go</button>
      </div>
      <select id="srcSelect" class="btn" style="width:100%;height:28px;justify-content:flex-start">
        <option value="nse">Source: Official NSE XBRL</option>
        <option value="screener">Source: Screener.in</option>
      </select>
      <button id="importBtn" class="btn ok" type="button" style="width:100%">Import Scan 007 Picks</button>
    </div>
    <div class="site-info" id="siteInfo"></div>
    <div class="s07-box" id="s07Box">
      <div class="s07-head"><span id="s07Title">Scan 007 Picks</span><button id="fetchAllS07Btn" class="btn ok" style="height:22px;padding:0 8px;font-size:10px" type="button">Fetch All</button></div>
      <div class="s07-pills" id="s07Pills"></div>
    </div>
    <div class="sb-grp">Cached Watchlist (<span id="wlCount">0</span>)</div>
    <div class="watchlist" id="watchlistBox"></div>
  </aside>

  <div class="main-col">
    <header class="topbar">
      <div class="tb-left">
        <div class="tb-title" id="topTitle">Fin Terminal — Fundamental Analysis</div>
        <span id="topBadge" class="tag g" style="display:none"></span>
      </div>
      <div class="nav-tools">
        <a id="sourceLink" class="btn" href="#" target="_blank" rel="noopener" style="display:none;text-decoration:none">Source: Screener.in ↗</a>
        <button id="refreshBtn" class="btn ok" type="button" style="display:none">Refresh Data</button>
        <button id="backupBtn" class="btn pri" type="button">Backup Notes</button>
        <button id="restoreBtn" class="btn" type="button">Restore</button>
        <input id="restoreFile" type="file" accept=".json,application/json" style="display:none">
      </div>
    </header>

    <div class="tabs" id="tabBar" style="display:none">
      <div class="tab active" data-tab="overview">Overview &amp; Red Flags</div>
      <div class="tab" data-tab="fscore">Piotroski &amp; DuPont</div>
      <div class="tab" data-tab="finratios">Financial Ratios</div>
      <div class="tab" data-tab="valuation">Intrinsic Value</div>
      <div class="tab" data-tab="quarters">Quarterly</div>
      <div class="tab" data-tab="pl">Annual P&amp;L</div>
      <div class="tab" data-tab="bs">Balance Sheet &amp; CF</div>
      <div class="tab" data-tab="ratios">Shareholding</div>
      <div class="tab" data-tab="announcements">Corporate Announcements</div>
      <div class="tab" data-tab="peers">Peers</div>
      <div class="tab" data-tab="crosscheck">NSE vs Screener Audit</div>
      <div class="tab" data-tab="notes">Notes</div>
    </div>

    <main class="wrap" id="mainWrap">
      <div class="empty-hero">
        <h2>Fundamental &amp; Financial Analysis Terminal</h2>
        <p>Enter any NSE symbol on the left (such as <b>TECHM</b>, <b>SUNPHARMA</b>, <b>HAL</b>, or <b>OBEROIRLTY</b>) or click <b>Import Scan 007 Picks</b> to analyze financials, red flags, and intrinsic value.</p>
      </div>
    </main>
  </div>
</div>
<div id="toast" class="toast"></div>

<script src="/static/app.js"></script>
</body>
</html>
"""

_STATIC_APP_CSS = r""":root{
  --bg:#000000;--rail:#050507;--surf:#0a0a0c;--surf2:#111115;--surf3:#18181d;
  --line:#1d1d22;--line2:#2c2c34;--ink:#f4f4f5;--ink2:#d4d4d8;--mute:#71717a;
  --up:#10b981;--up-bg:rgba(16,185,129,.12);--up-bd:rgba(16,185,129,.35);
  --dn:#ef4444;--dn-bg:rgba(239,68,68,.12);--dn-bd:rgba(239,68,68,.35);
  --am:#f59e0b;--am-bg:rgba(245,158,11,.12);--am-bd:rgba(245,158,11,.35);
  --blue:#3b82f6;--blue-bg:rgba(59,130,246,.14);--blue-bd:rgba(59,130,246,.42);
  --rail-w:248px;--top-h:54px;
}
*{box-sizing:border-box}
html{background:var(--bg);scroll-behavior:smooth}
body{
  margin:0;color:var(--ink);background:var(--bg);
  font:13px/1.5 "Segoe UI Variable Text","Segoe UI",Inter,system-ui,-apple-system,sans-serif;
  font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased;
}
.app-shell{display:flex;min-height:100vh}
.sidebar{
  position:fixed;left:0;top:0;bottom:0;width:var(--rail-w);
  background:var(--rail);border-right:1px solid var(--line);
  display:flex;flex-direction:column;z-index:30;
}
.sb-brand{
  height:var(--top-h);padding:0 16px;display:flex;align-items:center;gap:10px;
  border-bottom:1px solid var(--line);
}
.logo{
  width:28px;height:28px;border-radius:7px;display:grid;place-items:center;
  background:#3b82f6;color:#fff;font-weight:800;font-size:12px;flex-shrink:0;
}
.sb-title{font-size:13.5px;font-weight:700;color:#fff;line-height:1.1}
.sb-sub{font-size:10px;font-weight:600;color:var(--mute);letter-spacing:.08em;text-transform:uppercase}
.sb-search{padding:12px 12px 8px;border-bottom:1px solid var(--line);display:flex;flex-direction:column;gap:7px}
.sb-search-row{display:flex;gap:6px}
.sb-search input{
  flex:1;min-width:0;height:30px;padding:0 9px;border-radius:6px;
  border:1px solid var(--line2);background:#000;color:#fff;
  font:600 12px/1 inherit;text-transform:uppercase;
}
.sb-search input:focus{outline:none;border-color:var(--blue)}
.sb-grp{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#52525b;padding:10px 12px 4px}
.watchlist{flex:1;overflow-y:auto;padding:4px 8px 12px;display:flex;flex-direction:column;gap:3px}
.wl-item{
  display:flex;align-items:center;justify-content:space-between;gap:6px;
  padding:7px 10px;border-radius:6px;cursor:pointer;border:1px solid transparent;
  transition:background .12s,border-color .12s;
}
.wl-item:hover{background:#121216}
.wl-item.active{background:#16161d;border-color:var(--line2)}
.wl-sym{font-weight:700;font-size:12.5px;color:#fff}
.wl-sub{font-size:10.5px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:130px}
.wl-sc{font-size:11px;font-weight:700;padding:1px 6px;border-radius:99px}
.wl-right{display:flex;align-items:center;gap:4px}
.wl-del{visibility:hidden;width:18px;height:18px;padding:0;border:0;border-radius:4px;background:transparent;color:var(--mute);font:700 13px/1 inherit;cursor:pointer}
.wl-item:hover .wl-del{visibility:visible}
.wl-del:hover{background:var(--dn-bg);color:#f87171}
.main-col{flex:1;margin-left:var(--rail-w);min-width:0;display:flex;flex-direction:column}
.topbar{
  position:sticky;top:0;z-index:25;height:var(--top-h);
  background:rgba(0,0,0,.92);backdrop-filter:blur(12px);
  border-bottom:1px solid var(--line);padding:0 22px;
  display:flex;align-items:center;justify-content:space-between;gap:12px;
}
.tb-left{display:flex;align-items:center;gap:12px;min-width:0}
.tb-title{font-size:14.5px;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nav-tools{display:flex;align-items:center;gap:6px;flex-shrink:0}
.btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  cursor:pointer;height:28px;padding:0 11px;border-radius:6px;
  border:1px solid #2c2c34;background:#141418;color:#e4e4e7;
  font:600 11.5px/1 inherit;white-space:nowrap;transition:all .14s;
}
.btn:hover{border-color:#52525b;color:#fff;background:#1f1f25}
.btn.pri{background:var(--blue-bg);border-color:var(--blue-bd);color:#93c5fd}
.btn.pri:hover{background:#2563eb;border-color:#3b82f6;color:#fff}
.btn.ok{background:var(--up-bg);border-color:var(--up-bd);color:#34d399}
.btn.ok:hover{background:#059669;border-color:#10b981;color:#fff}
.btn:disabled{opacity:.5;cursor:not-allowed}

.tabs{
  display:flex;gap:2px;padding:8px 22px 0;border-bottom:1px solid var(--line);
  background:var(--bg);flex-wrap:wrap;
}
.tab{
  padding:7px 11px;font-size:11.5px;font-weight:600;color:var(--mute);
  cursor:pointer;border-bottom:2px solid transparent;white-space:nowrap;
}
.s07-box{padding:6px 10px 8px;border-bottom:1px solid var(--line);display:none}
.s07-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:10px;font-weight:700;text-transform:uppercase;color:var(--up)}
.s07-pills{display:flex;flex-wrap:wrap;gap:4px;max-height:140px;overflow-y:auto}
.s07-pill{
  padding:3px 7px;border-radius:5px;font-size:10.5px;font-weight:700;cursor:pointer;
  background:#121216;border:1px solid var(--line2);color:var(--ink2);transition:all .12s;
}
.s07-pill:hover{border-color:var(--blue);color:#fff;background:var(--blue-bg)}
.s07-pill.done{border-color:var(--up-bd);color:#34d399;background:var(--up-bg)}
.dp-eq{
  display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;
  padding:14px 16px;border-radius:8px;background:#000;border:1px solid var(--line2);margin:10px 0 14px;
}
.dp-box{text-align:center;flex:1;min-width:110px}
.dp-box small{display:block;font-size:10px;text-transform:uppercase;color:var(--mute);font-weight:700}
.dp-box b{display:block;font-size:20px;margin-top:2px}
.dp-op{font-size:18px;font-weight:700;color:var(--mute)}
.tab:hover{color:#fff}
.tab.active{color:#fff;border-bottom-color:var(--blue)}

.wrap{padding:18px 22px 56px;max-width:1440px;width:100%}
.panel{background:var(--surf);border:1px solid var(--line);border-radius:8px;padding:16px 18px;margin-bottom:14px}
.kp{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin-bottom:14px}
.kcard{background:var(--surf);padding:12px 14px;border:1px solid var(--line);border-radius:8px}
.kcard small{display:block;color:var(--mute);font-size:10px;text-transform:uppercase;letter-spacing:.08em;font-weight:700}
.kcard b{display:block;font-size:19px;font-weight:700;margin:3px 0 1px}
.kcard span{font-size:11px;color:var(--mute)}
.pillars{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-bottom:14px}
.pcard{background:var(--surf2);border:1px solid var(--line);border-radius:8px;padding:12px 14px;border-top:2px solid var(--line2)}
.pcard.g{border-top-color:var(--up)}.pcard.a{border-top-color:var(--am)}.pcard.r{border-top-color:var(--dn)}
.pcard small{display:flex;justify-content:space-between;color:var(--mute);font-size:10px;text-transform:uppercase;font-weight:700}
.pcard b{display:block;font-size:12.5px;margin-top:6px;color:#fff}

.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-bottom:14px}
.rf-item{padding:10px 12px;border-radius:7px;border:1px solid var(--line);margin-bottom:8px;background:var(--surf2)}
.rf-item.r{border-color:var(--dn-bd);background:var(--dn-bg)}
.rf-item.a{border-color:var(--am-bd);background:var(--am-bg)}
.rf-item.g{border-color:var(--up-bd);background:var(--up-bg)}
.rf-item b{display:block;font-size:12.5px;margin-bottom:2px}
.rf-item span{font-size:12px;color:var(--ink2)}
.rf-item span b{display:inline;font-size:inherit;margin:0}
.num-in{background:var(--surf2);color:var(--ink);border:1px solid var(--line2);border-radius:6px;height:28px;padding:0 8px;width:160px;margin-top:3px;font:inherit}

.tag{display:inline-block;padding:2px 8px;border-radius:99px;font-size:10.5px;font-weight:600;border:1px solid}
.tag.g{color:#34d399;border-color:var(--up-bd);background:var(--up-bg)}
.tag.a{color:#fbbf24;border-color:var(--am-bd);background:var(--am-bg)}
.tag.r{color:#f87171;border-color:var(--dn-bd);background:var(--dn-bg)}
.up{color:var(--up)}.dn{color:var(--dn)}.am{color:var(--am)}.mu{color:var(--mute)}

.scroll{overflow-x:auto;border:1px solid var(--line);border-radius:8px;background:var(--surf)}
table{border-collapse:collapse;width:100%;min-width:760px}
th{
  padding:9px 11px;text-align:right;font-weight:700;font-size:10px;text-transform:uppercase;
  letter-spacing:.06em;color:var(--mute);background:var(--surf2);border-bottom:1px solid var(--line);white-space:nowrap;
}
td{padding:8px 11px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap;font-size:12.5px}
th:first-child,td:first-child{text-align:left;padding-left:14px;position:sticky;left:0;background:var(--surf2);font-weight:600}
tbody td:first-child{background:var(--surf)}
tbody tr:hover td{background:#121216}

.slider-row{display:flex;align-items:center;gap:12px;margin:10px 0}
.slider-row label{width:190px;font-size:12px;color:var(--ink2);font-weight:600}
.slider-row input[type=range]{flex:1;accent-color:var(--blue)}
.slider-row b{width:64px;text-align:right;font-size:13px}
.val-out{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:14px}
.val-box{background:#000;border:1px solid var(--line2);border-radius:7px;padding:12px 14px}
.val-box small{display:block;font-size:10px;text-transform:uppercase;color:var(--mute);font-weight:700}
.val-box b{display:block;font-size:20px;margin-top:4px}

.notes-grid{display:grid;grid-template-columns:220px 1fr;gap:14px}
.field{display:flex;flex-direction:column;gap:4px;margin-bottom:10px}
.field label{font-size:10.5px;text-transform:uppercase;color:var(--mute);font-weight:700}
.field input,.field select,.field textarea{
  padding:8px 10px;border-radius:6px;border:1px solid var(--line2);
  background:#000;color:#fff;font:500 12.5px/1.4 inherit;
}
.field textarea{min-height:130px;resize:vertical}

.empty-hero{
  text-align:center;padding:64px 24px;border:1px dashed var(--line2);
  border-radius:10px;background:var(--surf);max-width:620px;margin:40px auto;
}
.empty-hero h2{margin:0 0 8px;font-size:20px}
.empty-hero p{margin:0 0 18px;color:var(--mute);font-size:13px}
.toast{
  position:fixed;right:20px;bottom:20px;background:var(--surf3);color:#fff;border:1px solid var(--line2);
  padding:10px 15px;border-radius:8px;font-size:12px;font-weight:600;
  box-shadow:0 10px 28px rgba(0,0,0,.8);opacity:0;pointer-events:none;transition:opacity .2s;z-index:60;
}
.toast.show{opacity:1}
@media(max-width:1100px){.kp{grid-template-columns:repeat(3,1fr)}.pillars{grid-template-columns:repeat(2,1fr)}.grid2{grid-template-columns:1fr}}
@media(max-width:860px){.sidebar{display:none}.main-col{margin-left:0}.notes-grid{grid-template-columns:1fr}}
.site-info{display:none;padding:8px 12px;border-bottom:1px solid var(--line);font-size:10.5px;line-height:1.5;color:var(--mute)}
.site-info a{color:#93c5fd;text-decoration:none;font-weight:700}
.static-site #refreshBtn,.static-site .wl-del,.static-site #srcSelect,.static-site #fetchAllS07Btn,
.static-site .tab[data-tab="crosscheck"]{display:none !important}
"""

_STATIC_APP_JS = r"""(function(){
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
"""


# ==================== utils ====================
def _clean_text(s):
    if not s:
        return ""
    txt = re.sub(r"<[^>]+>", " ", str(s))
    txt = re.sub(r"\[\d+\]", "", txt)
    return _html.unescape(re.sub(r"\s+", " ", txt)).strip()


def _to_float(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in ("-", "--", "N/A", "NA", "None"):
        return None
    s = s.replace(",", "").replace("₹", "").replace("%", "").replace("Cr.", "").strip()
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_any_date(val):
    s = str(val or "").strip()
    if not s:
        return None
    # Try the whole string first, then without any time part ("31-Mar-2024 17:30:00", "2024-03-31T00:00:00")
    candidates = [s]
    head = re.split(r"[\sT]", s, maxsplit=1)[0].strip()
    if head and head != s:
        candidates.append(head)
    for cand in candidates:
        for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%B-%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y"):
            try:
                return dt.datetime.strptime(cand, fmt).date()
            except ValueError:
                pass
    return None


def _cagr_pct(v_old, v_new, yrs):
    if v_old is None or v_new is None or v_old <= 0 or v_new <= 0 or yrs <= 0:
        return None
    return round(((v_new / v_old) ** (1.0 / yrs) - 1.0) * 100.0, 1)


def _label_to_end_date(lbl):
    """Convert Screener header like 'Mar 2024' or 'Dec 2023' to ISO end date '2024-03-31'."""
    s = str(lbl or "").strip()
    if not s or "ttm" in s.lower():
        return None
    for fmt in ("%b %Y", "%B %Y"):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            # Last day of that month
            nxt = dt.date(d.year + (1 if d.month == 12 else 0), (d.month % 12) + 1, 1)
            return (nxt - dt.timedelta(days=1)).isoformat()
        except ValueError:
            pass
    return None


def _atomic_write_text(path, text):
    """Write to a temp file and swap it in, so a crash mid-write never leaves a half-written file."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _clean_symbol(raw):
    return re.sub(r"[^A-Z0-9&_-]", "", str(raw or "").strip().upper())


# ==================== config ====================
PROJECT_ROOT = Path(__file__).resolve().parent

DEFAULT_HOST = "127.0.0.1"  # never listen on other interfaces: the API has no login
DEFAULT_PORT = 8708
CONFIG_FILE_NAME = "fin_terminal_config.json"
MAX_POST_BYTES = 5 * 1024 * 1024

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT)
    # Folder holding Scan 007's signal_history.csv / nse_history.db / ind_nifty500list.csv.
    # None = look next to the data folder, then in ../STOCK PIC (the original layout).
    scan007_dir: Path = None

    @property
    def db_path(self):
        return self.data_dir / "fin_analysis.db"

    @property
    def notes_path(self):
        return self.data_dir / "fin_thesis_state.json"

    @property
    def backup_dir(self):
        return self.data_dir / "ARCHIVE" / "auto_backups"

    def scan007_dirs(self):
        if self.scan007_dir is not None:
            return [Path(self.scan007_dir)]
        return [self.data_dir, self.data_dir.parent / "STOCK PIC"]

    def scan007_file(self, name):
        """First existing copy of a Scan 007 file, or None."""
        for d in self.scan007_dirs():
            p = Path(d) / name
            if p.exists():
                return p
        return None


settings = Settings()


def _read_config_file(data_dir):
    p = Path(data_dir) / CONFIG_FILE_NAME
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def configure(port=None, data_dir=None, scan007_dir=None, environ=None):
    """Resolve settings from flags > environment > config file > defaults and install them globally."""
    env = os.environ if environ is None else environ
    ddir = data_dir or env.get("FIN_TERMINAL_DATA_DIR") or PROJECT_ROOT
    ddir = Path(ddir).expanduser().resolve()
    cfg = _read_config_file(ddir)

    port_v = port or env.get("FIN_TERMINAL_PORT") or cfg.get("port") or DEFAULT_PORT
    try:
        port_v = int(port_v)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid port: {port_v!r}")
    if not 1 <= port_v <= 65535:
        raise ValueError(f"Port out of range: {port_v}")

    s07 = scan007_dir or env.get("FIN_TERMINAL_SCAN007_DIR") or cfg.get("scan007_dir")
    s07 = Path(s07).expanduser() if s07 else None
    if s07 is not None and not s07.is_absolute():
        s07 = (ddir / s07).resolve()

    settings.port = port_v
    settings.data_dir = ddir
    settings.scan007_dir = s07
    return settings


# ==================== tables ====================
def _find_row(table, keywords):
    for row in (table or {}).get("rows", []) or []:
        if not row:
            continue
        lbl = str(row[0]).lower()
        if any(k in lbl for k in keywords):
            return row
    return None


def _hdr_labels(table, skip_ttm=True):
    hdrs = (table or {}).get("headers") or []
    out = []
    for h in hdrs[1:]:
        s = str(h or "").strip()
        if not s or (skip_ttm and "ttm" in s.lower()):
            continue
        out.append(s)
    return out


def _series_map(table, keywords, skip_ttm=True):
    """{column label: float or None} for the first row matching keywords, in column order."""
    row = _find_row(table, keywords)
    hdrs = (table or {}).get("headers") or []
    out = {}
    if not row:
        return out
    for i in range(1, min(len(row), len(hdrs))):
        lbl = str(hdrs[i] or "").strip()
        if not lbl or (skip_ttm and "ttm" in lbl.lower()):
            continue
        out[lbl] = _to_float(row[i])
    return out


# ==================== analysis ====================
# ---------- Fundamental Analytics & Red-Flag Engine ----------
#
# All series are read as {column label -> value}, keeping blank cells as None, and are lined up on the
# same fiscal-year labels. This guarantees that "latest year" and "previous year" always mean the same
# year for every line item (a blank cell can no longer shift values into the wrong year).

# Rule-of-thumb thresholds by sector type. Edit these to suit your own view.
#   opm: (good, ok) operating margin %;  pe: (cheap, fair) P/E;  roce: (good, ok) %
SECTOR_PROFILES = {
    "financial":     {"label": "Banks / NBFCs / Insurance", "opm": (None, None), "pe": (15, 25), "roce": (None, None)},
    "it_services":   {"label": "IT / Software",              "opm": (20, 12),    "pe": (25, 40), "roce": (25, 15)},
    "fmcg_consumer": {"label": "FMCG / Consumer",            "opm": (18, 10),    "pe": (35, 60), "roce": (25, 15)},
    "pharma_health": {"label": "Pharma / Healthcare",        "opm": (20, 12),    "pe": (30, 45), "roce": (18, 12)},
    "retail_trading": {"label": "Retail / Trading",          "opm": (10, 5),     "pe": (40, 70), "roce": (18, 12)},
    "capital_heavy": {"label": "Capital-intensive / Cyclical", "opm": (18, 10),  "pe": (15, 25), "roce": (15, 10)},
    "default":       {"label": "General",                    "opm": (18, 10),    "pe": (22, 40), "roce": (18, 12)},
}

_SECTOR_PATTERNS = [
    ("financial", r"\bbank|nbfc|non[- ]banking|housing financ|micro ?financ|insurance|financial (?:services|institution)|"
                  r"finance -|lending|asset management|wealth management|broking|stockbroking|capital markets|investment compan"),
    ("it_services", r"software|\bit\b|it services|it - |information technology|computers"),
    ("pharma_health", r"pharma|healthcare|hospital|diagnostic|biotech|drug"),
    ("fmcg_consumer", r"fmcg|personal care|household|food|beverage|tobacco|consumer|paints|dairy|alcohol|breweries"),
    ("retail_trading", r"retail|trading|distribution|e-?commerce|department store"),
    ("capital_heavy", r"cement|steel|metal|iron|alumin|copper|zinc|mining|power|utilit|oil|gas|refiner|petro|chemical|"
                      r"fertili|paper|textile|sugar|construction|infrastructure|realty|real estate|auto|shipping|airline"),
]


def _sector_profile(data, pl):
    sector = str(data.get("sector") or "").lower()
    if data.get("is_lender") or _find_row(pl, ["financing profit", "financing margin"]):
        return "financial"
    for key, pat in _SECTOR_PATTERNS:
        if re.search(pat, sector):
            return key
    return "default"


def _fiscal_years(pl, bs, cf):
    """Fiscal-year labels to align on: the P&L's annual columns (so half-year balance-sheet columns are ignored)."""
    return _hdr_labels(pl) or _hdr_labels(bs) or _hdr_labels(cf)


def _at(m, years, idx):
    """Value of series m at position idx of years (None if out of range / blank)."""
    if idx is None or idx < 0 or idx >= len(years):
        return None
    return m.get(years[idx])


def _last_idx(years, *maps):
    """Index of the latest year in which every given series has a value."""
    for i in range(len(years) - 1, -1, -1):
        if all(m.get(years[i]) is not None for m in maps):
            return i
    return None


def _ordered_vals(m):
    return [v for v in m.values() if v is not None]


def _avg(a, b):
    if a is None:
        return None
    return (a + b) / 2.0 if b is not None else a


def _cagr_from_series(m, years, ref_idx, n):
    """CAGR over n fiscal years ending at ref_idx; None if either end is missing or not positive."""
    if ref_idx is None or ref_idx - n < 0:
        return None
    return _cagr_pct(_at(m, years, ref_idx - n), _at(m, years, ref_idx), n)


def _growth_sub_score(cagr_v, start, end, good, ok):
    """
    10 / 6 / 2 points from a CAGR. When the CAGR is undefined because of losses:
      - slipped from profit into loss (end <= 0): 0 points
      - turnaround from loss to profit: 6 points
    Returns (points or None if no data, note).
    """
    if cagr_v is not None:
        return (10 if cagr_v >= good else (6 if cagr_v >= ok else 2)), ""
    if end is not None and end <= 0:
        return 0, "declined into losses"
    if start is not None and end is not None and start <= 0 < end:
        return 6, "turnaround from loss"
    return None, ""


_CLEAN_SHARE_MULTIPLES = (1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 10.0)


def _share_count_change(sh_t, sh_t1):
    """
    Classify a change in share count. Returns (kind, ratio):
      kind = "bonus_split" (clean multiple: 1:1 bonus, 2:1 split, ...), "dilution", "reduction", "flat", or None.
    """
    if sh_t is None or sh_t1 is None or sh_t1 <= 0 or sh_t <= 0:
        return None, None
    r = sh_t / sh_t1
    if r >= 1.4 and any(abs(r / c - 1.0) <= 0.03 for c in _CLEAN_SHARE_MULTIPLES):
        return "bonus_split", r
    if r > 1.02:
        return "dilution", r
    if r < 0.98:
        return "reduction", r
    return "flat", r


def _share_series(m_pat, m_eps, m_eq, years):
    """
    Share count proxy per year: PAT / EPS (unchanged by face-value or capital reclassification),
    falling back to equity share capital. Bonus issues and splits are recognised separately.
    """
    out, basis = {}, {}
    for y in years:
        p, e = m_pat.get(y), m_eps.get(y)
        if p is not None and e is not None and abs(e) > 1e-9 and abs(p) > 1e-9 and (p > 0) == (e > 0):
            out[y] = abs(p / e)
            basis[y] = "PAT ÷ EPS"
        elif m_eq.get(y) is not None:
            out[y] = m_eq.get(y)
            basis[y] = "Equity Capital"
    return out, basis


def _compute_piotroski(ctx):
    """9-point Piotroski F-Score on year-aligned data (not applicable to lenders)."""
    if ctx["is_fin"]:
        return {
            "applicable": False, "score": None, "tested": 0,
            "verdict": "Not applicable to banks / NBFCs / insurers",
            "checks": [],
        }
    Y = ctx["years"]
    M = ctx["m"]
    t = _last_idx(Y, M["pat"], M["ta"])
    if t is None:
        t = _last_idx(Y, M["pat"])
    t1 = (t - 1) if (t is not None and t >= 1) else None
    t2 = (t - 2) if (t is not None and t >= 2) else None

    def a(key, idx):
        return _at(M[key], Y, idx)

    pat1, pat0 = a("pat", t), a("pat", t1)
    cfo1 = a("cfo", t)
    ta1, ta0, ta_2 = a("ta", t), a("ta", t1), a("ta", t2)
    borr1, borr0 = a("borr", t), a("borr", t1)
    opm1, opm0 = a("opm", t), a("opm", t1)
    sales1, sales0 = a("sales", t), a("sales", t1)

    # ROA and asset turnover on AVERAGE assets (closing assets only when the earlier year is missing)
    avg_ta1, avg_ta0 = _avg(ta1, ta0), _avg(ta0, ta_2)
    roa1 = (pat1 / avg_ta1 * 100.0) if (pat1 is not None and avg_ta1 and avg_ta1 > 0) else None
    roa0 = (pat0 / avg_ta0 * 100.0) if (pat0 is not None and avg_ta0 and avg_ta0 > 0) else None
    lev1 = (borr1 / ta1 * 100.0) if (borr1 is not None and ta1 and ta1 > 0) else None
    lev0 = (borr0 / ta0 * 100.0) if (borr0 is not None and ta0 and ta0 > 0) else None
    at1 = (sales1 / avg_ta1) if (sales1 is not None and avg_ta1 and avg_ta1 > 0) else None
    at0 = (sales0 / avg_ta0) if (sales0 is not None and avg_ta0 and avg_ta0 > 0) else None

    # Liquidity: real current ratio where filed (NSE XBRL); Screener's Other Assets / Other Liabilities otherwise
    ca1, ca0, cl1, cl0 = a("ca", t), a("ca", t1), a("cl", t), a("cl", t1)
    if None not in (ca1, ca0, cl1, cl0) and cl1 > 0 and cl0 > 0:
        liq1, liq0, liq_name = ca1 / cl1, ca0 / cl0, "Current Ratio"
    else:
        oa1, oa0, ol1, ol0 = a("oa", t), a("oa", t1), a("ol", t), a("ol", t1)
        liq1 = (oa1 / ol1) if (oa1 is not None and ol1 and ol1 > 0) else None
        liq0 = (oa0 / ol0) if (oa0 is not None and ol0 and ol0 > 0) else None
        liq_name = "Other Assets ÷ Other Liabilities (Screener proxy, not a true current ratio)"

    sh_map, sh_basis = ctx["shares"], ctx["shares_basis"]
    sh1 = sh_map.get(Y[t]) if t is not None else None
    sh0 = sh_map.get(Y[t1]) if t1 is not None else None
    sh_kind, sh_ratio = _share_count_change(sh1, sh0)

    yr_t = Y[t] if t is not None else "t"
    yr_t1 = Y[t1] if t1 is not None else "t-1"
    checks = []

    def _add(cat, name, passed, calc_txt, formula):
        """passed: True / False / None (None = not enough data, shown as N/A and not counted)."""
        checks.append({
            "cat": cat,
            "name": name,
            "pass": passed if passed is None else bool(passed),
            "calc": calc_txt,
            "formula": formula,
        })

    _add("Profitability", "1. Positive Net Income",
         None if pat1 is None else pat1 > 0,
         f"PAT {yr_t} = ₹{pat1:,.0f} Cr" if pat1 is not None else "N/A", "Net Profit > 0")
    _add("Profitability", "2. Positive Operating Cash Flow",
         None if cfo1 is None else cfo1 > 0,
         f"CFO {yr_t} = ₹{cfo1:,.0f} Cr" if cfo1 is not None else "N/A", "CFO > 0")
    _add("Profitability", "3. Improving ROA",
         None if (roa1 is None or roa0 is None) else roa1 > roa0,
         f"{yr_t}: {roa1:.2f}% vs {yr_t1}: {roa0:.2f}%" if (roa1 is not None and roa0 is not None) else "N/A",
         "ROA(t) > ROA(t-1), on average total assets")
    _add("Profitability", "4. Cash Flow Quality (Accruals)",
         None if (cfo1 is None or pat1 is None) else cfo1 > pat1,
         f"CFO ₹{cfo1:,.0f} vs PAT ₹{pat1:,.0f}" if (cfo1 is not None and pat1 is not None) else "N/A", "CFO > Net Profit")
    if borr1 == 0:
        lev_pass, lev_calc = True, "Debt-free"
    elif lev1 is not None and lev0 is not None:
        lev_pass, lev_calc = lev1 <= lev0, f"Debt/Assets {lev1:.1f}% vs {lev0:.1f}%"
    else:
        lev_pass, lev_calc = None, "N/A"
    _add("Leverage & Liquidity", "5. Lower / Zero Leverage", lev_pass, lev_calc, "Debt/Assets(t) <= Debt/Assets(t-1)")
    _add("Leverage & Liquidity", "6. Improving Liquidity",
         None if (liq1 is None or liq0 is None) else liq1 > liq0,
         f"{liq_name}: {liq1:.2f}x vs {liq0:.2f}x" if (liq1 is not None and liq0 is not None) else "N/A",
         liq_name + " (t) > (t-1)")
    if sh_kind is None:
        dil_pass, dil_calc = None, "N/A"
    elif sh_kind == "bonus_split":
        dil_pass, dil_calc = True, f"Share count ×{sh_ratio:.2f} — bonus issue / split (no dilution)"
    elif sh_kind == "dilution":
        dil_pass, dil_calc = False, f"Share count +{(sh_ratio - 1) * 100:.1f}% (basis: {sh_basis.get(Y[t], '')})"
    else:
        dil_pass, dil_calc = True, f"Share count {(sh_ratio - 1) * 100:+.1f}% (basis: {sh_basis.get(Y[t], '')})"
    _add("Leverage & Liquidity", "7. No Equity Dilution", dil_pass, dil_calc,
         "Shares(t) <= Shares(t-1); bonus issues / splits are not dilution")
    _add("Operating Efficiency", "8. Improving Operating Margin",
         None if (opm1 is None or opm0 is None) else opm1 > opm0,
         f"OPM {opm1:.1f}% vs {opm0:.1f}%" if (opm1 is not None and opm0 is not None) else "N/A", "OPM %(t) > OPM %(t-1)")
    _add("Operating Efficiency", "9. Improving Asset Turnover",
         None if (at1 is None or at0 is None) else at1 > at0,
         f"{at1:.2f}x vs {at0:.2f}x" if (at1 is not None and at0 is not None) else "N/A",
         "Sales ÷ avg Assets (t) > (t-1)")

    tested = sum(1 for c in checks if c["pass"] is not None)
    score = sum(1 for c in checks if c["pass"] is True)
    if tested < 6:
        verdict = f"Insufficient data ({tested} of 9 tests could be run)"
    else:
        ratio = score / tested
        verdict = "Strong Financial Health" if ratio >= 0.78 else ("Moderate / Average" if ratio >= 0.44 else "Weak / High Risk")
        if tested < 9:
            verdict += f" ({tested} of 9 tests had data)"
    return {"applicable": True, "score": score, "tested": tested, "verdict": verdict, "checks": checks}


def _compute_dupont(ctx):
    """3-Step DuPont ROE Breakdown on year-aligned data: ROE = Net Margin x Asset Turnover x Equity Multiplier."""
    Y, M = ctx["years"], ctx["m"]
    rows = []
    for i, y in enumerate(Y):
        s, p, ta = M["sales"].get(y), M["pat_own"].get(y), M["ta"].get(y)
        eq, res = M["eq"].get(y), M["res"].get(y)
        if None in (s, p, ta, eq, res):
            continue
        nw = eq + res
        npm = (p / s * 100.0) if s else None
        at = (s / ta) if ta else None
        em = (ta / nw) if nw > 0 else None
        roe_d = (npm * at * em) if (npm is not None and at is not None and em is not None) else None
        borr = M["borr"].get(y)
        rows.append({
            "year": y,
            "npm": round(npm, 2) if npm is not None else None,
            "at": round(at, 2) if at is not None else None,
            "em": round(em, 2) if em is not None else None,
            "de": round(borr / nw, 2) if (borr is not None and nw > 0) else None,
            "roe": round(roe_d, 2) if roe_d is not None else None,
        })
    rows = rows[-5:]

    latest = rows[-1] if rows else {}
    driver = "Balanced ROE across margins, asset efficiency, and leverage."
    em, de = latest.get("em"), latest.get("de")
    if ctx["is_fin"]:
        driver = ("Lenders naturally run high equity multipliers (deposits and borrowings fund the loan book). "
                  "Judge leverage with capital adequacy (CAR / Tier-1), not this multiplier.")
    elif de is not None and de > 1.0:
        driver = f"Leverage-Driven ROE: Debt/Equity is {de}x (equity multiplier {em}x) — borrowings amplify returns. Monitor solvency."
    elif em is not None and em > 2.5:
        driver = (f"High equity multiplier ({em}x) but low debt (D/E {de if de is not None else 'N/A'}x): the assets are funded mostly by "
                  f"operating liabilities such as trade payables or customer advances, not borrowing. This is usually a strength, not a risk.")
    elif latest.get("npm") is not None and latest["npm"] >= 18:
        driver = f"Margin-Driven ROE: High Net Profit Margin ({latest['npm']}%) indicates strong pricing power or moat."
    elif latest.get("at") is not None and latest["at"] >= 1.2:
        driver = f"Efficiency-Driven ROE: High Asset Turnover ({latest['at']}x) shows strong revenue generation per rupee of assets."

    return {"latest": latest, "history": rows, "driver": driver}


def _compute_detailed_ratios(ctx):
    """Financial ratios library with Definition, Formula, Actual Calculation, and Interpretation (year-aligned)."""
    Y, M, prof = ctx["years"], ctx["m"], ctx["profile"]
    is_fin = ctx["is_fin"]
    ratios = ctx["ratios"]
    t = ctx["ref_idx"]
    yr = Y[t] if t is not None else ""

    def a(key, idx=t):
        return _at(M[key], Y, idx)

    sales, op, pbt, pat, intr, oi = a("sales"), a("op"), a("pbt"), a("pat"), a("int"), a("oi")
    pat_own = a("pat_own")
    cfo = a("cfo")
    # Balance-sheet items for the same fiscal year
    ta, fa, borr = a("ta"), a("fa"), a("borr")
    eq, res = a("eq"), a("res")
    nw = (eq + res) if (eq is not None and res is not None) else None
    ta_prev = a("ta", t - 1) if t is not None else None
    avg_ta = _avg(ta, ta_prev)

    price = ratios.get("Current Price")
    pe = ratios.get("Stock P/E")
    bv = ratios.get("Book Value")
    roce = ratios.get("ROCE")
    roe = ratios.get("ROE")
    div_y = ratios.get("Dividend Yield")
    pat_cagr_3y = ctx["pat_cagr_3y"]
    opm_good, opm_ok = prof["opm"]
    pe_cheap, pe_fair = prof["pe"]
    roce_good, roce_ok = prof["roce"]
    sec_lbl = prof["label"]

    items = []

    def _add(cat, name, val_str, sev, defn, formula, calc, interp):
        items.append({
            "cat": cat, "name": name, "val": val_str, "sev": sev,
            "defn": defn, "formula": formula, "calc": calc, "interp": interp,
        })

    # Profitability
    if op is not None and sales and not is_fin:
        v = op / sales * 100.0
        _add("Profitability", "Operating Profit Margin (OPM)", f"{v:.1f}%", "g" if v >= opm_good else ("a" if v >= opm_ok else "r"),
             "Percentage of revenue left after core operating expenses, before depreciation, interest, other income and tax.",
             "(Operating Profit ÷ Sales) × 100", f"{yr}: (₹{op:,.0f} ÷ ₹{sales:,.0f}) × 100 = {v:.1f}%",
             f"Benchmarks for {sec_lbl}: good ≥ {opm_good}%, acceptable ≥ {opm_ok}%. " +
             ("Strong core operating profitability." if v >= opm_good else ("Healthy operating margin." if v >= opm_ok else "Thin operating margin for this sector; sensitive to cost inflation.")))
    if pat is not None and sales:
        v = pat / sales * 100.0
        _add("Profitability", "Net Profit Margin (NPM)", f"{v:.1f}%", "g" if v >= 12 else ("a" if v >= 6 else "r"),
             "How much net profit the company keeps from every ₹100 of revenue after all expenses, interest, and taxes.",
             "(Net Profit ÷ Sales) × 100", f"{yr}: (₹{pat:,.0f} ÷ ₹{sales:,.0f}) × 100 = {v:.1f}%",
             "High bottom-line retention per rupee of revenue." if v >= 12 else ("Moderate net margin." if v >= 6 else "Low net margin; watch interest/tax drag."))
    if roce is not None and not is_fin:
        _add("Profitability", "Return on Capital Employed (ROCE)", f"{roce:.1f}%", "g" if roce >= roce_good else ("a" if roce >= roce_ok else "r"),
             "How efficiently the company generates operating profit from all capital (equity + debt).",
             "EBIT (PBT + Interest) ÷ Average Capital Employed (Net Worth + Borrowings) × 100", f"Reported ROCE = {roce:.1f}%",
             f"Benchmarks for {sec_lbl}: good ≥ {roce_good}%, acceptable ≥ {roce_ok}%. " +
             ("Excellent capital efficiency." if roce >= roce_good else ("Acceptable capital return." if roce >= roce_ok else "Below a typical cost-of-capital hurdle.")))
    if roe is not None:
        calc_s = f"Reported ROE = {roe:.1f}%"
        if pat_own is not None and nw and nw > 0:
            calc_s = f"{yr}: ₹{pat_own:,.0f} ÷ ₹{nw:,.0f} (closing) = {pat_own / nw * 100:.1f}% · Reported (avg equity): {roe:.1f}%"
        _add("Profitability", "Return on Equity (ROE)", f"{roe:.1f}%", "g" if roe >= 15 else ("a" if roe >= 10 else "r"),
             "Net return generated for equity shareholders on their net worth (equity + reserves).",
             "(Profit to Owners ÷ Average Shareholders' Equity) × 100", calc_s,
             "Superior return generated for equity shareholders." if roe >= 15 else ("Moderate shareholder return." if roe >= 10 else "Weak return on equity."))
    if pat is not None and avg_ta and avg_ta > 0:
        v = pat / avg_ta * 100.0
        if is_fin:
            sev = "g" if v >= 1.5 else ("a" if v >= 0.9 else "r")
            interp = ("Strong lender profitability (ROA ≥ 1.5%)." if v >= 1.5 else
                      ("Average lender profitability." if v >= 0.9 else "Weak lender profitability."))
        else:
            sev = "g" if v >= 8 else ("a" if v >= 4 else "r")
            interp = ("Asset-light or highly profitable asset base." if v >= 8 else
                      ("Standard asset productivity." if v >= 4 else "Asset-heavy or low-margin business."))
        _add("Profitability", "Return on Assets (ROA)", f"{v:.2f}%", sev,
             "How profitably the company uses its total asset base to generate net earnings.",
             "(Net Profit ÷ Average Total Assets) × 100", f"{yr}: (₹{pat:,.0f} ÷ ₹{avg_ta:,.0f}) × 100 = {v:.2f}%", interp)

    # Valuation
    if pe is not None and pe > 0:
        basis = ctx.get("pe_basis") or "Current Share Price ÷ EPS (TTM)"
        _add("Valuation", "Price-to-Earnings (P/E)", f"{pe:.1f}x", "g" if pe <= pe_cheap else ("a" if pe <= pe_fair else "r"),
             "How many rupees investors pay today for ₹1 of the company's earnings.",
             basis, f"₹{price:,.2f} ÷ ₹{price / pe:,.2f} = {pe:.1f}x" if price else f"{pe:.1f}x",
             f"Benchmarks for {sec_lbl}: cheap ≤ {pe_cheap}x, fair ≤ {pe_fair}x. " +
             ("Reasonably valued relative to earnings." if pe <= pe_cheap else ("Growth premium priced in." if pe <= pe_fair else "Rich valuation; requires high sustained growth.")))
        ey = 100.0 / pe
        _add("Valuation", "Earnings Yield", f"{ey:.2f}%", "g" if ey >= 5 else ("a" if ey >= 2.5 else "r"),
             "Inverse of P/E: the percentage earnings return on the current share price, comparable with bond yields.",
             "(EPS ÷ Current Price) × 100  [= 1 ÷ P/E]", f"(1 ÷ {pe:.1f}) × 100 = {ey:.2f}%",
             "Attractive earnings yield vs risk-free bonds." if ey >= 5 else "Low initial earnings yield; depends on future growth.")
    elif pat is not None and pat <= 0:
        _add("Valuation", "Price-to-Earnings (P/E)", "Loss", "r",
             "P/E is not meaningful when the company is making losses.", "Price ÷ EPS",
             f"{yr} Net Profit = ₹{pat:,.0f} Cr", "Loss-making: valuation rests entirely on a future recovery.")
    if price and bv and bv > 0:
        pb = price / bv
        if is_fin:
            sev = "g" if pb <= 1.5 else ("a" if pb <= 3 else "r")
        else:
            sev = "g" if pb <= 3 else ("a" if pb <= 7 else "r")
        _add("Valuation", "Price-to-Book (P/B)", f"{pb:.2f}x", sev,
             "Market price of a share compared with its accounting net asset value (book value) per share.",
             "Current Share Price ÷ Book Value per Share", f"₹{price:,.2f} ÷ ₹{bv:,.2f} = {pb:.2f}x",
             ("For lenders P/B is the primary valuation yardstick; compare with sustainable ROE." if is_fin else
              ("Modest multiple of net asset value." if pb <= 3 else ("Premium justified only if ROE stays high." if pb <= 7 else "Very high P/B multiple; little book-value cushion."))))
    if pe and pe > 0 and pat_cagr_3y and pat_cagr_3y > 0:
        peg = pe / pat_cagr_3y
        _add("Valuation", "PEG Ratio (3Y)", f"{peg:.2f}x", "g" if peg <= 1.2 else ("a" if peg <= 2.2 else "r"),
             "P/E adjusted for earnings growth; near or below 1.0 suggests growth is reasonably priced. 3-year growth is volatile — treat as a rough guide.",
             "Stock P/E ÷ 3-Year PAT CAGR (%)", f"{pe:.1f} ÷ {pat_cagr_3y:.1f}% = {peg:.2f}x",
             "Fairly priced relative to growth (<=1.2)." if peg <= 1.2 else ("Moderately priced for growth." if peg <= 2.2 else "Expensive relative to recent 3Y profit growth."))
    if div_y is not None:
        _add("Valuation", "Dividend Yield", f"{div_y:.2f}%", "g" if div_y >= 1.5 else "a",
             "Annual cash dividend paid to shareholders as a percentage of the current share price.",
             "(Annual Dividend ÷ Market Cap) × 100", f"Yield = {div_y:.2f}%",
             "Meaningful cash payout to shareholders." if div_y >= 1.5 else "Low dividend yield (profits mostly reinvested for growth).")

    # Solvency & Leverage (not meaningful for lenders: deposits/borrowings are their raw material)
    if not is_fin:
        if nw is not None and nw <= 0:
            _add("Solvency", "Net Worth", f"₹{nw:,.0f} Cr", "r",
                 "Shareholders' equity (equity capital + reserves).", "Equity Capital + Reserves",
                 f"{yr}: ₹{eq:,.0f} + ₹{res:,.0f} = ₹{nw:,.0f} Cr",
                 "NEGATIVE net worth: accumulated losses exceed all capital put in. Debt/Equity is not meaningful — this is a severe solvency warning.")
        if borr is not None and nw and nw > 0:
            de = borr / nw
            _add("Solvency", "Debt-to-Equity (D/E)", f"{de:.2f}x", "g" if de <= 0.4 else ("a" if de <= 1.0 else "r"),
                 "Financial leverage: total borrowings compared with shareholders' equity.",
                 "Total Borrowings ÷ Shareholders' Equity", f"{yr}: ₹{borr:,.0f} ÷ ₹{nw:,.0f} = {de:.2f}x",
                 "Conservative balance sheet." if de <= 0.4 else ("Manageable leverage." if de <= 1.0 else "High leverage; monitor debt servicing."))
        if borr is not None and ta and ta > 0:
            da = borr / ta * 100.0
            _add("Solvency", "Debt-to-Assets", f"{da:.1f}%", "g" if da <= 20 else ("a" if da <= 45 else "r"),
                 "Share of total assets financed by borrowing rather than equity or operating liabilities.",
                 "(Total Borrowings ÷ Total Assets) × 100", f"{yr}: (₹{borr:,.0f} ÷ ₹{ta:,.0f}) × 100 = {da:.1f}%",
                 "Low proportion of assets funded by debt." if da <= 20 else ("Moderate debt funding." if da <= 45 else "Heavy reliance on debt financing."))
        if pbt is not None and intr and intr > 0:
            core_ebit = pbt + intr - (oi or 0.0)
            ic = core_ebit / intr
            _add("Solvency", "Interest Coverage Ratio", f"{ic:.1f}x", "g" if ic >= 5 else ("a" if ic >= 2.5 else "r"),
                 "How many times operating profit (EBIT excluding other income such as treasury gains) covers interest cost.",
                 "(PBT + Interest − Other Income) ÷ Interest Expense",
                 f"{yr}: (₹{pbt:,.0f} + ₹{intr:,.0f} − ₹{(oi or 0):,.0f}) ÷ ₹{intr:,.0f} = {ic:.1f}x",
                 "Very comfortable ability to service interest." if ic >= 5 else ("Adequate interest coverage." if ic >= 2.5 else "Tight interest coverage; solvency risk."))

    # Efficiency
    if sales and avg_ta and avg_ta > 0 and not is_fin:
        at = sales / avg_ta
        _add("Efficiency", "Asset Turnover", f"{at:.2f}x", "g" if at >= 1.0 else ("a" if at >= 0.5 else "r"),
             "How efficiently the company uses its total assets to generate sales.",
             "Annual Sales ÷ Average Total Assets", f"{yr}: ₹{sales:,.0f} ÷ ₹{avg_ta:,.0f} = {at:.2f}x",
             "Efficient revenue generation from total asset base." if at >= 1.0 else "Capital-intensive asset base; relies on margins.")
    if sales and fa and fa > 0 and not is_fin:
        fat = sales / fa
        _add("Efficiency", "Fixed Asset Turnover", f"{fat:.2f}x", "g" if fat >= 2.5 else ("a" if fat >= 1.0 else "r"),
             "Revenue generated per rupee of property, plant and equipment (net block).",
             "Annual Sales ÷ Fixed Assets", f"{yr}: ₹{sales:,.0f} ÷ ₹{fa:,.0f} = {fat:.2f}x",
             "High utilization of plant & fixed assets." if fat >= 2.5 else "Moderate fixed asset utilization.")

    # Cash Flow Quality (not meaningful for lenders: loan growth flows through CFO)
    if not is_fin:
        if cfo is not None and pat is not None and pat > 0:
            cp = cfo / pat * 100.0
            _add("Cash Quality", "CFO / Net Profit (Latest FY)", f"{cp:.1f}%", "g" if cp >= 85 else ("a" if cp >= 65 else "r"),
                 "Earnings quality: what percentage of accounting profit actually turned into operating cash.",
                 "(Cash Flow from Operations ÷ Net Profit) × 100", f"{yr}: (₹{cfo:,.0f} ÷ ₹{pat:,.0f}) × 100 = {cp:.1f}%",
                 "Strong earnings quality — profits converting into real cash." if cp >= 85 else ("Moderate cash conversion." if cp >= 65 else "Weak cash conversion; check receivables/inventory."))
        if cfo is not None and sales:
            cm = cfo / sales * 100.0
            _add("Cash Quality", "Operating Cash Flow Margin", f"{cm:.1f}%", "g" if cm >= 15 else ("a" if cm >= 8 else "r"),
                 "Operating cash generated for every ₹100 of sales.",
                 "(Cash Flow from Operations ÷ Sales) × 100", f"{yr}: (₹{cfo:,.0f} ÷ ₹{sales:,.0f}) × 100 = {cm:.1f}%",
                 "Strong cash generation per rupee of sales." if cm >= 15 else "Standard operating cash margin.")
        fcf = ctx["fcf_map"].get(yr) if yr else None
        if fcf is not None and sales:
            fm = fcf / sales * 100.0
            _add("Cash Quality", "Free Cash Flow Margin", f"{fm:.1f}%", "g" if fm >= 8 else ("a" if fm >= 0 else "r"),
                 "Cash left after operating needs AND capital expenditure, per ₹100 of sales.",
                 "(CFO − Capex) ÷ Sales × 100", f"{yr}: ₹{fcf:,.0f} ÷ ₹{sales:,.0f} = {fm:.1f}% · {ctx['fcf_method']}",
                 "Self-funding business that generates surplus cash." if fm >= 8 else ("Roughly self-funding." if fm >= 0 else "Capex exceeds operating cash — growth is funded by debt or equity."))

    return items


def analyze_company(data):
    ratios = data.get("ratios", {}) or {}
    cagr = data.get("cagr", {}) or {}
    tables = data.get("tables", {}) or {}
    pl = tables.get("profit_loss", {}) or {}
    bs = tables.get("balance_sheet", {}) or {}
    cf = tables.get("cash_flow", {}) or {}
    sh = tables.get("shareholding", {}) or {}
    rt = tables.get("ratios_table", {}) or {}

    profile_key = _sector_profile(data, pl)
    prof = SECTOR_PROFILES[profile_key]
    is_fin = profile_key == "financial"

    Y = _fiscal_years(pl, bs, cf)
    S = _series_map
    M = {
        "sales": S(pl, ["sales", "revenue"]),
        "op": S(pl, ["operating profit", "financing profit"]),
        "opm": S(pl, ["opm %", "financing margin"]),
        "int": S(pl, ["interest"]),
        "oi": S(pl, ["other income"]),
        "dep": S(pl, ["depreciation"]),
        "pbt": S(pl, ["profit before tax"]),
        "pat": S(pl, ["net profit"]),
        "tax": S(pl, ["tax %"]),
        "cfo": S(cf, ["cash from operating activity"]),
        "capex": S(cf, ["capex"]),
        "fcf_rep": S(cf, ["free cash flow"]),
        "borr": S(bs, ["borrowings"]),
        "eq": S(bs, ["equity capital"]),
        "res": S(bs, ["reserves"]),
        "ta": S(bs, ["total assets"]),
        "fa": S(bs, ["fixed assets"]),
        "cwip": S(bs, ["cwip", "capital work in progress"]),
        "ca": S(bs, ["current assets"]),
        "cl": S(bs, ["current liabilities"]),
        "oa": S(bs, ["other assets"]),
        "ol": S(bs, ["other liabilities"]),
        "cash": S(bs, ["cash & liquid", "cash and liquid", "cash & equivalents"]),
        "nci": S(bs, ["non-controlling", "minority interest"]),
    }
    M["pat_own"] = S(pl, ["profit to owners"]) or M["pat"]
    if not M["pat_own"]:
        M["pat_own"] = M["pat"]
    m_eps = S(pl, ["eps in rs"])
    m_eps_all = S(pl, ["eps in rs"], skip_ttm=False)
    m_opm_all = S(pl, ["opm %", "financing margin"], skip_ttm=False)

    # Reference fiscal year = latest year with reported profit (or sales)
    ref = _last_idx(Y, M["pat"])
    if ref is None:
        ref = _last_idx(Y, M["sales"])
    ref_yr = Y[ref] if ref is not None else None

    def at_ref(key, offset=0):
        return _at(M[key], Y, ref - offset) if ref is not None else None

    pat_ref = at_ref("pat")

    roce = ratios.get("ROCE")
    roe = ratios.get("ROE")
    pe = ratios.get("Stock P/E")
    price = ratios.get("Current Price")
    bv = ratios.get("Book Value")
    pb = round(price / bv, 2) if (price and bv and bv > 0) else None

    # Margins (latest may be TTM; compared with the 3 periods before it)
    opm_vals = _ordered_vals(m_opm_all)
    latest_opm = opm_vals[-1] if opm_vals else None
    avg3_opm = round(sum(opm_vals[-4:-1]) / 3.0, 1) if len(opm_vals) >= 4 else None

    eps_vals = _ordered_vals(m_eps_all)
    latest_eps = eps_vals[-1] if eps_vals else (round(price / pe, 2) if (price and pe and pe > 0) else None)

    # 3-year CFO vs PAT over fiscal years where BOTH are reported
    cf_years = [y for y in Y if M["cfo"].get(y) is not None and M["pat"].get(y) is not None][-3:]
    s_cfo = sum(M["cfo"][y] for y in cf_years) if cf_years else None
    s_pat = sum(M["pat"][y] for y in cf_years) if cf_years else None
    cfo_pat_3y = round((s_cfo / s_pat) * 100.0, 1) if (cf_years and s_pat and s_pat > 0) else None

    # Balance sheet at the latest fiscal year where equity, reserves are reported
    bs_idx = _last_idx(Y, M["eq"], M["res"])
    net_worth = (_at(M["eq"], Y, bs_idx) + _at(M["res"], Y, bs_idx)) if bs_idx is not None else None
    borr_bs = _at(M["borr"], Y, bs_idx) if bs_idx is not None else None
    negative_nw = net_worth is not None and net_worth <= 0
    debt_eq = round(borr_bs / net_worth, 2) if (borr_bs is not None and net_worth and net_worth > 0) else None

    # Interest coverage on core EBIT (excludes other income)
    int_cov = None
    i_ref, p_ref, oi_ref = at_ref("int"), at_ref("pbt"), at_ref("oi")
    if i_ref is not None and i_ref > 0 and p_ref is not None:
        int_cov = round((p_ref + i_ref - (oi_ref or 0.0)) / i_ref, 1)
    elif i_ref is not None and i_ref > 0 and at_ref("op") is not None:
        int_cov = round(at_ref("op") / i_ref, 1)

    # Promoter holding (quarterly columns of the shareholding table)
    prom_m = S(sh, ["promoters"], skip_ttm=False)
    prom_cols = list(prom_m.values())
    prom_latest = prom_cols[-1] if prom_cols else None
    prom_chg = round(prom_cols[-1] - prom_cols[-5], 2) if (len(prom_cols) >= 5 and prom_cols[-1] is not None and prom_cols[-5] is not None) else None

    # Share count (for dilution) — PAT / EPS, falling back to equity capital
    shares_map, shares_basis = _share_series(M["pat_own"], m_eps, M["eq"], Y)

    # ----- Free cash flow (CFO - capex) per fiscal year -----
    fcf_map = {}
    fcf_methods = set()
    for i, y in enumerate(Y):
        cfo_y = M["cfo"].get(y)
        if cfo_y is None:
            continue
        if M["fcf_rep"].get(y) is not None:
            fcf_map[y] = M["fcf_rep"][y]
            fcf_methods.add("reported capex")
            continue
        if M["capex"].get(y) is not None:
            fcf_map[y] = round(cfo_y - abs(M["capex"][y]), 2)
            fcf_methods.add("reported capex")
            continue
        # Estimated capex = change in net fixed assets (+ CWIP) + depreciation for the year
        fa1, fa0, dep = M["fa"].get(y), _at(M["fa"], Y, i - 1), M["dep"].get(y)
        if fa1 is not None and fa0 is not None and dep is not None:
            cw1, cw0 = M["cwip"].get(y) or 0.0, (_at(M["cwip"], Y, i - 1) or 0.0)
            capex_est = max(0.0, (fa1 + cw1) - (fa0 + cw0) + dep)
            fcf_map[y] = round(cfo_y - capex_est, 2)
            fcf_methods.add("estimated capex")
    if fcf_methods == {"reported capex"}:
        fcf_method = "Capex as reported in the cash-flow statement"
    elif fcf_methods == {"estimated capex"}:
        fcf_method = "Capex estimated as Δ(net fixed assets + CWIP) + depreciation (summary data has no capex line)"
    elif fcf_methods:
        fcf_method = "Mix of reported capex and estimated capex (Δ net fixed assets + CWIP + depreciation)"
    else:
        fcf_method = "Not available"

    # ----- Growth (historical) -----
    sales_cagr_3y = (cagr.get("Compounded Sales Growth", {}) or {}).get("3 Years")
    pat_cagr_3y = (cagr.get("Compounded Profit Growth", {}) or {}).get("3 Years")
    if sales_cagr_3y is None:
        sales_cagr_3y = _cagr_from_series(M["sales"], Y, ref, 3)
    if pat_cagr_3y is None:
        pat_cagr_3y = _cagr_from_series(M["pat"], Y, ref, 3)

    def _span_cagr(m, n_max=5):
        """CAGR over up to n_max years ending at the reference year; returns (cagr, years used)."""
        if ref is None:
            return None, None
        for n in range(n_max, 1, -1):
            v = _cagr_from_series(m, Y, ref, n)
            if v is not None:
                return v, n
        return None, None

    h_sales_5y = (cagr.get("Compounded Sales Growth", {}) or {}).get("5 Years")
    sales_span = 5
    if h_sales_5y is None:
        h_sales_5y, sales_span = _span_cagr(M["sales"])
    h_pat_5y = (cagr.get("Compounded Profit Growth", {}) or {}).get("5 Years")
    pat_span = 5
    if h_pat_5y is None:
        h_pat_5y, pat_span = _span_cagr(M["pat"])
    h_cfo_3y = _cagr_from_series(M["cfo"], Y, ref, 3)
    h_cfo_5y, cfo_span = _span_cagr(M["cfo"])

    pillars = []

    def _pillar(name, pts, headline, has_data=True, good=16, ok=10):
        pillars.append({
            "name": name,
            "has_data": bool(has_data),
            "status": ("mu" if not has_data else ("g" if pts >= good else ("a" if pts >= ok else "r"))),
            "score": pts if has_data else None,
            "headline": headline,
        })

    # 1. Growth
    sales_start = at_ref("sales", 3) if ref is not None else None
    pat_start = at_ref("pat", 3) if ref is not None else None
    g_s, g_s_note = _growth_sub_score(sales_cagr_3y, sales_start, at_ref("sales"), 12, 6)
    g_p, g_p_note = _growth_sub_score(pat_cagr_3y, pat_start, pat_ref, 15, 8)
    g_subs = [x for x in (g_s, g_p) if x is not None]
    g_head = (f"3Y Sales {sales_cagr_3y if sales_cagr_3y is not None else 'N/A'}%"
              + (f" ({g_s_note})" if g_s_note else "")
              + f" · PAT {pat_cagr_3y if pat_cagr_3y is not None else 'N/A'}%"
              + (f" ({g_p_note})" if g_p_note else ""))
    if g_subs:
        _pillar("Growth", round(sum(g_subs) * 20.0 / (10.0 * len(g_subs))), g_head, ok=10, good=15)
    else:
        _pillar("Growth", 0, "Growth: insufficient history", has_data=False)

    # 2. Profitability
    if is_fin:
        ta_ref, ta_prev = at_ref("ta"), at_ref("ta", 1)
        avg_ta = _avg(ta_ref, ta_prev)
        roa = round(pat_ref / avg_ta * 100.0, 2) if (pat_ref is not None and avg_ta and avg_ta > 0) else None
        subs, wts = [], []
        if roe is not None:
            subs.append(12 if roe >= 15 else (8 if roe >= 11 else (3 if roe >= 0 else 0)))
            wts.append(12)
        if roa is not None:
            subs.append(8 if roa >= 1.5 else (5 if roa >= 0.9 else (2 if roa >= 0 else 0)))
            wts.append(8)
        head = f"ROE {roe if roe is not None else 'N/A'}% · ROA {roa if roa is not None else 'N/A'}%"
        if subs:
            _pillar("Profitability", round(sum(subs) * 20.0 / sum(wts)), head)
        else:
            _pillar("Profitability", 0, head, has_data=False)
    else:
        rg, rk = prof["roce"]
        subs, wts = [], []
        if roce is not None:
            subs.append(0 if roce < 0 else (12 if roce >= rg else (8 if roce >= rk else 3)))
            wts.append(12)
        if roe is not None:
            subs.append(0 if roe < 0 else (8 if roe >= 15 else (5 if roe >= 10 else 2)))
            wts.append(8)
        elif pat_ref is not None and pat_ref < 0:
            subs.append(0)
            wts.append(8)
        head = (f"ROCE {roce if roce is not None else 'N/A'}% · ROE {roe if roe is not None else 'N/A'}% · "
                f"OPM {latest_opm if latest_opm is not None else 'N/A'}%")
        if subs:
            _pillar("Profitability", round(sum(subs) * 20.0 / sum(wts)), head)
        else:
            _pillar("Profitability", 0, head, has_data=False)

    # 3. Cash Quality (not applicable to lenders)
    cash_state = None
    if is_fin:
        _pillar("Cash Quality", 0, "Not applicable to lenders (loan growth runs through operating cash flow)", has_data=False)
    elif cf_years:
        if s_pat is not None and s_pat > 0:
            c_pts = 0 if cfo_pat_3y < 0 else (20 if cfo_pat_3y >= 85 else (13 if cfo_pat_3y >= 65 else 5))
            c_head = f"3Y CFO / PAT: {cfo_pat_3y}%"
        elif s_cfo is not None and s_cfo <= 0:
            c_pts, cash_state = 0, "loss_negcfo"
            c_head = f"Losses AND negative operating cash flow ({len(cf_years)}Y: PAT ₹{s_pat:,.0f} Cr, CFO ₹{s_cfo:,.0f} Cr)"
        else:
            c_pts, cash_state = 8, "loss_poscfo"
            c_head = f"Loss-making but cash-generative ({len(cf_years)}Y CFO ₹{s_cfo:,.0f} Cr)"
        _pillar("Cash Quality", c_pts, c_head)
    else:
        _pillar("Cash Quality", 0, "CFO / PAT: data not available", has_data=False)

    # 4. Balance Sheet
    if is_fin:
        if negative_nw:
            _pillar("Balance Sheet", 0, "NEGATIVE net worth")
        else:
            _pillar("Balance Sheet", 0, "Use capital adequacy (CAR), GNPA/NNPA and provisioning — not in summary data", has_data=False)
    elif negative_nw:
        _pillar("Balance Sheet", 0, f"NEGATIVE net worth (₹{net_worth:,.0f} Cr) — Debt/Equity not meaningful")
    elif debt_eq is not None:
        b_pts = 20 if debt_eq <= 0.4 else (13 if debt_eq <= 1.0 else (5 if debt_eq <= 2.0 else 2))
        if int_cov is not None and int_cov < 1.5:
            b_pts = min(b_pts, 5)
        _pillar("Balance Sheet", b_pts, f"Debt/Equity: {debt_eq}x" + (f" · Int. Cov: {int_cov}x" if int_cov is not None else ""))
    else:
        _pillar("Balance Sheet", 0, "Debt/Equity: data not available", has_data=False)

    # 5. Valuation (sector-aware)
    cheap, fair = prof["pe"]
    if is_fin and pb is not None:
        v_pts = 20 if pb <= 1.5 else (14 if pb <= 3 else 7)
        _pillar("Valuation", v_pts, f"P/B: {pb}x" + (f" · P/E: {pe}x" if pe is not None else ""), good=16, ok=11)
    elif pe is not None and pe > 0:
        v_pts = 20 if pe <= cheap else (14 if pe <= fair else 7)
        _pillar("Valuation", v_pts, f"P/E: {pe}x vs {prof['label']} cheap ≤{cheap}x / fair ≤{fair}x" + (f" · P/B: {pb}x" if pb is not None else ""), good=16, ok=11)
    elif (pe is not None and pe <= 0) or (pat_ref is not None and pat_ref <= 0):
        _pillar("Valuation", 4, "Loss-making: P/E not meaningful", good=16, ok=11)
    else:
        _pillar("Valuation", 0, "P/E: data not available", has_data=False)

    data_pillars = [p for p in pillars if p["has_data"]]
    n_data = len(data_pillars)
    total_score = round(sum(p["score"] for p in data_pillars) * 100.0 / (20.0 * n_data)) if n_data else 0
    if n_data < 3:
        grade = "Insufficient Data"
    else:
        grade = "Strong" if total_score >= 78 else ("Solid" if total_score >= 60 else ("Caution" if total_score >= 45 else "Weak"))
    grade_sev = {"Strong": "g", "Solid": "g", "Caution": "a", "Weak": "r"}.get(grade, "a")

    # ----- Red flags -----
    red_flags = []
    if negative_nw:
        red_flags.append({
            "sev": "r",
            "title": "Negative Net Worth",
            "detail": f"Equity + reserves is ₹{net_worth:,.0f} Cr ({Y[bs_idx]}): accumulated losses exceed all capital. Serious solvency risk.",
        })
    if pat_ref is not None and pat_ref < 0:
        prev_pat = at_ref("pat", 1)
        red_flags.append({
            "sev": "r",
            "title": "Loss-Making",
            "detail": f"Net loss of ₹{abs(pat_ref):,.0f} Cr in {ref_yr}" + (f" (previous year: ₹{prev_pat:,.0f} Cr)." if prev_pat is not None else "."),
        })
    if not is_fin:
        if cash_state == "loss_negcfo":
            red_flags.append({
                "sev": "r",
                "title": "Losses with Negative Operating Cash Flow",
                "detail": f"Over the last {len(cf_years)} years both profit (₹{s_pat:,.0f} Cr) and operating cash flow (₹{s_cfo:,.0f} Cr) were negative — the business is consuming cash.",
            })
        elif cfo_pat_3y is not None and cfo_pat_3y < 70:
            red_flags.append({
                "sev": "r",
                "title": "Weak Cash Conversion",
                "detail": f"{len(cf_years)}-year cumulative CFO / PAT is {cfo_pat_3y}% (below 70% benchmark). Verify receivables and working capital.",
            })
        if debt_eq is not None and debt_eq > 1.0:
            red_flags.append({
                "sev": "r" if debt_eq > 1.5 else "a",
                "title": "Elevated Leverage",
                "detail": f"Debt-to-Equity stands at {debt_eq}x. Check debt servicing comfort.",
            })
        if int_cov is not None and int_cov < 1.5:
            red_flags.append({
                "sev": "r",
                "title": "Weak Interest Coverage",
                "detail": f"Core EBIT (excl. other income) covers interest only {int_cov}x in {ref_yr}.",
            })
        # Debt-funded cash burn: negative free cash flow while borrowings rise
        fcf_yrs = [y for y in Y if y in fcf_map][-3:]
        if len(fcf_yrs) >= 2:
            fcf_sum = sum(fcf_map[y] for y in fcf_yrs)
            b_start, b_end = M["borr"].get(fcf_yrs[0]), M["borr"].get(fcf_yrs[-1])
            if fcf_sum < 0 and b_start is not None and b_end is not None and b_end > b_start * 1.1 and (b_end - b_start) > 0:
                red_flags.append({
                    "sev": "a",
                    "title": "Negative Free Cash Flow Funded by Debt",
                    "detail": f"Cumulative FCF {fcf_yrs[0]}–{fcf_yrs[-1]} is ₹{fcf_sum:,.0f} Cr while borrowings rose from ₹{b_start:,.0f} to ₹{b_end:,.0f} Cr. ({fcf_method})",
                })
        # Receivables growing faster than sales: rising debtor days
        dd_vals = _ordered_vals(S(rt, ["debtor days"], skip_ttm=False))
        if len(dd_vals) >= 4 and dd_vals[-4] is not None and dd_vals[-4] > 0:
            dd_now, dd_then = dd_vals[-1], dd_vals[-4]
            if dd_now - dd_then >= 15 and dd_now >= dd_then * 1.25:
                red_flags.append({
                    "sev": "a",
                    "title": "Receivables Growing Faster Than Sales",
                    "detail": f"Debtor days rose from {dd_then:.0f} to {dd_now:.0f} over 3 years — customers are taking longer to pay (or revenue is being booked aggressively).",
                })
    if latest_opm is not None and avg3_opm is not None and (avg3_opm - latest_opm) >= 3.0:
        red_flags.append({
            "sev": "a",
            "title": "Operating Margin Compression",
            "detail": f"Latest OPM ({latest_opm:.1f}%) is {avg3_opm - latest_opm:.1f} pts below its prior 3-period average ({avg3_opm:.1f}%).",
        })
    oi_r, pbt_r = at_ref("oi"), at_ref("pbt")
    if not is_fin and oi_r is not None and pbt_r is not None and pbt_r > 0:
        oi_share = (oi_r / pbt_r) * 100.0
        if oi_share > 25.0:
            red_flags.append({
                "sev": "a",
                "title": "High Reliance on Other Income",
                "detail": f"Other Income accounts for {oi_share:.1f}% of Profit Before Tax in {ref_yr}.",
            })
    # Effective tax rate (Screener 'Tax %' row, else derived as (PBT - PAT) / PBT)
    tax_rate = at_ref("tax")
    if tax_rate is None and pbt_r is not None and pbt_r > 0 and pat_ref is not None:
        tax_rate = round((pbt_r - pat_ref) / pbt_r * 100.0, 1)
    if tax_rate is not None and pbt_r is not None and pbt_r > 0 and (tax_rate < 12 or tax_rate > 40):
        red_flags.append({
            "sev": "a",
            "title": "Unusual Effective Tax Rate",
            "detail": f"Effective tax rate of {tax_rate:.1f}% in {ref_yr} (typical: 17–30%). Check for tax holidays, loss carry-forwards, deferred tax swings or one-offs.",
        })
    if prom_chg is not None and prom_chg <= -2.0:
        red_flags.append({
            "sev": "a",
            "title": "Declining Promoter Stake",
            "detail": (f"Promoter holding fell by {abs(prom_chg):.2f} pts over the last 4 quarters (now {prom_latest:.2f}%). "
                       "Check whether promoters sold or whether a QIP / preferential issue diluted everyone (stake falls without any sale)."),
        })
    pledge = data.get("pledge") or None
    pledge_pct = pledge.get("pct") if isinstance(pledge, dict) else None
    if pledge_pct is not None and pledge_pct >= 5:
        red_flags.append({
            "sev": "r" if pledge_pct >= 20 else "a",
            "title": "Promoter Shares Pledged",
            "detail": f"{pledge_pct:.2f}% pledged/encumbered" + (f" (as of {pledge.get('as_of')})" if pledge.get("as_of") else "")
                      + ". A falling share price can trigger forced selling by lenders.",
        })
    for ann in (data.get("announcements") or []):
        if ann.get("category") == "Governance / Leadership" and ann.get("sev") == "r":
            red_flags.append({
                "sev": "r",
                "title": "Auditor / CFO Resignation Filed",
                "detail": f"{ann.get('date', '')}: {ann.get('subject', '')}",
            })
            break

    data_notes = []
    if pledge_pct is None:
        data_notes.append("Promoter pledge data was not available from NSE for this stock — check the NSE 'Pledged data' page.")
    data_notes.append("Contingent liabilities, related-party transactions and auditor qualifications are not in the summary data — check the annual report.")
    if is_fin:
        data_notes.append("Lender: CFO, Debt/Equity, Piotroski and DCF are switched off. Check CAR, GNPA/NNPA, NIM and credit costs.")

    if not red_flags:
        if n_data >= 4:
            red_flags.append({
                "sev": "g",
                "title": "No Major Quantitative Red Flags Detected",
                "detail": "Profitability, cash conversion, leverage, margins, and promoter stake pass the automated baseline checks.",
            })
        else:
            red_flags.append({
                "sev": "a",
                "title": "Not Enough Data to Clear the Checks",
                "detail": f"Only {n_data} of 5 scoring pillars had data, so the absence of red flags does not mean the company is healthy.",
            })

    # ----- Charts (fiscal-year aligned; missing values stay empty instead of shifting) -----
    chart_labels = Y[-8:]
    chart_data = {
        "labels": chart_labels,
        "sales": [M["sales"].get(y) for y in chart_labels],
        "pat": [M["pat"].get(y) for y in chart_labels],
        "opm": [M["opm"].get(y) for y in chart_labels],
        "cfo": [M["cfo"].get(y) for y in chart_labels],
    }

    # ----- DCF / valuation inputs -----
    fcf_years = [y for y in Y if y in fcf_map][-3:]
    cfo_years3 = [y for y in Y if M["cfo"].get(y) is not None][-3:]
    avg_fcf = round(sum(fcf_map[y] for y in fcf_years) / len(fcf_years), 2) if len(fcf_years) >= 2 else None
    avg_cfo = round(sum(M["cfo"][y] for y in cfo_years3) / len(cfo_years3), 2) if cfo_years3 else None

    # Default growth: sales/PAT growth (more stable than CFO growth), clamped to a sensible range
    g_cands = sorted(v for v in (sales_cagr_3y, pat_cagr_3y) if v is not None and v > 0)
    if g_cands:
        default_growth = g_cands[len(g_cands) // 2] if len(g_cands) % 2 else sum(g_cands) / len(g_cands)
    else:
        default_growth = 8.0
    default_growth = max(3.0, min(20.0, float(default_growth)))

    cash_last = _ordered_vals({y: M["cash"].get(y) for y in Y})
    nci_last = _ordered_vals({y: M["nci"].get(y) for y in Y})
    mcap = ratios.get("Market Cap")
    shares_cr = round(mcap / price, 4) if (mcap and price and price > 0) else 0
    borr_latest = borr_bs if borr_bs is not None else (_ordered_vals({y: M["borr"].get(y) for y in Y}) or [0])[-1]

    ctx = {
        "years": Y, "m": M, "is_fin": is_fin, "profile": prof, "ratios": ratios,
        "ref_idx": ref, "pat_cagr_3y": pat_cagr_3y, "shares": shares_map, "shares_basis": shares_basis,
        "fcf_map": fcf_map, "fcf_method": fcf_method, "pe_basis": data.get("pe_basis"),
    }

    return {
        "score": total_score,
        "grade": grade,
        "grade_sev": grade_sev,
        "pillars_with_data": n_data,
        "sector_profile": profile_key,
        "sector_profile_label": prof["label"],
        "is_financial": is_fin,
        "pillars": pillars,
        "red_flags": red_flags,
        "data_notes": data_notes,
        "charts": chart_data,
        "valuation_defaults": {
            "price": price or 0,
            "mcap": mcap or 0,
            "shares_cr": shares_cr,
            "borrowings": borr_latest or 0,
            "cash": cash_last[-1] if cash_last else 0,
            "cash_known": bool(cash_last),
            "minority": nci_last[-1] if nci_last else 0,
            "minority_known": bool(nci_last),
            "fcf_last3": [{"year": y, "val": fcf_map[y]} for y in fcf_years],
            "avg_3y_fcf": avg_fcf,
            "fcf_method": fcf_method,
            "cfo_last3": [{"year": y, "val": M["cfo"][y]} for y in cfo_years3],
            "avg_3y_cfo": avg_cfo if avg_cfo is not None else 0,
            "eps": latest_eps or 0,
            "growth": round(default_growth, 1),
            "terminal_growth": 4.0,
            "discount": 12.0,
            # Lenders: justified P/B = (ROE - g) / (r - g)
            "book_value": bv or 0,
            "roe": roe,
            "fin_coe": 13.0,
            "fin_growth": 6.0,
            "hist_growth": {
                "sales_3y": sales_cagr_3y,
                "sales_5y": h_sales_5y,
                "sales_span": f"{sales_span}Y" if sales_span else "5Y",
                "pat_3y": pat_cagr_3y,
                "pat_5y": h_pat_5y,
                "pat_span": f"{pat_span}Y" if pat_span else "5Y",
                "cfo_3y": h_cfo_3y,
                "cfo_5y": h_cfo_5y,
                "cfo_span": f"{cfo_span}Y" if cfo_span else "5Y",
            },
        },
        "piotroski": _compute_piotroski(ctx),
        "dupont": _compute_dupont(ctx),
        "detailed_ratios": _compute_detailed_ratios(ctx),
        "peer_metrics": {
            "sales_3y": sales_cagr_3y,
            "pat_3y": pat_cagr_3y,
            "opm": latest_opm,
            "debt_eq": debt_eq,
            "cfo_pat": cfo_pat_3y,
            "pb": pb,
        },
    }


# ==================== storage ====================
def _open_db():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.db_path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companies (
            symbol TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            source_mode TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            data_json TEXT NOT NULL
        );
        """
    )
    return conn


def save_company_db(symbol, payload):
    conn = _open_db()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO companies(symbol, name, sector, source_mode, fetched_at, data_json)
            VALUES (?,?,?,?,?,?)
            """,
            (
                symbol,
                payload.get("name", symbol),
                payload.get("sector", "N/A"),
                payload.get("source_mode", "consolidated"),
                payload.get("fetched_at", dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
                json.dumps(payload, ensure_ascii=False),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def load_company_db(symbol):
    conn = _open_db()
    try:
        row = conn.execute(
            "SELECT data_json FROM companies WHERE symbol = ?", (symbol.upper(),)
        ).fetchone()
        if not row:
            return None
        d = json.loads(row[0])
        if not d.get("source_url"):
            sym_u = d.get("symbol", symbol.upper())
            mode = d.get("source_mode", "consolidated")
            d["source_url"] = (
                f"https://www.screener.in/company/{sym_u}/consolidated/"
                if mode == "consolidated"
                else f"https://www.screener.in/company/{sym_u}/"
            )
        # Always refresh derived analytics (Piotroski, DuPont, Ratios, DCF) from stored raw tables;
        # if the current rules cannot score an old row, keep the analysis it was saved with.
        try:
            d["analysis"] = analyze_company(d)
        except Exception:
            d.setdefault("analysis", {})
        return d
    finally:
        conn.close()


def company_summary(d, symbol=None, name=None, sector=None, fetched_at=None):
    """Watchlist / peer-table row for one company payload (scores recomputed with the current rules)."""
    try:
        an = analyze_company(d)
    except Exception:
        an = d.get("analysis") or {}
    rt = d.get("ratios") or {}
    return {
        "symbol": symbol or d.get("symbol"),
        "name": name or d.get("name") or symbol,
        "sector": sector or d.get("sector") or "N/A",
        "fetched_at": fetched_at or d.get("fetched_at", ""),
        "source_mode": d.get("source_mode", ""),
        "price": rt.get("Current Price"),
        "mcap": rt.get("Market Cap"),
        "pe": rt.get("Stock P/E"),
        "roce": rt.get("ROCE"),
        "roe": rt.get("ROE"),
        "score": an.get("score", 0),
        "grade": an.get("grade", "N/A"),
        "metrics": an.get("peer_metrics", {}),
    }


def list_companies_db():
    conn = _open_db()
    try:
        rows = conn.execute(
            "SELECT symbol, name, sector, fetched_at, data_json FROM companies ORDER BY fetched_at DESC"
        ).fetchall()
        out = []
        for sym, name, sector, fetched_at, dj in rows:
            try:
                out.append(company_summary(json.loads(dj), sym, name, sector, fetched_at))
            except Exception:
                continue
        return out
    finally:
        conn.close()


def delete_company_db(symbol):
    conn = _open_db()
    try:
        conn.execute("DELETE FROM companies WHERE symbol = ?", (symbol.upper(),))
        conn.commit()
    finally:
        conn.close()


# ==================== notes ====================
# ---------- Thesis State & Auto-Backup ----------
def load_thesis_state():
    p = settings.notes_path
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("notes", {})
                return d
            raise ValueError("notes file is not a JSON object")
        except Exception:
            # Never let a damaged file be silently replaced by an empty one on the next save:
            # keep a copy so the notes can be recovered (daily backups are in ARCHIVE/auto_backups).
            try:
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                p.replace(p.with_name(f"{p.stem}.corrupt-{stamp}.json"))
            except Exception:
                pass
    return {"notes": {}}


_THESIS_LOCK = threading.Lock()


def save_thesis_state(payload):
    text = json.dumps(payload, indent=2)
    with _THESIS_LOCK:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(settings.notes_path, text)
        try:
            bkp_dir = settings.backup_dir
            bkp_dir.mkdir(parents=True, exist_ok=True)
            day_tag = dt.date.today().strftime("%Y-%m-%d")
            _atomic_write_text(bkp_dir / f"fin_thesis_state_{day_tag}.json", text)
        except Exception:
            pass


# ==================== scan007 ====================
SIGNALS_FILE = "signal_history.csv"
PRICE_DB_FILE = "nse_history.db"
NIFTY500_FILE = "ind_nifty500list.csv"


def _read_csv_rows(path):
    """(lower-cased header, rows) using the csv module, so quoted commas and a UTF-8 BOM are handled."""
    with open(path, newline="", encoding="utf-8-sig", errors="ignore") as fh:
        rows = [r for r in csv.reader(fh) if r and any(c.strip() for c in r)]
    if not rows:
        return [], []
    return [c.strip().lower() for c in rows[0]], [[c.strip() for c in r] for r in rows[1:]]


def _local_price_and_sector_fallback(symbol):
    """Fallback to Scan 007's nse_history.db & ind_nifty500list.csv when the NSE quote API is rate-limited."""
    symbol = str(symbol or "").strip().upper()
    price, high52, low52, sector = None, None, None, None
    db_p = settings.scan007_file(PRICE_DB_FILE)
    if db_p is not None:
        try:
            with closing(sqlite3.connect(f"file:{db_p}?mode=ro", uri=True, timeout=10)) as conn:
                rows = conn.execute(
                    "SELECT close, high, low FROM equity_bars WHERE symbol = ? ORDER BY trade_date DESC LIMIT 252",
                    (symbol,),
                ).fetchall()
            if rows:
                price = round(float(rows[0][0]), 2)
                high52 = round(max(float(r[1]) for r in rows), 2)
                low52 = round(min(float(r[2]) for r in rows), 2)
        except Exception:
            pass
    csv_p = settings.scan007_file(NIFTY500_FILE)
    if csv_p is not None:
        try:
            hdr, rows = _read_csv_rows(csv_p)
            sym_i = hdr.index("symbol") if "symbol" in hdr else 0
            sec_i = next((i for i, c in enumerate(hdr) if c in ("industry", "sector", "basic industry")), -1)
            if sec_i >= 0:
                for parts in rows:
                    if len(parts) > max(sym_i, sec_i) and parts[sym_i].upper() == symbol:
                        sector = parts[sec_i] or None
                        break
        except Exception:
            pass
    return price, high52, low52, sector


def find_scan007_symbols():
    """ACTIVE symbols from Scan 007's signal_history.csv, in file order, without duplicates."""
    for d in settings.scan007_dirs():
        p = d / SIGNALS_FILE
        if not p.exists():
            continue
        try:
            hdr, rows = _read_csv_rows(p)
        except Exception:
            continue
        if not rows:
            continue
        sym_i = hdr.index("symbol") if "symbol" in hdr else 0
        st_i = hdr.index("status") if "status" in hdr else -1
        syms = []
        for parts in rows:
            if len(parts) <= sym_i:
                continue
            if st_i >= 0 and len(parts) > st_i and parts[st_i].upper() != "ACTIVE":
                continue
            s = parts[sym_i].upper()
            if s and s not in syms:
                syms.append(s)
        return syms
    return []


def scan007_status():
    """Where Fin Terminal is looking for Scan 007, and which files it found (shown in the UI)."""
    return {
        "configured_dir": str(settings.scan007_dir) if settings.scan007_dir else None,
        "search_dirs": [str(d) for d in settings.scan007_dirs()],
        "files": {
            name: (str(settings.scan007_file(name)) if settings.scan007_file(name) else None)
            for name in (SIGNALS_FILE, PRICE_DB_FILE, NIFTY500_FILE)
        },
    }


# ==================== sources.xbrl ====================
def _xbrl_local_name(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_nse_xbrl_xml(xml_text, require_annual=True, period_type=None):
    """
    Parse an official NSE Ind-AS XBRL XML filing (General Corporate, Banking/NBFC,
    or 2025/2026 Integrated Filing XBRL) and return a LIST of standardized period dicts
    in Rs Crores.
      - period_type="annual" (or require_annual=True): strictly full-year contexts (>= 300 days)
      - period_type="quarterly": strictly single-quarter contexts (60 to 110 days)
    """
    if not xml_text or "<" not in xml_text:
        return []
    try:
        root = ET.fromstring(xml_text.encode("utf-8", errors="ignore"))
    except Exception:
        return []

    mode = period_type if period_type in ("annual", "quarterly", "any") else ("annual" if require_annual else "any")

    # Map contextId -> (kind, start_date, end_date, duration_days, has_dim)
    contexts = {}
    for elem in root.iter():
        if _xbrl_local_name(elem.tag) != "context":
            continue
        cid = elem.attrib.get("id", "")
        if not cid:
            continue
        start_s = end_s = inst_s = ""
        has_dim = False
        for ch in elem.iter():
            ln = _xbrl_local_name(ch.tag)
            if ln in ("segment", "scenario", "explicitMember", "typedMember"):
                has_dim = True
            elif ln == "startDate" and ch.text:
                start_s = ch.text.strip()[:10]
            elif ln == "endDate" and ch.text:
                end_s = ch.text.strip()[:10]
            elif ln == "instant" and ch.text:
                inst_s = ch.text.strip()[:10]
        if inst_s:
            contexts[cid] = ("instant", inst_s, inst_s, 0, has_dim)
        elif start_s and end_s:
            try:
                d0 = dt.date.fromisoformat(start_s)
                d1 = dt.date.fromisoformat(end_s)
                dur = (d1 - d0).days
            except Exception:
                dur = 0
            contexts[cid] = ("duration", start_s, end_s, dur, has_dim)

    clean_ctx = {k: v for k, v in contexts.items() if not v[4]}
    if not clean_ctx:
        clean_ctx = contexts

    if mode == "annual":
        target_ends = sorted({v[2] for v in clean_ctx.values() if v[0] == "duration" and v[3] >= 300 and v[2]})
    elif mode == "quarterly":
        target_ends = sorted({v[2] for v in clean_ctx.values() if v[0] == "duration" and 60 <= v[3] <= 110 and v[2]})
    else:
        target_ends = sorted({v[2] for v in clean_ctx.values() if v[2]})

    if not target_ends:
        return []

    company_name = ""
    facts_by_end = {e: {} for e in target_ends}
    for elem in root.iter():
        name = _xbrl_local_name(elem.tag)
        if name == "NameOfTheCompany" and elem.text and not company_name:
            company_name = elem.text.strip()
        cid = elem.attrib.get("contextRef")
        if not cid or cid not in clean_ctx or not elem.text:
            continue
        val = _to_float(elem.text)
        if val is None:
            continue
        kind, _s, end_s, dur, _dim = clean_ctx[cid]
        if end_s not in facts_by_end:
            continue
        if mode == "annual" and kind == "duration" and dur < 300:
            continue
        if mode == "quarterly":
            if kind != "duration" or not (60 <= dur <= 110):
                continue
        bucket = facts_by_end[end_s]
        prev = bucket.get(name)
        if prev is None or (kind == "duration" and dur > prev[1]):
            bucket[name] = (val, dur, elem.attrib.get("unitRef", ""))

    results = []
    for end_d in target_ends:
        raw_facts = facts_by_end[end_d]
        if not raw_facts:
            continue

        def _pick_cr(tag_names, is_per_share=False):
            for tn in tag_names:
                if tn in raw_facts:
                    v = raw_facts[tn][0]
                    if is_per_share:
                        return round(v, 2)
                    return round(v / 1e7, 2)
            return None

        def _pick_sum(tag_groups):
            """Sum the first available tag from each group; None if no group is present."""
            total, found = 0.0, False
            for grp in tag_groups:
                v = _pick_cr(grp)
                if v is not None:
                    total += v
                    found = True
            return round(total, 2) if found else None

        is_lender = ("InterestEarned" in raw_facts) and ("RevenueFromOperations" not in raw_facts)
        sales = _pick_cr([
            "RevenueFromOperations", "InterestEarned", "TotalRevenueFromOperations", "IncomeFromOperations"
        ])
        other_inc = _pick_cr(["OtherIncome"]) or 0.0
        total_exp = _pick_cr(["TotalExpenses", "Expenses"])
        fin_cost = _pick_cr(["FinanceCosts", "InterestExpended"]) or 0.0
        dep = _pick_cr(["DepreciationDepletionAndAmortisationExpense", "DepreciationAndAmortisationExpense"]) or 0.0
        pbt = _pick_cr(["ProfitBeforeTax", "ProfitLossBeforeTax"])
        # Profit before exceptional items: keeps one-off gains/losses out of operating profit
        pbt_pre_exc = _pick_cr(["ProfitBeforeExceptionalItemsAndTax", "ProfitLossBeforeExceptionalItemsAndTax"])
        pat = _pick_cr([
            "ProfitLossForPeriod", "ProfitLossForThePeriod",
            "ProfitLossAttributableToOwnersOfParent", "NetProfitLossForThePeriod"
        ])
        pat_owners = _pick_cr([
            "ProfitLossAttributableToOwnersOfParent", "ProfitOrLossAttributableToOwnersOfParent",
        ])
        if pat_owners is None:
            pat_owners = pat
        eps = _pick_cr([
            "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
            "BasicEarningsLossPerShareFromContinuingOperations",
            "DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
        ], is_per_share=True)

        if sales is None and pat is None:
            continue

        base_pbt = pbt_pre_exc if pbt_pre_exc is not None else pbt
        op_profit = None
        if is_lender:
            # Lenders: interest paid is their cost of goods, so it is NOT added back.
            # Financing Profit (Screener definition) = PBT - Other Income + Depreciation
            if base_pbt is not None:
                op_profit = round(base_pbt - other_inc + dep, 2)
        elif base_pbt is not None:
            op_profit = round(base_pbt + fin_cost + dep - other_inc, 2)
        elif sales is not None and total_exp is not None:
            op_profit = round(sales - total_exp + fin_cost + dep, 2)
        opm = round((op_profit / sales) * 100.0, 1) if (op_profit is not None and sales and sales != 0) else None

        eq_cap = _pick_cr(["EquityShareCapital", "PaidUpValueOfEquityShareCapital"])
        reserves = _pick_cr(["OtherEquity", "ReservesExcludingRevaluationReserves"])
        borr_nc = _pick_cr(["BorrowingsNoncurrent", "LongTermBorrowings"]) or 0.0
        borr_c = _pick_cr(["BorrowingsCurrent", "ShortTermBorrowings"]) or 0.0
        borrowings = _pick_cr(["Borrowings", "TotalBorrowings"])
        if borrowings is None and (borr_nc or borr_c):
            borrowings = round(borr_nc + borr_c, 2)
        # Lease liabilities (Ind AS 116) - Screener includes these in Borrowings
        lease_liab = _pick_sum([
            ["LeaseLiabilitiesNoncurrent", "NoncurrentLeaseLiabilities", "LeaseLiabilitiesNonCurrent", "FinancialLiabilitiesLeaseLiabilitiesNoncurrent"],
            ["LeaseLiabilitiesCurrent", "CurrentLeaseLiabilities", "FinancialLiabilitiesLeaseLiabilitiesCurrent"],
        ])
        if lease_liab is None:
            lease_liab = _pick_cr(["LeaseLiabilities"])
        total_assets = _pick_cr(["Assets", "TotalAssets"])
        fixed_assets = _pick_cr(["PropertyPlantAndEquipment", "FixedAssets", "TangibleAssets"])
        curr_assets = _pick_cr(["CurrentAssets", "TotalCurrentAssets"])
        curr_liab = _pick_cr(["CurrentLiabilities", "TotalCurrentLiabilities"])
        nci = _pick_cr(["NonControllingInterest", "NonControllingInterests", "EquityAttributableToNonControllingInterests"])
        cash = _pick_sum([
            ["CashAndCashEquivalents"],
            ["BankBalanceOtherThanCashAndCashEquivalents", "OtherBankBalances"],
            ["CurrentInvestments"],
        ])

        # Working Capital Balance Sheet schedules (for Debtor / Inventory / Payable Days)
        receivables = _pick_cr(["TradeReceivablesCurrent", "TradeReceivables"])
        inventories = _pick_cr(["Inventories"])
        payables = _pick_cr(["TradePayablesCurrent", "TradePayables"])
        # Cost of goods sold = materials + traded goods purchased + change in inventories
        cogs = None
        mat = _pick_cr(["CostOfMaterialsConsumed"])
        purch = _pick_cr(["PurchasesOfStockInTrade"])
        if mat is not None or purch is not None:
            chg_inv = _pick_cr(["ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade"]) or 0.0
            cogs = round((mat or 0.0) + (purch or 0.0) + chg_inv, 2)
            if cogs <= 0:
                cogs = None

        cfo = _pick_cr([
            "CashFlowsFromUsedInOperatingActivities",
            "NetCashFlowsFromUsedInOperatingActivities",
        ])
        cfi = _pick_cr([
            "CashFlowsFromUsedInInvestingActivities",
            "NetCashFlowsFromUsedInInvestingActivities",
        ])
        cff = _pick_cr([
            "CashFlowsFromUsedInFinancingActivities",
            "NetCashFlowsFromUsedInFinancingActivities",
        ])
        capex = _pick_sum([
            ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "PurchaseOfPropertyPlantAndEquipment"],
            ["PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities", "PurchaseOfIntangibleAssets"],
        ])
        capex = round(abs(capex), 2) if capex is not None else None
        div_paid = _pick_cr(["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"])
        div_paid = round(abs(div_paid), 2) if div_paid is not None else None

        try:
            dt_end = dt.date.fromisoformat(end_d)
            period_lbl = dt_end.strftime("%b %Y")
        except Exception:
            period_lbl = end_d

        results.append({
            "end_date": end_d,
            "label": period_lbl,
            "company_name": company_name,
            "is_lender": is_lender,
            "sales": sales,
            "other_inc": other_inc,
            "op_profit": op_profit,
            "opm": opm,
            "interest": fin_cost,
            "dep": dep,
            "pbt": pbt,
            "pat": pat,
            "pat_owners": pat_owners,
            "eps": eps,
            "eq_cap": eq_cap,
            "reserves": reserves,
            "borrowings": borrowings if borrowings is not None else 0.0,
            "lease_liab": lease_liab,
            "total_assets": total_assets,
            "fixed_assets": fixed_assets,
            "curr_assets": curr_assets,
            "curr_liab": curr_liab,
            "nci": nci,
            "cash": cash,
            "receivables": receivables,
            "inventories": inventories,
            "payables": payables,
            "cogs": cogs,
            "cfo": cfo,
            "cfi": cfi,
            "cff": cff,
            "capex": capex,
            "div_paid": div_paid,
        })

    return results


# ==================== sources.screener ====================
class _TableExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._is_head = False
        self._cur_table = None
        self._cur_row = None
        self._cur_cell = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._in_table = True
            self._cur_table = {"headers": [], "rows": []}
        elif self._in_table and tag == "tr":
            self._in_row = True
            self._cur_row = []
            self._is_head = False
        elif self._in_row and tag in ("th", "td"):
            self._in_cell = True
            self._cur_cell = []
            if tag == "th":
                self._is_head = True

    def handle_data(self, data):
        if self._in_cell:
            self._cur_cell.append(data)

    def handle_endtag(self, tag):
        if self._in_cell and tag in ("th", "td"):
            self._in_cell = False
            txt = re.sub(r"\s+", " ", "".join(self._cur_cell)).strip()
            txt = re.sub(r"\s*\+$", "", txt).strip()
            self._cur_row.append(txt)
        elif self._in_row and tag == "tr":
            self._in_row = False
            if self._cur_row and any(x for x in self._cur_row):
                if self._is_head and not self._cur_table["headers"]:
                    self._cur_table["headers"] = self._cur_row
                else:
                    self._cur_table["rows"].append(self._cur_row)
        elif self._in_table and tag == "table":
            self._in_table = False
            if self._cur_table["headers"] or self._cur_table["rows"]:
                self.tables.append(self._cur_table)
            self._cur_table = None


def _extract_section_table(html_text, section_id):
    pat = re.compile(
        rf'<section[^>]*id="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        re.I | re.S,
    )
    m = pat.search(html_text)
    if not m:
        return {"headers": [], "rows": []}
    parser = _TableExtractor()
    parser.feed(m.group(1))
    if not parser.tables:
        return {"headers": [], "rows": []}
    best = max(parser.tables, key=lambda t: len(t["rows"]))
    return best


def _extract_top_ratios(html_text):
    ratios = {}
    m_ul = re.search(r'<ul[^>]*id="top-ratios"[^>]*>(.*?)</ul>', html_text, re.I | re.S)
    if not m_ul:
        return ratios
    for li in re.findall(r"<li[^>]*>(.*?)</li>", m_ul.group(1), re.I | re.S):
        m_name = re.search(r'class="name"[^>]*>(.*?)</span>', li, re.I | re.S)
        if not m_name:
            continue
        k = _clean_text(m_name.group(1))
        nums = re.findall(r'class="number"[^>]*>(.*?)</span>', li, re.I | re.S)
        if not nums:
            continue
        if len(nums) >= 2 and "high" in k.lower() and "low" in k.lower():
            ratios["52W High"] = _to_float(nums[0])
            ratios["52W Low"] = _to_float(nums[1])
        else:
            ratios[k] = _to_float(nums[0])
    return ratios


def _extract_cagr_blocks(html_text):
    out = {}
    for tbl_html in re.findall(r'<table[^>]*class="ranges-table"[^>]*>(.*?)</table>', html_text, re.I | re.S):
        p = _TableExtractor()
        p.feed(f"<table>{tbl_html}</table>")
        if not p.tables:
            continue
        t = p.tables[0]
        title = t["headers"][0] if t["headers"] else ""
        if not title:
            continue
        block = {}
        for r in t["rows"]:
            if len(r) >= 2:
                k = r[0].replace(":", "").strip()
                block[k] = _to_float(r[1])
        out[title] = block
    return out


def parse_screener_html(symbol, html_text, source_mode="consolidated"):
    m_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.I | re.S)
    name = _clean_text(m_h1.group(1)) if m_h1 else symbol

    m_about = re.search(r'class="[^"]*\babout\b[^"]*"[^>]*>(.*?)</div>', html_text, re.I | re.S)
    about = _clean_text(m_about.group(1)) if m_about else "Company overview unavailable."

    sector = "N/A"
    m_peers = re.search(r'<section[^>]*id="peers"[^>]*>(.*?)</section>', html_text, re.I | re.S)
    if m_peers:
        links = re.findall(r'<a[^>]*href="/market/[^"]*"[^>]*>(.*?)</a>', m_peers.group(1), re.I | re.S)
        if links:
            sector = _clean_text(links[-1])

    ratios = _extract_top_ratios(html_text)
    cagr = _extract_cagr_blocks(html_text)
    tables = {
        "quarters": _extract_section_table(html_text, "quarters"),
        "profit_loss": _extract_section_table(html_text, "profit-loss"),
        "balance_sheet": _extract_section_table(html_text, "balance-sheet"),
        "cash_flow": _extract_section_table(html_text, "cash-flow"),
        "ratios_table": _extract_section_table(html_text, "ratios"),
        "shareholding": _extract_section_table(html_text, "shareholding"),
    }

    source_url = (
        f"https://www.screener.in/company/{symbol}/consolidated/"
        if source_mode == "consolidated"
        else f"https://www.screener.in/company/{symbol}/"
    )
    payload = {
        "symbol": symbol,
        "name": name,
        "sector": sector,
        "about": about,
        "source_mode": source_mode,
        "source_url": source_url,
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "ratios": ratios,
        "cagr": cagr,
        "tables": tables,
    }
    payload["analysis"] = analyze_company(payload)
    return payload


def fetch_screener_fundamentals(symbol):
    sym = re.sub(r"[^A-Z0-9&_-]", "", str(symbol or "").strip().upper())
    if not sym:
        raise ValueError("Invalid NSE symbol.")
    last_err = "Company not found on Screener.in."
    thin_consolidated = None
    for mode, url in (
        ("consolidated", f"https://www.screener.in/company/{sym}/consolidated/"),
        ("standalone", f"https://www.screener.in/company/{sym}/"),
    ):
        try:
            r = requests.get(url, headers=HEADERS, timeout=16)
            if r.status_code == 200 and "top-ratios" in r.text:
                parsed = parse_screener_html(sym, r.text, source_mode=mode)
                if mode == "consolidated" and len(parsed["tables"]["profit_loss"]["rows"]) < 3:
                    # Keep it as a fallback in case the standalone page fails
                    thin_consolidated = parsed
                    continue
                return parsed
            elif r.status_code == 429:
                last_err = "Screener.in rate limit reached. Wait 30 seconds and try again."
            elif r.status_code == 404:
                last_err = f"Symbol '{sym}' was not found on Screener.in."
        except Exception as exc:
            last_err = f"Network error fetching {sym}: {type(exc).__name__}"
    if thin_consolidated is not None:
        return thin_consolidated
    raise RuntimeError(last_err)


def _extract_screener_annual_periods(scr_data):
    """Convert Screener.in P&L, Balance Sheet, and Cash Flow tables into NSE-compatible annual period dicts."""
    tables = (scr_data or {}).get("tables") or {}
    pl = tables.get("profit_loss") or {}
    bs = tables.get("balance_sheet") or {}
    cf = tables.get("cash_flow") or {}

    def _tbl_map(tbl, kws):
        hdrs = tbl.get("headers") or []
        row = _find_row(tbl, kws)
        out = {}
        if not row or len(hdrs) < 2:
            return out
        for i in range(1, min(len(hdrs), len(row))):
            end_d = _label_to_end_date(hdrs[i])
            if end_d:
                out[end_d] = _to_float(row[i])
        return out

    m_sales = _tbl_map(pl, ["sales", "revenue"])
    m_op = _tbl_map(pl, ["operating profit", "financing profit"])
    m_opm = _tbl_map(pl, ["opm %", "financing margin"])
    m_oi = _tbl_map(pl, ["other income"])
    m_int = _tbl_map(pl, ["interest"])
    m_dep = _tbl_map(pl, ["depreciation"])
    m_pbt = _tbl_map(pl, ["profit before tax"])
    m_pat = _tbl_map(pl, ["net profit"])
    m_eps = _tbl_map(pl, ["eps in rs"])

    m_eq = _tbl_map(bs, ["equity capital"])
    m_res = _tbl_map(bs, ["reserves"])
    m_borr = _tbl_map(bs, ["borrowings"])
    m_ol = _tbl_map(bs, ["other liabilities"])
    m_fa = _tbl_map(bs, ["fixed assets"])
    m_oa = _tbl_map(bs, ["other assets"])
    m_ta = _tbl_map(bs, ["total assets"])

    m_cfo = _tbl_map(cf, ["cash from operating activity"])
    m_cfi = _tbl_map(cf, ["cash from investing activity"])
    m_cff = _tbl_map(cf, ["cash from financing activity"])

    all_dates = sorted(set(m_sales.keys()) | set(m_pat.keys()))
    periods = []
    for end_d in all_dates:
        s = m_sales.get(end_d)
        p = m_pat.get(end_d)
        if s is None and p is None:
            continue
        try:
            lbl = dt.date.fromisoformat(end_d).strftime("%b %Y")
        except Exception:
            lbl = end_d
        periods.append({
            "end_date": end_d,
            "label": lbl,
            "company_name": scr_data.get("name", ""),
            "sales": s,
            "other_inc": m_oi.get(end_d) if m_oi.get(end_d) is not None else 0.0,
            "op_profit": m_op.get(end_d),
            "opm": m_opm.get(end_d),
            "interest": m_int.get(end_d) if m_int.get(end_d) is not None else 0.0,
            "dep": m_dep.get(end_d) if m_dep.get(end_d) is not None else 0.0,
            "pbt": m_pbt.get(end_d),
            "pat": p,
            "pat_owners": p,
            "eps": m_eps.get(end_d),
            "eq_cap": m_eq.get(end_d),
            "reserves": m_res.get(end_d),
            # Screener "Borrowings" already include lease liabilities
            "borrowings": m_borr.get(end_d) if m_borr.get(end_d) is not None else 0.0,
            "lease_liab": None,
            "total_assets": m_ta.get(end_d),
            "fixed_assets": m_fa.get(end_d),
            # Screener's "Other Assets / Liabilities" are NOT current assets / liabilities,
            # so they are kept separate and never mixed into the NSE current-asset rows.
            "other_assets": m_oa.get(end_d),
            "other_liab": m_ol.get(end_d),
            "curr_assets": None,
            "curr_liab": None,
            "nci": None,
            "cash": None,
            "receivables": None,
            "inventories": None,
            "payables": None,
            "cogs": None,
            "cfo": m_cfo.get(end_d),
            "cfi": m_cfi.get(end_d),
            "cff": m_cff.get(end_d),
            "capex": None,
            "div_paid": None,
            "is_lender": bool(_find_row(pl, ["financing profit"])),
            "_origin": "screener",
        })
    return periods


def _extract_screener_quarterly_periods(scr_data):
    """Convert Screener.in Quarterly Results table into standardized period dicts (3rd Priority fallback)."""
    tables = (scr_data or {}).get("tables") or {}
    qt = tables.get("quarters") or {}
    hdrs = qt.get("headers") or []
    if len(hdrs) < 2 or not qt.get("rows"):
        return []

    def _q_map(kws):
        row = _find_row(qt, kws)
        out = {}
        if not row:
            return out
        for i in range(1, min(len(hdrs), len(row))):
            end_d = _label_to_end_date(hdrs[i])
            if end_d:
                out[end_d] = _to_float(row[i])
        return out

    m_sales = _q_map(["sales", "revenue"])
    m_op = _q_map(["operating profit", "financing profit"])
    m_opm = _q_map(["opm %", "financing margin"])
    m_oi = _q_map(["other income"])
    m_int = _q_map(["interest"])
    m_dep = _q_map(["depreciation"])
    m_pbt = _q_map(["profit before tax"])
    m_pat = _q_map(["net profit"])
    m_eps = _q_map(["eps in rs"])

    all_dates = sorted(set(m_sales.keys()) | set(m_pat.keys()))
    periods = []
    for end_d in all_dates:
        s = m_sales.get(end_d)
        p = m_pat.get(end_d)
        if s is None and p is None:
            continue
        try:
            lbl = dt.date.fromisoformat(end_d).strftime("%b %Y")
        except Exception:
            lbl = end_d
        periods.append({
            "end_date": end_d,
            "label": lbl,
            "sales": s,
            "other_inc": m_oi.get(end_d) if m_oi.get(end_d) is not None else 0.0,
            "op_profit": m_op.get(end_d),
            "opm": m_opm.get(end_d),
            "interest": m_int.get(end_d) if m_int.get(end_d) is not None else 0.0,
            "dep": m_dep.get(end_d) if m_dep.get(end_d) is not None else 0.0,
            "pbt": m_pbt.get(end_d),
            "pat": p,
            "eps": m_eps.get(end_d),
            "_q_src": "Screener",
        })
    return periods


# ==================== sources.bse ====================
# ---------- Official BSE India XBRL Quarterly Engine (2nd Priority after NSE) ----------
BSE_API_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.bseindia.com",
    "Referer": "https://www.bseindia.com/",
}


def _resolve_bse_scrip_code(sess, symbol, isin=None):
    """Resolve 6-digit BSE Scrip Code using ISIN (exact) or NSE Symbol via BSE PeerSmartSearch."""
    isin_u = str(isin or "").strip().upper()
    sym_u = str(symbol or "").strip().upper()
    queries = []
    if len(isin_u) >= 10:
        queries.append(isin_u)
    if sym_u:
        queries.append(sym_u)

    sym_pat = re.compile(r"(?<![A-Z0-9&-])" + re.escape(sym_u) + r"(?![A-Z0-9&-])") if sym_u else None
    for q_txt in queries:
        try:
            r = sess.get(
                "https://api.bseindia.com/BseIndiaAPI/api/PeerSmartSearch/w",
                params={"Type": "SS", "text": q_txt},
                headers=BSE_API_HEADERS,
                timeout=12,
            )
            if r.status_code != 200 or not r.text:
                continue
            txt = r.text
            # The search is fuzzy and can list several companies. Only accept a code whose
            # result entry also contains this company's ISIN or its exact NSE symbol.
            entries = re.split(r"<li\b", txt, flags=re.I) if re.search(r"<li\b", txt, re.I) else [txt]
            matched = []
            for ent in entries:
                ent_codes = re.findall(r"(?<!\d)([5-9]\d{5})(?!\d)", ent)
                if not ent_codes:
                    continue
                ent_u = _clean_text(ent).upper() + " " + ent.upper()
                if len(isin_u) >= 10 and isin_u in ent_u:
                    return ent_codes[0]
                if sym_pat and sym_pat.search(ent_u):
                    matched.append(ent_codes[0])
            uniq = list(dict.fromkeys(matched))
            if len(uniq) == 1:
                return uniq[0]
            # Searched by ISIN and BSE returned exactly one company: safe to use
            all_codes = list(dict.fromkeys(re.findall(r"(?<!\d)([5-9]\d{5})(?!\d)", txt)))
            if q_txt == isin_u and len(all_codes) == 1:
                return all_codes[0]
        except Exception:
            pass
    return None


def _fetch_bse_quarterly_xbrl(symbol, isin=None, max_q=8):
    """
    Fetch Official BSE Regulation 33 XBRL XML filings for `symbol` / `isin` and return
    a dict keyed by YYYY-MM of single-quarter (60-110 day) parsed period dicts.
    """
    sess = requests.Session()
    sess.headers.update(BSE_API_HEADERS)
    try:
        sess.get("https://www.bseindia.com/", timeout=10)
    except Exception:
        pass

    scrip_code = _resolve_bse_scrip_code(sess, symbol, isin=isin)
    if not scrip_code:
        return {}

    xbrl_urls = []
    seen_u = set()

    def _add_xbrl(u):
        u_s = str(u or "").strip()
        if not u_s:
            return
        if u_s.startswith("/"):
            u_s = "https://www.bseindia.com" + u_s
        if u_s.startswith("http") and ".xml" in u_s.lower() and u_s not in seen_u:
            seen_u.add(u_s)
            xbrl_urls.append(u_s)

    # Route A: BSE Corporate Results / Announcements API (last 3 years)
    today_d = dt.date.today()
    dt_to = today_d.strftime("%Y%m%d")
    dt_from = (today_d - dt.timedelta(days=1150)).strftime("%Y%m%d")
    for pno in (1, 2):
        try:
            r = sess.get(
                "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w",
                params={
                    "pageno": pno,
                    "strCat": "Result",
                    "strPrevDate": dt_from,
                    "strScrip": scrip_code,
                    "strSearch": "P",
                    "strToDate": dt_to,
                    "strType": "C",
                    "subcategory": "-1",
                },
                headers=BSE_API_HEADERS,
                timeout=12,
            )
            if r.status_code == 200:
                js = r.json()
                tbl = js.get("Table") if isinstance(js, dict) else None
                if isinstance(tbl, list):
                    for row in tbl:
                        if not isinstance(row, dict):
                            continue
                        for k, v in row.items():
                            if "xbrl" in k.lower() or (isinstance(v, str) and ".xml" in v.lower()):
                                _add_xbrl(v)
        except Exception:
            pass

    # Route B: BSE TabResults / Comp_Resultsnew HTML archive (contains direct .xml XBRL links)
    for url_bse, params_bse in (
        ("https://api.bseindia.com/BseIndiaAPI/api/TabResults/w", {"scripcode": scrip_code, "tabtype": "RESULTS"}),
        ("https://www.bseindia.com/corporates/Comp_Resultsnew.aspx", {"Code": scrip_code}),
    ):
        try:
            r = sess.get(url_bse, params=params_bse, headers=BSE_API_HEADERS, timeout=12)
            if r.status_code == 200 and r.text:
                for m in re.findall(r'https?://[^"\'\s<>]+\.xml', r.text, re.I):
                    _add_xbrl(m)
                for m in re.findall(r'href=["\']([^"\']+\.xml)["\']', r.text, re.I):
                    _add_xbrl(m)
        except Exception:
            pass

    cons_u = [u for u in xbrl_urls if "cons" in u.lower()]
    other_u = [u for u in xbrl_urls if "cons" not in u.lower()]
    ordered_urls = cons_u + other_u

    by_ym = {}
    for xurl in ordered_urls[:18]:
        if len(by_ym) >= max_q:
            break
        try:
            time.sleep(0.25)
            rx = sess.get(xurl, headers=BSE_API_HEADERS, timeout=15)
            if rx.status_code != 200 or not rx.text:
                continue
            q_periods = parse_nse_xbrl_xml(rx.text, period_type="quarterly")
            for qp in q_periods:
                ym = str(qp.get("end_date", ""))[:7]
                if ym and ym not in by_ym:
                    qpc = dict(qp)
                    qpc["_q_src"] = "BSE"
                    qpc["xbrl_url"] = xurl
                    by_ym[ym] = qpc
        except Exception:
            continue

    return by_ym


# ==================== sources.announcements ====================
# ---------- Corporate Announcements Engine (NSE 1st -> BSE 2nd + FY Financial Impact) ----------
_CR_AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\b\.?|lakhs?|lacs?|million|mn\b|billion|bn\b)",
    re.I,
)
_USD_AMOUNT_RE = re.compile(r"(?:usd|us\$|\$)\s*([\d,]+(?:\.\d+)?)\s*(million|mn\b|billion|bn\b)", re.I)
USD_INR_APPROX = 85.0


def _extract_amount_cr(txt):
    """Best-effort: find the largest rupee (or USD) amount mentioned in a filing title, in ₹ Crore."""
    best = None
    for num_s, unit in _CR_AMOUNT_RE.findall(txt or ""):
        v = _to_float(num_s)
        if v is None:
            continue
        u = unit.lower().rstrip(".")
        if u.startswith("lakh") or u.startswith("lac"):
            v = v / 100.0
        elif u in ("million", "mn"):
            v = v / 10.0
        elif u in ("billion", "bn"):
            v = v * 100.0
        best = v if best is None else max(best, v)
    for num_s, unit in _USD_AMOUNT_RE.findall(txt or ""):
        v = _to_float(num_s)
        if v is None:
            continue
        mult = 1e6 if unit.lower().startswith("m") else 1e9
        v = v * mult * USD_INR_APPROX / 1e7
        best = v if best is None else max(best, v)
    return round(best, 2) if best is not None else None


def _has_kw(low, patterns):
    """Whole-word keyword match (patterns are regex fragments; a trailing \\w* allows word stems)."""
    return re.search(r"\b(?:" + "|".join(patterns) + r")\b", low) is not None


# Ordered: the first matching category wins
_ANN_RULES = [
    ("capital", [r"allotment", r"allot(?:s|ted)?", r"qip", r"qualified institutions? placement", r"preferential",
                 r"warrants?", r"rights issue", r"bonus", r"(?:stock|share)\s+split", r"sub-?division", r"esops?",
                 r"esps", r"buy-?back"]),
    ("mna", [r"acquisitions?", r"acquir\w*", r"mergers?", r"amalgamation", r"scheme of arrangement",
             r"joint ventures?", r"jv", r"incorporat\w*", r"wholly[- ]owned subsidiary", r"subsidiar\w*",
             r"divest\w*", r"stake sale", r"demerger"]),
    ("order", [r"orders?", r"contracts?", r"bagged", r"bags", r"loa", r"letter of (?:award|acceptance|intent)",
               r"purchase orders?", r"commercial production", r"commissioning", r"commissioned",
               r"capacity expansion", r"new plant"]),
    ("dividend", [r"dividends?", r"interim dividend", r"book closure", r"record date"]),
    ("rating", [r"credit ratings?", r"ratings?", r"crisil", r"icra", r"care ratings", r"care edge", r"careedge",
                r"india ratings", r"brickwork", r"acuite"]),
    ("results", [r"financial results?", r"outcome of (?:the )?board meeting", r"investor presentation",
                 r"earnings call", r"transcript", r"con-?call", r"analysts?(?:/| and | & )?investors? meet"]),
    ("governance", [r"resign\w*", r"appointment", r"appointed", r"cessation", r"key managerial", r"kmp",
                    r"auditors?", r"directors?", r"ceo", r"cfo", r"managing director", r"company secretary"]),
    ("routine", [r"trading window", r"closure of trading", r"newspaper", r"compliance", r"reg(?:ulation)?\.?\s*30",
                 r"intimation", r"certificate"]),
]

# "Order" from a court/tribunal/regulator is not a business order win
_LEGAL_ORDER_RE = re.compile(r"\b(?:nclt|nclat|court|tribunal|sebi|gst|tax|income tax|demand|penalty|show cause|adjudicat\w*|cci)\b")


def _classify_and_summarize_announcement(subject, detail, annual_sales=None):
    """
    Classify a corporate announcement into a category and attach GENERIC guidance about the kind of
    financial impact such filings usually have. This is keyword-based and does not read the filing itself.
    For order wins, the size is compared with annual revenue when an amount is stated in the title.
    """
    txt = f"{subject or ''} {detail or ''}".strip()
    low = txt.lower()

    cat_key = "other"
    for key, pats in _ANN_RULES:
        if _has_kw(low, pats):
            if key == "order" and _LEGAL_ORDER_RE.search(low) and not _has_kw(low, [r"bagged", r"bags", r"loa", r"letter of (?:award|acceptance|intent)", r"purchase orders?"]):
                cat_key = "legal"
                break
            cat_key = key
            break

    if cat_key == "capital":
        cat, sev = "Capital & Equity Action", "a"
        if _has_kw(low, [r"buy-?back"]):
            summary = "Share buyback announcement reducing floating equity supply."
            fy_impact = "Lowers share count and interest/other income on the cash used; supports EPS if executed during the FY."
        elif _has_kw(low, [r"bonus", r"(?:stock|share)\s+split", r"sub-?division"]):
            summary = "Bonus issue or stock split adjusting share count and face value."
            fy_impact = "Neutral to total earnings and cash flows; per-share figures (EPS, book value) adjust proportionally."
        else:
            summary = "Equity issuance, allotment, warrant conversion, or capital raise action."
            fy_impact = "May dilute weighted-average shares (EPS/ROE) or add fresh capital/cash in the current FY."
    elif cat_key == "mna":
        cat, sev = "M&A / Restructuring / JV", "a"
        summary = "Corporate restructuring, subsidiary/JV formation, stake change, or acquisition filing."
        fy_impact = "Can shift consolidated Revenue, EBITDA, Debt, or Goodwill/Capex once effective."
    elif cat_key == "order":
        cat = "Order / Capex / Operations"
        summary = "Business order win, commercial milestone, or capacity/commissioning update."
        amt = _extract_amount_cr(txt)
        if amt is not None and annual_sales and annual_sales > 0:
            pct = amt / annual_sales * 100.0
            if pct >= 10:
                sev, size_txt = "g", "MATERIAL"
            elif pct >= 3:
                sev, size_txt = "g", "Moderate"
            else:
                sev, size_txt = "a", "Small"
            fy_impact = (f"{size_txt}: stated value ≈ ₹{amt:,.0f} Cr = {pct:.1f}% of last FY revenue "
                         f"(₹{annual_sales:,.0f} Cr). Revenue is recognised as the order is executed, often over several years.")
        elif amt is not None:
            sev = "a"
            fy_impact = f"Stated value ≈ ₹{amt:,.0f} Cr (revenue not available to judge size). Revenue is recognised on execution."
        else:
            sev = "a"
            fy_impact = "Size not stated in the title — open the filing to judge materiality before treating it as positive."
    elif cat_key == "legal":
        cat, sev = "Legal / Regulatory Order", "a"
        summary = "Order from a court, tribunal, tax authority or regulator."
        fy_impact = "Check the filing for any demand, penalty or provision amount and whether it is being contested."
    elif cat_key == "dividend":
        cat, sev = "Dividend / Record Date", "g"
        summary = "Dividend declaration or record date / book closure notice."
        fy_impact = "Cash outflow in Financing Cash Flow when paid; does not reduce Net Profit (PAT)."
    elif cat_key == "rating":
        cat, sev = "Credit Rating", "a"
        summary = "Credit rating action or outlook update by a rating agency."
        if _has_kw(low, [r"upgrade\w*", r"positive"]):
            sev = "g"
        elif _has_kw(low, [r"downgrade\w*", r"negative", r"watch with negative", r"default"]):
            sev = "r"
        fy_impact = "Signals borrowing cost & refinancing profile; upgrades can lower interest expense over time, downgrades raise funding risk."
    elif cat_key == "results":
        cat, sev = "Results & Investor Update", "a"
        summary = "Financial results filing, board outcome, or earnings/investor presentation update."
        fy_impact = "Updates reported revenue, margins and cash flows — read the numbers; the filing type alone is not positive or negative."
    elif cat_key == "governance":
        cat, sev = "Governance / Leadership", "a"
        summary = "Board, KMP, leadership, or statutory auditor change disclosure."
        if _has_kw(low, [r"resign\w*"]) and _has_kw(low, [r"auditors?", r"cfo", r"chief financial officer"]):
            sev = "r"
            summary = "Resignation of the auditor or CFO — a known governance warning sign; read the stated reason."
        fy_impact = "Primarily governance/execution context; auditor or CFO exits close to results deserve extra scrutiny."
    elif cat_key == "routine":
        cat, sev = "Routine Regulatory Filing", "a"
        summary = "Routine SEBI LODR compliance, window closure, or statutory intimation."
        fy_impact = "Typically neutral to current-FY financials unless tied to a material event in the attachment."
    else:
        cat, sev = "Corporate Disclosure", "a"
        summary = "General exchange disclosure filed by the company."
        fy_impact = "Review the filing to check whether it changes current-FY revenue, costs, capex, or balance sheet items."

    clean_subj = _clean_text(txt)
    if len(clean_subj) > 155:
        clean_subj = clean_subj[:152].rstrip() + "..."

    return {
        "category": cat,
        "sev": sev,
        "summary": f"{clean_subj} — {summary}",
        "fy_impact": "Typical impact (generic, keyword-based): " + fy_impact,
    }


def _fetch_nse_announcements(cli, sym, limit=15, annual_sales=None):
    """1st Preference: Official NSE Corporate Announcements API."""
    today_d = dt.date.today()
    d_to = today_d.strftime("%d-%m-%Y")
    d_from = (today_d - dt.timedelta(days=180)).strftime("%d-%m-%Y")
    out = []
    for params in (
        {"index": "equities", "symbol": sym, "from_date": d_from, "to_date": d_to},
        {"index": "equities", "symbol": sym},
    ):
        js = cli.get_json("/api/corporate-announcements", params)
        rows = (js.get("data") if isinstance(js, dict) else js) or []
        if not isinstance(rows, list) or not rows:
            continue
        for r in rows[:limit]:
            if not isinstance(r, dict):
                continue
            subj = _clean_text(r.get("subject") or r.get("desc") or r.get("sm_name") or "Corporate Announcement")
            desc = _clean_text(r.get("attchmntText") or r.get("desc") or "")
            dt_str = _clean_text(r.get("an_dt") or r.get("ex_date") or r.get("sort_date") or "")
            att = str(r.get("attchmntFile") or "").strip()
            if att and not att.startswith("http"):
                att = "https://nsearchives.nseindia.com/corporate/" + att.lstrip("/") if "nseindia.com" not in att else att
            meta_txt = _classify_and_summarize_announcement(subj, desc, annual_sales=annual_sales)
            out.append({
                "date": dt_str,
                "source": "NSE",
                "subject": subj,
                "category": meta_txt["category"],
                "sev": meta_txt["sev"],
                "summary": meta_txt["summary"],
                "fy_impact": meta_txt["fy_impact"],
                "url": att,
            })
        if out:
            break
    return out


def _fetch_bse_announcements(sym, isin=None, limit=15, annual_sales=None):
    """2nd Preference: Official BSE Corporate Announcements API when NSE announcements are unavailable."""
    sess = requests.Session()
    sess.headers.update(BSE_API_HEADERS)
    try:
        sess.get("https://www.bseindia.com/", timeout=10)
    except Exception:
        pass
    scrip_code = _resolve_bse_scrip_code(sess, sym, isin=isin)
    if not scrip_code:
        return []
    today_d = dt.date.today()
    dt_to = today_d.strftime("%Y%m%d")
    dt_from = (today_d - dt.timedelta(days=180)).strftime("%Y%m%d")
    out = []
    try:
        r = sess.get(
            "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w",
            params={
                "pageno": 1,
                "strCat": "-1",
                "strPrevDate": dt_from,
                "strScrip": scrip_code,
                "strSearch": "P",
                "strToDate": dt_to,
                "strType": "C",
                "subcategory": "-1",
            },
            headers=BSE_API_HEADERS,
            timeout=12,
        )
        if r.status_code == 200:
            js = r.json()
            tbl = js.get("Table") if isinstance(js, dict) else None
            if isinstance(tbl, list):
                for row in tbl[:limit]:
                    if not isinstance(row, dict):
                        continue
                    subj = _clean_text(row.get("HEADLINE") or row.get("NEWSSUB") or "BSE Announcement")
                    desc = _clean_text(row.get("MORE") or row.get("NSURL") or "")
                    dt_str = _clean_text(row.get("DT_TM") or row.get("NEWS_DT") or "")
                    att = str(row.get("ATTACHMENTNAME") or "").strip()
                    if att and not att.startswith("http"):
                        att = f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{att}"
                    meta_txt = _classify_and_summarize_announcement(subj, desc, annual_sales=annual_sales)
                    out.append({
                        "date": dt_str,
                        "source": "BSE",
                        "subject": subj,
                        "category": meta_txt["category"],
                        "sev": meta_txt["sev"],
                        "summary": meta_txt["summary"],
                        "fy_impact": meta_txt["fy_impact"],
                        "url": att,
                    })
    except Exception:
        pass
    return out


def fetch_corporate_announcements_waterfall(cli, sym, isin=None, limit=15, annual_sales=None):
    """Fetch recent corporate announcements with 1st preference NSE and 2nd preference BSE."""
    nse_items = []
    try:
        nse_items = _fetch_nse_announcements(cli, sym, limit=limit, annual_sales=annual_sales)
    except Exception:
        nse_items = []
    if nse_items:
        return nse_items, "NSE Corporate Announcements"
    bse_items = []
    try:
        bse_items = _fetch_bse_announcements(sym, isin=isin, limit=limit, annual_sales=annual_sales)
    except Exception:
        bse_items = []
    if bse_items:
        return bse_items, "BSE Corporate Announcements (Fallback)"
    return [], "No recent announcements found on NSE / BSE"


# ==================== sources.nse ====================
NSE_HOME = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": NSE_HOME + "/",
}


class _NseSession:
    def __init__(self):
        hdrs = dict(NSE_HEADERS)
        try:
            from curl_cffi import requests as creq
            self.s = creq.Session(impersonate="chrome")
            hdrs.pop("User-Agent", None)
        except Exception:
            self.s = requests.Session()
        self.s.headers.update(hdrs)
        try:
            self.s.get(NSE_HOME, timeout=14)
        except Exception:
            pass

    def get_json(self, path, params=None):
        for _ in range(2):
            try:
                time.sleep(0.35)
                r = self.s.get(NSE_HOME + path, params=params or {}, timeout=14)
                if r.status_code == 200:
                    return r.json()
                self.s.get(NSE_HOME, timeout=14)
            except Exception:
                pass
        return None

    def get_text(self, url):
        for _ in range(2):
            try:
                time.sleep(0.3)
                r = self.s.get(url, timeout=18)
                if r.status_code == 200 and r.text:
                    return r.text
            except Exception:
                pass
        return None


def parse_nse_shareholding_master(sh_rows):
    """
    Parse official NSE /api/corporate-share-holdings-master JSON rows into a
    standardized Shareholding Pattern table (Promoters %, Public %, Employee Trusts %)
    for up to the latest 10 quarters.
    """
    if not isinstance(sh_rows, list) or not sh_rows:
        return {"headers": [], "rows": []}

    by_date = {}
    for r in sh_rows:
        if not isinstance(r, dict):
            continue
        d_raw = str(r.get("date") or r.get("asOnDate") or "").strip()
        d_obj = _parse_any_date(d_raw)
        if not d_obj:
            continue
        iso = d_obj.isoformat()
        if iso in by_date:
            continue
        prom = _to_float(r.get("pr_and_prgrp") if "pr_and_prgrp" in r else r.get("promoterAndPromoterGroup"))
        pub = _to_float(r.get("public_val") if "public_val" in r else r.get("public"))
        emp = _to_float(r.get("employeeTrusts") if "employeeTrusts" in r else r.get("nonPromoterNonPublic"))
        if prom is None and pub is None:
            continue
        by_date[iso] = {
            "label": d_obj.strftime("%b %Y"),
            "prom": prom,
            "pub": pub,
            "emp": emp if emp is not None else 0.0,
        }

    ordered = [by_date[k] for k in sorted(by_date.keys())[-10:]]
    if not ordered:
        return {"headers": [], "rows": []}

    def _fp(v):
        return f"{v:.2f}%" if v is not None else "-"

    hdrs = [""] + [x["label"] for x in ordered]
    rows = [
        ["Promoters"] + [_fp(x["prom"]) for x in ordered],
        ["Public"] + [_fp(x["pub"]) for x in ordered],
    ]
    if any((x["emp"] or 0.0) > 0 for x in ordered):
        rows.append(["Employee Trusts / Non-Promoter"] + [_fp(x["emp"]) for x in ordered])
    return {"headers": hdrs, "rows": rows}


def parse_nse_pledge(js):
    """
    Best-effort parser for NSE /api/corporate-pledgedata. NSE has changed field names over time,
    so this looks for a percentage field mentioning 'pledg'/'encumb' in the most recent row.
    Returns {"pct": float, "as_of": str, "field": str} or None when the data is unavailable.
    """
    rows = js.get("data") if isinstance(js, dict) else js
    if not isinstance(rows, list) or not rows:
        return None

    def _row_date(r):
        for k, v in r.items():
            if "date" in str(k).lower():
                d = _parse_any_date(v)
                if d:
                    return d
        return dt.date(1900, 1, 1)

    dict_rows = [r for r in rows if isinstance(r, dict)]
    if not dict_rows:
        return None
    latest = max(dict_rows, key=_row_date)

    best = None
    for k, v in latest.items():
        kl = str(k).lower()
        if not (("pledg" in kl or "encumb" in kl) and ("per" in kl or "pct" in kl or "%" in kl)):
            continue
        fv = _to_float(v)
        if fv is None or fv < 0 or fv > 100:
            continue
        # Prefer "% of promoter holding pledged" over "% of total shares pledged"
        rank = 2 if "promot" in kl else 1
        if best is None or rank > best[0]:
            best = (rank, fv, k)
    if best is None:
        return None
    d = _row_date(latest)
    return {
        "pct": round(best[1], 2),
        "as_of": d.strftime("%d-%b-%Y") if d.year > 1900 else "",
        "field": str(best[2]),
    }


def fetch_nse_pledge(symbol):
    """Standalone pledge lookup (used for Screener-sourced data). Returns None on any failure."""
    try:
        cli = _NseSession()
        return parse_nse_pledge(cli.get_json("/api/corporate-pledgedata", {"index": "equities", "symbol": symbol}))
    except Exception:
        return None


def _merge_nse_with_screener_5y(nse_years, scr_data):
    """
    Keep ALL Official NSE XBRL years untouched (strict priority), and backfill ONLY
    earlier missing fiscal years from Screener.in so the result has 5 full fiscal years.
    Returns (merged_5y_list, nse_count, backfill_count).
    """
    nse_by_ym = {}
    for y in nse_years:
        ym = str(y.get("end_date", ""))[:7]
        if ym:
            yc = dict(y)
            yc["_origin"] = "nse"
            nse_by_ym[ym] = yc

    nse_count = len(nse_by_ym)
    if nse_count >= 5 or not scr_data:
        return sorted(nse_by_ym.values(), key=lambda x: x["end_date"])[-5:], nse_count, 0

    scr_periods = _extract_screener_annual_periods(scr_data)
    earliest_nse_ym = min(nse_by_ym.keys()) if nse_by_ym else "9999-99"

    merged = dict(nse_by_ym)
    backfilled = 0
    # Add Screener years strictly earlier than earliest NSE year (newest first until we have 5 total)
    earlier_scr = [p for p in scr_periods if str(p["end_date"])[:7] < earliest_nse_ym]
    for p in sorted(earlier_scr, key=lambda x: x["end_date"], reverse=True):
        if len(merged) >= 5:
            break
        ym = str(p["end_date"])[:7]
        if ym not in merged:
            merged[ym] = p
            backfilled += 1

    final_5y = sorted(merged.values(), key=lambda x: x["end_date"])[-5:]
    return final_5y, nse_count, backfilled


def _merge_quarterly_waterfall(nse_q_list, bse_q_map, scr_data, max_q=8):
    """
    Strict 3-Tier Priority Waterfall for 8 Quarters:
      1st Preference: Official NSE XBRL
      2nd Preference: Official BSE XBRL (fills quarters missing from NSE)
      3rd Preference: Screener.in (fills any remaining missing quarters up to 8)
    Returns (ordered_8q_list, source_summary_str).
    """
    by_ym = {}
    for qp in (nse_q_list or []):
        ym = str(qp.get("end_date", ""))[:7]
        if ym and ym not in by_ym:
            qpc = dict(qp)
            qpc["_q_src"] = "NSE"
            by_ym[ym] = qpc

    if len(by_ym) < max_q and bse_q_map:
        for ym in sorted(bse_q_map.keys(), reverse=True):
            if len(by_ym) >= max_q:
                break
            if ym not in by_ym:
                qpc = dict(bse_q_map[ym])
                qpc["_q_src"] = "BSE"
                by_ym[ym] = qpc

    if len(by_ym) < max_q and scr_data:
        scr_q_list = _extract_screener_quarterly_periods(scr_data)
        for qp in sorted(scr_q_list, key=lambda x: x["end_date"], reverse=True):
            if len(by_ym) >= max_q:
                break
            ym = str(qp.get("end_date", ""))[:7]
            if ym and ym not in by_ym:
                qpc = dict(qp)
                qpc["_q_src"] = "Screener"
                by_ym[ym] = qpc

    final_q = sorted(by_ym.values(), key=lambda x: x["end_date"])[-max_q:]
    nse_c = sum(1 for x in final_q if x.get("_q_src") == "NSE")
    bse_c = sum(1 for x in final_q if x.get("_q_src") == "BSE")
    scr_c = sum(1 for x in final_q if x.get("_q_src") == "Screener")

    parts = []
    if nse_c:
        parts.append(f"{nse_c}Q NSE XBRL")
    if bse_c:
        parts.append(f"{bse_c}Q BSE XBRL")
    if scr_c:
        parts.append(f"{scr_c}Q Screener.in")
    summary = " + ".join(parts) if parts else "No quarterly data"
    return final_q, summary


def fetch_nse_xbrl_fundamentals(symbol):
    """
    100% Official NSE Engine (Last 5 Full Fiscal Years + Last 8 Quarters + Shareholding + Working Capital Ratios):
      - Live Price, Market Cap, P/E, 52W High/Low, Face Value & Sector from NSE Quote API
      - Official Annual Report PDF links from NSE /api/annual-reports
      - Audited Full-Year (>= 300 days) & Quarterly (60-110 days) Financials from Official NSE XBRL XML filings
      - Official Shareholding Pattern from NSE /api/corporate-share-holdings-master
    """
    sym = re.sub(r"[^A-Z0-9&_-]", "", str(symbol or "").strip().upper())
    if not sym:
        raise ValueError("Invalid NSE symbol.")

    cli = _NseSession()
    try:
        cli.s.get(f"{NSE_HOME}/get-quotes/equity?symbol={sym}", timeout=12)
        cli.s.headers.update({
            "Referer": f"{NSE_HOME}/get-quotes/equity?symbol={sym}",
            "X-Requested-With": "XMLHttpRequest",
        })
    except Exception:
        pass

    # 1. Live Quote & Metadata
    q = cli.get_json("/api/quote-equity", {"symbol": sym}) or {}
    info = q.get("info") or {}
    pinfo = q.get("priceInfo") or {}
    sinfo = q.get("securityInfo") or {}
    meta = q.get("metadata") or {}

    name = info.get("companyName") or sym
    sector = info.get("industry") or (q.get("industryInfo") or {}).get("industry") or "N/A"
    price = _to_float(pinfo.get("lastPrice"))
    w52 = pinfo.get("weekHighLow") or {}
    high52 = _to_float(w52.get("max"))
    low52 = _to_float(w52.get("min"))
    isin = str(info.get("isin") or meta.get("isin") or "").strip().upper()
    face_val = _to_float(sinfo.get("faceValue"))
    issued_size = _to_float(sinfo.get("issuedSize"))
    mcap = round((price * issued_size) / 1e7, 0) if (price and issued_size) else None
    pe = _to_float(meta.get("pdSymbolPe"))

    # 2. Official Annual Reports PDF Links
    ar_js = cli.get_json("/api/annual-reports", {"index": "equities", "symbol": sym})
    annual_reports = []
    ar_list = (ar_js.get("data") if isinstance(ar_js, dict) else ar_js) or []
    if isinstance(ar_list, list):
        for item in ar_list[:5]:
            if not isinstance(item, dict):
                continue
            fn = item.get("fileName") or ""
            fy = f"FY{item.get('fromYr', '')}-{str(item.get('toYr', ''))[-2:]}"
            if fn:
                annual_reports.append({"fy": fy, "url": fn})

    # 3. Official Shareholding Pattern (Promoters / Public / Employee Trusts)
    sh_js = cli.get_json("/api/corporate-share-holdings-master", {"index": "equities", "symbol": sym})
    sh_rows_raw = (sh_js.get("data") if isinstance(sh_js, dict) else sh_js) or []
    shareholding_tbl = parse_nse_shareholding_master(sh_rows_raw)

    # 3B. Promoter pledge (encumbered shares) — best-effort; None if NSE does not return it
    pledge_info = parse_nse_pledge(cli.get_json("/api/corporate-pledgedata", {"index": "equities", "symbol": sym}))

    # 4. Official Financial Results XBRL Links (6-Year Date Range + Legacy Annual/Quarterly + 2025/2026 Integrated Filing)
    today_d = dt.date.today()
    d_to = today_d.strftime("%d-%m-%Y")
    d_from_6y = (today_d - dt.timedelta(days=2200)).strftime("%d-%m-%Y")
    fr_rows = []
    for path, params, prio in (
        ("/api/corporates-financial-results", {"index": "equities", "symbol": sym, "period": "Annual", "from_date": d_from_6y, "to_date": d_to}, 0),
        ("/api/corporates-financial-results", {"index": "equities", "symbol": sym, "period": "Annual"}, 0),
        ("/api/integrated-filing-results", {"index": "equities", "symbol": sym, "from_date": d_from_6y, "to_date": d_to}, 1),
        ("/api/integrated-filing-results", {"index": "equities", "symbol": sym}, 1),
        ("/api/corporates-financial-results", {"index": "equities", "symbol": sym, "period": "Quarterly", "from_date": d_from_6y, "to_date": d_to}, 2),
        ("/api/corporates-financial-results", {"index": "equities", "symbol": sym, "period": "Quarterly"}, 2),
    ):
        res = cli.get_json(path, params)
        rows = (res.get("data") if isinstance(res, dict) else res) or []
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict):
                    rc = dict(r)
                    rc["_prio"] = prio
                    fr_rows.append(rc)

    def _xbrl_url_of(r):
        for k in ("xbrl", "xbrlFile", "xbrl_url", "attachment"):
            u = str(r.get(k) or "").strip()
            if u.startswith("http") and ".xml" in u.lower():
                return u
        return ""

    def _is_cons(r):
        txt = " ".join(str(r.get(k) or "") for k in ("consolidated", "nature", "relatingTo", "type")).lower()
        return "cons" in txt

    cons_filings = [r for r in fr_rows if _xbrl_url_of(r) and _is_cons(r)]
    std_filings = [r for r in fr_rows if _xbrl_url_of(r) and not _is_cons(r)]
    chosen = cons_filings if cons_filings else std_filings
    source_mode = "NSE XBRL (Consolidated)" if cons_filings else "NSE XBRL (Standalone)"

    # Cache downloaded XML texts so we never fetch the same XBRL URL twice
    xml_cache = {}
    def _get_xml(u):
        if u not in xml_cache:
            xml_cache[u] = cli.get_text(u) or ""
        return xml_cache[u]

    # 4A. Annual Full-Year XBRL Extraction (Last 5 Fiscal Years)
    ann_candidates = []
    seen_urls = set()
    for r in chosen:
        xurl = _xbrl_url_of(r)
        if not xurl or xurl in seen_urls:
            continue
        td_raw = str(r.get("toDate") or r.get("qe_Date") or r.get("filingDate") or "").strip()
        td_dt = _parse_any_date(td_raw) or dt.date(1900, 1, 1)
        is_yr_end = (r.get("_prio", 2) == 0) or (td_dt.month in (3, 12))
        seen_urls.add(xurl)
        ann_candidates.append((0 if is_yr_end else 1, -td_dt.toordinal(), xurl))

    ann_candidates.sort()

    parsed_by_end = {}
    latest_xbrl_url = f"https://www.nseindia.com/companies-listing/corporate-filings-financial-results?symbol={sym}"
    for _yr_flag, _neg_ord, xurl in ann_candidates[:30]:
        if len(parsed_by_end) >= 5:
            break
        xml_txt = _get_xml(xurl)
        if not xml_txt:
            continue
        periods = parse_nse_xbrl_xml(xml_txt, period_type="annual")
        for p in periods:
            end_d = p["end_date"]
            if end_d not in parsed_by_end:
                p["xbrl_url"] = xurl
                parsed_by_end[end_d] = p
            else:
                existing = parsed_by_end[end_d]
                for k_f, v_f in p.items():
                    if existing.get(k_f) is None and v_f is not None:
                        existing[k_f] = v_f

    parsed_years = sorted(parsed_by_end.values(), key=lambda x: x["end_date"])[-5:]
    if not parsed_years:
        raise RuntimeError(
            f"Could not find audited full-year NSE XBRL filings for {sym}. Switch source to Screener.in for full 10-year history."
        )

    # 4A-2. Hybrid 5-Year Backfill: keep Official NSE XBRL years locked, backfill earlier years from Screener.in if < 5 years
    scr_backfill_data = None
    nse_yr_cnt = len(parsed_years)
    bf_yr_cnt = 0
    if nse_yr_cnt < 5:
        try:
            scr_backfill_data = fetch_screener_fundamentals(sym)
            parsed_years, nse_yr_cnt, bf_yr_cnt = _merge_nse_with_screener_5y(parsed_years, scr_backfill_data)
            if bf_yr_cnt > 0:
                source_mode = f"{source_mode} [{nse_yr_cnt}Y NSE + {bf_yr_cnt}Y Screener]"
        except Exception:
            scr_backfill_data = None

    # 4B. Quarterly XBRL Extraction (Last 8 Single Quarters, strictly 60-110 days)
    q_candidates = []
    seen_q = set()
    for r in chosen:
        xurl = _xbrl_url_of(r)
        if not xurl or xurl in seen_q:
            continue
        td_raw = str(r.get("toDate") or r.get("qe_Date") or r.get("filingDate") or "").strip()
        td_dt = _parse_any_date(td_raw) or dt.date(1900, 1, 1)
        seen_q.add(xurl)
        q_candidates.append((-td_dt.toordinal(), xurl))

    q_candidates.sort()
    parsed_q_by_end = {}
    for _neg_ord, xurl in q_candidates[:16]:
        if len(parsed_q_by_end) >= 8:
            break
        xml_txt = _get_xml(xurl)
        if not xml_txt:
            continue
        q_periods = parse_nse_xbrl_xml(xml_txt, period_type="quarterly")
        for qp in q_periods:
            end_d = qp["end_date"]
            if end_d not in parsed_q_by_end:
                parsed_q_by_end[end_d] = qp

    nse_quarters_raw = sorted(parsed_q_by_end.values(), key=lambda x: x["end_date"])[-8:]

    # 2nd Preference: Official BSE XBRL if NSE has fewer than 8 quarters
    bse_q_map = {}
    if len(nse_quarters_raw) < 8:
        try:
            bse_q_map = _fetch_bse_quarterly_xbrl(sym, isin=isin, max_q=8)
        except Exception:
            bse_q_map = {}

    # 3rd Preference: Screener.in if NSE + BSE combined still have fewer than 8 quarters
    need_scr_q = len({str(x["end_date"])[:7] for x in nse_quarters_raw} | set(bse_q_map.keys())) < 8
    if need_scr_q and scr_backfill_data is None:
        try:
            scr_backfill_data = fetch_screener_fundamentals(sym)
        except Exception:
            scr_backfill_data = None

    parsed_quarters, quarterly_source_summary = _merge_quarterly_waterfall(
        nse_quarters_raw, bse_q_map, scr_backfill_data, max_q=8
    )

    latest_xbrl_url = parsed_years[-1].get("xbrl_url", latest_xbrl_url)
    if name == sym and parsed_years[-1].get("company_name"):
        name = parsed_years[-1]["company_name"]

    is_lender = any(y.get("is_lender") for y in parsed_years)

    def _fmt_v(v, pct=False, dec=2):
        if v is None:
            return "-"
        return f"{v:.1f}%" if pct else f"{v:,.{dec}f}"

    def _row(label, key, years, **kw):
        return [label] + [_fmt_v(y.get(key), **kw) for y in years]

    def _total_debt(y):
        b = y.get("borrowings")
        if b is None:
            return None
        # Screener-backfilled years already include leases; NSE years add them explicitly
        return round(b + (y.get("lease_liab") or 0.0), 2) if y.get("_origin") != "screener" else b

    def _fcf(y):
        if y.get("cfo") is None or y.get("capex") is None:
            return None
        return round(y["cfo"] - y["capex"], 2)

    for y in parsed_years:
        y["total_debt"] = _total_debt(y)
        y["fcf"] = _fcf(y)

    hdrs = [""] + [y["label"] for y in parsed_years]
    op_lbl, opm_lbl = ("Financing Profit", "Financing Margin %") if is_lender else ("Operating Profit", "OPM %")
    pl_rows = [
        _row("Sales" if not is_lender else "Revenue", "sales", parsed_years),
        _row(op_lbl, "op_profit", parsed_years),
        _row(opm_lbl, "opm", parsed_years, pct=True),
        _row("Other Income", "other_inc", parsed_years),
        _row("Interest", "interest", parsed_years),
        _row("Depreciation", "dep", parsed_years),
        _row("Profit before tax", "pbt", parsed_years),
        _row("Net Profit", "pat", parsed_years),
        _row("Profit to Owners (excl. minority)", "pat_owners", parsed_years),
        _row("EPS in Rs", "eps", parsed_years),
        ["Data Source"] + [("Screener.in" if y.get("_origin") == "screener" else "NSE XBRL") for y in parsed_years],
    ]
    bs_rows = [
        _row("Equity Capital", "eq_cap", parsed_years),
        _row("Reserves", "reserves", parsed_years),
        _row("Borrowings (incl. lease liabilities)", "total_debt", parsed_years),
        _row("of which Lease Liabilities", "lease_liab", parsed_years),
        _row("Non-controlling Interest", "nci", parsed_years),
        _row("Current Liabilities", "curr_liab", parsed_years),
        _row("Fixed Assets", "fixed_assets", parsed_years),
        _row("Current Assets", "curr_assets", parsed_years),
        _row("Cash & Liquid Investments", "cash", parsed_years),
        _row("Total Assets", "total_assets", parsed_years),
    ]
    if any(y.get("other_assets") is not None for y in parsed_years):
        # Only present for Screener-backfilled years; Screener's definition, shown separately
        bs_rows.append(_row("Other Assets (Screener definition)", "other_assets", parsed_years))
        bs_rows.append(_row("Other Liabilities (Screener definition)", "other_liab", parsed_years))
    cf_rows = [
        _row("Cash from Operating Activity", "cfo", parsed_years),
        _row("Cash from Investing Activity", "cfi", parsed_years),
        _row("Cash from Financing Activity", "cff", parsed_years),
        _row("Capex (Purchase of Fixed Assets)", "capex", parsed_years),
        _row("Free Cash Flow (CFO - Capex)", "fcf", parsed_years),
        _row("Dividends Paid", "div_paid", parsed_years),
    ]

    # Build Quarterly Results table (fallback to Screener if NSE quarterly XBRLs were unavailable)
    q_tbl = {"headers": [], "rows": []}
    if parsed_quarters:
        q_hdrs = [""] + [x["label"] for x in parsed_quarters]
        q_rows = [
            ["Sales" if not is_lender else "Revenue"] + [_fmt_v(x.get("sales")) for x in parsed_quarters],
            [op_lbl] + [_fmt_v(x.get("op_profit")) for x in parsed_quarters],
            [opm_lbl] + [_fmt_v(x.get("opm"), pct=True) for x in parsed_quarters],
            ["Other Income"] + [_fmt_v(x.get("other_inc")) for x in parsed_quarters],
            ["Interest"] + [_fmt_v(x.get("interest")) for x in parsed_quarters],
            ["Depreciation"] + [_fmt_v(x.get("dep")) for x in parsed_quarters],
            ["Profit before tax"] + [_fmt_v(x.get("pbt")) for x in parsed_quarters],
            ["Net Profit"] + [_fmt_v(x.get("pat")) for x in parsed_quarters],
            ["EPS in Rs"] + [_fmt_v(x.get("eps")) for x in parsed_quarters],
            ["Data Source"] + [str(x.get("_q_src") or "-") for x in parsed_quarters],
        ]
        q_tbl = {"headers": q_hdrs, "rows": q_rows}

    # Efficiency & Working Capital Ratios. Debtor days use sales; inventory and payable days use
    # cost of goods sold (falls back to sales only when COGS is not filed, and says so).
    dd_row, inv_row, pay_row, ccc_row, roce_yr_row = ["Debtor Days"], ["Inventory Days"], ["Days Payable"], ["Cash Conversion Cycle"], ["ROCE % (avg capital employed)"]
    basis_row = ["Inventory / Payable Days Basis"]
    prev_ce = None
    for y in parsed_years:
        s = y.get("sales")
        cogs = y.get("cogs")
        wc_base = cogs if (cogs and cogs > 0) else s
        dd = round((y["receivables"] / s) * 365.0) if (y.get("receivables") is not None and s and s > 0) else None
        invd = round((y["inventories"] / wc_base) * 365.0) if (y.get("inventories") is not None and wc_base and wc_base > 0) else None
        payd = round((y["payables"] / wc_base) * 365.0) if (y.get("payables") is not None and wc_base and wc_base > 0) else None
        # CCC only when all three parts are known; a missing part is never treated as zero
        ccc = (dd + invd - payd) if (dd is not None and invd is not None and payd is not None) else None
        nw_y = (y["eq_cap"] + y["reserves"]) if (y.get("eq_cap") is not None and y.get("reserves") is not None) else None
        ce_y = (nw_y + (y.get("total_debt") or 0.0)) if nw_y is not None else None
        ebit_y = (y["pbt"] + (y.get("interest") or 0.0)) if y.get("pbt") is not None else None
        ce_avg = ((ce_y + prev_ce) / 2.0) if (ce_y is not None and prev_ce is not None) else ce_y
        rc_y = round((ebit_y / ce_avg) * 100.0, 1) if (ebit_y is not None and ce_avg and ce_avg > 0 and not is_lender) else None
        prev_ce = ce_y
        dd_row.append(str(dd) if dd is not None else "-")
        inv_row.append(str(invd) if invd is not None else "-")
        pay_row.append(str(payd) if payd is not None else "-")
        ccc_row.append(str(ccc) if ccc is not None else "-")
        roce_yr_row.append(f"{rc_y:.1f}%" if rc_y is not None else "-")
        basis_row.append("COGS" if (cogs and cogs > 0) else ("Sales (COGS not filed)" if s else "-"))
    ratios_tbl = {"headers": hdrs, "rows": [dd_row, inv_row, pay_row, ccc_row, roce_yr_row, basis_row]}

    lt = parsed_years[-1]
    prev_y = parsed_years[-2] if len(parsed_years) >= 2 else None
    if price is None or sector == "N/A":
        fb_p, fb_h, fb_l, fb_sec = _local_price_and_sector_fallback(sym)
        if price is None and fb_p is not None:
            price = fb_p
        if high52 is None and fb_h is not None:
            high52 = fb_h
        if low52 is None and fb_l is not None:
            low52 = fb_l
        if sector == "N/A" and fb_sec:
            sector = fb_sec

    def _nw(y):
        if not y or y.get("eq_cap") is None or y.get("reserves") is None:
            return None
        return y["eq_cap"] + y["reserves"]

    nw = _nw(lt)
    nw_prev = _nw(prev_y)
    nw_avg = ((nw + nw_prev) / 2.0) if (nw is not None and nw_prev is not None) else nw
    # ROE: owners' profit over average owners' equity (equity excludes minority interest)
    pat_own = lt.get("pat_owners") if lt.get("pat_owners") is not None else lt.get("pat")
    roe = round((pat_own / nw_avg) * 100.0, 1) if (pat_own is not None and nw_avg and nw_avg > 0) else None
    # ROCE: EBIT over AVERAGE capital employed (same basis as Screener). Not meaningful for lenders.
    cap_emp = (nw + (lt.get("total_debt") or 0.0)) if nw is not None else None
    cap_emp_prev = (nw_prev + (prev_y.get("total_debt") or 0.0)) if nw_prev is not None else None
    ce_avg = ((cap_emp + cap_emp_prev) / 2.0) if (cap_emp is not None and cap_emp_prev is not None) else cap_emp
    ebit = (lt["pbt"] + (lt["interest"] or 0.0)) if lt["pbt"] is not None else None
    roce = round((ebit / ce_avg) * 100.0, 1) if (ebit is not None and ce_avg and ce_avg > 0 and not is_lender) else None

    # Shares (crore) — prefer exchange issued size; else owners' PAT / EPS (both attributable to owners)
    shares_cr = (mcap / price) if (mcap and price and price > 0) else None
    if shares_cr is None and pat_own and lt.get("eps") and lt["eps"] > 0 and pat_own > 0:
        shares_cr = round(pat_own / lt["eps"], 4)
    elif shares_cr is None and lt.get("eq_cap") and face_val and face_val > 0:
        shares_cr = round(lt["eq_cap"] / face_val, 4)
    if mcap is None and price and shares_cr and shares_cr > 0:
        mcap = round(price * shares_cr, 0)

    book_val = round(nw / shares_cr, 2) if (nw and shares_cr and shares_cr > 0) else None

    # TTM EPS = sum of the last 4 consecutive quarters; otherwise fall back to the last full-year EPS
    ttm_eps, pe_basis = None, None
    q_eps = [(q.get("end_date"), q.get("eps")) for q in parsed_quarters if q.get("eps") is not None]
    if len(q_eps) >= 4:
        last4 = q_eps[-4:]
        try:
            span = (dt.date.fromisoformat(last4[-1][0]) - dt.date.fromisoformat(last4[0][0])).days
        except Exception:
            span = 0
        if 250 <= span <= 300:
            ttm_eps = round(sum(e for _d, e in last4), 2)
    if pe is not None:
        pe_basis = "NSE quote (trailing EPS)"
    elif price and ttm_eps and ttm_eps > 0:
        pe = round(price / ttm_eps, 1)
        pe_basis = "Price ÷ TTM EPS (sum of last 4 quarters)"
    elif price and lt.get("eps") and lt["eps"] > 0:
        pe = round(price / lt["eps"], 1)
        pe_basis = f"Price ÷ FY EPS ({lt['label']}) — not TTM, may be stale"

    def _cagr_between(y_old, y_new, key):
        if not y_old or not y_new:
            return None
        try:
            yrs = (dt.date.fromisoformat(y_new["end_date"]) - dt.date.fromisoformat(y_old["end_date"])).days / 365.25
        except Exception:
            return None
        yrs = round(yrs)
        return _cagr_pct(y_old.get(key), y_new.get(key), yrs) if yrs >= 1 else None

    # 3-year CAGR between fiscal years that are actually 3 years apart (gaps no longer distort it)
    def _find_years_back(n):
        try:
            target = dt.date.fromisoformat(lt["end_date"]).year - n
        except Exception:
            return None
        for y in parsed_years:
            try:
                if dt.date.fromisoformat(y["end_date"]).year == target:
                    return y
            except Exception:
                continue
        return None

    base_3y = _find_years_back(3) or (parsed_years[0] if len(parsed_years) >= 2 else None)
    sales_3y = _cagr_between(base_3y, lt, "sales")
    pat_3y = _cagr_between(base_3y, lt, "pat")
    base_5y = _find_years_back(5) or _find_years_back(4)
    sales_5y = _cagr_between(base_5y, lt, "sales") if base_5y else None
    pat_5y = _cagr_between(base_5y, lt, "pat") if base_5y else None

    # Trailing dividend yield from dividends actually paid in the last FY
    div_yield = None
    if lt.get("div_paid") is not None and mcap and mcap > 0:
        div_yield = round(lt["div_paid"] / mcap * 100.0, 2)

    if scr_backfill_data:
        sr = scr_backfill_data.get("ratios") or {}
        if price is None:
            price = sr.get("Current Price")
        if high52 is None:
            high52 = sr.get("52W High")
        if low52 is None:
            low52 = sr.get("52W Low")
        if mcap is None:
            mcap = sr.get("Market Cap")
        if pe is None and sr.get("Stock P/E") is not None:
            pe = sr.get("Stock P/E")
            pe_basis = "Screener.in (TTM)"
        if face_val is None:
            face_val = sr.get("Face Value")
        if sr.get("Dividend Yield") is not None:
            div_yield = sr.get("Dividend Yield")
        if sector == "N/A" and scr_backfill_data.get("sector") not in (None, "", "N/A"):
            sector = scr_backfill_data.get("sector")
        if not q_tbl.get("rows") and (scr_backfill_data.get("tables") or {}).get("quarters", {}).get("rows"):
            q_tbl = scr_backfill_data["tables"]["quarters"]
            quarterly_source_summary = "8Q Screener.in"
        if not shareholding_tbl.get("rows") and (scr_backfill_data.get("tables") or {}).get("shareholding", {}).get("rows"):
            shareholding_tbl = scr_backfill_data["tables"]["shareholding"]

    ratios = {
        "Market Cap": mcap,
        "Current Price": price,
        "52W High": high52,
        "52W Low": low52,
        "Stock P/E": pe,
        "Book Value": book_val,
        "Dividend Yield": div_yield,
        "ROCE": roce,
        "ROE": roe,
        "Face Value": face_val,
    }
    cagr = {
        "Compounded Sales Growth": {"3 Years": sales_3y, "5 Years": sales_5y},
        "Compounded Profit Growth": {"3 Years": pat_3y, "5 Years": pat_5y},
    }
    tables = {
        "quarters": q_tbl,
        "profit_loss": {"headers": hdrs, "rows": pl_rows},
        "balance_sheet": {"headers": hdrs, "rows": bs_rows},
        "cash_flow": {"headers": hdrs, "rows": cf_rows},
        "ratios_table": ratios_tbl,
        "shareholding": shareholding_tbl,
    }

    announcements, ann_source_lbl = fetch_corporate_announcements_waterfall(
        cli, sym, isin=isin, limit=15, annual_sales=lt.get("sales")
    )

    about = (
        f"Hybrid 5-Year Financial Data: latest {nse_yr_cnt} audited fiscal year(s) from Official NSE XBRL + "
        f"{bf_yr_cnt} earlier year(s) backfilled from Screener.in. Note: the two sources define some lines differently "
        f"(e.g. Screener's ROCE/ROE, 'Other Assets'), so growth rates that span both sources mix methods."
        if bf_yr_cnt > 0 else
        f"Official NSE India audited XBRL financial data ({len(parsed_years)} annual fiscal years, "
        f"{len(parsed_quarters)} quarters, and official shareholding pattern)."
    )
    payload = {
        "symbol": sym,
        "name": name,
        "sector": sector,
        "about": about,
        "source_mode": source_mode,
        "quarterly_source": quarterly_source_summary,
        "announcements": announcements,
        "announcements_source": ann_source_lbl,
        "source_url": latest_xbrl_url,
        "annual_reports": annual_reports,
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "ratios": ratios,
        "pe_basis": pe_basis,
        "is_lender": is_lender,
        "pledge": pledge_info,
        "cagr": cagr,
        "tables": tables,
    }
    payload["analysis"] = analyze_company(payload)
    return payload


# ==================== crosscheck ====================
def crosscheck_nse_vs_screener(symbol):
    """
    Live audit comparing Official NSE XBRL vs Screener.in across key financial metrics,
    strictly aligned to the same Fiscal Year (and quarter for shareholding) so period
    offsets never cause false mismatches.
    """
    sym = re.sub(r"[^A-Z0-9&_-]", "", str(symbol or "").strip().upper())
    nse_d = fetch_nse_xbrl_fundamentals(sym)
    scr_d = fetch_screener_fundamentals(sym)

    def _period_map(d, tbl_key, kws):
        tbl = d.get("tables", {}).get(tbl_key, {})
        hdrs = tbl.get("headers") or []
        row = _find_row(tbl, kws)
        out = {}
        if not row or len(hdrs) < 2:
            return out
        for i in range(1, min(len(hdrs), len(row))):
            h_clean = str(hdrs[i]).strip()
            if not h_clean or "ttm" in h_clean.lower():
                continue
            v = _to_float(row[i])
            if v is not None:
                out[h_clean.lower()] = (h_clean, v)
        return out

    def _aligned_pair(tbl_key, kws):
        nm = _period_map(nse_d, tbl_key, kws)
        sm = _period_map(scr_d, tbl_key, kws)
        common = [k for k in nm.keys() if k in sm]
        if common:
            # Pick the most recent common period
            best_k = sorted(common, key=lambda x: _label_to_end_date(x) or x)[-1]
            return nm[best_k][1], sm[best_k][1], nm[best_k][0]
        n_last = list(nm.values())[-1] if nm else (None, None)
        s_last = list(sm.values())[-1] if sm else (None, None)
        lbl = f"{n_last[0] or 'N/A'} vs {s_last[0] or 'N/A'}"
        return n_last[1], s_last[1], lbl

    n_sales, s_sales, fy_sales = _aligned_pair("profit_loss", ["sales", "revenue"])
    n_op, s_op, fy_op = _aligned_pair("profit_loss", ["operating profit", "financing profit"])
    n_pat, s_pat, fy_pat = _aligned_pair("profit_loss", ["net profit"])
    n_borr, s_borr, fy_borr = _aligned_pair("balance_sheet", ["borrowings"])
    n_cfo, s_cfo, fy_cfo = _aligned_pair("cash_flow", ["cash from operating activity"])
    n_prom, s_prom, sh_qtr = _aligned_pair("shareholding", ["promoters"])

    # Compute common 3-Year Avg CFO across overlapping fiscal years
    n_cfo_map = _period_map(nse_d, "cash_flow", ["cash from operating activity"])
    s_cfo_map = _period_map(scr_d, "cash_flow", ["cash from operating activity"])
    common_cfo_keys = sorted([k for k in n_cfo_map if k in s_cfo_map], key=lambda x: _label_to_end_date(x) or x)[-3:]
    if common_cfo_keys:
        n_avg3 = round(sum(n_cfo_map[k][1] for k in common_cfo_keys) / len(common_cfo_keys), 2)
        s_avg3 = round(sum(s_cfo_map[k][1] for k in common_cfo_keys) / len(common_cfo_keys), 2)
        cfo3_lbl = f"3Y Avg CFO ({', '.join(n_cfo_map[k][0] for k in common_cfo_keys)})"
    else:
        n_avg3 = nse_d["analysis"]["valuation_defaults"].get("avg_3y_cfo")
        s_avg3 = scr_d["analysis"]["valuation_defaults"].get("avg_3y_cfo")
        cfo3_lbl = "3-Year Avg CFO for DCF (₹ Cr)"

    metrics = [
        ("Current Price (₹)", nse_d["ratios"].get("Current Price"), scr_d["ratios"].get("Current Price"), "₹", "Live quote vs Screener cached quote"),
        ("Market Cap (₹ Cr)", nse_d["ratios"].get("Market Cap"), scr_d["ratios"].get("Market Cap"), "₹ Cr", "Price × Total Issued Shares"),
        ("Stock P/E (x)", nse_d["ratios"].get("Stock P/E"), scr_d["ratios"].get("Stock P/E"), "x", "NSE uses trailing 4Q EPS; Screener uses TTM Owners' PAT"),
        ("ROCE (%)", nse_d["ratios"].get("ROCE"), scr_d["ratios"].get("ROCE"), "%", "Both on average capital employed (EBIT incl. other income)"),
        ("ROE (%)", nse_d["ratios"].get("ROE"), scr_d["ratios"].get("ROE"), "%", "Owners' PAT ÷ average owners' equity"),
        (f"Annual Sales ({fy_sales})", n_sales, s_sales, "₹ Cr", "Same Fiscal Year Revenue"),
        (f"Operating Profit ({fy_op})", n_op, s_op, "₹ Cr", "Same Fiscal Year EBITDA; NSE figure excludes exceptional items"),
        (f"Net Profit / PAT ({fy_pat})", n_pat, s_pat, "₹ Cr", "Total PAT (incl. minority share) on both sides"),
        (f"Total Borrowings ({fy_borr})", n_borr, s_borr, "₹ Cr", "Both include lease liabilities (NSE: where filed in XBRL)"),
        (f"Operating Cash Flow ({fy_cfo})", n_cfo, s_cfo, "₹ Cr", "Same Fiscal Year CFO"),
        (cfo3_lbl, n_avg3, s_avg3, "₹ Cr", "Aligned 3-Year CFO Average"),
        (f"Promoter Holding ({sh_qtr})", n_prom, s_prom, "%", "Aligned Quarter Shareholding"),
    ]

    rows = []
    matches = 0
    compared = 0
    for label, nv, sv, unit, note in metrics:
        var_pct = None
        status = "N/A"
        sev = "a"
        if nv is not None and sv is not None:
            compared += 1
            denom = abs(sv) if abs(sv) > 1e-6 else (abs(nv) if abs(nv) > 1e-6 else 1.0)
            var_pct = round(((nv - sv) / denom) * 100.0, 2)
            av = abs(var_pct)
            if av <= 2.5 or abs(nv - sv) <= 1.0:
                status, sev = "MATCH", "g"
                matches += 1
            elif av <= 12.0:
                status, sev = "METHODOLOGY DIFF", "a"
            else:
                status, sev = "CHECK", "r"
        rows.append({
            "metric": label,
            "unit": unit,
            "nse": nv,
            "screener": sv,
            "var_pct": var_pct,
            "status": status,
            "sev": sev,
            "note": note,
        })

    return {
        "symbol": sym,
        "nse_mode": nse_d.get("source_mode"),
        "screener_mode": scr_d.get("source_mode"),
        "nse_url": nse_d.get("source_url"),
        "screener_url": scr_d.get("source_url"),
        "nse_fy": fy_sales,
        "screener_fy": fy_sales,
        "period_note": "Each row is compared on the most recent period both sources report; the period is shown in the metric name.",
        "matches": matches,
        "compared": compared,
        "rows": rows,
    }


# ==================== server ====================
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
_EMBEDDED = {"index.html": _STATIC_INDEX_HTML, "app.css": _STATIC_APP_CSS, "app.js": _STATIC_APP_JS}


def allowed_hosts():
    return {f"{settings.host}:{settings.port}", f"localhost:{settings.port}"}


def allowed_origins():
    return {f"http://{h}" for h in allowed_hosts()}


def analyze_symbol(sym, force=False, source="nse", fallback="nse"):
    """
    Cached-or-fresh company data.
      source: "nse" | "screener" -> fetch from that source unless already cached from it
              "auto"             -> use the cached copy whatever its source; refresh keeps its source,
                                    nothing cached -> fetch from `fallback`
    """
    cached = load_company_db(sym)
    is_nse_cached = bool(cached) and "nse xbrl" in str(cached.get("source_mode", "")).lower()
    if cached and not force:
        if source == "auto" or (source == "nse" and is_nse_cached) or (source == "screener" and not is_nse_cached):
            return cached
    if source == "auto":
        source = ("nse" if is_nse_cached else "screener") if cached else fallback
    if source == "nse":
        fresh = fetch_nse_xbrl_fundamentals(sym)
    else:
        fresh = fetch_screener_fundamentals(sym)
        fresh["pledge"] = fetch_nse_pledge(fresh.get("symbol") or sym)
        fresh["analysis"] = analyze_company(fresh)
    save_company_db(fresh.get("symbol") or sym, fresh)
    return fresh


class FinHandler(BaseHTTPRequestHandler):
    server_version = "FinTerminal"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def _request_allowed(self):
        """
        Block other websites open in your browser from using this local server:
          - Host must be this app (stops DNS-rebinding pages from reading your data)
          - Origin, when the browser sends one, must be this app (stops cross-site writes)
        """
        host = str(self.headers.get("Host", "")).strip().lower()
        if host not in allowed_hosts():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in allowed_origins():
            return False
        return True

    def _symbol_param(self, qs):
        return _clean_symbol((qs.get("symbol") or [""])[0])

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in STATIC_FILES:
            fname, ctype = STATIC_FILES[u.path]
            self._send(200, _EMBEDDED[fname], ctype)
            return
        if not u.path.startswith("/api/"):
            self._json(404, {"error": "Not found"})
            return
        if not self._request_allowed():
            self._json(403, {"error": "Forbidden"})
            return
        qs = parse_qs(u.query)
        if u.path == "/api/watchlist":
            self._json(200, list_companies_db())
        elif u.path == "/api/thesis":
            self._json(200, load_thesis_state())
        elif u.path == "/api/import_scan007":
            self._json(200, {"symbols": find_scan007_symbols(), "status": scan007_status()})
        elif u.path == "/api/scan007_status":
            self._json(200, scan007_status())
        elif u.path == "/api/crosscheck":
            sym = self._symbol_param(qs)
            if not sym:
                self._json(400, {"error": "Symbol is required."})
                return
            try:
                self._json(200, crosscheck_nse_vs_screener(sym))
            except Exception as exc:
                self._json(400, {"error": str(exc)})
        elif u.path == "/api/analyze":
            sym = self._symbol_param(qs)
            if not sym:
                self._json(400, {"error": "Symbol is required."})
                return
            force = (qs.get("force") or ["0"])[0] == "1"
            source = (qs.get("source") or ["nse"])[0].strip().lower()
            if source not in ("nse", "screener", "auto"):
                source = "nse"
            fallback = (qs.get("fallback") or ["nse"])[0].strip().lower()
            if fallback not in ("nse", "screener"):
                fallback = "nse"
            try:
                self._json(200, analyze_symbol(sym, force=force, source=source, fallback=fallback))
            except Exception as exc:
                self._json(400, {"error": str(exc)})
        else:
            self._json(404, {"error": "Not found"})

    def _read_json_body(self):
        ctype = str(self.headers.get("Content-Type", "")).lower()
        if "application/json" not in ctype:
            return None, (415, "Content-Type must be application/json")
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_POST_BYTES:
            return None, (413, "Request too large")
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            return json.loads(raw.decode("utf-8")), None
        except Exception as exc:
            return None, (400, f"Invalid JSON: {exc}")

    def do_POST(self):
        if not self._request_allowed():
            self._json(403, {"ok": False, "error": "Forbidden"})
            return
        if self.path != "/api/thesis":
            self._json(404, {"error": "Not found"})
            return
        parsed, err = self._read_json_body()
        if err:
            self._json(err[0], {"ok": False, "error": err[1]})
            return
        try:
            if not isinstance(parsed, dict) or not isinstance(parsed.get("notes", {}), dict):
                raise ValueError("Expected a JSON object with a 'notes' object")
            parsed.setdefault("notes", {})
            save_thesis_state(parsed)
            self._json(200, {"ok": True})
        except Exception as exc:
            self._json(400, {"ok": False, "error": str(exc)})

    def do_DELETE(self):
        if not self._request_allowed():
            self._json(403, {"ok": False, "error": "Forbidden"})
            return
        u = urlparse(self.path)
        if u.path != "/api/company":
            self._json(404, {"error": "Not found"})
            return
        sym = self._symbol_param(parse_qs(u.query))
        if not sym:
            self._json(400, {"ok": False, "error": "Symbol is required."})
            return
        delete_company_db(sym)
        self._json(200, {"ok": True, "symbol": sym})


def make_server():
    """Bind the server (raises OSError if the port is taken)."""
    return ThreadingHTTPServer((settings.host, settings.port), FinHandler)


# ==================== launcher ====================
def _write_text(path, text, executable=False):
    try:
        path.write_text(text, encoding="utf-8", newline="")
        if executable:
            path.chmod(0o755)
    except Exception:
        pass


def ensure_launchers(base_dir=PROJECT_ROOT):
    """
    Write double-click launchers for this computer's OS into the project folder.
    They run this script with the same interpreter that is running now.
    """
    py_exe = Path(sys.executable).resolve()
    if os.name == "nt":
        pyw_exe = py_exe.with_name("pythonw.exe")
        runner = pyw_exe if pyw_exe.exists() else py_exe
        _write_text(base_dir / "Fin_Terminal_App.vbs", (
            'Set sh = CreateObject("WScript.Shell")\r\n'
            f'sh.CurrentDirectory = "{base_dir}"\r\n'
            f'sh.Run """{runner}"" ""{Path(__file__).resolve()}"" --app", 0, False\r\n'
        ))
        _write_text(base_dir / "Fin_Terminal_App.bat", (
            "@echo off\r\n"
            'cd /d "%~dp0"\r\n'
            f'start "" "{runner}" "%~dp0{Path(__file__).name}" --app\r\n'
        ))
    else:
        script = (
            "#!/bin/sh\n"
            f'cd "{base_dir}" || exit 1\n'
            f'exec "{py_exe}" "{Path(__file__).resolve()}" --app "$@"\n'
        )
        name = "Fin_Terminal_App.command" if sys.platform == "darwin" else "fin_terminal_app.sh"
        _write_text(base_dir / name, script, executable=True)


def _app_browser_candidates():
    """Chromium-family browsers that support --app=URL (a window without tabs or address bar)."""
    if os.name == "nt":
        return [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
    if sys.platform == "darwin":
        apps = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"]
        out = []
        for app in apps:
            for root in ("/Applications", os.path.expanduser("~/Applications")):
                out.append(f"{root}/{app}.app/Contents/MacOS/{app}")
        return out
    names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"]
    return [p for p in (shutil.which(n) for n in names) if p]


def open_app_window(url):
    for exe in _app_browser_candidates():
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", "--start-maximized"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="fin_terminal.py", description="Fin Terminal - local fundamental analysis terminal for NSE stocks.")
    p.add_argument("--port", type=int, help="Port to serve on (default 8708)")
    p.add_argument("--data-dir", help="Folder for the cache DB, notes and backups (default: the project folder)")
    p.add_argument("--scan007-dir", help="Folder of the Scan 007 scanner (signal_history.csv, nse_history.db, ind_nifty500list.csv)")
    p.add_argument("--no-browser", action="store_true", help="Start the server without opening a window")
    p.add_argument("--no-launchers", action="store_true", help="Do not write the double-click launcher files")
    p.add_argument("--app", action="store_true", help=argparse.SUPPRESS)  # used by the generated launchers
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    configure(port=args.port, data_dir=args.data_dir, scan007_dir=args.scan007_dir)
    if not args.no_launchers:
        ensure_launchers()
    _open_db().close()
    url = f"http://{settings.host}:{settings.port}/"
    try:
        server = make_server()
    except OSError:
        # Already running (or the port is taken): just open a window to the running instance
        print(f"Fin Terminal already running at {url} - opening it.", flush=True)
        if not args.no_browser:
            open_app_window(url)
        return 0
    if not args.no_browser:
        threading.Timer(0.25, lambda: open_app_window(url)).start()
    print(f"Fin Terminal {__version__} running at {url}  (data: {settings.data_dir})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
