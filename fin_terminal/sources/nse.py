"""Official NSE engine: live quote, annual reports, XBRL financials, shareholding and pledge data."""
import datetime as dt
import re
import time

import requests

from ..analysis import analyze_company
from ..config import HEADERS
from ..scan007 import _local_price_and_sector_fallback
from ..utils import _cagr_pct, _parse_any_date, _to_float
from .announcements import fetch_corporate_announcements_waterfall
from .bse import _fetch_bse_quarterly_xbrl
from .screener import (
    _extract_screener_annual_periods,
    _extract_screener_quarterly_periods,
    fetch_screener_fundamentals,
)
from .xbrl import parse_nse_xbrl_xml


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
