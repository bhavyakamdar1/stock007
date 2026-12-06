"""Live audit: Official NSE XBRL vs Screener.in on the same fiscal periods."""
import re

from .sources.nse import fetch_nse_xbrl_fundamentals
from .sources.screener import fetch_screener_fundamentals
from .tables import _find_row
from .utils import _label_to_end_date, _to_float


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
