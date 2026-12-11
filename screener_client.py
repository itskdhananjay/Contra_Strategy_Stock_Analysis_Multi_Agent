"""Screener.in Basic (free tier) authenticated client and fundamental parser."""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.screener.in"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass
class CompanyRecord:
    """Normalized fundamental & valuation record parsed from Screener.in Basic."""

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
    roce_pct: float | None = None
    roe_pct: float | None = None

    # Audited annual & TTM figures (in Rs. Cr unless noted)
    annual_years_count: int = 0
    ttm_sales: float | None = None
    ttm_operating_profit: float | None = None
    ttm_opm_pct: float | None = None
    ttm_interest: float | None = None
    ttm_depreciation: float | None = None
    ttm_pbt: float | None = None
    ttm_net_profit: float | None = None
    ttm_eps: float | None = None
    latest_fy_eps: float | None = None
    prev_fy_eps: float | None = None
    fy_3y_ago_eps: float | None = None
    latest_dividend_payout_pct: float | None = None

    # 3-year quality & cash flow series (most recent 3 full annual periods)
    opm_3y_series: list[float] = field(default_factory=list)
    roe_3y_series: list[float] = field(default_factory=list)
    cfo_3y_series: list[float] = field(default_factory=list)
    fcf_3y_series: list[float] = field(default_factory=list)
    pat_3y_series: list[float] = field(default_factory=list)
    latest_cfo: float | None = None

    # Quarterly EPS / Net Profit YoY trajectory (most recent quarters)
    qtr_eps_series: list[float] = field(default_factory=list)
    qtr_pat_series: list[float] = field(default_factory=list)
    qtr_labels: list[str] = field(default_factory=list)

    # Balance sheet (latest reported period)
    equity_capital: float | None = None
    reserves: float | None = None
    borrowings: float | None = None
    short_term_borrowings: float | None = None
    other_liabilities: float | None = None
    non_controlling_interest: float | None = None
    other_assets: float | None = None
    total_assets: float | None = None
    current_assets_est: float | None = None
    current_liabilities_est: float | None = None


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file into os.environ if unset."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def parse_number(text: str | None) -> float | None:
    """Parse Indian-formatted numeric strings (commas, %, Rs., Cr.) into float."""
    if not text:
        return None
    cleaned = text.replace(",", "").replace("₹", "").replace("Rs.", "").replace("Cr.", "")
    cleaned = cleaned.replace("%", "").strip()
    if not cleaned or cleaned in {"-", "--", "N/A", "NA"}:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _parse_table(table_el: Any) -> tuple[list[str], dict[str, dict[str, float | None]]]:
    """Parse a Screener.in financial table into (column_headers, {row_label: {col: val}})."""
    if table_el is None:
        return [], {}
    headers = [th.get_text(" ", strip=True) for th in table_el.select("thead th")]
    # First column header is blank/metric label
    col_names = headers[1:] if len(headers) > 1 else []
    rows: dict[str, dict[str, float | None]] = {}
    for tr in table_el.select("tbody tr"):
        cells = tr.find_all("td")
        if len(cells) < 2:
            continue
        raw_label = cells[0].get_text(" ", strip=True).rstrip("+").strip()
        row_dict: dict[str, float | None] = {}
        for idx, col in enumerate(col_names):
            if idx + 1 < len(cells):
                row_dict[col] = parse_number(cells[idx + 1].get_text(" ", strip=True))
        rows[raw_label] = row_dict
    return col_names, rows


def _find_row(rows: dict[str, dict[str, float | None]], prefixes: tuple[str, ...]) -> dict[str, float | None]:
    """Find the first row whose label starts with any of the given prefixes."""
    for label, values in rows.items():
        low = label.lower()
        for prefix in prefixes:
            if low.startswith(prefix.lower()):
                return values
    return {}


def _trailing_values(row: dict[str, float | None], cols: list[str], count: int, exclude_ttm: bool = True) -> list[float]:
    """Extract up to `count` non-None numeric values from the end of `cols`."""
    selected_cols = [c for c in cols if not (exclude_ttm and c.upper() == "TTM")]
    vals = [row[c] for c in selected_cols if row.get(c) is not None]
    return vals[-count:] if count > 0 else vals


