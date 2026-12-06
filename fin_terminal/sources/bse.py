"""Official BSE XBRL quarterly results (2nd priority after NSE)."""
import datetime as dt
import re
import time

import requests

from ..config import HEADERS
from ..utils import _clean_text
from .xbrl import parse_nse_xbrl_xml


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
