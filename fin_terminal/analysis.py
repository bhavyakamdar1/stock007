"""
Fundamental analytics: 5-pillar health score, red flags, Piotroski F-Score, DuPont,
detailed ratio library and DCF inputs. Pure functions of the stored company payload.
"""
import re

from .tables import _find_row, _hdr_labels, _series_map
from .utils import _cagr_pct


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
