"""
NEXUS Document Intelligence Pipeline: Text & Markdown Parser
============================================================
Preserves Markdown headings, code blocks, bullet/numbered lists,
paragraph structures, and Markdown tables.
Does not flatten documents into a single giant string.
"""

import re
from typing import Dict, Any, List, Optional, Tuple

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData
)


def _parse_markdown_tables(text: str, source_id: str) -> List[TableData]:
    """Extracts Markdown tables (| h1 | h2 | ... |) into TableData."""
    tables = []
    lines = text.splitlines()
    i = 0
    table_idx = 1

    while i < len(lines):
        line = lines[i].strip()
        if line.startswith('|') and line.endswith('|'):
            # Collect all consecutive pipe lines
            table_lines = []
            j = i
            while j < len(lines) and lines[j].strip().startswith('|') and lines[j].strip().endswith('|'):
                table_lines.append(lines[j].strip())
                j += 1

            if len(table_lines) >= 2:
                # Check if second line is a separator like |---|---|
                is_sep = bool(re.match(r'^\|[\s:-|]+\|$', table_lines[1]))
                header_line = table_lines[0]
                headers = [c.strip() for c in header_line.strip('|').split('|')]

                data_lines = table_lines[2:] if is_sep else table_lines[1:]
                rows = []
                for row_line in data_lines:
                    if re.match(r'^\|[\s:-|]+\|$', row_line):
                        continue
                    row = [c.strip() for c in row_line.strip('|').split('|')]
                    rows.append(row)

                if headers and rows:
                    tables.append(TableData(
                        sheet_name=f"Markdown Table {table_idx}",
                        headers=headers,
                        rows=rows,
                        range_str=f"R1:C{len(headers)}",
                        page=max(1, i // 40 + 1),
                        source_id=source_id
                    ))
                    table_idx += 1
                i = j
                continue
        i += 1

    return tables


def parse_text_or_markdown(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1",
    is_markdown: bool = False
) -> ParsedDocument:
    """
    Parses plain text (.txt) or markdown (.md) documents.
    """
    decoded_text = ""
    for enc in ["utf-8", "utf-8-sig", "latin-1", "cp1252"]:
        try:
            decoded_text = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue

    if not decoded_text:
        decoded_text = file_bytes.decode("utf-8", errors="replace")

    sections_found: List[str] = []
    lines = decoded_text.splitlines()
    current_section = "Main"

    if is_markdown or filename.lower().endswith((".md", ".markdown")):
        is_markdown = True
        for line in lines:
            m = re.match(r'^(#{1,6})\s+(.+)$', line.strip())
            if m:
                heading = m.group(2).strip()
                if heading and heading not in sections_found:
                    sections_found.append(heading)
    else:
        # For plain text, detect all-caps section titles or numbered titles
        for line in lines:
            stripped = line.strip()
            if re.match(r'^[0-9]+(?:\.[0-9]+)*\s+[A-Z]', stripped) or (stripped.isupper() and 4 <= len(stripped) <= 60):
                if stripped not in sections_found:
                    sections_found.append(stripped)

    if not sections_found:
        sections_found = ["General"]

    # Segment into approximate pages (~2500 chars per page)
    page_texts: Dict[int, str] = {}
    page_size = 2500
    total_len = len(decoded_text)
    total_pages = max(1, (total_len + page_size - 1) // page_size)

    for p in range(1, total_pages + 1):
        start = (p - 1) * page_size
        end = min(total_len, p * page_size)
        page_texts[p] = decoded_text[start:end]

    tables = _parse_markdown_tables(decoded_text, source_id) if is_markdown else []

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="md" if is_markdown else "txt",
        mime_type="text/markdown" if is_markdown else "text/plain",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=total_pages,
        sections=sections_found,
        chunks=[],
        tables=tables,
        is_scanned=False,
        has_ocr_applied=False,
        page_texts=page_texts,
        metadata={"is_markdown": is_markdown, "total_lines": len(lines)}
    )
