"""Shared fixtures: offline Screener.in pages, XBRL filings and an isolated data folder."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fin_terminal import config  # noqa: E402

YEARS = ["Mar 2019", "Mar 2020", "Mar 2021", "Mar 2022", "Mar 2023", "Mar 2024"]


def _table_html(headers, rows):
    th = "".join(f"<th>{h}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table class='data-table'><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"


def _section(sec_id, headers, rows):
    return f'<section id="{sec_id}" class="card">{_table_html(headers, rows)}</section>'


def healthy_company_tables():
    """A steadily growing, cash-generative, low-debt manufacturer (values in Rs Cr)."""
    hdr = [""] + YEARS + ["TTM"]
    pl = [
        ["Sales +", "1,000", "1,100", "1,250", "1,450", "1,700", "2,000", "2,100"],
        ["Expenses +", "800", "870", "980", "1,130", "1,320", "1,540", "1,610"],
        ["Operating Profit", "200", "230", "270", "320", "380", "460", "490"],
        ["OPM %", "20%", "21%", "22%", "22%", "22%", "23%", "23%"],
        ["Other Income +", "10", "12", "14", "15", "16", "20", "21"],
        ["Interest", "10", "10", "9", "8", "8", "7", "7"],
        ["Depreciation", "30", "32", "35", "38", "42", "48", "50"],
        ["Profit before tax", "170", "200", "240", "289", "346", "425", "454"],
        ["Tax %", "25%", "25%", "25%", "25%", "25%", "25%", "25%"],
        ["Net Profit +", "128", "150", "180", "217", "260", "319", "340"],
        ["EPS in Rs", "12.80", "15.00", "18.00", "21.70", "26.00", "31.90", "34.00"],
    ]
    bs_hdr = [""] + YEARS
    bs = [
        ["Equity Capital", "100", "100", "100", "100", "100", "100"],
        ["Reserves", "600", "700", "820", "960", "1,130", "1,340"],
        ["Borrowings +", "120", "110", "100", "90", "80", "70"],
        ["Other Liabilities +", "180", "200", "230", "260", "300", "350"],
        ["Total Liabilities", "1,000", "1,110", "1,250", "1,410", "1,610", "1,860"],
        ["Fixed Assets +", "400", "420", "450", "490", "540", "600"],
        ["CWIP", "20", "20", "25", "30", "30", "40"],
        ["Investments", "80", "100", "120", "140", "170", "200"],
        ["Other Assets +", "500", "570", "655", "750", "870", "1,020"],
        ["Total Assets", "1,000", "1,110", "1,250", "1,410", "1,610", "1,860"],
    ]
    cf = [
        ["Cash from Operating Activity +", "140", "165", "200", "235", "285", "350"],
        ["Cash from Investing Activity +", "-60", "-70", "-80", "-90", "-110", "-130"],
        ["Cash from Financing Activity +", "-50", "-60", "-70", "-80", "-90", "-110"],
        ["Net Cash Flow", "30", "35", "50", "65", "85", "110"],
    ]
    rt = [
        ["Debtor Days", "45", "44", "46", "45", "44", "45"],
        ["Inventory Days", "60", "58", "57", "59", "58", "57"],
        ["ROCE %", "22%", "23%", "24%", "26%", "27%", "29%"],
    ]
    q_hdr = ["", "Mar 2023", "Jun 2023", "Sep 2023", "Dec 2023", "Mar 2024"]
    q = [
        ["Sales +", "450", "480", "490", "510", "520"],
        ["Operating Profit", "100", "110", "112", "118", "120"],
        ["OPM %", "22%", "23%", "23%", "23%", "23%"],
        ["Net Profit +", "70", "75", "78", "82", "84"],
        ["EPS in Rs", "7.0", "7.5", "7.8", "8.2", "8.4"],
    ]
    sh_hdr = ["", "Mar 2023", "Jun 2023", "Sep 2023", "Dec 2023", "Mar 2024"]
    sh = [
        ["Promoters +", "60.10%", "60.10%", "60.05%", "60.00%", "60.00%"],
        ["FIIs +", "15.00%", "15.20%", "15.40%", "15.60%", "15.80%"],
        ["Public +", "24.90%", "24.70%", "24.55%", "24.40%", "24.20%"],
    ]
    return {
        "quarters": (q_hdr, q), "profit-loss": (hdr, pl), "balance-sheet": (bs_hdr, bs),
        "cash-flow": (bs_hdr, cf), "ratios": (bs_hdr, rt), "shareholding": (sh_hdr, sh),
    }


def screener_page(name="Acme Industries Ltd", sector="Industrial Machinery", tables=None, ratios=None):
    tables = tables or healthy_company_tables()
    ratios = ratios or {
        "Market Cap": "6,400", "Current Price": "640", "Stock P/E": "20.1",
        "Book Value": "144", "Dividend Yield": "1.2", "ROCE": "29.0", "ROE": "24.5", "Face Value": "10",
    }
    lis = "".join(
        f'<li class="flex"><span class="name">{k}</span><span class="value">₹ <span class="number">{v}</span></span></li>'
        for k, v in ratios.items()
    )
    lis += '<li><span class="name">High / Low</span><span class="value">₹ <span class="number">700</span> / <span class="number">480</span></span></li>'
    ranges = (
        '<table class="ranges-table"><tr><th colspan="2">Compounded Sales Growth</th></tr>'
        '<tr><td>10 Years:</td><td>14%</td></tr><tr><td>5 Years:</td><td>15%</td></tr>'
        '<tr><td>3 Years:</td><td>17%</td></tr><tr><td>TTM:</td><td>12%</td></tr></table>'
        '<table class="ranges-table"><tr><th colspan="2">Compounded Profit Growth</th></tr>'
        '<tr><td>5 Years:</td><td>20%</td></tr><tr><td>3 Years:</td><td>21%</td></tr></table>'
    )
    secs = "".join(_section(k, h, r) for k, (h, r) in tables.items())
    peers = f'<section id="peers"><a href="/market/IN01/">Industrials</a> <a href="/market/IN01/IN0101/">{sector}</a></section>'
    return (
        f"<html><body><h1 class='margin-0'>{name}</h1>"
        '<div class="company-profile"><div class="sub show-more-box about"><p>Makes machines.</p></div></div>'
        f'<ul id="top-ratios">{lis}</ul>{ranges}{peers}{secs}</body></html>'
    )


def xbrl_filing(ctxs, facts, company="ACME INDUSTRIES LIMITED"):
    """
    ctxs: {id: ("duration", start, end) | ("instant", date) | (..., "dim")}
    facts: [(tag, ctx_id, value_in_rupees)]
    """
    parts = []
    for cid, spec in ctxs.items():
        dim = '<xbrli:segment><xbrldi:explicitMember dimension="x">y</xbrldi:explicitMember></xbrli:segment>' if spec[-1] == "dim" else ""
        if spec[0] == "instant":
            period = f"<xbrli:instant>{spec[1]}</xbrli:instant>"
        else:
            period = f"<xbrli:startDate>{spec[1]}</xbrli:startDate><xbrli:endDate>{spec[2]}</xbrli:endDate>"
        parts.append(
            f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>{dim}'
            f"</xbrli:entity><xbrli:period>{period}</xbrli:period></xbrli:context>"
        )
    fx = "".join(f'<in-capmkt:{t} contextRef="{c}" unitRef="INR" decimals="-5">{v}</in-capmkt:{t}>' for t, c, v in facts)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:in-capmkt="http://www.sebi.gov.in/xbrl/2023">'
        + "".join(parts)
        + f'<in-capmkt:NameOfTheCompany contextRef="FY24">{company}</in-capmkt:NameOfTheCompany>'
        + fx + "</xbrli:xbrl>"
    )


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Point every module at an empty temporary data folder (and no Scan 007 folder)."""
    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    monkeypatch.setattr(config.settings, "scan007_dir", tmp_path / "scan007")
    (tmp_path / "scan007").mkdir()
    return tmp_path
