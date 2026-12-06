"""Health score, red flags, Piotroski, DuPont, ratio library, DCF inputs and announcement classification."""
import copy

import pytest

from fin_terminal.analysis import _growth_sub_score, _share_count_change, analyze_company
from fin_terminal.sources.announcements import _classify_and_summarize_announcement, _extract_amount_cr
from fin_terminal.sources.screener import parse_screener_html

from conftest import screener_page


@pytest.fixture
def healthy():
    return parse_screener_html("ACME", screener_page())


def _set_row(data, table, label, values):
    """Overwrite the year columns (after the label) of the row whose label starts with `label`."""
    for row in data["tables"][table]["rows"]:
        if row[0].lower().startswith(label.lower()):
            row[1:1 + len(values)] = [str(v) for v in values]
            return
    raise KeyError(label)


def _titles(an):
    return [f["title"] for f in an["red_flags"]]


def test_healthy_company_scores_well(healthy):
    an = healthy["analysis"]
    assert an["grade"] in ("Strong", "Solid") and an["score"] >= 60
    assert an["pillars_with_data"] == 5
    assert an["sector_profile"] == "default"
    # Promoter pledge is unknown for this fixture: reported as a data note, not a flag
    assert any("pledge" in n.lower() for n in an["data_notes"])
    assert _titles(an) == ["No Major Quantitative Red Flags Detected"]
    assert an["piotroski"]["applicable"] and an["piotroski"]["tested"] >= 6
    assert an["dupont"]["history"] and an["dupont"]["latest"]["year"] == "Mar 2024"


def test_charts_skip_ttm_and_stay_year_aligned(healthy):
    ch = healthy["analysis"]["charts"]
    assert ch["labels"][-1] == "Mar 2024" and "TTM" not in ch["labels"]
    assert ch["sales"][-1] == 2000 and ch["pat"][-1] == 319


def test_blank_cell_does_not_shift_years(healthy):
    d = copy.deepcopy(healthy)
    _set_row(d, "cash_flow", "Cash from Operating", ["140", "165", "200", "235", "285", ""])
    an = analyze_company(d)
    cfo = dict(zip(an["charts"]["labels"], an["charts"]["cfo"]))
    assert cfo["Mar 2024"] is None and cfo["Mar 2023"] == 285


def test_distressed_company_red_flags(healthy):
    d = copy.deepcopy(healthy)
    _set_row(d, "profit_loss", "Net Profit", [-50, -80, -120, -150, -200, -260, -270])
    _set_row(d, "profit_loss", "Profit before tax", [-50, -80, -120, -150, -200, -260, -270])
    _set_row(d, "cash_flow", "Cash from Operating", [-10, -20, -40, -60, -80, -100])
    _set_row(d, "balance_sheet", "Reserves", [100, 0, -100, -200, -300, -500])
    d["ratios"].update({"Stock P/E": None, "ROE": -40.0, "ROCE": -10.0})
    an = analyze_company(d)
    t = _titles(an)
    assert "Negative Net Worth" in t and "Loss-Making" in t
    assert "Losses with Negative Operating Cash Flow" in t
    assert an["grade"] == "Weak"
    bal = next(p for p in an["pillars"] if p["name"] == "Balance Sheet")
    assert bal["score"] == 0 and "NEGATIVE" in bal["headline"]


def test_leverage_and_interest_cover_flags(healthy):
    d = copy.deepcopy(healthy)
    _set_row(d, "balance_sheet", "Borrowings", [1500, 1700, 1900, 2100, 2300, 2500])
    _set_row(d, "profit_loss", "Interest", [200, 210, 230, 260, 300, 340, 350])
    _set_row(d, "profit_loss", "Profit before tax", [100, 110, 120, 130, 140, 150, 160])  # (150+340-20)/340 = 1.4x
    an = analyze_company(d)
    lev = next(f for f in an["red_flags"] if f["title"] == "Elevated Leverage")
    assert lev["sev"] == "r"  # D/E 1.74x > 1.5
    assert "Weak Interest Coverage" in _titles(an)


def test_pledge_and_auditor_resignation_flags(healthy):
    d = copy.deepcopy(healthy)
    d["pledge"] = {"pct": 25.0, "as_of": "31-Mar-2024"}
    d["announcements"] = [{
        "category": "Governance / Leadership", "sev": "r", "date": "01-Apr-2024",
        "subject": "Resignation of Statutory Auditor",
    }]
    an = analyze_company(d)
    pledge = next(f for f in an["red_flags"] if f["title"] == "Promoter Shares Pledged")
    assert pledge["sev"] == "r" and "31-Mar-2024" in pledge["detail"]
    assert "Auditor / CFO Resignation Filed" in _titles(an)
    assert not any("pledge" in n.lower() for n in an["data_notes"])


