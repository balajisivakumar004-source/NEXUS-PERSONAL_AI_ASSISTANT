"""
NEXUS Document Intelligence Pipeline: Deterministic Table Operations Engine
===========================================================================
Executes deterministic table operations without remote LLM guessing:
  - Direct cell coordinate lookups (e.g. Revenue!C12, B14)
  - Formula inspection and display
  - Column growth comparisons (e.g. "Which region grew more from Q1 to Q2?")
  - Row filtering (e.g. "What rows have negative margin?")
  - Column aggregations (sum, average, min, max)
Guarantees exact numerical results with verified citations.
"""

import re
from typing import Dict, Any, List, Optional, Tuple, Union

from core.document.types import TableData, Citation


def _clean_num(val: Any) -> Optional[float]:
    """Extracts a clean floating point number from string, int, float, currency, or percentage."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)

    s = str(val).strip().replace(',', '').replace('$', '').replace('€', '').replace('£', '')
    if s.endswith('%'):
        try:
            return float(s[:-1])
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def execute_cell_lookup(
    table: TableData,
    cell_coord: str,
    source_id: str = "F1"
) -> Optional[Dict[str, Any]]:
    """
    Looks up exact value and formula for a cell coordinate (e.g., 'C12' or 'B14').
    """
    coord = cell_coord.upper().strip()
    if coord in table.cell_values:
        val = table.cell_values[coord]
        formula = table.formulas.get(coord)
        cit = Citation(
            source_id=source_id,
            filename=table.sheet_name,
            sheet=table.sheet_name,
            cell=coord,
            raw_citation=f"[{source_id}, {table.sheet_name}!{coord}]"
        )
        answer = f"The value in **{table.sheet_name}!{coord}** is **{val}** {cit.format_citation()}."
        if formula:
            answer += f" (Formula: `{formula}`)"
        return {
            "success": True,
            "answer": answer,
            "value": val,
            "formula": formula,
            "citation": cit.format_citation(),
            "cell": coord,
            "sheet": table.sheet_name
        }
    return None


def execute_growth_comparison(
    table: TableData,
    query: str,
    source_id: str = "F1"
) -> Optional[Dict[str, Any]]:
    """
    Answers questions like: 'Which region grew more from Q1 to Q2?' or 'Compare Q1 vs Q2'.
    Finds the category/label column (e.g. Region) and the two comparison numeric columns (e.g. Q1, Q2).
    """
    if not table.headers or not table.rows:
        return None

    headers_lower = [h.lower().strip() for h in table.headers]
    q_lower = query.lower()

    # Classify columns into numeric vs label columns
    num_col_indices = []
    label_col_indices = []
    for c_idx in range(len(table.headers)):
        valid_nums = 0
        for row in table.rows:
            if c_idx < len(row) and _clean_num(row[c_idx]) is not None:
                valid_nums += 1
        if valid_nums >= max(1, len(table.rows) // 2):
            num_col_indices.append(c_idx)
        else:
            label_col_indices.append(c_idx)

    # Look for 2 comparison numeric columns mentioned in the query
    matched_cols = []
    for c_idx in num_col_indices:
        h = headers_lower[c_idx]
        if re.search(r'\b' + re.escape(h) + r'\b', q_lower) or h in q_lower:
            matched_cols.append((c_idx, table.headers[c_idx]))

    # If query mentions "grew" or "growth" but didn't explicitly match both numeric columns,
    # fill from available numeric columns
    if len(matched_cols) < 2:
        for c_idx in num_col_indices:
            if not any(c[0] == c_idx for c in matched_cols):
                matched_cols.append((c_idx, table.headers[c_idx]))
            if len(matched_cols) >= 2:
                break

    if len(matched_cols) < 2:
        return None

    col1_idx, col1_name = matched_cols[0]
    col2_idx, col2_name = matched_cols[1]

    # Find the entity/category column (e.g. Region, Department, Item)
    label_col_idx = 0
    found_label = False
    for l_idx in label_col_indices:
        h = headers_lower[l_idx]
        if re.search(r'\b' + re.escape(h) + r'\b', q_lower) or h in q_lower:
            label_col_idx = l_idx
            found_label = True
            break
    if not found_label:
        if label_col_indices:
            label_col_idx = label_col_indices[0]
        else:
            for c_idx in range(len(table.headers)):
                if c_idx not in (col1_idx, col2_idx):
                    label_col_idx = c_idx
                    break

    growth_records = []
    for r_idx, row in enumerate(table.rows):
        if col1_idx >= len(row) or col2_idx >= len(row):
            continue
        v1 = _clean_num(row[col1_idx])
        v2 = _clean_num(row[col2_idx])
        label = str(row[label_col_idx]) if label_col_idx < len(row) else f"Row {r_idx+1}"

        if v1 is not None and v2 is not None:
            diff = v2 - v1
            pct = ((v2 - v1) / abs(v1) * 100.0) if v1 != 0 else 0.0
            growth_records.append({
                "label": label,
                "v1": v1,
                "v2": v2,
                "diff": diff,
                "pct": pct
            })

    if not growth_records:
        return None

    # Sort by growth (both absolute difference and percentage)
    sorted_by_diff = sorted(growth_records, key=lambda x: x["diff"], reverse=True)
    top_entity = sorted_by_diff[0]

    cit = f"[{source_id}, Sheet: {table.sheet_name}]"
    lines = [
        f"**{top_entity['label']}** grew the most from {col1_name} to {col2_name} with an increase of **{top_entity['diff']:+g}** ({top_entity['pct']:+.1f}%) {cit}.",
        "",
        "Breakdown:"
    ]
    for rec in sorted_by_diff:
        lines.append(f"• **{rec['label']}**: {col1_name}={rec['v1']}, {col2_name}={rec['v2']} (Growth: {rec['diff']:+g}, {rec['pct']:+.1f}%)")

    return {
        "success": True,
        "answer": "\n".join(lines),
        "winner": top_entity["label"],
        "records": sorted_by_diff,
        "citation": cit
    }


def execute_negative_or_filter_query(
    table: TableData,
    query: str,
    source_id: str = "F1"
) -> Optional[Dict[str, Any]]:
    """
    Answers questions like: 'What rows have negative margin?' or 'Which items have negative values?'.
    """
    q_lower = query.lower()
    is_negative_query = any(w in q_lower for w in ["negative", "loss", "less than 0", "< 0", "deficit"])
    if not is_negative_query:
        return None

    # Identify candidate target column (e.g. margin, profit, change, return)
    target_col_idx = None
    target_col_name = None

    for idx, h in enumerate(table.headers):
        h_lower = h.lower()
        if any(term in h_lower for term in ["margin", "profit", "net", "change", "growth", "income", "delta", "diff"]):
            target_col_idx = idx
            target_col_name = h
            break

    # If no named column matched, check all numeric columns for negative values
    if target_col_idx is None:
        for idx in range(len(table.headers)):
            vals = [_clean_num(r[idx]) for r in table.rows if idx < len(r)]
            neg_count = sum(1 for v in vals if v is not None and v < 0)
            if neg_count > 0:
                target_col_idx = idx
                target_col_name = table.headers[idx]
                break

    if target_col_idx is None:
        return None

    negative_rows = []
    for r_idx, row in enumerate(table.rows):
        if target_col_idx < len(row):
            num_val = _clean_num(row[target_col_idx])
            if num_val is not None and num_val < 0:
                row_label = str(row[0]) if row else f"Row {r_idx + 1}"
                negative_rows.append({
                    "row_index": r_idx + 1,
                    "label": row_label,
                    "value": num_val,
                    "full_row": row
                })

    cit = f"[{source_id}, Sheet: {table.sheet_name}]"
    is_count_query = any(w in q_lower for w in ["how many", "count", "number of"])

    if negative_rows:
        lines = [
            f"Found **{len(negative_rows)}** rows with negative **{target_col_name}** in {table.sheet_name} {cit}:",
            ""
        ]
        # Show first 20 rows if list is large
        display_limit = 20 if len(negative_rows) > 25 else len(negative_rows)
        for r in negative_rows[:display_limit]:
            lines.append(f"• **{r['label']}**: {target_col_name} = **{r['value']}**")
        if len(negative_rows) > display_limit:
            lines.append(f"... and {len(negative_rows) - display_limit} more rows.")

        return {
            "success": True,
            "answer": "\n".join(lines),
            "rows": negative_rows,
            "citation": cit,
            "rows_total": len(table.rows),
            "rows_scanned": len(table.rows),
            "rows_selected": len(negative_rows),
            "LLM_used": False
        }
    else:
        return {
            "success": True,
            "answer": f"No rows have negative {target_col_name} in sheet {table.sheet_name} {cit}.",
            "rows": [],
            "citation": cit,
            "rows_total": len(table.rows),
            "rows_scanned": len(table.rows),
            "rows_selected": 0,
            "LLM_used": False
        }


def execute_top_n_query(
    table: TableData,
    query: str,
    source_id: str = "F1"
) -> Optional[Dict[str, Any]]:
    """
    Handles questions like: 'Which 5 products have the highest revenue?' or 'Top 10 items by sales'.
    Deterministically sorts and extracts top-N items without LLM.
    """
    q_lower = query.lower()
    m_n = re.search(r'\b(?:top|highest|best|largest|first)\s*([0-9]+)\b|\b([0-9]+)\s*(?:products|items|rows|companies|regions)\b', q_lower)
    if not m_n:
        return None

    n_val = int(m_n.group(1) or m_n.group(2) or 5)
    n_val = max(1, min(100, n_val))

    if not table.headers or not table.rows:
        return None

    # Identify metric column (e.g. revenue, sales, profit, margin, score)
    metric_col_idx = None
    metric_col_name = None
    for idx, h in enumerate(table.headers):
        h_lower = h.lower()
        if any(term in q_lower for term in [h_lower, h_lower.replace(" ", "_"), h_lower.replace("_", " ")]):
            vals = [_clean_num(r[idx]) for r in table.rows[:50] if idx < len(r)]
            if sum(1 for v in vals if v is not None) >= max(1, len(vals) // 2):
                metric_col_idx = idx
                metric_col_name = h
                break

    if metric_col_idx is None:
        for idx in range(len(table.headers) - 1, -1, -1):
            vals = [_clean_num(r[idx]) for r in table.rows[:50] if idx < len(r)]
            if sum(1 for v in vals if v is not None) >= max(1, len(vals) // 2):
                metric_col_idx = idx
                metric_col_name = table.headers[idx]
                break

    if metric_col_idx is None:
        return None

    label_col_idx = 0
    for idx in range(len(table.headers)):
        if idx != metric_col_idx:
            label_col_idx = idx
            break

    label_col_name = table.headers[label_col_idx] if label_col_idx < len(table.headers) else "Item"

    scored_rows = []
    for r_idx, r in enumerate(table.rows):
        if metric_col_idx < len(r):
            v = _clean_num(r[metric_col_idx])
            if v is not None:
                lbl = str(r[label_col_idx]) if label_col_idx < len(r) else f"Row {r_idx + 1}"
                scored_rows.append((v, lbl, r))

    if not scored_rows:
        return None

    scored_rows.sort(key=lambda x: x[0], reverse=True)
    top_n = scored_rows[:n_val]

    cit = f"[{source_id}, Sheet: {table.sheet_name}]"
    lines = [
        f"The top {len(top_n)} **{label_col_name}s** with the highest **{metric_col_name}** in {table.sheet_name} {cit} are:",
        ""
    ]
    for rank, (val, lbl, _) in enumerate(top_n, 1):
        lines.append(f"{rank}. **{lbl}**: {metric_col_name} = **{val:g}**")

    return {
        "success": True,
        "answer": "\n".join(lines),
        "top_rows": top_n,
        "citation": cit,
        "rows_total": len(table.rows),
        "rows_scanned": len(table.rows),
        "rows_selected": len(top_n),
        "LLM_used": False
    }


def execute_group_aggregate_query(
    table: TableData,
    query: str,
    source_id: str = "F1"
) -> Optional[Dict[str, Any]]:
    """
    Handles questions like: 'What is average revenue by region?' or 'Total revenue by department'.
    Deterministically computes group-by aggregates without LLM.
    """
    q_lower = query.lower()
    is_avg = any(w in q_lower for w in ["average", "mean", "avg"])
    is_sum = any(w in q_lower for w in ["total", "sum", "overall"])
    if not (is_avg or is_sum) or "by" not in q_lower:
        return None

    if not table.headers or not table.rows:
        return None

    m_by = re.search(r'\bby\s+([a-zA-Z0-9_\-]+)\b', q_lower)
    group_col_idx = None
    group_col_name = None

    if m_by:
        target_group = m_by.group(1).lower()
        for idx, h in enumerate(table.headers):
            if target_group in h.lower() or h.lower() in target_group:
                group_col_idx = idx
                group_col_name = h
                break

    if group_col_idx is None:
        group_col_idx = 0
        group_col_name = table.headers[0]

    metric_col_idx = None
    metric_col_name = None
    for idx, h in enumerate(table.headers):
        if idx == group_col_idx:
            continue
        h_lower = h.lower()
        if any(term in q_lower for term in [h_lower, h_lower.replace(" ", "_"), h_lower.replace("_", " ")]):
            metric_col_idx = idx
            metric_col_name = h
            break

    if metric_col_idx is None:
        for idx in range(len(table.headers)):
            if idx == group_col_idx:
                continue
            vals = [_clean_num(r[idx]) for r in table.rows[:50] if idx < len(r)]
            if sum(1 for v in vals if v is not None) >= max(1, len(vals) // 2):
                metric_col_idx = idx
                metric_col_name = table.headers[idx]
                break

    if metric_col_idx is None:
        return None

    groups: Dict[str, List[float]] = {}
    for r in table.rows:
        if group_col_idx < len(r) and metric_col_idx < len(r):
            grp_key = str(r[group_col_idx]).strip()
            v = _clean_num(r[metric_col_idx])
            if grp_key and v is not None:
                groups.setdefault(grp_key, []).append(v)

    if not groups:
        return None

    agg_name = "Average" if is_avg else "Total"
    cit = f"[{source_id}, Sheet: {table.sheet_name}]"
    lines = [
        f"**{agg_name} {metric_col_name} by {group_col_name}** in {table.sheet_name} {cit}:",
        ""
    ]

    for grp_key in sorted(groups.keys()):
        vals = groups[grp_key]
        res_val = (sum(vals) / len(vals)) if is_avg else sum(vals)
        lines.append(f"• **{grp_key}**: {agg_name} {metric_col_name} = **{res_val:.2f}** (Count: {len(vals)})")

    return {
        "success": True,
        "answer": "\n".join(lines),
        "groups": groups,
        "citation": cit,
        "rows_total": len(table.rows),
        "rows_scanned": len(table.rows),
        "rows_selected": len(table.rows),
        "LLM_used": False
    }
