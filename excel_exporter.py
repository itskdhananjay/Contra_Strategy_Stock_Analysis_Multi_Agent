"""Single-sheet Executive Excel Dashboard (.xlsx) exporter for the 4-Agent Pipeline."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

IST = timezone(timedelta(hours=5, minutes=30))

NAVY_FILL = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
KPI_BG_FILL = PatternFill(start_color="F4F7FA", end_color="F4F7FA", fill_type="solid")
KPI_HDR_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
ZEBRA_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

GROUP_FILLS = {
    "MASTER": PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid"),
    "CONTRA": PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid"),
    "TECH": PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid"),
    "FUND": PatternFill(start_color="3730A3", end_color="3730A3", fill_type="solid"),
    "RISK": PatternFill(start_color="7F1D1D", end_color="7F1D1D", fill_type="solid"),
}

DECISION_FILLS = {
    "HIGH_CONVICTION_BUY": PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid"),
    "TECHNICAL_BUY_FAIR_VALUE": PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid"),
    "BUY": PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid"),
    "APPROVE": PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid"),
    "VALUE_INTACT_WAIT_TECH_ENTRY": PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
    "HOLD": PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
    "REDUCE_SIZE": PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
    "AVOID_OVERVALUED": PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
    "SELL": PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
    "VETO_RED_FLAG": PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
    "VETO": PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
    "REJECT_RED_FLAG": PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
    "WAIT_TRIGGER": PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid"),
    "NO_TRADE": PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid"),
}

THIN_SIDE = Side(style="thin", color="CBD5E1")
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
CARD_BORDER = Border(
    left=Side(style="medium", color="94A3B8"),
    right=Side(style="medium", color="94A3B8"),
    top=Side(style="medium", color="94A3B8"),
    bottom=Side(style="medium", color="94A3B8"),
)

PRIORITY_ORDER = {
    "HIGH_CONVICTION_BUY": 0,
    "TECHNICAL_BUY_FAIR_VALUE": 1,
    "VALUE_INTACT_WAIT_TECH_ENTRY": 2,
    "WATCHLIST": 3,
    "AVOID_OVERVALUED": 4,
    "VETO_RED_FLAG": 5,
}


def _draw_kpi_card(
    ws: Any, start_col: int, end_col: int, top_row: int, label: str, formula_or_val: Any, accent_hex: str = "1E293B"
) -> None:
    """Render a compact 3-row KPI card across [start_col..end_col]."""
    c1 = get_column_letter(start_col)
    c2 = get_column_letter(end_col)
    ws.merge_cells(f"{c1}{top_row}:{c2}{top_row}")
    ws.merge_cells(f"{c1}{top_row + 1}:{c2}{top_row + 2}")

    hdr = ws.cell(row=top_row, column=start_col, value=label)
    hdr.font = Font(name="Calibri", size=10, bold=True, color="334155")
    hdr.fill = KPI_HDR_FILL
    hdr.alignment = Alignment(horizontal="center", vertical="center")

    val = ws.cell(row=top_row + 1, column=start_col, value=formula_or_val)
    val.font = Font(name="Calibri", size=16, bold=True, color=accent_hex)
    val.fill = KPI_BG_FILL
    val.alignment = Alignment(horizontal="center", vertical="center")

    for r in range(top_row, top_row + 3):
        for c in range(start_col, end_col + 1):
            ws.cell(row=r, column=c).border = CARD_BORDER


def export_master_workbook(
    output_path: Path,
    master_rows: list[dict[str, Any]],
    contra_rows: list[dict[str, Any]],
    tech_rows: list[dict[str, Any]],
    fund_rows: list[dict[str, Any]],
    risk_rows: list[dict[str, Any]],
    macro_info: dict[str, Any] | None = None,
    report_date: str | None = None,
) -> Path:
    """Create a clean single-worksheet Excel Dashboard with title, 6 KPI cards, and unified 4-agent table."""
    date_str = report_date or datetime.now(IST).strftime("%d %b %Y")
    wb = Workbook()
    ws = wb.active
    ws.title = "Dashboard"
    ws.views.sheetView[0].showGridLines = False

    contra_map = {r["ticker"]: r for r in contra_rows}
    tech_map = {r["ticker"]: r for r in tech_rows}
    fund_map = {r["ticker"]: r for r in fund_rows}
    risk_map = {r["ticker"]: r for r in risk_rows}

    ordered_master = sorted(
        master_rows,
        key=lambda r: (PRIORITY_ORDER.get(r["master_action"], 9), -(r.get("margin_of_safety_pct") or -999.0)),
    )
    n_stocks = len(ordered_master)
    group_row = 7
    header_row = 8
    data_start_row = 9
    data_end_row = data_start_row + max(0, n_stocks - 1)

    # --- Row 1: Executive Title Banner ---
    ws.merge_cells("A1:AC1")
    t_cell = ws["A1"]
    t_cell.value = f"Equity Research Report {date_str} - Investment Dashboard"
    t_cell.font = Font(name="Calibri", size=15, bold=True, color="FFFFFF")
    t_cell.fill = NAVY_FILL
    t_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    # --- Rows 3-5: 6 Key KPI Cards ---
    b_range = f"$B${data_start_row}:$B${max(data_start_row, data_end_row)}"
    _draw_kpi_card(ws, 1, 3, 3, "Shortlisted Stocks", f"=COUNTA($A${data_start_row}:$A${max(data_start_row, data_end_row)})", "1E293B")
    _draw_kpi_card(ws, 4, 6, 3, "Actionable Buys", f'=COUNTIF({b_range},"*BUY*")', "047857")
    _draw_kpi_card(ws, 7, 9, 3, "Value / Wait Tech", f'=COUNTIF({b_range},"VALUE_INTACT_WAIT_TECH_ENTRY")', "1D4ED8")
    _draw_kpi_card(ws, 10, 12, 3, "Risk Vetoes", f'=COUNTIF({b_range},"VETO_RED_FLAG")', "B91C1C")
    _draw_kpi_card(ws, 13, 15, 3, "Overvalued (Avoid)", f'=COUNTIF({b_range},"AVOID_OVERVALUED")', "B45309")
    _draw_kpi_card(
        ws,
        16,
        18,
        3,
        "Macro Regime",
        macro_info.get("macro_index_regime", "FAIR") if macro_info else "FAIR",
        "3730A3",
    )

    # --- Row 7: Agent Group Banner Headers ---
    group_spans = [
        (f"A{group_row}:D{group_row}", "CORE & MASTER VERDICT", "MASTER"),
        (f"E{group_row}:J{group_row}", "AGENT 1: DREMAN CONTRA", "CONTRA"),
        (f"K{group_row}:Q{group_row}", "AGENT 2: MURPHY TECHNICAL", "TECH"),
        (f"R{group_row}:W{group_row}", "AGENT 3: FUNDAMENTAL & DCF", "FUND"),
        (f"X{group_row}:AC{group_row}", "AGENT 4: CHIEF RISK & GLOBAL", "RISK"),
    ]
    ws.row_dimensions[group_row].height = 22
    for rng, label, gkey in group_spans:
        ws.merge_cells(rng)
        top_left = rng.split(":")[0]
        cell = ws[top_left]
        cell.value = label
        cell.fill = GROUP_FILLS[gkey]
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # --- Row 8: Unified 29-Column Table Headers ---
    headers = [
        "Ticker",
        "Master Decision",
        "Company Name",
        "Industry",
        "Contra Wt %",
        "P/E (Q)",
        "P/CF",
        "P/BV",
        "Div Yld %",
        "Cons Fwd P/E",
        "Tech Signal",
        "Grade",
        "Regime",
        "Entry (Rs)",
        "Stop (Rs)",
        "Target 2 (Rs)",
        "RRR",
        "Fund Verdict",
        "Checklist",
        "ROE %",
        "D/E",
        "Fair Value (Rs)",
        "MoS %",
        "Risk Decision",
        "Risk Rating",
        "Global Risk",
        "Approved Sh",
        "Approved Wt %",
        "Key Thesis / Red Flags & Rejection Notes",
    ]
    ws.row_dimensions[header_row].height = 26
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=col_idx, value=h)
        c.fill = NAVY_FILL
        c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = CELL_BORDER

    # --- Rows 9+: Unified 4-Agent Rows ---
    highlight_cols = {2, 11, 18, 24}
    for idx, mr in enumerate(ordered_master):
        r_num = data_start_row + idx
        tk = mr["ticker"]
        co = contra_map.get(tk, {})
        tc = tech_map.get(tk, {})
        fn = fund_map.get(tk, {})
        rk = risk_map.get(tk, {})

        ep = tc.get("execution_plan", {})
        f2 = fn.get("stage_2_fundamentals", {})
        f3 = fn.get("stage_3_valuation", {})
        r3 = rk.get("tier_3_global_risk", {})
        r4 = rk.get("tier_4_position_sizing", {})

        pe_disp = f"{co.get('pe_ratio')} (Q{co.get('pe_quintile')})" if co.get("pe_ratio") is not None else "N/A"
        notes_parts = []
        if rk.get("veto_or_reduction_reasons"):
            notes_parts.append("Risk: " + "; ".join(rk["veto_or_reduction_reasons"]))
        if tc.get("rejection_reasons"):
            notes_parts.append("Tech: " + "; ".join(tc["rejection_reasons"]))
        if fn.get("final_decision", {}).get("thesis_summary"):
            notes_parts.append(fn["final_decision"]["thesis_summary"])
        notes_str = " | ".join(notes_parts) or co.get("contrarian_thesis", "")

        row_vals = [
            tk,
            mr.get("master_action"),
            mr.get("company_name"),
            mr.get("industry"),
            co.get("target_weight_pct"),
            pe_disp,
            co.get("pcf_ratio"),
            co.get("pbv_ratio"),
            co.get("dividend_yield_pct"),
            co.get("conservative_forward_pe"),
            mr.get("technical_signal"),
            mr.get("technical_grade"),
            mr.get("technical_regime"),
            ep.get("entry_price"),
            ep.get("stop_loss"),
            ep.get("target_2_measured"),
            ep.get("reward_to_risk_ratio"),
            mr.get("fundamental_verdict"),
            mr.get("fundamental_checklist"),
            f2.get("roe_pct"),
            f2.get("debt_to_equity"),
            f3.get("intrinsic_fair_value_per_share"),
            f3.get("margin_of_safety_pct"),
            mr.get("risk_decision"),
            mr.get("risk_rating"),
            r3.get("global_risk_level"),
            r4.get("approved_shares"),
            r4.get("approved_portfolio_weight_pct"),
            notes_str,
        ]
        ws.row_dimensions[r_num].height = 28
        for col_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r_num, column=col_idx, value=val)
            cell.font = Font(name="Calibri", size=10, bold=(col_idx == 1))
            cell.border = CELL_BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=(col_idx in {3, 4, 29}))
            if idx % 2 == 1:
                cell.fill = ZEBRA_FILL
            if col_idx in highlight_cols and isinstance(val, str):
                fill = DECISION_FILLS.get(val.strip())
                if fill:
                    cell.fill = fill
                    cell.font = Font(name="Calibri", size=10, bold=True)
            if col_idx in {5, 9, 20, 23, 28} and isinstance(val, (int, float)):
                cell.number_format = "0.00"
            elif col_idx in {14, 15, 16, 22} and isinstance(val, (int, float)):
                cell.number_format = "#,##0.00"

    ws.freeze_panes = f"C{data_start_row}"
    if n_stocks > 0:
        ws.auto_filter.ref = f"A{header_row}:AC{data_end_row}"

    col_widths = {
        1: 13, 2: 28, 3: 28, 4: 24, 5: 11, 6: 12, 7: 9, 8: 9, 9: 10, 10: 12,
        11: 12, 12: 9, 13: 14, 14: 11, 15: 11, 16: 12, 17: 9, 18: 15, 19: 10,
        20: 9, 21: 9, 22: 14, 23: 10, 24: 13, 25: 11, 26: 11, 27: 11, 28: 12, 29: 52,
    }
    for c_idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = width

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
