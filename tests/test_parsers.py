"""Screener.in HTML parsing, XBRL parsing, NSE JSON parsers and the source-priority merges."""
import pytest

from fin_terminal.sources import screener
from fin_terminal.sources.nse import (
    _merge_nse_with_screener_5y,
    _merge_quarterly_waterfall,
    parse_nse_pledge,
    parse_nse_shareholding_master,
)
from fin_terminal.sources.xbrl import parse_nse_xbrl_xml
from fin_terminal.utils import _cagr_pct, _clean_symbol, _label_to_end_date, _parse_any_date, _to_float

from conftest import screener_page, xbrl_filing


# ---------- utils ----------
@pytest.mark.parametrize("raw,expected", [
    ("1,234.5", 1234.5), ("₹ 640", 640.0), ("23%", 23.0), ("1,200 Cr.", 1200.0), ("-45", -45.0),
    ("-", None), ("", None), (None, None), ("N/A", None), ("abc", None), ("nan", None), ("inf", None),
])
def test_to_float(raw, expected):
    assert _to_float(raw) == expected


def test_dates_and_labels():
    assert str(_parse_any_date("31-Mar-2024")) == "2024-03-31"
    assert str(_parse_any_date("2024-03-31T00:00:00")) == "2024-03-31"
    assert str(_parse_any_date("31-Mar-2024 17:30:00")) == "2024-03-31"
    assert _parse_any_date("garbage") is None
    assert _label_to_end_date("Mar 2024") == "2024-03-31"
    assert _label_to_end_date("Dec 2023") == "2023-12-31"
    assert _label_to_end_date("Feb 2024") == "2024-02-29"
    assert _label_to_end_date("TTM") is None


def test_cagr_and_symbol():
    assert _cagr_pct(100, 200, 1) == 100.0
    assert _cagr_pct(100, 133.1, 3) == 10.0
    assert _cagr_pct(-5, 10, 3) is None and _cagr_pct(100, 120, 0) is None
    assert _clean_symbol(" m&m <script> ") == "M&MSCRIPT"
    assert _clean_symbol("bajaj-auto") == "BAJAJ-AUTO"


# ---------- Screener.in ----------
def test_parse_screener_page():
    d = screener.parse_screener_html("ACME", screener_page())
    assert d["name"] == "Acme Industries Ltd"
    assert d["sector"] == "Industrial Machinery"
    assert d["about"] == "Makes machines."
    assert d["ratios"]["Current Price"] == 640.0
    assert d["ratios"]["52W High"] == 700.0 and d["ratios"]["52W Low"] == 480.0
    assert d["cagr"]["Compounded Sales Growth"]["3 Years"] == 17.0
    pl = d["tables"]["profit_loss"]
    assert pl["headers"][-1] == "TTM"
    assert pl["rows"][0][0] == "Sales"  # the "+" expander is stripped from labels
    assert d["source_url"].endswith("/company/ACME/consolidated/")
    assert d["analysis"]["grade"] in ("Strong", "Solid")


class _Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def test_fetch_screener_falls_back_to_standalone_when_consolidated_is_thin(monkeypatch):
    thin = screener_page(tables={"profit-loss": (["", "Mar 2024"], [["Sales", "10"]])})
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return _Resp(200, thin if url.endswith("/consolidated/") else screener_page())

    monkeypatch.setattr(screener.requests, "get", fake_get)
    d = screener.fetch_screener_fundamentals("acme")
    assert d["source_mode"] == "standalone"
    assert len(calls) == 2


def test_fetch_screener_reports_not_found(monkeypatch):
    monkeypatch.setattr(screener.requests, "get", lambda url, **kw: _Resp(404))
    with pytest.raises(RuntimeError, match="not found"):
        screener.fetch_screener_fundamentals("NOPE")
    with pytest.raises(ValueError):
        screener.fetch_screener_fundamentals("<>")


def test_screener_period_extractors():
    d = screener.parse_screener_html("ACME", screener_page())
    years = screener._extract_screener_annual_periods(d)
    assert [y["end_date"] for y in years][-1] == "2024-03-31"
    last = years[-1]
    assert last["sales"] == 2000 and last["pat"] == 319 and last["borrowings"] == 70
    assert last["curr_assets"] is None and last["other_assets"] == 1020  # never mixed up
    qs = screener._extract_screener_quarterly_periods(d)
    assert len(qs) == 5 and qs[-1]["_q_src"] == "Screener"


# ---------- XBRL ----------
FY_CTX = {
    "FY24": ("duration", "2023-04-01", "2024-03-31"),
    "FY23": ("duration", "2022-04-01", "2023-03-31"),
    "I24": ("instant", "2024-03-31"),
    "Q4": ("duration", "2024-01-01", "2024-03-31"),
    "SEG": ("duration", "2023-04-01", "2024-03-31", "dim"),
}
CR = 10_000_000  # 1 crore in rupees


def _facts():
    return [
        ("RevenueFromOperations", "FY24", 2000 * CR), ("RevenueFromOperations", "FY23", 1700 * CR),
        ("RevenueFromOperations", "Q4", 520 * CR),
        ("RevenueFromOperations", "SEG", 999 * CR),  # segment figure: must be ignored
        ("OtherIncome", "FY24", 20 * CR), ("FinanceCosts", "FY24", 7 * CR),
        ("DepreciationDepletionAndAmortisationExpense", "FY24", 48 * CR),
        ("ProfitBeforeTax", "FY24", 425 * CR), ("ProfitLossForPeriod", "FY24", 319 * CR),
        ("ProfitLossForPeriod", "FY23", 260 * CR), ("ProfitLossForPeriod", "Q4", 84 * CR),
        ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "FY24", "31.90"),
        ("EquityShareCapital", "I24", 100 * CR), ("OtherEquity", "I24", 1340 * CR),
        ("BorrowingsNoncurrent", "I24", 50 * CR), ("BorrowingsCurrent", "I24", 20 * CR),
        ("LeaseLiabilitiesNoncurrent", "I24", 4 * CR), ("LeaseLiabilitiesCurrent", "I24", 1 * CR),
        ("CashAndCashEquivalents", "I24", 30 * CR), ("CurrentInvestments", "I24", 70 * CR),
        ("CashFlowsFromUsedInOperatingActivities", "FY24", 350 * CR),
        ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "FY24", -110 * CR),
        ("DividendsPaidClassifiedAsFinancingActivities", "FY24", -60 * CR),
    ]


