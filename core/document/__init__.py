"""
NEXUS Document Intelligence Pipeline Package
============================================
Exported public classes, functions, and interfaces.
"""

from core.document.types import (
    DocumentChunk,
    TableData,
    ParsedDocument,
    QueryIntent,
    QueryAnalysis,
    Citation,
    DocumentQAResult,
    FILE_QA_MAX_RETRIEVED_CHUNKS,
    FILE_QA_MAX_CONTEXT_CHARS,
    FILE_SUMMARY_SECTION_CONTEXT_CHARS,
    FILE_SUMMARY_FINAL_CONTEXT_CHARS,
    MAX_FILE_SIZE_MB,
    MAX_PDF_PAGES,
    MAX_SPREADSHEET_ROWS_PER_SHEET
)
from core.document.detector import detect_file_type
from core.document.chunking import chunk_document
from core.document.indexer import DocumentIndex
from core.document.query_analyzer import analyze_query
from core.document.retriever import DocumentRetriever
from core.document.table_engine import (
    execute_cell_lookup,
    execute_growth_comparison,
    execute_negative_or_filter_query
)
from core.document.synthesis import (
    generate_grounded_answer,
    hierarchical_summarize,
    validate_citations
)
from core.document.cache import (
    compute_file_fingerprint,
    global_document_cache
)
from core.document.pipeline import (
    DocumentIntelligencePipeline,
    document_pipeline
)

__all__ = [
    "DocumentChunk",
    "TableData",
    "ParsedDocument",
    "QueryIntent",
    "QueryAnalysis",
    "Citation",
    "DocumentQAResult",
    "detect_file_type",
    "chunk_document",
    "DocumentIndex",
    "analyze_query",
    "DocumentRetriever",
    "execute_cell_lookup",
    "execute_growth_comparison",
    "execute_negative_or_filter_query",
    "generate_grounded_answer",
    "hierarchical_summarize",
    "validate_citations",
    "compute_file_fingerprint",
    "global_document_cache",
    "DocumentIntelligencePipeline",
    "document_pipeline",
]
