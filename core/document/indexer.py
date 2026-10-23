"""
NEXUS Document Intelligence Pipeline: Structural & Lexical Indexer
==================================================================
Builds in-memory inverted indices, direct page maps, section maps,
and spreadsheet cell coordinate maps for ultra-fast, question-directed retrieval.
Supports BM25-style lexical scoring with section/title boosts.
"""

import re
import math
from collections import defaultdict
from typing import Dict, Any, List, Optional, Tuple, Set

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData
)


def _tokenize(text: str) -> List[str]:
    """Tokenizes text into lowercase alphanumeric terms."""
    if not text:
        return []
    return [t.lower() for t in re.findall(r'[a-zA-Z0-9_\-\.%]+', text) if len(t) > 1]


class DocumentIndex:
    """
    In-memory index for a single document or multi-document collection.
    """
    def __init__(self, doc: ParsedDocument):
        self.file_id = doc.file_id
        self.source_id = doc.source_id
        self.filename = doc.filename
        self.file_type = doc.file_type
        self.chunks: List[DocumentChunk] = doc.chunks
        self.tables: List[TableData] = doc.tables

        # Direct lookups
        self.page_to_chunks: Dict[int, List[DocumentChunk]] = defaultdict(list)
        self.section_to_chunks: Dict[str, List[DocumentChunk]] = defaultdict(list)
        self.sheet_to_table: Dict[str, TableData] = {}

        # Inverted index for BM25/lexical retrieval
        self.term_postings: Dict[str, List[Tuple[int, float]]] = defaultdict(list)  # term -> [(chunk_idx, tf)]
        self.doc_freq: Dict[str, int] = defaultdict(int)
        self.chunk_lengths: List[int] = []
        self.avg_chunk_length: float = 0.0

        self._build_index()

    def _build_index(self):
        total_len = 0
        for idx, chunk in enumerate(self.chunks):
            if chunk.page is not None:
                self.page_to_chunks[chunk.page].append(chunk)
            if chunk.section:
                sec_key = chunk.section.lower().strip()
                self.section_to_chunks[sec_key].append(chunk)

            tokens = _tokenize(chunk.text)
            c_len = max(1, len(tokens))
            self.chunk_lengths.append(c_len)
            total_len += c_len

            term_counts: Dict[str, int] = defaultdict(int)
            for t in tokens:
                term_counts[t] += 1

            # Boost section terms if present
            if chunk.section:
                sec_tokens = _tokenize(chunk.section)
                for st in sec_tokens:
                    term_counts[st] = term_counts.get(st, 0) + 3

            for term, count in term_counts.items():
                self.term_postings[term].append((idx, count / c_len))
                self.doc_freq[term] += 1

        for tbl in self.tables:
            s_name = tbl.sheet_name.lower().strip()
            self.sheet_to_table[s_name] = tbl

        if self.chunks:
            self.avg_chunk_length = total_len / len(self.chunks)

    def retrieve_by_page(self, page_num: int, include_surrounding: bool = False) -> List[DocumentChunk]:
        """Direct O(1) page addressing."""
        results = []
        if page_num in self.page_to_chunks:
            results.extend(self.page_to_chunks[page_num])

        if include_surrounding:
            if page_num - 1 in self.page_to_chunks:
                results.extend(self.page_to_chunks[page_num - 1])
            if page_num + 1 in self.page_to_chunks:
                results.extend(self.page_to_chunks[page_num + 1])

        return results

    def retrieve_by_section(self, section_query: str) -> List[DocumentChunk]:
        """Direct section addressing."""
        q_norm = section_query.lower().strip()
        matched = []
        for sec_name, chunks in self.section_to_chunks.items():
            if q_norm in sec_name or sec_name in q_norm:
                matched.extend(chunks)
        return matched

    def lookup_cell(self, sheet_name: Optional[str], cell_coord: str) -> Optional[Tuple[Any, Optional[str], TableData]]:
        """
        Direct cell coordinate lookup (e.g. sheet='Revenue', cell='B14').
        Returns: (value, formula_or_none, table_data)
        """
        coord_clean = cell_coord.upper().strip()
        tbl = None
        if sheet_name:
            s_clean = sheet_name.lower().strip()
            tbl = self.sheet_to_table.get(s_clean)
            if not tbl:
                for s_key, t in self.sheet_to_table.items():
                    if s_key in s_clean or s_clean in s_key:
                        tbl = t
                        break

        if tbl and coord_clean in tbl.cell_values and tbl.cell_values[coord_clean] not in (None, ""):
            return tbl.cell_values[coord_clean], tbl.formulas.get(coord_clean), tbl

        # Fallback: scan all tables for non-empty coordinate value
        for t in self.tables:
            if coord_clean in t.cell_values and t.cell_values[coord_clean] not in (None, ""):
                return t.cell_values[coord_clean], t.formulas.get(coord_clean), t

        if tbl and coord_clean in tbl.cell_values:
            return tbl.cell_values[coord_clean], tbl.formulas.get(coord_clean), tbl

        return None

    def search_lexical(
        self,
        query: str,
        top_k: int = 6,
        prefer_tables: bool = False
    ) -> List[Tuple[DocumentChunk, float]]:
        """
        BM25-style lexical scoring with section and content-type boosting.
        """
        q_tokens = _tokenize(query)
        if not q_tokens or not self.chunks:
            return [(c, 1.0) for c in self.chunks[:top_k]]

        k1 = 1.2
        b = 0.75
        N = len(self.chunks)
        scores: Dict[int, float] = defaultdict(float)

        for token in q_tokens:
            postings = self.term_postings.get(token, [])
            df = self.doc_freq.get(token, 0)
            if df == 0:
                continue

            # Standard BM25 IDF
            idf = math.log((N - df + 0.5) / (df + 0.5) + 1.0)

            for chunk_idx, tf in postings:
                c_len = self.chunk_lengths[chunk_idx]
                norm_tf = (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * (c_len / max(1.0, self.avg_chunk_length))))
                scores[chunk_idx] += idf * norm_tf

        # Content-type boost
        for chunk_idx in list(scores.keys()):
            chunk = self.chunks[chunk_idx]
            if prefer_tables and chunk.content_type == "table":
                scores[chunk_idx] *= 2.0
            # Heading/title boost
            if chunk.section and any(t in chunk.section.lower() for t in q_tokens):
                scores[chunk_idx] *= 1.5

        sorted_chunks = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return [(self.chunks[idx], score) for idx, score in sorted_chunks[:top_k]]
