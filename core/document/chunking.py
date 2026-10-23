"""
NEXUS Document Intelligence Pipeline: Structure-Aware Chunking Engine
=====================================================================
Generates structure-aware chunks respecting document headings, paragraph groups,
tables, and page boundaries (target: 500–1200 tokens / 2000–4800 chars).
Retains complete provenance metadata for every chunk:
  {file_id, source_id, filename, page, section, chunk_index, content_type, text}.
Never loses page provenance during chunking.
"""

import re
from typing import List, Dict, Any, Optional

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData,
    CHUNK_TARGET_MIN_CHARS,
    CHUNK_TARGET_MAX_CHARS,
    CHUNK_OVERLAP_CHARS
)


def _approx_token_count(text: str) -> int:
    """Estimates tokens based on whitespace and punctuation splits (~1 token per 4 chars)."""
    if not text:
        return 0
    words = len(text.split())
    return max(words, len(text) // 4)


def build_table_chunk(
    table: TableData,
    file_id: str,
    source_id: str,
    filename: str,
    chunk_index: int
) -> DocumentChunk:
    """
    Constructs a dedicated table chunk preserving headers and tabular format.
    """
    lines = [f"Table: {table.sheet_name}"]
    if table.headers:
        lines.append(" | ".join(table.headers))
        lines.append("-" * min(80, len(" | ".join(table.headers))))

    for row in table.rows[:60]:  # Cap individual table chunk row preview
        row_str = " | ".join(str(c) if c is not None else "" for c in row)
        lines.append(row_str)

    if len(table.rows) > 60:
        lines.append(f"... [{len(table.rows) - 60} more rows in sheet {table.sheet_name}] ...")

    table_text = "\n".join(lines)
    return DocumentChunk(
        chunk_id=f"{file_id}_tbl_{chunk_index}",
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        page=table.page,
        section=table.section or table.sheet_name,
        chunk_index=chunk_index,
        content_type="table",
        text=table_text,
        token_count=_approx_token_count(table_text),
        metadata={"sheet_name": table.sheet_name, "range": table.range_str}
    )


def chunk_document(doc: ParsedDocument) -> List[DocumentChunk]:
    """
    Chunks a ParsedDocument into structure-aware, provenance-grounded DocumentChunk objects.
    """
    chunks: List[DocumentChunk] = []
    chunk_idx = 0

    # 1. Process Dedicated Tables
    for tbl in doc.tables:
        t_chunk = build_table_chunk(tbl, doc.file_id, doc.source_id, doc.filename, chunk_idx)
        chunks.append(t_chunk)
        chunk_idx += 1

    # 2. Process Page-Aware Text Chunks
    # If the document has page_texts, chunk page-by-page to guarantee page provenance
    if doc.page_texts:
        for page_num in sorted(doc.page_texts.keys()):
            p_text = doc.page_texts[page_num].strip()
            if not p_text:
                continue

            # Identify section for this page if possible
            page_section = None
            for s in doc.sections:
                if s.lower() in p_text.lower():
                    page_section = s
                    break
            if not page_section and doc.sections:
                page_section = doc.sections[min(page_num - 1, len(doc.sections) - 1)]

            # If page text fits within target max chunk size, keep as single chunk
            if len(p_text) <= CHUNK_TARGET_MAX_CHARS:
                c = DocumentChunk(
                    chunk_id=f"{doc.file_id}_p{page_num}_{chunk_idx}",
                    file_id=doc.file_id,
                    source_id=doc.source_id,
                    filename=doc.filename,
                    page=page_num,
                    section=page_section,
                    chunk_index=chunk_idx,
                    content_type="text",
                    text=p_text,
                    token_count=_approx_token_count(p_text),
                    metadata={"page": page_num}
                )
                chunks.append(c)
                chunk_idx += 1
            else:
                # Split large page text by paragraph groups
                paragraphs = [p.strip() for p in p_text.split("\n\n") if p.strip()]
                current_chunk_text = ""

                for para in paragraphs:
                    if len(current_chunk_text) + len(para) + 2 > CHUNK_TARGET_MAX_CHARS and len(current_chunk_text) >= CHUNK_TARGET_MIN_CHARS:
                        c = DocumentChunk(
                            chunk_id=f"{doc.file_id}_p{page_num}_{chunk_idx}",
                            file_id=doc.file_id,
                            source_id=doc.source_id,
                            filename=doc.filename,
                            page=page_num,
                            section=page_section,
                            chunk_index=chunk_idx,
                            content_type="text",
                            text=current_chunk_text.strip(),
                            token_count=_approx_token_count(current_chunk_text),
                            metadata={"page": page_num}
                        )
                        chunks.append(c)
                        chunk_idx += 1
                        # Retain brief overlap
                        overlap = current_chunk_text[-CHUNK_OVERLAP_CHARS:] if len(current_chunk_text) > CHUNK_OVERLAP_CHARS else ""
                        current_chunk_text = overlap + "\n\n" + para
                    else:
                        if current_chunk_text:
                            current_chunk_text += "\n\n" + para
                        else:
                            current_chunk_text = para

                if current_chunk_text.strip():
                    c = DocumentChunk(
                        chunk_id=f"{doc.file_id}_p{page_num}_{chunk_idx}",
                        file_id=doc.file_id,
                        source_id=doc.source_id,
                        filename=doc.filename,
                        page=page_num,
                        section=page_section,
                        chunk_index=chunk_idx,
                        content_type="text",
                        text=current_chunk_text.strip(),
                        token_count=_approx_token_count(current_chunk_text),
                        metadata={"page": page_num}
                    )
                    chunks.append(c)
                    chunk_idx += 1

    # 3. Process Image / Visual Overview
    if doc.file_type == "image" and doc.image_bytes and not chunks:
        visual_desc = doc.page_texts.get(1, f"Image: {doc.filename}")
        c = DocumentChunk(
            chunk_id=f"{doc.file_id}_img_{chunk_idx}",
            file_id=doc.file_id,
            source_id=doc.source_id,
            filename=doc.filename,
            page=1,
            section="Visual Content",
            chunk_index=chunk_idx,
            content_type="figure",
            text=visual_desc,
            token_count=_approx_token_count(visual_desc),
            metadata={"is_visual": True}
        )
        chunks.append(c)
        chunk_idx += 1

    return chunks