def test_parse_xbrl_annual():
    periods = parse_nse_xbrl_xml(xbrl_filing(FY_CTX, _facts()), period_type="annual")
    assert [p["end_date"] for p in periods] == ["2023-03-31", "2024-03-31"]
    fy = periods[-1]
    assert fy["company_name"] == "ACME INDUSTRIES LIMITED"
    assert fy["sales"] == 2000.0  # rupees -> crore, segment value ignored
    assert fy["op_profit"] == 425 + 7 + 48 - 20  # PBT + interest + dep - other income
    assert fy["opm"] == 23.0
    assert fy["eps"] == 31.9  # per-share values are not scaled
    assert fy["borrowings"] == 70.0 and fy["lease_liab"] == 5.0
    assert fy["cash"] == 100.0
    assert fy["capex"] == 110.0 and fy["div_paid"] == 60.0
    assert fy["is_lender"] is False


def test_parse_xbrl_quarterly_only_keeps_single_quarters():
    periods = parse_nse_xbrl_xml(xbrl_filing(FY_CTX, _facts()), period_type="quarterly")
    assert len(periods) == 1
    assert periods[0]["end_date"] == "2024-03-31" and periods[0]["sales"] == 520.0 and periods[0]["pat"] == 84.0


def test_parse_xbrl_lender_and_bad_input():
    ctx = {"FY24": ("duration", "2023-04-01", "2024-03-31")}
    facts = [("InterestEarned", "FY24", 900 * CR), ("OtherIncome", "FY24", 100 * CR),
             ("InterestExpended", "FY24", 500 * CR), ("ProfitBeforeTax", "FY24", 200 * CR),
             ("ProfitLossForPeriod", "FY24", 150 * CR)]
    fy = parse_nse_xbrl_xml(xbrl_filing(ctx, facts), period_type="annual")[0]
    assert fy["is_lender"] is True
    assert fy["op_profit"] == 200 - 100  # interest expended is NOT added back for lenders
    assert parse_nse_xbrl_xml("") == [] and parse_nse_xbrl_xml("<not xml") == []


# ---------- NSE JSON ----------
def test_shareholding_master():
    rows = [
        {"date": "31-Mar-2024", "pr_and_prgrp": "60.00", "public_val": "40.00", "employeeTrusts": "0"},
        {"date": "31-Dec-2023", "pr_and_prgrp": "61.00", "public_val": "39.00"},
        {"date": "31-Mar-2024", "pr_and_prgrp": "99"},  # duplicate date: first one wins
        {"date": "bad"},
    ]
    t = parse_nse_shareholding_master(rows)
    assert t["headers"] == ["", "Dec 2023", "Mar 2024"]
    assert t["rows"][0] == ["Promoters", "61.00%", "60.00%"]
    assert len(t["rows"]) == 2  # no employee-trust row when all zero
    assert parse_nse_shareholding_master(None) == {"headers": [], "rows": []}


def test_pledge_parser_prefers_promoter_percentage():
    js = {"data": [
        {"shp_date": "31-Dec-2023", "per_promoter_shares_pledged": "1.0"},
        {"shp_date": "31-Mar-2024", "per_total_shares_pledged": "3.0", "per_promoter_shares_pledged": "12.5"},
    ]}
    p = parse_nse_pledge(js)
    assert p["pct"] == 12.5 and p["as_of"] == "31-Mar-2024"
    assert parse_nse_pledge(None) is None and parse_nse_pledge({"data": []}) is None


# ---------- source priority ----------
def test_quarterly_waterfall_priority():
    nse = [{"end_date": "2024-03-31", "label": "Mar 2024", "sales": 1}]
    bse = {"2024-03": {"end_date": "2024-03-31", "sales": 2}, "2023-12": {"end_date": "2023-12-31", "sales": 3}}
    scr = screener.parse_screener_html("ACME", screener_page())
    final, summary = _merge_quarterly_waterfall(nse, bse, scr, max_q=8)
    by_end = {q["end_date"]: q for q in final}
    assert by_end["2024-03-31"]["_q_src"] == "NSE" and by_end["2024-03-31"]["sales"] == 1
    assert by_end["2023-12-31"]["_q_src"] == "BSE"
    assert by_end["2023-09-30"]["_q_src"] == "Screener"
    assert summary == "1Q NSE XBRL + 1Q BSE XBRL + 3Q Screener.in"


def test_five_year_backfill_keeps_nse_years():
    nse = [{"end_date": "2023-03-31", "sales": 1}, {"end_date": "2024-03-31", "sales": 2}]
    scr = screener.parse_screener_html("ACME", screener_page())
    merged, n_nse, n_bf = _merge_nse_with_screener_5y(nse, scr)
    assert (n_nse, n_bf) == (2, 3)
    assert [m["end_date"][:4] for m in merged] == ["2020", "2021", "2022", "2023", "2024"]
    assert merged[-1]["sales"] == 2 and merged[-1]["_origin"] == "nse"
    assert merged[0]["_origin"] == "screener"
