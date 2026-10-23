"""
NEXUS Document Intelligence Pipeline: DOC / DOCX Parser
=======================================================
Preserves headings, section hierarchy, paragraphs, lists, and tables.
Maintains structured mapping: {section: '3.2 Risk Analysis', paragraph_index: 4, text: '...', source_id: 'F1'}.
Handles Word 97-2003 binary (.doc) files via stream/text extraction.
"""

import io
import re
from typing import Dict, Any, List, Optional, Tuple

try:
    import docx
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData
)


def _parse_binary_doc(file_bytes: bytes, filename: str, file_id: str, source_id: str) -> ParsedDocument:
    """
    Fallback parser for legacy binary Word 97-2003 (.doc) files.
    Extracts text strings from OLE streams while filtering non-printable binary junk.
    """
    # Extract printable unicode / ASCII blocks
    text_blocks = []
    # Try UTF-16LE strings (standard in Word 97-2003 WordDocument streams)
    try:
        utf16_text = file_bytes.decode('utf-16le', errors='ignore')
        # Keep sequences of printable characters >= 4 chars
        clean_parts = re.findall(r'[\w\s.,;:!?\'"()\-_/$%]{6,}', utf16_text)
        if len(" ".join(clean_parts)) > 100:
            text_blocks = clean_parts
    except Exception:
        pass

    if not text_blocks:
        # Fallback to UTF-8 / ASCII strings
        ascii_text = file_bytes.decode('latin-1', errors='ignore')
        clean_parts = re.findall(r'[A-Za-z0-9\s.,;:!?\'"()\-_/$%]{6,}', ascii_text)
        text_blocks = clean_parts

    full_text = "\n\n".join(text_blocks).strip()
    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="doc",
        mime_type="application/msword",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=max(1, len(full_text) // 2500),
        sections=["General"],
        chunks=[],
        tables=[],
        is_scanned=False,
        has_ocr_applied=False,
        page_texts={1: full_text},
        metadata={"parser": "binary_ole_doc_fallback"}
    )


def parse_docx(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1"
) -> ParsedDocument:
    """
    Parses a DOCX (or DOC) file, preserving heading hierarchies,
    ordered paragraphs, lists, and tables.
    """
    if not DOCX_AVAILABLE:
        # Fallback to binary extraction if python-docx not installed
        return _parse_binary_doc(file_bytes, filename, file_id, source_id)

    # First attempt native docx parsing
    try:
        doc = docx.Document(io.BytesIO(file_bytes))
    except Exception:
        # If it fails, could be a binary Word 97-2003 .doc file
        return _parse_binary_doc(file_bytes, filename, file_id, source_id)

    sections_found: List[str] = []
    page_texts: Dict[int, str] = {1: ""}
    tables_found: List[TableData] = []
    current_section = "Introduction"
    current_page = 1
    total_chars = 0
    collected_paragraphs = []

    # Iterate through paragraphs in document order
    for p_idx, p in enumerate(doc.paragraphs):
        p_text = p.text.strip()
        if not p_text:
            continue

        style_name = (p.style.name if p.style else "").lower()
        if "heading" in style_name or re.match(r'^[0-9]+(?:\.[0-9]+)*\s+[A-Z]', p_text):
            current_section = p_text
            if p_text not in sections_found:
                sections_found.append(p_text)
            collected_paragraphs.append(f"\n## {p_text}\n")
        else:
            collected_paragraphs.append(p_text)

        total_chars += len(p_text)
        # Approximate page boundary for Word docs (~2500 chars/page)
        approx_page = max(1, (total_chars // 2500) + 1)
        if approx_page > current_page:
            current_page = approx_page
            page_texts[current_page] = ""

        page_texts[current_page] += p_text + "\n"

    # Extract tables
    for t_idx, table in enumerate(doc.tables):
        table_rows = []
        for row in table.rows:
            cell_texts = [cell.text.strip().replace('\n', ' ') for cell in row.cells]
            if any(cell_texts):
                table_rows.append(cell_texts)

        if len(table_rows) >= 1:
            headers = table_rows[0]
            data_rows = table_rows[1:] if len(table_rows) > 1 else []
            tbl_data = TableData(
                sheet_name=f"Table {t_idx + 1}",
                headers=headers,
                rows=data_rows,
                range_str=f"R1:C{len(headers)}",
                page=current_page,
                section=current_section,
                source_id=source_id
            )
            tables_found.append(tbl_data)

    if not sections_found:
        sections_found = ["General"]

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=max(1, current_page),
        sections=sections_found,
        chunks=[],
        tables=tables_found,
        is_scanned=False,
        has_ocr_applied=False,
        page_texts=page_texts,
        metadata={"sections_count": len(sections_found), "tables_count": len(tables_found)}
    )
