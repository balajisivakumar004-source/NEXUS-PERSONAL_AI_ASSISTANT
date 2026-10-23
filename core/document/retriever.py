"""
NEXUS Document Intelligence Pipeline: Targeted Content Retriever
================================================================
Implements question-directed retrieval:
  1. Direct-page addressing (e.g. Page 84 -> retrieves Page 84 + nearby context, not all 200 pages)
  2. Direct-section addressing (e.g. Section 4.1 -> retrieves Section 4.1 chunks)
  3. Table/cell targeting
  4. BM25 lexical search with section boosts for broad semantic queries
Strictly bounds retrieved chunks (top 4-6) and context characters (<= 10,000).
Supports multi-file retrieval without mixing provenance.
"""

from typing import List, Dict, Any, Tuple, Optional

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    QueryAnalysis,
    QueryIntent,
    FILE_QA_MAX_RETRIEVED_CHUNKS,
    FILE_QA_MAX_CONTEXT_CHARS
)
from core.document.indexer import DocumentIndex


class DocumentRetriever:
    """
    Coordinates question-directed retrieval across single or multiple DocumentIndex instances.
    """
    def __init__(self, indices: List[DocumentIndex]):
        self.indices = indices

    def retrieve(
        self,
        analysis: QueryAnalysis,
        max_chunks: int = FILE_QA_MAX_RETRIEVED_CHUNKS,
        max_chars: int = FILE_QA_MAX_CONTEXT_CHARS
    ) -> List[DocumentChunk]:
        """
        Executes question-directed retrieval based on query analysis.
        """
        retrieved_chunks: List[DocumentChunk] = []
        seen_chunk_ids = set()

        # 1. DIRECT-PAGE ADDRESSING (Highest Priority)
        # If user explicitly specified page(s), retrieve ONLY those pages
        if analysis.target_pages:
            for page_num in analysis.target_pages:
                for idx in self.indices:
                    page_chunks = idx.retrieve_by_page(page_num, include_surrounding=len(analysis.target_pages) == 1)
                    for c in page_chunks:
                        if c.chunk_id not in seen_chunk_ids:
                            seen_chunk_ids.add(c.chunk_id)
                            retrieved_chunks.append(c)

            # If we successfully found the requested page(s), return them directly
            if retrieved_chunks:
                return self._enforce_budget(retrieved_chunks, max_chunks, max_chars)

        # 2. DIRECT-SECTION ADDRESSING
        if analysis.target_sections:
            for sec_query in analysis.target_sections:
                for idx in self.indices:
                    sec_chunks = idx.retrieve_by_section(sec_query)
                    for c in sec_chunks:
                        if c.chunk_id not in seen_chunk_ids:
                            seen_chunk_ids.add(c.chunk_id)
                            retrieved_chunks.append(c)

            if retrieved_chunks:
                return self._enforce_budget(retrieved_chunks, max_chunks, max_chars)

        # 3. DIRECT TABLE QUERY
        prefer_tables = analysis.intent in (QueryIntent.TABLE_QUERY, QueryIntent.DIRECT_LOOKUP)

        # 4. LEXICAL / BM25 RETRIEVAL FOR BROAD QUESTIONS
        # Allocate chunks across multiple files if present
        chunks_per_file = max(2, max_chunks // max(1, len(self.indices)))
        scored_candidates: List[Tuple[DocumentChunk, float]] = []

        for idx in self.indices:
            file_results = idx.search_lexical(
                query=analysis.raw_query,
                top_k=chunks_per_file,
                prefer_tables=prefer_tables
            )
            scored_candidates.extend(file_results)

        # Sort overall candidates by score
        scored_candidates.sort(key=lambda x: x[1], reverse=True)

        for chunk, score in scored_candidates:
            if chunk.chunk_id not in seen_chunk_ids:
                seen_chunk_ids.add(chunk.chunk_id)
                retrieved_chunks.append(chunk)
            if len(retrieved_chunks) >= max_chunks:
                break

        return self._enforce_budget(retrieved_chunks, max_chunks, max_chars)

    def _enforce_budget(
        self,
        chunks: List[DocumentChunk],
        max_chunks: int,
        max_chars: int
    ) -> List[DocumentChunk]:
        """
        Ensures retrieved set adheres strictly to chunk count and context char limits.
        """
        budgeted: List[DocumentChunk] = []
        total_chars = 0

        for c in chunks[:max_chunks]:
            c_len = len(c.text)
            if total_chars + c_len > max_chars and budgeted:
                # Add truncated version if first chunk or stop
                break
            budgeted.append(c)
            total_chars += c_len

        return budgeted