class ScreenerBasicClient:
    """Client for Screener.in free/basic tier with polite rate limiting and local cache."""

    def __init__(
        self,
        email: str,
        password: str,
        cache_dir: Path,
        delay_sec: float = 0.25,
        cache_ttl_hours: float = 24.0,
    ) -> None:
        if not email or not password:
            raise ValueError("Screener.in credentials (SCREENER_EMAIL, SCREENER_PASSWORD) are required.")
        self.email = email
        self.password = password
        self.cache_dir = cache_dir
        self.delay_sec = delay_sec
        self.cache_ttl_sec = cache_ttl_hours * 3600.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._logged_in = False
        (self.cache_dir / "companies").mkdir(parents=True, exist_ok=True)

    def login(self) -> None:
        """Authenticate with Screener.in via CSRF form login."""
        if self._logged_in:
            return
        resp = self.session.get(f"{BASE_URL}/login/", timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        csrf_el = soup.find("input", {"name": "csrfmiddlewaretoken"})
        if not csrf_el or not csrf_el.get("value"):
            raise RuntimeError("Could not locate CSRF token on Screener.in login page.")

        payload = {
            "csrfmiddlewaretoken": csrf_el["value"],
            "username": self.email,
            "password": self.password,
            "next": "/",
        }
        post_resp = self.session.post(
            f"{BASE_URL}/login/",
            data=payload,
            headers={"Referer": f"{BASE_URL}/login/"},
            timeout=20,
        )
        post_resp.raise_for_status()
        if "logout" not in post_resp.text.lower():
            raise RuntimeError("Screener.in authentication failed. Please verify credentials.")
        self._logged_in = True

    def _get_with_retry(self, url: str, params: dict[str, Any] | None = None, max_retries: int = 4) -> requests.Response:
        """Perform GET with polite delay and exponential backoff on rate limits."""
        self.login()
        for attempt in range(max_retries):
            if self.delay_sec > 0:
                time.sleep(self.delay_sec)
            resp = self.session.get(url, params=params, timeout=25)
            if resp.status_code in {429, 502, 503, 504}:
                wait = min(15.0, (2 ** attempt) * 1.5)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp
        raise RuntimeError(f"Exceeded max retries fetching {url}")

    def fetch_universe_candidates(
        self,
        min_market_cap_cr: float = 5000.0,
        universe_limit: int = 500,
        use_cache: bool = True,
    ) -> tuple[int, list[dict[str, str]]]:
        """Fetch top Indian equities above `min_market_cap_cr` sorted by Market Cap desc.

        Returns:
            (total_screener_matches, list of {"company_id", "ticker", "name", "href"})
        """
        cache_file = self.cache_dir / f"universe_mc{int(min_market_cap_cr)}_lim{universe_limit}.json"
        if use_cache and cache_file.exists():
            age = time.time() - cache_file.stat().st_mtime
            if age <= self.cache_ttl_sec:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                return cached["total_matches"], cached["items"]

        query = f"Market Capitalization > {min_market_cap_cr}"
        items: list[dict[str, str]] = []
        total_matches = 0
        page = 1
        max_pages = max(1, (universe_limit + 49) // 50)

        while page <= max_pages and len(items) < universe_limit:
            resp = self._get_with_retry(
                f"{BASE_URL}/screen/raw/",
                params={
                    "query": query,
                    "sort": "Market Capitalization",
                    "order": "desc",
                    "limit": 50,
                    "page": page,
                },
            )
            soup = BeautifulSoup(resp.text, "html.parser")
            if page == 1:
                for el in soup.select("p, div.sub"):
                    txt = el.get_text(" ", strip=True)
                    m = re.search(r"(\d[\d,]*)\s+results?\s+found", txt, re.IGNORECASE)
                    if m:
                        total_matches = int(m.group(1).replace(",", ""))
                        break

            rows = soup.select("table.data-table tr[data-row-company-id]")
            if not rows:
                break

            for tr in rows:
                cid = tr.get("data-row-company-id", "").strip()
                link = tr.find("a")
                if not link or not link.get("href"):
                    continue
                href = link["href"].strip()
                # /company/RELIANCE/consolidated/ or /company/500325/
                parts = [p for p in href.split("/") if p]
                ticker = parts[1] if len(parts) >= 2 else href
                name = link.get_text(" ", strip=True)
                items.append(
                    {
                        "company_id": cid,
                        "ticker": ticker,
                        "name": name,
                        "href": href,
                    }
                )
                if len(items) >= universe_limit:
                    break

            next_link = soup.select_one(".pagination a:-soup-contains('Next')")
            if not next_link:
                break
            page += 1

        if total_matches == 0:
            total_matches = len(items)

        cache_file.write_text(
            json.dumps({"total_matches": total_matches, "items": items}, indent=2),
            encoding="utf-8",
        )
        return total_matches, items

    def _fetch_schedule(self, company_id: str, parent: str, consolidated: bool) -> dict[str, dict[str, float | None]]:
        """Fetch expandable schedule JSON for a Balance Sheet line item."""
        if not company_id:
            return {}
        params = {
            "parent": parent,
            "section": "balance-sheet",
            "consolidated": "true" if consolidated else "",
        }
        try:
            resp = self._get_with_retry(f"{BASE_URL}/api/company/{company_id}/schedules/", params=params)
            raw_json = resp.json()
        except Exception:
            return {}
        parsed: dict[str, dict[str, float | None]] = {}
        if isinstance(raw_json, dict):
            for label, series in raw_json.items():
                if isinstance(series, dict):
                    parsed[label] = {k: parse_number(str(v)) for k, v in series.items()}
        return parsed

    def fetch_company_record(
        self,
        ticker: str,
        href: str | None = None,
        use_cache: bool = True,
        fetch_schedules: bool = True,
    ) -> CompanyRecord | None:
        """Fetch and parse a single company's Screener.in Basic profile & financial statements."""
        safe_ticker = re.sub(r"[^A-Za-z0-9._-]", "_", ticker)
        cache_file = self.cache_dir / "companies" / f"{safe_ticker}.json"
        if use_cache and cache_file.exists():
            age = time.time() - cache_file.stat().st_mtime
            if age <= self.cache_ttl_sec:
                return CompanyRecord(**json.loads(cache_file.read_text(encoding="utf-8")))

        target_path = href or f"/company/{ticker}/consolidated/"
        resp = self._get_with_retry(f"{BASE_URL}{target_path}")
        soup = BeautifulSoup(resp.text, "html.parser")
        is_consolidated = "/consolidated/" in resp.url

        # Fallback to standalone if consolidated P&L table is empty
        pl_cols, pl_rows = _parse_table(soup.select_one("#profit-loss table.data-table"))
        if not pl_cols and is_consolidated:
            resp = self._get_with_retry(f"{BASE_URL}/company/{ticker}/")
            soup = BeautifulSoup(resp.text, "html.parser")
            is_consolidated = False
            pl_cols, pl_rows = _parse_table(soup.select_one("#profit-loss table.data-table"))

        info_el = soup.select_one("#company-info")
        company_id = info_el.get("data-company-id", "").strip() if info_el else ""
        h1 = soup.select_one("h1")
        company_name = h1.get_text(" ", strip=True) if h1 else ticker

        # Sector & industry breadcrumbs under #peers
        peer_links = [a.get_text(" ", strip=True) for a in soup.select("#peers p.sub a")]
        sector = peer_links[0] if len(peer_links) >= 1 else "Unknown"
        industry = peer_links[-1] if len(peer_links) >= 1 else "Unknown"

        # Top Ratios
        top_ratios: dict[str, float | None] = {}
        for li in soup.select("#top-ratios li"):
            name_el = li.select_one(".name")
            val_el = li.select_one(".value")
            if name_el and val_el:
                top_ratios[name_el.get_text(" ", strip=True)] = parse_number(val_el.get_text(" ", strip=True))

        # Quarterly, Balance Sheet, Cash Flow, Ratios tables
        q_cols, q_rows = _parse_table(soup.select_one("#quarters table.data-table"))
        bs_cols, bs_rows = _parse_table(soup.select_one("#balance-sheet table.data-table"))
        cf_cols, cf_rows = _parse_table(soup.select_one("#cash-flow table.data-table"))
        rat_cols, rat_rows = _parse_table(soup.select_one("#ratios table.data-table"))

        # P&L metrics
        annual_cols = [c for c in pl_cols if c.upper() != "TTM"]
        ttm_col = "TTM" if "TTM" in pl_cols else (annual_cols[-1] if annual_cols else None)

        sales_row = _find_row(pl_rows, ("Sales", "Revenue", "Financing Profit"))
        op_profit_row = _find_row(pl_rows, ("Operating Profit", "Financing Profit"))
        opm_row = _find_row(pl_rows, ("OPM %", "Financing Margin %"))
        interest_row = _find_row(pl_rows, ("Interest",))
        dep_row = _find_row(pl_rows, ("Depreciation",))
        pbt_row = _find_row(pl_rows, ("Profit before tax",))
        pat_row = _find_row(pl_rows, ("Net Profit",))
        eps_row = _find_row(pl_rows, ("EPS in Rs",))
        payout_row = _find_row(pl_rows, ("Dividend Payout %",))

        def _val(row: dict[str, float | None], col: str | None) -> float | None:
            return row.get(col) if col else None

        eps_annual = _trailing_values(eps_row, pl_cols, 4, exclude_ttm=True)
        latest_fy_eps = eps_annual[-1] if len(eps_annual) >= 1 else None
        prev_fy_eps = eps_annual[-2] if len(eps_annual) >= 2 else None
        fy_3y_ago_eps = eps_annual[-4] if len(eps_annual) >= 4 else (eps_annual[0] if len(eps_annual) >= 3 else None)

        # 3-year quality series (last 3 full annual periods)
        opm_3y = _trailing_values(opm_row, pl_cols, 3, exclude_ttm=True)
        pat_3y = _trailing_values(pat_row, pl_cols, 3, exclude_ttm=True)
        cfo_row = _find_row(cf_rows, ("Cash from Operating Activity",))
        fcf_row = _find_row(cf_rows, ("Free Cash Flow",))
        cfo_3y = _trailing_values(cfo_row, cf_cols, 3, exclude_ttm=True)
        fcf_3y = _trailing_values(fcf_row, cf_cols, 3, exclude_ttm=True)

        # ROE series: Screener #ratios has ROCE %, while ROE can be derived cleanly per year from PAT / (Equity + Reserves)
        eq_row = _find_row(bs_rows, ("Equity Capital",))
        res_row = _find_row(bs_rows, ("Reserves",))
        bor_row = _find_row(bs_rows, ("Borrowings",))
        oliab_row = _find_row(bs_rows, ("Other Liabilities",))
        tliab_row = _find_row(bs_rows, ("Total Liabilities",))
        oasset_row = _find_row(bs_rows, ("Other Assets",))
        tasset_row = _find_row(bs_rows, ("Total Assets",))

        roe_3y: list[float] = []
        for col in annual_cols[-3:]:
            pat_v = pat_row.get(col)
            eq_v = eq_row.get(col)
            res_v = res_row.get(col)
            if pat_v is not None and eq_v is not None and res_v is not None and (eq_v + res_v) > 0:
                roe_3y.append(round((pat_v / (eq_v + res_v)) * 100.0, 2))
        if not roe_3y and top_ratios.get("ROE") is not None:
            roe_3y = [top_ratios["ROE"]]

        # Latest balance sheet period
        latest_bs_col = bs_cols[-1] if bs_cols else None
        equity_cap = _val(eq_row, latest_bs_col)
        reserves = _val(res_row, latest_bs_col)
        borrowings = _val(bor_row, latest_bs_col)
        other_liabilities = _val(oliab_row, latest_bs_col)
        other_assets = _val(oasset_row, latest_bs_col)
        total_assets = _val(tasset_row, latest_bs_col) or _val(tliab_row, latest_bs_col)

        # Expand schedules when available for exact Current Ratio & Short-term Borrowings
        short_term_debt: float | None = None
        nci: float | None = None
        curr_assets_est = other_assets
        curr_liab_est = other_liabilities
        if fetch_schedules and company_id and latest_bs_col:
            oa_sched = self._fetch_schedule(company_id, "Other Assets", is_consolidated)
            ol_sched = self._fetch_schedule(company_id, "Other Liabilities", is_consolidated)
            bor_sched = self._fetch_schedule(company_id, "Borrowings", is_consolidated)

            if oa_sched:
                ca_parts = [
                    oa_sched.get(k, {}).get(latest_bs_col)
                    for k in ("Inventories", "Trade receivables", "Cash Equivalents", "Loans n Advances", "Other asset items")
                ]
                valid_ca = [v for v in ca_parts if v is not None]
                if valid_ca:
                    curr_assets_est = sum(valid_ca)

            if bor_sched:
                short_term_debt = bor_sched.get("Short term Borrowings", {}).get(latest_bs_col)

            if ol_sched:
                nci = ol_sched.get("Non controlling int", {}).get(latest_bs_col) or 0.0
                tp = ol_sched.get("Trade Payables", {}).get(latest_bs_col)
                oli = ol_sched.get("Other liability items", {}).get(latest_bs_col)
                if tp is not None or oli is not None:
                    curr_liab_est = (tp or 0.0) + (oli or 0.0) + (short_term_debt or 0.0)
                elif other_liabilities is not None:
                    curr_liab_est = max(0.0, other_liabilities - nci) + (short_term_debt or 0.0)

        # Quarterly EPS & Net Profit trajectory
        q_eps_row = _find_row(q_rows, ("EPS in Rs",))
        q_pat_row = _find_row(q_rows, ("Net Profit",))
        q_eps_vals = [q_eps_row.get(c) for c in q_cols]
        q_pat_vals = [q_pat_row.get(c) for c in q_cols]

        payout_vals = _trailing_values(payout_row, pl_cols, 1, exclude_ttm=True)
        cfo_vals = _trailing_values(cfo_row, cf_cols, 1, exclude_ttm=True)

        record = CompanyRecord(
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
            roce_pct=top_ratios.get("ROCE"),
            roe_pct=top_ratios.get("ROE"),
            annual_years_count=len(annual_cols),
            ttm_sales=_val(sales_row, ttm_col),
            ttm_operating_profit=_val(op_profit_row, ttm_col),
            ttm_opm_pct=_val(opm_row, ttm_col),
            ttm_interest=_val(interest_row, ttm_col),
            ttm_depreciation=_val(dep_row, ttm_col),
            ttm_pbt=_val(pbt_row, ttm_col),
            ttm_net_profit=_val(pat_row, ttm_col),
            ttm_eps=_val(eps_row, ttm_col),
            latest_fy_eps=latest_fy_eps,
            prev_fy_eps=prev_fy_eps,
            fy_3y_ago_eps=fy_3y_ago_eps,
            latest_dividend_payout_pct=payout_vals[-1] if payout_vals else None,
            opm_3y_series=opm_3y,
            roe_3y_series=roe_3y,
            cfo_3y_series=cfo_3y,
            fcf_3y_series=fcf_3y,
            pat_3y_series=pat_3y,
            latest_cfo=cfo_vals[-1] if cfo_vals else None,
            qtr_eps_series=[v if v is not None else float("nan") for v in q_eps_vals],
            qtr_pat_series=[v if v is not None else float("nan") for v in q_pat_vals],
            qtr_labels=q_cols,
            equity_capital=equity_cap,
            reserves=reserves,
            borrowings=borrowings,
            short_term_borrowings=short_term_debt,
            other_liabilities=other_liabilities,
            non_controlling_interest=nci,
            other_assets=other_assets,
            total_assets=total_assets,
            current_assets_est=curr_assets_est,
            current_liabilities_est=curr_liab_est,
        )
        # Replace NaN in lists with None for strict JSON compliance
        record.qtr_eps_series = [None if (v != v) else v for v in record.qtr_eps_series]  # type: ignore[misc]
        record.qtr_pat_series = [None if (v != v) else v for v in record.qtr_pat_series]  # type: ignore[misc]

        cache_file.write_text(json.dumps(asdict(record), indent=2), encoding="utf-8")
        return record

    def enrich_balance_sheet_schedules(
        self,
        records: list[CompanyRecord],
        max_workers: int = 3,
    ) -> list[CompanyRecord]:
        """Populate exact Current Assets/Liabilities schedules for shortlisted companies."""
        self.login()

        def _enrich_one(rec: CompanyRecord) -> CompanyRecord:
            if rec.short_term_borrowings is not None and rec.non_controlling_interest is not None:
                return rec
            if not rec.company_id:
                return rec

            # Inspect latest BS column by fetching only if schedules weren't cached
            safe_ticker = re.sub(r"[^A-Za-z0-9._-]", "_", rec.ticker)
            cache_file = self.cache_dir / "companies" / f"{safe_ticker}.json"
            oa_sched = self._fetch_schedule(rec.company_id, "Other Assets", rec.is_consolidated)
            ol_sched = self._fetch_schedule(rec.company_id, "Other Liabilities", rec.is_consolidated)
            bor_sched = self._fetch_schedule(rec.company_id, "Borrowings", rec.is_consolidated)

            def _latest_col(sched: dict[str, dict[str, float | None]]) -> str | None:
                for series in sched.values():
                    if series:
                        return list(series.keys())[-1]
                return None

            latest_col = _latest_col(oa_sched) or _latest_col(ol_sched) or _latest_col(bor_sched)
            if latest_col:
                if oa_sched:
                    ca_parts = [
                        oa_sched.get(k, {}).get(latest_col)
                        for k in ("Inventories", "Trade receivables", "Cash Equivalents", "Loans n Advances", "Other asset items")
                    ]
                    valid_ca = [v for v in ca_parts if v is not None]
                    if valid_ca:
                        rec.current_assets_est = sum(valid_ca)
                if bor_sched:
                    rec.short_term_borrowings = bor_sched.get("Short term Borrowings", {}).get(latest_col)
                if ol_sched:
                    nci = ol_sched.get("Non controlling int", {}).get(latest_col) or 0.0
                    rec.non_controlling_interest = nci
                    tp = ol_sched.get("Trade Payables", {}).get(latest_col)
                    oli = ol_sched.get("Other liability items", {}).get(latest_col)
                    if tp is not None or oli is not None:
                        rec.current_liabilities_est = (tp or 0.0) + (oli or 0.0) + (rec.short_term_borrowings or 0.0)
                    elif rec.other_liabilities is not None:
                        rec.current_liabilities_est = max(0.0, rec.other_liabilities - nci) + (
                            rec.short_term_borrowings or 0.0
                        )
                cache_file.write_text(json.dumps(asdict(rec), indent=2), encoding="utf-8")
            return rec

        enriched: list[CompanyRecord] = []
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_enrich_one, r) for r in records]
            total = len(futs)
            done = 0
            for fut in as_completed(futs):
                done += 1
                try:
                    enriched.append(fut.result())
                except Exception as exc:
                    print(f"[warn] Schedule enrichment error: {exc}")
                if done % 25 == 0 or done == total:
                    print(f"      ...enriched schedules {done}/{total}")
        return enriched

    def fetch_many_companies(
        self,
        universe_items: list[dict[str, str]],
        max_workers: int = 3,
        use_cache: bool = True,
        fetch_schedules: bool = True,
    ) -> list[CompanyRecord]:
        """Fetch company records concurrently while respecting rate limits."""
        # Authenticate once before spawning threads
        self.login()
        records: list[CompanyRecord] = []
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {
                pool.submit(
                    self.fetch_company_record,
                    item["ticker"],
                    item.get("href"),
                    use_cache,
                    fetch_schedules,
                ): item["ticker"]
                for item in universe_items
            }
            total = len(future_map)
            done = 0
            for fut in as_completed(future_map):
                done += 1
                try:
                    rec = fut.result()
                    if rec is not None:
                        records.append(rec)
                except Exception as exc:
                    ticker = future_map[fut]
                    print(f"[warn] Skipping {ticker}: {exc}")
                if done % 50 == 0 or done == total:
                    print(f"      ...fetched {done}/{total} companies")
        return records
