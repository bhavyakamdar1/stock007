"""Parser for official Ind-AS XBRL filings (NSE and BSE use the same taxonomy)."""
import datetime as dt
import xml.etree.ElementTree as ET

from ..utils import _to_float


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
