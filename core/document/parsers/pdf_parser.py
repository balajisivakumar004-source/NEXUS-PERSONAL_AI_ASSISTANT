"""
NEXUS Document Intelligence Pipeline: Page-Aware PDF Parser
===========================================================
Extracts page-aware text, headings, detected tables, and metadata.
Preserves page provenance: {page: 17, section: '...', text: '...', source_id: 'F1'}.
Detects scanned PDFs with insufficient text and sets is_scanned=True for
OCR/vision fallback without OCRing every PDF by default.
"""

import io
import re
from typing import Dict, Any, List, Optional, Tuple

try:
    from pypdf import PdfReader
    PYPDF_AVAILABLE = True
except ImportError:
    try:
        from PyPDF2 import PdfReader
        PYPDF_AVAILABLE = True
    except ImportError:
        PYPDF_AVAILABLE = False

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData,
    MAX_PDF_PAGES
)


def _detect_heading(line: str) -> Optional[str]:
    """Detects headings via numbered patterns, Title Case, or section labels."""
    clean = line.strip()
    if not clean or len(clean) > 90:
        return None

    # Numbered section: e.g. "1. Introduction", "3.2 Risk Analysis", "Section 4.1"
    if re.match(r'^(?:[0-9]{1,2}(?:\.[0-9]{1,2})*|Section\s+[0-9]+)\s+[A-Z]', clean, re.IGNORECASE):
        return clean

    # All uppercase heading: e.g. "EXPERIMENTAL RESULTS", "METHODOLOGY"
    if len(clean) >= 4 and clean.isupper() and re.match(r'^[A-Z0-9\s,\-_:()]+$', clean):
        return clean

    return None


def _detect_simple_table(lines: List[str], page_num: int, source_id: str) -> Optional[TableData]:
    """Detects consecutive lines that exhibit tabular column structures (pipes or uniform spacing)."""
    table_lines = []
    for line in lines:
        stripped = line.strip()
        # Pipe separated table
        if stripped.count('|') >= 2:
            table_lines.append([c.strip() for c in stripped.split('|') if c.strip()])
        # Uniform tab/multi-space separated columns
        elif '\t' in stripped:
            parts = [c.strip() for c in stripped.split('\t') if c.strip()]
            if len(parts) >= 2:
                table_lines.append(parts)
        else:
            multi_space = re.split(r'\s{3,}', stripped)
            if len(multi_space) >= 3:
                table_lines.append([c.strip() for c in multi_space if c.strip()])

    if len(table_lines) >= 2:
        headers = table_lines[0]
        rows = table_lines[1:]
        return TableData(
            sheet_name=f"Page {page_num} Table",
            headers=headers,
            rows=rows,
            range_str=f"R1:C{len(headers)}",
            page=page_num,
            source_id=source_id
        )
    return None


def parse_pdf(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1"
) -> ParsedDocument:
    """
    Parses a PDF into a structured, page-aware ParsedDocument.
    """
    if not PYPDF_AVAILABLE:
        raise RuntimeError("PDF parser library (pypdf/PyPDF2) is not installed.")

    reader = PdfReader(io.BytesIO(file_bytes))
    total_pages = min(len(reader.pages), MAX_PDF_PAGES)

    page_texts: Dict[int, str] = {}
    sections_found: List[str] = []
    tables_found: List[TableData] = []
    total_char_count = 0
    page_images: Dict[int, bytes] = {}
    current_section = "Introduction"

    for idx in range(total_pages):
        page_num = idx + 1
        page_obj = reader.pages[idx]
        raw_text = (page_obj.extract_text() or "").strip()
        page_texts[page_num] = raw_text
        total_char_count += len(raw_text)

        # Extract embedded page images for scanned PDF OCR fallback
        try:
            if hasattr(page_obj, "images") and len(page_obj.images) > 0:
                page_images[page_num] = page_obj.images[0].data
        except Exception:
            pass

        lines = raw_text.splitlines()
        for line in lines:
            h = _detect_heading(line)
            if h and h not in sections_found:
                sections_found.append(h)
                current_section = h

        # Detect any tables on this page
        tbl = _detect_simple_table(lines, page_num, source_id)
        if tbl:
            tbl.section = current_section
            tables_found.append(tbl)

    # Scanned document detection:
    # A text PDF typically has > 100 characters per page. If total text is minimal,
    # mark as scanned so vision/OCR fallback can be used on demand.
    avg_chars_per_page = total_char_count / max(1, total_pages)
    is_scanned = (total_char_count < 30) or (avg_chars_per_page < 40.0)

    # Metadata extraction
    meta_dict = {}
    if reader.metadata:
        try:
            meta_dict = {
                "title": getattr(reader.metadata, "title", None) or reader.metadata.get("/Title"),
                "author": getattr(reader.metadata, "author", None) or reader.metadata.get("/Author"),
                "subject": getattr(reader.metadata, "subject", None) or reader.metadata.get("/Subject"),
                "creator": getattr(reader.metadata, "creator", None) or reader.metadata.get("/Creator"),
            }
            meta_dict = {k: str(v) for k, v in meta_dict.items() if v}
        except Exception:
            pass

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="pdf",
        mime_type="application/pdf",
        file_size_bytes=len(file_bytes),
        fingerprint="",  # Set by caller
        total_pages=total_pages,
        sections=sections_found,
        chunks=[],  # Populated by chunker
        tables=tables_found,
        is_scanned=is_scanned,
        has_ocr_applied=False,
        page_texts=page_texts,
        page_images=page_images,
        metadata=meta_dict
    )
