"""Screener.in page scraper (consolidated, with standalone fallback) and period extractors."""
import datetime as dt
from html.parser import HTMLParser
import re

import requests

from ..analysis import analyze_company
from ..config import HEADERS
from ..tables import _find_row
from ..utils import _clean_text, _label_to_end_date, _to_float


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
