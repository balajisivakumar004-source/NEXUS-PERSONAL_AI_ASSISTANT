"""
NEXUS Document Intelligence Pipeline: Data Types & Schema
==========================================================
Defines all structured data records, query intents, chunk schemas,
provenance metadata, and centralized context/resource limits.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Any, Optional, List, Tuple, Union


# =====================================================================
# Centralized Budgets & Configuration Limits
# =====================================================================

FILE_QA_MAX_RETRIEVED_CHUNKS: int = 6
FILE_QA_MAX_CONTEXT_CHARS: int = 10000

FILE_SUMMARY_SECTION_CONTEXT_CHARS: int = 8000
FILE_SUMMARY_FINAL_CONTEXT_CHARS: int = 12000

MAX_FILE_SIZE_MB: int = 50
MAX_FILE_SIZE_BYTES: int = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_PDF_PAGES: int = 500
MAX_SPREADSHEET_ROWS_PER_SHEET: int = 100000

CHUNK_TARGET_MIN_TOKENS: int = 500
CHUNK_TARGET_MAX_TOKENS: int = 1200
CHUNK_TARGET_MIN_CHARS: int = 2000
CHUNK_TARGET_MAX_CHARS: int = 4800
CHUNK_OVERLAP_CHARS: int = 200


# =====================================================================
# Query Intents
# =====================================================================

class QueryIntent(str, Enum):
    DIRECT_LOOKUP = "DIRECT_LOOKUP"
    SUMMARY = "SUMMARY"
    SECTION_SUMMARY = "SECTION_SUMMARY"
    COMPARE = "COMPARE"
    TABLE_QUERY = "TABLE_QUERY"
    CHART_QUERY = "CHART_QUERY"
    IMAGE_QUERY = "IMAGE_QUERY"
    EXTRACT = "EXTRACT"
    EXPLAIN = "EXPLAIN"
    CROSS_FILE_ANALYSIS = "CROSS_FILE_ANALYSIS"


# =====================================================================
# Core Data Records
# =====================================================================

@dataclass
class DocumentChunk:
    """
    Structure-aware document chunk preserving complete provenance.
    """
    chunk_id: str
    file_id: str
    source_id: str  # e.g., 'F1', 'F2'
    filename: str
    page: Optional[int] = None
    section: Optional[str] = None
    chunk_index: int = 0
    content_type: str = "text"  # 'text', 'table', 'figure', 'code'
    text: str = ""
    token_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "file_id": self.file_id,
            "source_id": self.source_id,
            "filename": self.filename,
            "page": self.page,
            "section": self.section,
            "chunk_index": self.chunk_index,
            "content_type": self.content_type,
            "text": self.text,
            "token_count": self.token_count,
            "metadata": self.metadata
        }


@dataclass
class TableData:
    """
    Structured representation of spreadsheet sheets or document tables.
    Preserves headers, rows, range, and formulas without flattening into prose.
    """
    sheet_name: str
    headers: List[str] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)
    range_str: str = ""
    formulas: Dict[str, str] = field(default_factory=dict)  # e.g., 'B14': '=SUM(B2:B13)'
    cell_values: Dict[str, Any] = field(default_factory=dict)  # e.g., 'B14': 1420.5
    page: Optional[int] = None
    section: Optional[str] = None
    source_id: str = "F1"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sheet": self.sheet_name,
            "headers": self.headers,
            "rows": self.rows,
            "range": self.range_str,
            "formulas": self.formulas,
            "cell_values": self.cell_values,
            "page": self.page,
            "section": self.section,
            "source_id": self.source_id
        }


@dataclass
class ParsedDocument:
    """
    Unified normalized document structure output by parsers.
    """
    file_id: str
    source_id: str  # 'F1', 'F2', etc.
    filename: str
    file_type: str  # 'pdf', 'docx', 'doc', 'txt', 'md', 'csv', 'xls', 'xlsx', 'image', 'pptx'
    mime_type: str
    file_size_bytes: int
    fingerprint: str  # SHA-256
    total_pages: int = 1
    sections: List[str] = field(default_factory=list)
    chunks: List[DocumentChunk] = field(default_factory=list)
    tables: List[TableData] = field(default_factory=list)
    is_scanned: bool = False
    has_ocr_applied: bool = False
    page_texts: Dict[int, str] = field(default_factory=dict)
    page_images: Dict[int, bytes] = field(default_factory=dict)
    image_bytes: Optional[bytes] = None
    summary: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_id": self.file_id,
            "source_id": self.source_id,
            "filename": self.filename,
            "file_type": self.file_type,
            "mime_type": self.mime_type,
            "file_size_bytes": self.file_size_bytes,
            "fingerprint": self.fingerprint,
            "total_pages": self.total_pages,
            "sections": self.sections,
            "chunk_count": len(self.chunks),
            "table_count": len(self.tables),
            "is_scanned": self.is_scanned,
            "has_ocr_applied": self.has_ocr_applied,
            "metadata": self.metadata
        }


@dataclass
class QueryAnalysis:
    """
    Structured query analysis and targeted addressing coordinates.
    """
    intent: QueryIntent
    target_pages: List[int] = field(default_factory=list)
    target_sections: List[str] = field(default_factory=list)
    target_cells: List[Tuple[str, str]] = field(default_factory=list)  # [(sheet, cell)]
    target_files: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    raw_query: str = ""
    is_deterministic: bool = False


@dataclass
class Citation:
    """
    Structured citation reference grounded in file content.
    """
    source_id: str
    filename: str
    page: Optional[int] = None
    section: Optional[str] = None
    sheet: Optional[str] = None
    cell: Optional[str] = None
    raw_citation: str = ""
    valid: bool = True

    def format_citation(self) -> str:
        parts = [self.source_id]
        if self.sheet and self.cell:
            return f"[{self.source_id}, {self.sheet}!{self.cell}]"
        elif self.sheet:
            parts.append(f"Sheet: {self.sheet}")
            if self.cell:
                parts.append(self.cell)
        elif self.cell:
            parts.append(f"Cell: {self.cell}")
        elif self.page is not None:
            parts.append(f"p.{self.page}")
        elif self.section:
            parts.append(f"Section {self.section}")
        return f"[{', '.join(parts)}]"


@dataclass
class DocumentQAResult:
    """
    Output payload for file query answering.
    """
    status: str  # 'success', 'error', 'partial'
    answer: str
    citations: List[Dict[str, Any]] = field(default_factory=list)
    sources: List[Dict[str, Any]] = field(default_factory=list)
    chunks_used: List[Dict[str, Any]] = field(default_factory=list)
    intent: str = "EXPLAIN"
    deterministic: bool = False
    timings_ms: Dict[str, float] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "success": self.status == "success",
            "reply": self.answer,
            "answer": self.answer,
            "citations": self.citations,
            "sources": self.sources,
            "chunks_used": self.chunks_used,
            "intent": self.intent,
            "deterministic": self.deterministic,
            "timings_ms": self.timings_ms,
            "metadata": self.metadata,
            "error": self.error
        }
