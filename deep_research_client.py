"""Deep Screener.in Basic extractor for 5-year financials, shareholding, and announcements."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from screener_client import BASE_URL, ScreenerBasicClient, _find_row, _parse_table, parse_number


@dataclass
class DeepCompanyData:
    """5-year consolidated financials, schedules, shareholding, and documents from Screener.in Basic."""

    ticker: str
    company_id: str
    company_name: str
    sector: str
    industry: str
    is_consolidated: bool
    market_cap_cr: float | None = None
    current_price: float | None = None
    stock_pe: float | None = None
    book_value_per_share: float | None = None
    dividend_yield_pct: float | None = None
    face_value: float | None = None
    roce_pct: float | None = None
    roe_pct: float | None = None

    # 5-year aligned annual columns (oldest -> newest, excluding TTM)
    annual_years: list[str] = field(default_factory=list)
    sales_5y: list[float] = field(default_factory=list)
    op_profit_5y: list[float] = field(default_factory=list)
    opm_5y: list[float] = field(default_factory=list)
    other_income_5y: list[float] = field(default_factory=list)
    interest_5y: list[float] = field(default_factory=list)
    depreciation_5y: list[float] = field(default_factory=list)
    pbt_5y: list[float] = field(default_factory=list)
    tax_pct_5y: list[float] = field(default_factory=list)
    pat_5y: list[float] = field(default_factory=list)
    eps_5y: list[float] = field(default_factory=list)
    material_cost_pct_5y: list[float] = field(default_factory=list)

    # TTM snapshot
    ttm_sales: float | None = None
    ttm_op_profit: float | None = None
    ttm_interest: float | None = None
    ttm_depreciation: float | None = None
    ttm_pbt: float | None = None
    ttm_pat: float | None = None
    ttm_eps: float | None = None

    # 5-year Balance Sheet (aligned to annual_years or latest available BS cols)
    bs_years: list[str] = field(default_factory=list)
    equity_capital_5y: list[float] = field(default_factory=list)
    reserves_5y: list[float] = field(default_factory=list)
    borrowings_5y: list[float] = field(default_factory=list)
    other_liabilities_5y: list[float] = field(default_factory=list)
    fixed_assets_5y: list[float] = field(default_factory=list)
    cwip_5y: list[float] = field(default_factory=list)
    investments_5y: list[float] = field(default_factory=list)
    other_assets_5y: list[float] = field(default_factory=list)
    total_assets_5y: list[float] = field(default_factory=list)

    # Latest schedule breakdowns
    latest_cash_equivalents: float | None = None
    latest_inventories: float | None = None
    latest_trade_receivables: float | None = None
    latest_current_assets: float | None = None
    latest_current_liabilities: float | None = None

    # 5-year Cash Flow & CapEx
    cf_years: list[str] = field(default_factory=list)
    cfo_5y: list[float] = field(default_factory=list)
    capex_5y: list[float] = field(default_factory=list)
    fcf_5y: list[float] = field(default_factory=list)

    # 5-year Working Capital & Efficiency Ratios
    ratio_years: list[str] = field(default_factory=list)
    debtor_days_5y: list[float] = field(default_factory=list)
    inventory_days_5y: list[float] = field(default_factory=list)
    working_capital_days_5y: list[float] = field(default_factory=list)
    roce_5y: list[float] = field(default_factory=list)

    # Shareholding pattern (recent quarters)
    shareholding_quarters: list[str] = field(default_factory=list)
    promoter_pct_q: list[float] = field(default_factory=list)
    fii_pct_q: list[float] = field(default_factory=list)
    dii_pct_q: list[float] = field(default_factory=list)
    public_pct_q: list[float] = field(default_factory=list)

    # Qualitative Screener Pros/Cons & Documents/Announcements
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    annual_report_links: list[dict[str, str]] = field(default_factory=list)
    recent_announcements: list[str] = field(default_factory=list)


def _series_for_cols(row: dict[str, float | None], cols: list[str], default: float = 0.0) -> list[float]:
    return [float(row[c]) if row.get(c) is not None else default for c in cols]


def fetch_deep_company_data(
    client: ScreenerBasicClient,
    ticker: str,
    use_cache: bool = True,
) -> DeepCompanyData:
    """Fetch and cache full 5-year Screener.in Basic dataset for a shortlisted ticker."""
    deep_dir = client.cache_dir / "deep"
    deep_dir.mkdir(parents=True, exist_ok=True)
    safe_tk = re.sub(r"[^A-Za-z0-9._-]", "_", ticker)
    cache_file = deep_dir / f"{safe_tk}.json"
    if use_cache and cache_file.exists():
        if (time.time() - cache_file.stat().st_mtime) <= client.cache_ttl_sec:
            return DeepCompanyData(**json.loads(cache_file.read_text(encoding="utf-8")))

    resp = client._get_with_retry(f"{BASE_URL}/company/{ticker}/consolidated/")
    soup = BeautifulSoup(resp.text, "html.parser")
    is_consolidated = "/consolidated/" in resp.url

    pl_cols, pl_rows = _parse_table(soup.select_one("#profit-loss table.data-table"))
    if not pl_cols and is_consolidated:
        resp = client._get_with_retry(f"{BASE_URL}/company/{ticker}/")
        soup = BeautifulSoup(resp.text, "html.parser")
        is_consolidated = False
        pl_cols, pl_rows = _parse_table(soup.select_one("#profit-loss table.data-table"))

    info_el = soup.select_one("#company-info")
    company_id = info_el.get("data-company-id", "").strip() if info_el else ""
    h1 = soup.select_one("h1")
    company_name = h1.get_text(" ", strip=True) if h1 else ticker
    peer_links = [a.get_text(" ", strip=True) for a in soup.select("#peers p.sub a")]
    sector = peer_links[0] if len(peer_links) >= 1 else "Unknown"
    industry = peer_links[-1] if len(peer_links) >= 1 else "Unknown"

    top_ratios: dict[str, float | None] = {}
    for li in soup.select("#top-ratios li"):
        name_el = li.select_one(".name")
        val_el = li.select_one(".value")
        if name_el and val_el:
            top_ratios[name_el.get_text(" ", strip=True)] = parse_number(val_el.get_text(" ", strip=True))

    bs_cols, bs_rows = _parse_table(soup.select_one("#balance-sheet table.data-table"))
    cf_cols, cf_rows = _parse_table(soup.select_one("#cash-flow table.data-table"))
    rat_cols, rat_rows = _parse_table(soup.select_one("#ratios table.data-table"))
    sh_cols, sh_rows = _parse_table(soup.select_one("#shareholding table.data-table"))

    annual_cols = [c for c in pl_cols if c.upper() != "TTM"][-5:]
    ttm_col = "TTM" if "TTM" in pl_cols else (annual_cols[-1] if annual_cols else None)

    sales_r = _find_row(pl_rows, ("Sales", "Revenue", "Financing Profit"))
    op_r = _find_row(pl_rows, ("Operating Profit", "Financing Profit"))
    opm_r = _find_row(pl_rows, ("OPM %", "Financing Margin %"))
    oi_r = _find_row(pl_rows, ("Other Income",))
    int_r = _find_row(pl_rows, ("Interest",))
    dep_r = _find_row(pl_rows, ("Depreciation",))
    pbt_r = _find_row(pl_rows, ("Profit before tax",))
    tax_r = _find_row(pl_rows, ("Tax %",))
    pat_r = _find_row(pl_rows, ("Net Profit",))
    eps_r = _find_row(pl_rows, ("EPS in Rs",))

    # Fetch P&L Expenses schedule for Material Cost % (to compute exact GPM %)
    mat_cost_5y: list[float] = []
    if company_id:
        try:
            exp_resp = client._get_with_retry(
                f"{BASE_URL}/api/company/{company_id}/schedules/",
                params={"parent": "Expenses", "section": "profit-loss", "consolidated": "true" if is_consolidated else ""},
            )
            exp_json = exp_resp.json()
            mat_dict = exp_json.get("Material Cost %") or {}
            if isinstance(mat_dict, dict) and mat_dict:
                mat_cost_5y = [parse_number(str(mat_dict.get(c))) or 0.0 for c in annual_cols]
        except Exception:
            mat_cost_5y = []

    bs_5y_cols = bs_cols[-5:]
    eq_r = _find_row(bs_rows, ("Equity Capital",))
    res_r = _find_row(bs_rows, ("Reserves",))
    bor_r = _find_row(bs_rows, ("Borrowings",))
    ol_r = _find_row(bs_rows, ("Other Liabilities",))
    fa_r = _find_row(bs_rows, ("Fixed Assets",))
    cwip_r = _find_row(bs_rows, ("CWIP",))
    inv_r = _find_row(bs_rows, ("Investments",))
    oa_r = _find_row(bs_rows, ("Other Assets",))
    ta_r = _find_row(bs_rows, ("Total Assets",))

    # Schedules for latest Cash Equivalents, Inventories, Trade Receivables, Current Assets/Liab
    oa_sched = client._fetch_schedule(company_id, "Other Assets", is_consolidated) if company_id else {}
    ol_sched = client._fetch_schedule(company_id, "Other Liabilities", is_consolidated) if company_id else {}
    bor_sched = client._fetch_schedule(company_id, "Borrowings", is_consolidated) if company_id else {}
    latest_bs_col = bs_5y_cols[-1] if bs_5y_cols else None

    cash_eq = oa_sched.get("Cash Equivalents", {}).get(latest_bs_col) if (oa_sched and latest_bs_col) else None
    invs = oa_sched.get("Inventories", {}).get(latest_bs_col) if (oa_sched and latest_bs_col) else None
    recs = oa_sched.get("Trade receivables", {}).get(latest_bs_col) if (oa_sched and latest_bs_col) else None
    curr_assets = None
    if oa_sched and latest_bs_col:
        parts = [oa_sched.get(k, {}).get(latest_bs_col) for k in ("Inventories", "Trade receivables", "Cash Equivalents", "Loans n Advances", "Other asset items")]
        valid = [p for p in parts if p is not None]
        if valid:
            curr_assets = sum(valid)
    elif latest_bs_col:
        curr_assets = oa_r.get(latest_bs_col)

    curr_liab = None
    if ol_sched and latest_bs_col:
        tp = ol_sched.get("Trade Payables", {}).get(latest_bs_col)
        oli = ol_sched.get("Other liability items", {}).get(latest_bs_col)
        st_debt = bor_sched.get("Short term Borrowings", {}).get(latest_bs_col) if bor_sched else None
        if tp is not None or oli is not None:
            curr_liab = (tp or 0.0) + (oli or 0.0) + (st_debt or 0.0)
    elif latest_bs_col:
        curr_liab = ol_r.get(latest_bs_col)

    # Cash Flow & CapEx schedule
    cf_5y_cols = cf_cols[-5:]
    cfo_r = _find_row(cf_rows, ("Cash from Operating Activity",))
    fcf_r = _find_row(cf_rows, ("Free Cash Flow",))
    capex_5y: list[float] = []
    if company_id and cf_5y_cols:
        try:
            cfi_resp = client._get_with_retry(
                f"{BASE_URL}/api/company/{company_id}/schedules/",
                params={"parent": "Cash from Investing Activity", "section": "cash-flow", "consolidated": "true" if is_consolidated else ""},
            )
            cfi_json = cfi_resp.json()
            fa_purch = cfi_json.get("Fixed assets purchased") or {}
            fa_sold = cfi_json.get("Fixed assets sold") or {}
            for c in cf_5y_cols:
                p_val = abs(parse_number(str(fa_purch.get(c))) or 0.0)
                s_val = abs(parse_number(str(fa_sold.get(c))) or 0.0)
                capex_5y.append(round(max(0.0, p_val - s_val), 2))
        except Exception:
            capex_5y = []

    cfo_5y = _series_for_cols(cfo_r, cf_5y_cols)
    fcf_5y = _series_for_cols(fcf_r, cf_5y_cols)
    if not capex_5y and cfo_5y and fcf_5y:
        capex_5y = [round(max(0.0, cfo - fcf), 2) for cfo, fcf in zip(cfo_5y, fcf_5y)]

    # Ratios
    rat_5y_cols = rat_cols[-5:]
    deb_days_r = _find_row(rat_rows, ("Debtor Days",))
    inv_days_r = _find_row(rat_rows, ("Inventory Days",))
    wc_days_r = _find_row(rat_rows, ("Working Capital Days",))
    roce_r = _find_row(rat_rows, ("ROCE %",))

    # Shareholding
    sh_q_cols = sh_cols[-6:]
    prom_r = _find_row(sh_rows, ("Promoters",))
    fii_r = _find_row(sh_rows, ("FIIs",))
    dii_r = _find_row(sh_rows, ("DIIs",))
    pub_r = _find_row(sh_rows, ("Public",))

    # Pros / Cons & Documents
    pros = [li.get_text(" ", strip=True) for li in soup.select("#analysis .pros li")]
    cons = [li.get_text(" ", strip=True) for li in soup.select("#analysis .cons li")]
    ar_links: list[dict[str, str]] = []
    announcements: list[str] = []
    for a in soup.select("#documents a"):
        txt = a.get_text(" ", strip=True)
        href = (a.get("href") or "").strip()
        if txt.lower().startswith("annual report"):
            ar_links.append({"title": txt, "url": href})
        elif txt and txt.lower() not in {"all", "show more"} and "bseindia" in href.lower():
            announcements.append(txt)

    def _ttm(row: dict[str, float | None]) -> float | None:
        return row.get(ttm_col) if ttm_col else None

    deep = DeepCompanyData(
        ticker=ticker,
        company_id=company_id,
        company_name=company_name,
        sector=sector,
        industry=industry,
        is_consolidated=is_consolidated,
        market_cap_cr=top_ratios.get("Market Cap"),
        current_price=top_ratios.get("Current Price"),
        stock_pe=top_ratios.get("Stock P/E"),
        book_value_per_share=top_ratios.get("Book Value"),
        dividend_yield_pct=top_ratios.get("Dividend Yield"),
        face_value=top_ratios.get("Face Value"),
        roce_pct=top_ratios.get("ROCE"),
        roe_pct=top_ratios.get("ROE"),
        annual_years=annual_cols,
        sales_5y=_series_for_cols(sales_r, annual_cols),
        op_profit_5y=_series_for_cols(op_r, annual_cols),
        opm_5y=_series_for_cols(opm_r, annual_cols),
        other_income_5y=_series_for_cols(oi_r, annual_cols),
        interest_5y=_series_for_cols(int_r, annual_cols),
        depreciation_5y=_series_for_cols(dep_r, annual_cols),
        pbt_5y=_series_for_cols(pbt_r, annual_cols),
        tax_pct_5y=_series_for_cols(tax_r, annual_cols),
        pat_5y=_series_for_cols(pat_r, annual_cols),
        eps_5y=_series_for_cols(eps_r, annual_cols),
        material_cost_pct_5y=mat_cost_5y,
        ttm_sales=_ttm(sales_r),
        ttm_op_profit=_ttm(op_r),
        ttm_interest=_ttm(int_r),
        ttm_depreciation=_ttm(dep_r),
        ttm_pbt=_ttm(pbt_r),
        ttm_pat=_ttm(pat_r),
        ttm_eps=_ttm(eps_r),
        bs_years=bs_5y_cols,
        equity_capital_5y=_series_for_cols(eq_r, bs_5y_cols),
        reserves_5y=_series_for_cols(res_r, bs_5y_cols),
        borrowings_5y=_series_for_cols(bor_r, bs_5y_cols),
        other_liabilities_5y=_series_for_cols(ol_r, bs_5y_cols),
        fixed_assets_5y=_series_for_cols(fa_r, bs_5y_cols),
        cwip_5y=_series_for_cols(cwip_r, bs_5y_cols),
        investments_5y=_series_for_cols(inv_r, bs_5y_cols),
        other_assets_5y=_series_for_cols(oa_r, bs_5y_cols),
        total_assets_5y=_series_for_cols(ta_r, bs_5y_cols),
        latest_cash_equivalents=cash_eq,
        latest_inventories=invs,
        latest_trade_receivables=recs,
        latest_current_assets=curr_assets,
        latest_current_liabilities=curr_liab,
        cf_years=cf_5y_cols,
        cfo_5y=cfo_5y,
        capex_5y=capex_5y,
        fcf_5y=fcf_5y,
        ratio_years=rat_5y_cols,
        debtor_days_5y=_series_for_cols(deb_days_r, rat_5y_cols),
        inventory_days_5y=_series_for_cols(inv_days_r, rat_5y_cols),
        working_capital_days_5y=_series_for_cols(wc_days_r, rat_5y_cols),
        roce_5y=_series_for_cols(roce_r, rat_5y_cols),
        shareholding_quarters=sh_q_cols,
        promoter_pct_q=_series_for_cols(prom_r, sh_q_cols),
        fii_pct_q=_series_for_cols(fii_r, sh_q_cols),
        dii_pct_q=_series_for_cols(dii_r, sh_q_cols),
        public_pct_q=_series_for_cols(pub_r, sh_q_cols),
        pros=pros,
        cons=cons,
        annual_report_links=ar_links[:5],
        recent_announcements=announcements[:12],
    )
    cache_file.write_text(json.dumps(asdict(deep), indent=2), encoding="utf-8")
    return deep


def fetch_deep_many(
    client: ScreenerBasicClient,
    tickers: list[str],
    max_workers: int = 3,
    use_cache: bool = True,
) -> dict[str, DeepCompanyData]:
    """Fetch DeepCompanyData for all shortlisted tickers concurrently."""
    client.login()
    results: dict[str, DeepCompanyData] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(fetch_deep_company_data, client, tk, use_cache): tk for tk in tickers}
        for fut in as_completed(futs):
            tk = futs[fut]
            try:
                results[tk] = fut.result()
            except Exception as exc:
                print(f"[warn] Deep fetch failed for {tk}: {exc}")
    return results
