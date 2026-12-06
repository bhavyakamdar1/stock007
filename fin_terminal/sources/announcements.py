"""Corporate announcements (NSE first, BSE fallback) with keyword-based classification."""
import datetime as dt
import re

import requests

from ..utils import _clean_text, _to_float
from .bse import BSE_API_HEADERS, _resolve_bse_scrip_code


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
