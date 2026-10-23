"""
NEXUS Document Intelligence Pipeline: Query Analyzer & Intent Classifier
========================================================================
Analyzes user queries deterministically without remote LLM latency.
Classifies query intent (DIRECT_LOOKUP, SUMMARY, TABLE_QUERY, CHART_QUERY, etc.)
and extracts targeted addressing coordinates: target_pages, target_sections, target_cells.
"""

import re
from typing import List, Tuple, Dict, Any, Optional

from core.document.types import QueryIntent, QueryAnalysis


def analyze_query(query: str, available_files_count: int = 1) -> QueryAnalysis:
    """
    Parses and classifies user questions into structured QueryAnalysis coordinates.
    """
    q_clean = (query or "").strip()
    q_lower = q_clean.lower()

    target_pages: List[int] = []
    target_sections: List[str] = []
    target_cells: List[Tuple[str, str]] = []

    # 1. Direct Page Addressing Detection
    # Matches: "page 84", "p.12", "p 12", "on page 4", "pages 5-7"
    page_matches = re.findall(r'\b(?:page|p\.?)\s*([0-9]{1,4})\b', q_lower)
    for pm in page_matches:
        try:
            target_pages.append(int(pm))
        except ValueError:
            pass

    # 2. Direct Cell Addressing Detection
    # Matches: "Revenue!B14", "'Q1 Revenue'!C12", "cell D5", "B14"
    sheet_cell_match = re.findall(r'(?:[\'"]([^\'"]+)[\'"]|\b([A-Za-z0-9_\-]+))!([A-Za-z]{1,3}[0-9]{1,7})', q_clean)
    for q_sheet, bare_sheet, cell_coord in sheet_cell_match:
        sheet_name = (q_sheet or bare_sheet or "").strip()
        target_cells.append((sheet_name, cell_coord.upper().strip()))

    cell_only_match = re.findall(r'\b(?:cell\s+)?([A-Z]{1,2}[0-9]{1,4})\b', q_clean)
    for c in cell_only_match:
        # Avoid duplicating coordinate if already captured with sheet
        if any(c.upper() == tc[1] for tc in target_cells):
            continue
        if "cell" in q_lower or "value in" in q_lower or "row" in q_lower or any(w in q_lower for w in ["excel", "sheet", "csv", "table"]):
            target_cells.append(("", c.upper().strip()))

    # 3. Direct Section Addressing Detection
    sec_match = re.findall(r'\b(?:section|sec\.?)\s*([0-9]+(?:\.[0-9]+)*|[A-Za-z0-9_\-\s]+)', q_lower)
    for sm in sec_match:
        target_sections.append(sm.strip())

    # 4. Intent Classification
    intent = QueryIntent.EXPLAIN
    is_deterministic = False

    # Cross-file analysis
    if available_files_count > 1 and any(p in q_lower for p in ["between both", "between the two", "across files", "compare the files", "compare both", "file 1", "file 2", "f1", "f2", "two reports"]):
        intent = QueryIntent.CROSS_FILE_ANALYSIS

    # Direct Lookup
    elif target_cells or (target_pages and any(w in q_lower for w in ["what does", "what is on", "say", "read", "show"])):
        intent = QueryIntent.DIRECT_LOOKUP
        is_deterministic = bool(target_cells)

    # Section Summary
    elif (target_pages or target_sections) and any(w in q_lower for w in ["summarize", "summary", "overview"]):
        intent = QueryIntent.SECTION_SUMMARY

    # Full Document Summary
    elif any(q_lower.startswith(w) for w in ["summarize", "give me a summary", "summary of", "what is this document about", "what is this file about", "overview of"]) or q_lower in ["summarize this file", "summarize this pdf", "summarize this document", "summary", "summarize"]:
        intent = QueryIntent.SUMMARY

    # Table / Spreadsheet Query
    elif any(w in q_lower for w in ["table", "sheet", "row", "column", "revenue", "margin", "highest growth", "growth", "negative", "sum", "average", "total", "which region", "compare 2025 vs 2026", "q1", "q2", "q3", "q4"]):
        intent = QueryIntent.TABLE_QUERY

    # Chart / Graph Query
    elif any(w in q_lower for w in ["chart", "graph", "plot", "axis", "axes", "trend", "peaks", "legend", "series", "y-axis", "x-axis"]):
        intent = QueryIntent.CHART_QUERY

    # Image / Visual Query
    elif any(w in q_lower for w in ["image", "picture", "photo", "diagram", "screenshot", "visual", "color", "who is in", "what does this look like"]):
        intent = QueryIntent.IMAGE_QUERY

    # Comparison
    elif any(w in q_lower for w in ["compare", "difference between", "versus", "vs"]):
        intent = QueryIntent.COMPARE

    # Direct Extraction
    elif any(w in q_lower for w in ["extract", "list all", "exact value", "how much", "how many", "what is the percentage"]):
        intent = QueryIntent.EXTRACT

    # Extract keywords
    keywords = [k for k in re.findall(r'\b[a-zA-Z0-9_\-]{3,}\b', q_lower) if k not in {"what", "when", "where", "which", "about", "this", "that", "from", "with", "page", "file"}]

    return QueryAnalysis(
        intent=intent,
        target_pages=target_pages,
        target_sections=target_sections,
        target_cells=target_cells,
        target_files=[],
        keywords=keywords,
        raw_query=q_clean,
        is_deterministic=is_deterministic
    )