def test_lender_switches_off_cash_and_piotroski(healthy):
    d = copy.deepcopy(healthy)
    d["sector"] = "Private Sector Bank"
    an = analyze_company(d)
    assert an["is_financial"] and an["sector_profile"] == "financial"
    assert an["piotroski"]["applicable"] is False
    cash = next(p for p in an["pillars"] if p["name"] == "Cash Quality")
    assert cash["has_data"] is False
    assert not any(r["cat"] == "Solvency" for r in an["detailed_ratios"])


def test_bonus_issue_is_not_dilution(healthy):
    d = copy.deepcopy(healthy)
    # 1:1 bonus in FY24: EPS halves while profit keeps growing -> share count doubles
    _set_row(d, "profit_loss", "EPS in Rs", ["12.80", "15.00", "18.00", "21.70", "26.00", "15.95", "17.00"])
    an = analyze_company(d)
    chk = next(c for c in an["piotroski"]["checks"] if c["name"].startswith("7."))
    assert chk["pass"] is True and "bonus" in chk["calc"].lower()


def test_dcf_defaults(healthy):
    vd = healthy["analysis"]["valuation_defaults"]
    assert vd["shares_cr"] == pytest.approx(10.0)
    assert vd["borrowings"] == 70
    assert vd["avg_3y_cfo"] == pytest.approx((235 + 285 + 350) / 3, abs=0.01)
    # Screener summary data has no capex line: capex is estimated from the fixed-asset change
    assert "estimated" in vd["fcf_method"].lower()
    assert 3.0 <= vd["growth"] <= 20.0
    assert vd["cash_known"] is False


def test_missing_tables_do_not_crash():
    an = analyze_company({"symbol": "X", "ratios": {}, "tables": {}})
    assert an["grade"] == "Insufficient Data" and an["pillars_with_data"] < 3


@pytest.mark.parametrize("new,old,expected", [
    (2.0, 1.0, "bonus_split"), (1.10, 1.0, "dilution"), (0.95, 1.0, "reduction"), (1.0, 1.0, "flat"), (None, 1.0, None),
])
def test_share_count_change(new, old, expected):
    assert _share_count_change(new, old)[0] == expected


def test_growth_sub_score():
    assert _growth_sub_score(20, 100, 170, 15, 8) == (10, "")
    assert _growth_sub_score(None, 100, -5, 15, 8) == (0, "declined into losses")
    assert _growth_sub_score(None, -5, 10, 15, 8) == (6, "turnaround from loss")
    assert _growth_sub_score(None, None, None, 15, 8) == (None, "")


# ---------- announcements ----------
@pytest.mark.parametrize("txt,expected", [
    ("Order worth Rs 500 crore", 500.0), ("Rs. 250 lakhs", 2.5), ("INR 1,200 Cr.", 1200.0),
    ("USD 10 million contract", 85.0), ("Rs 2 billion", 200.0), ("no amount here", None),
])
def test_extract_amount_cr(txt, expected):
    assert _extract_amount_cr(txt) == expected


def test_classify_order_size_against_revenue():
    c = _classify_and_summarize_announcement("Bagged order worth Rs 300 crore from NHAI", "", annual_sales=2000)
    assert c["category"] == "Order / Capex / Operations" and c["sev"] == "g"
    assert "MATERIAL" in c["fy_impact"]
    small = _classify_and_summarize_announcement("Received order of Rs 20 crore", "", annual_sales=2000)
    assert small["sev"] == "a" and "Small" in small["fy_impact"]


def test_classify_legal_order_and_governance():
    legal = _classify_and_summarize_announcement("Order passed by NCLT in the matter of", "")
    assert legal["category"] == "Legal / Regulatory Order"
    aud = _classify_and_summarize_announcement("Resignation of Statutory Auditors", "")
    assert aud["category"] == "Governance / Leadership" and aud["sev"] == "r"
    bb = _classify_and_summarize_announcement("Board approves Buyback of equity shares", "")
    assert bb["category"] == "Capital & Equity Action" and "buyback" in bb["summary"].lower()
    rating = _classify_and_summarize_announcement("CRISIL downgrades credit rating", "")
    assert rating["category"] == "Credit Rating" and rating["sev"] == "r"
