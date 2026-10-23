"""
NEXUS Document Intelligence Pipeline: Main Orchestration Engine
==============================================================
Orchestrates file ingestion, safe parsing, structure-aware chunking,
in-memory indexing, query intent analysis, targeted retrieval,
deterministic table operations, grounded synthesis, and citation validation.
"""

import time
import uuid
from typing import Dict, Any, List, Optional, Tuple, Union

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData,
    QueryIntent,
    QueryAnalysis,
    Citation,
    DocumentQAResult,
    FILE_QA_MAX_RETRIEVED_CHUNKS,
    FILE_QA_MAX_CONTEXT_CHARS
)
from core.document.detector import detect_file_type
from core.document.parsers.pdf_parser import parse_pdf
from core.document.parsers.docx_parser import parse_docx
from core.document.parsers.text_parser import parse_text_or_markdown
from core.document.parsers.spreadsheet_parser import parse_csv, parse_xlsx, parse_xls
from core.document.parsers.image_parser import parse_image, analyze_image_vision
from core.document.parsers.presentation_parser import parse_presentation
from core.document.chunking import chunk_document
from core.document.indexer import DocumentIndex
from core.document.query_analyzer import analyze_query
from core.document.retriever import DocumentRetriever
from core.document.table_engine import (
    execute_cell_lookup,
    execute_growth_comparison,
    execute_negative_or_filter_query,
    execute_top_n_query,
    execute_group_aggregate_query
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


class DocumentIntelligencePipeline:
    """
    Production-grade Document Intelligence Pipeline for NEXUS.
    """
    def __init__(self):
        # file_id -> (ParsedDocument, DocumentIndex)
        self.active_documents: Dict[str, Tuple[ParsedDocument, DocumentIndex]] = {}
        # session_id -> list of file_ids attached to that session
        self.session_files: Dict[str, List[str]] = {}

    def ingest_file(
        self,
        file_bytes: bytes,
        filename: Optional[str] = None,
        mime_type: Optional[str] = None,
        source_id: str = "F1",
        file_id: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> Tuple[ParsedDocument, Dict[str, float]]:
        """
        Ingests and indexes an uploaded file. Returns (ParsedDocument, timings_ms).
        Reuses cached parsed representations if SHA-256 fingerprint matches.
        """
        t0 = time.perf_counter()
        timings: Dict[str, float] = {}

        fname = filename or "document"
        clean_file_id = file_id or f"doc_{uuid.uuid4().hex[:10]}"
        fingerprint = compute_file_fingerprint(file_bytes)

        # Check Cache
        cached_entry = global_document_cache.get(fingerprint)
        if cached_entry is not None:
            cached_doc, cached_index = cached_entry
            # Create a clone with this request's file_id and source_id
            cloned_doc = ParsedDocument(
                file_id=clean_file_id,
                source_id=source_id,
                filename=fname,
                file_type=cached_doc.file_type,
                mime_type=cached_doc.mime_type,
                file_size_bytes=cached_doc.file_size_bytes,
                fingerprint=fingerprint,
                total_pages=cached_doc.total_pages,
                sections=list(cached_doc.sections),
                chunks=[
                    DocumentChunk(
                        chunk_id=f"{clean_file_id}_c{idx}",
                        file_id=clean_file_id,
                        source_id=source_id,
                        filename=fname,
                        page=c.page,
                        section=c.section,
                        chunk_index=idx,
                        content_type=c.content_type,
                        text=c.text,
                        token_count=c.token_count,
                        metadata=dict(c.metadata)
                    )
                    for idx, c in enumerate(cached_doc.chunks)
                ],
                tables=[
                    TableData(
                        sheet_name=t.sheet_name,
                        headers=list(t.headers),
                        rows=[list(r) for r in t.rows],
                        range_str=t.range_str,
                        formulas=dict(t.formulas),
                        cell_values=dict(t.cell_values),
                        page=t.page,
                        section=t.section,
                        source_id=source_id
                    )
                    for t in cached_doc.tables
                ],
                is_scanned=cached_doc.is_scanned,
                has_ocr_applied=cached_doc.has_ocr_applied,
                page_texts=dict(cached_doc.page_texts),
                page_images=dict(cached_doc.page_images),
                image_bytes=cached_doc.image_bytes,
                metadata=dict(cached_doc.metadata)
            )
            cloned_index = DocumentIndex(cloned_doc)
            self.active_documents[clean_file_id] = (cloned_doc, cloned_index)
            if session_id:
                self.attach_file_to_session(session_id, clean_file_id)

            timings["file_parse_ms"] = 0.0
            timings["index_build_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            timings["total_ms"] = timings["index_build_ms"]
            return cloned_doc, timings

        # 1. Detect File Format
        fmt, norm_mime, err = detect_file_type(file_bytes, filename=fname, mime_type=mime_type)
        if err:
            raise ValueError(f"File rejection: {err}")

        # 2. Parse by Format
        t_parse_start = time.perf_counter()
        if fmt == "pdf":
            parsed_doc = parse_pdf(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt in ("docx", "doc"):
            parsed_doc = parse_docx(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt in ("txt", "md"):
            parsed_doc = parse_text_or_markdown(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id, is_markdown=(fmt == "md"))
        elif fmt == "csv":
            parsed_doc = parse_csv(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt == "xlsx":
            parsed_doc = parse_xlsx(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt == "xls":
            parsed_doc = parse_xls(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt == "image":
            parsed_doc = parse_image(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        elif fmt == "pptx":
            parsed_doc = parse_presentation(file_bytes, filename=fname, file_id=clean_file_id, source_id=source_id)
        else:
            raise ValueError(f"Unsupported file format: {fmt}")

        parsed_doc.fingerprint = fingerprint
        parse_ms = round((time.perf_counter() - t_parse_start) * 1000.0, 2)

        # 3. Structure-Aware Chunking
        t_chunk_start = time.perf_counter()
        parsed_doc.chunks = chunk_document(parsed_doc)

        # 4. In-Memory Indexing
        doc_index = DocumentIndex(parsed_doc)
        index_ms = round((time.perf_counter() - t_chunk_start) * 1000.0, 2)

        # 5. Cache and Register
        global_document_cache.put(fingerprint, parsed_doc, doc_index)
        self.active_documents[clean_file_id] = (parsed_doc, doc_index)
        if session_id:
            self.attach_file_to_session(session_id, clean_file_id)

        timings["file_parse_ms"] = parse_ms
        timings["index_build_ms"] = index_ms
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return parsed_doc, timings

    def attach_file_to_session(self, session_id: str, file_id: str):
        """Maintains file context across multi-turn session queries."""
        if session_id not in self.session_files:
            self.session_files[session_id] = []
        if file_id not in self.session_files[session_id]:
            self.session_files[session_id].append(file_id)

    def get_session_files(self, session_id: str) -> List[str]:
        return self.session_files.get(session_id, [])

    def clear_session(self, session_id: str):
        if session_id in self.session_files:
            del self.session_files[session_id]

    def query_file(
        self,
        file_id: str,
        question: str,
        session_id: Optional[str] = None
    ) -> DocumentQAResult:
        """Queries a single file with targeted, question-directed retrieval."""
        return self.query_files(file_ids=[file_id], question=question, session_id=session_id)

    def query_files(
        self,
        file_ids: List[str],
        question: str,
        session_id: Optional[str] = None
    ) -> DocumentQAResult:
        """
        Coordinates question-directed retrieval and grounded answering across one or more files.
        """
        t_start = time.perf_counter()
        timings: Dict[str, float] = {
            "query_analysis_ms": 0.0,
            "retrieval_ms": 0.0,
            "table_query_ms": 0.0,
            "vision_ms": 0.0,
            "synthesis_ms": 0.0,
            "citation_validation_ms": 0.0,
            "total_ms": 0.0
        }

        # Resolve files
        valid_pairs: List[Tuple[ParsedDocument, DocumentIndex]] = []
        for f_id in file_ids:
            if f_id in self.active_documents:
                valid_pairs.append(self.active_documents[f_id])

        if not valid_pairs:
            return DocumentQAResult(
                status="error",
                answer="No active documents found to query.",
                error="Document not found or expired from session.",
                timings_ms=timings
            )

        # 1. Query Analysis
        t_qa = time.perf_counter()
        analysis = analyze_query(question, available_files_count=len(valid_pairs))
        timings["query_analysis_ms"] = round((time.perf_counter() - t_qa) * 1000.0, 2)

        # 2. FAST PATH A: Direct Cell Coordinate Lookup
        if analysis.target_cells:
            t_tbl = time.perf_counter()
            for sheet_hint, coord in analysis.target_cells:
                for doc, idx in valid_pairs:
                    cell_res = idx.lookup_cell(sheet_hint, coord)
                    if cell_res:
                        val, formula, tbl_data = cell_res
                        timings["table_query_ms"] = round((time.perf_counter() - t_tbl) * 1000.0, 2)
                        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                        answer = f"The value in **{tbl_data.sheet_name}!{coord}** is **{val}** [{doc.source_id}, {tbl_data.sheet_name}!{coord}]."
                        if formula:
                            answer += f" (Formula: `{formula}`)"
                        return DocumentQAResult(
                            status="success",
                            answer=answer,
                            citations=[{"source_id": doc.source_id, "sheet": tbl_data.sheet_name, "cell": coord, "valid": True}],
                            sources=[doc.to_dict()],
                            intent="DIRECT_LOOKUP",
                            deterministic=True,
                            timings_ms=timings,
                            metadata={"table": tbl_data.sheet_name, "cell": coord, "value": val, "formula": formula}
                        )

        # 3. FAST PATH B: Deterministic Table Operations (Growth / Min / Max / Negatives)
        if analysis.intent == QueryIntent.TABLE_QUERY:
            t_tbl = time.perf_counter()
            for doc, idx in valid_pairs:
                for tbl in doc.tables:
                    # Check growth comparison
                    if any(w in question.lower() for w in ["grew", "growth", "increase", "compare"]):
                        growth_res = execute_growth_comparison(tbl, question, source_id=doc.source_id)
                        if growth_res and growth_res.get("success"):
                            timings["table_query_ms"] = round((time.perf_counter() - t_tbl) * 1000.0, 2)
                            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                            return DocumentQAResult(
                                status="success",
                                answer=growth_res["answer"],
                                citations=[{"source_id": doc.source_id, "sheet": tbl.sheet_name, "valid": True}],
                                sources=[doc.to_dict()],
                                intent="TABLE_QUERY",
                                deterministic=True,
                                timings_ms=timings,
                                metadata={"winner": growth_res.get("winner"), "sheet": tbl.sheet_name}
                            )

                    # Check negative / loss filter
                    if any(w in question.lower() for w in ["negative", "loss", "deficit", "< 0"]):
                        neg_res = execute_negative_or_filter_query(tbl, question, source_id=doc.source_id)
                        if neg_res and neg_res.get("success"):
                            timings["table_query_ms"] = round((time.perf_counter() - t_tbl) * 1000.0, 2)
                            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                            return DocumentQAResult(
                                status="success",
                                answer=neg_res["answer"],
                                citations=[{"source_id": doc.source_id, "sheet": tbl.sheet_name, "valid": True}],
                                sources=[doc.to_dict()],
                                intent="TABLE_QUERY",
                                deterministic=True,
                                timings_ms=timings,
                                metadata={
                                    "rows": neg_res.get("rows"),
                                    "sheet": tbl.sheet_name,
                                    "LLM_used": False,
                                    "rows_total": neg_res.get("rows_total"),
                                    "rows_scanned": neg_res.get("rows_scanned"),
                                    "rows_selected": neg_res.get("rows_selected")
                                }
                            )

                    # Check top N ranking
                    if any(w in question.lower() for w in ["top", "highest", "lowest", "bottom", "rank", "best"]):
                        top_res = execute_top_n_query(tbl, question, source_id=doc.source_id)
                        if top_res and top_res.get("success"):
                            timings["table_query_ms"] = round((time.perf_counter() - t_tbl) * 1000.0, 2)
                            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                            return DocumentQAResult(
                                status="success",
                                answer=top_res["answer"],
                                citations=[{"source_id": doc.source_id, "sheet": tbl.sheet_name, "valid": True}],
                                sources=[doc.to_dict()],
                                intent="TABLE_QUERY",
                                deterministic=True,
                                timings_ms=timings,
                                metadata={
                                    "sheet": tbl.sheet_name,
                                    "LLM_used": False,
                                    "rows_total": top_res.get("rows_total"),
                                    "rows_scanned": top_res.get("rows_scanned"),
                                    "rows_selected": top_res.get("rows_selected")
                                }
                            )

                    # Check group-by aggregation
                    if any(w in question.lower() for w in ["average", "avg", "mean", "by "]):
                        agg_res = execute_group_aggregate_query(tbl, question, source_id=doc.source_id)
                        if agg_res and agg_res.get("success"):
                            timings["table_query_ms"] = round((time.perf_counter() - t_tbl) * 1000.0, 2)
                            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                            return DocumentQAResult(
                                status="success",
                                answer=agg_res["answer"],
                                citations=[{"source_id": doc.source_id, "sheet": tbl.sheet_name, "valid": True}],
                                sources=[doc.to_dict()],
                                intent="TABLE_QUERY",
                                deterministic=True,
                                timings_ms=timings,
                                metadata={
                                    "sheet": tbl.sheet_name,
                                    "LLM_used": False,
                                    "groups": list(agg_res.get("groups", {}).keys()),
                                    "rows_total": agg_res.get("rows_total"),
                                    "rows_scanned": agg_res.get("rows_scanned"),
                                    "rows_selected": agg_res.get("rows_selected")
                                }
                            )

        # 4. FAST PATH C: Image & Chart Vision Analysis
        if any(doc.file_type == "image" for doc, _ in valid_pairs):
            t_vis = time.perf_counter()
            for doc, _ in valid_pairs:
                if doc.file_type == "image" and doc.image_bytes:
                    is_chart = (analysis.intent == QueryIntent.CHART_QUERY) or any(
                        w in question.lower() for w in [
                            "chart", "graph", "plot", "bar", "line", "quarter",
                            "revenue", "axis", "trend", "highest", "lowest", "peak"
                        ]
                    )
                    vis_res = analyze_image_vision(doc.image_bytes, filename=doc.filename, user_question=question, is_chart_query=is_chart)
                    if vis_res.get("success"):
                        timings["vision_ms"] = round((time.perf_counter() - t_vis) * 1000.0, 2)
                        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                        cit_str = f"[{doc.source_id}, {doc.filename}]"
                        answer = f"{vis_res['text']} {cit_str}"
                        return DocumentQAResult(
                            status="success",
                            answer=answer,
                            citations=[{"source_id": doc.source_id, "filename": doc.filename, "valid": True}],
                            sources=[doc.to_dict()],
                            intent="CHART_QUERY" if is_chart else "IMAGE_QUERY",
                            deterministic=False,
                            timings_ms=timings,
                            metadata={"is_chart": is_chart}
                        )

        # 5. Targeted Content Retrieval
        t_ret = time.perf_counter()
        retriever = DocumentRetriever([idx for _, idx in valid_pairs])
        retrieved_chunks = retriever.retrieve(analysis)
        timings["retrieval_ms"] = round((time.perf_counter() - t_ret) * 1000.0, 2)

        # Check for scanned PDF fallback
        for doc, _ in valid_pairs:
            if doc.is_scanned and not doc.has_ocr_applied and not retrieved_chunks:
                if doc.page_images:
                    t_vis = time.perf_counter()
                    ocr_success = False
                    for p_num, img_bytes in doc.page_images.items():
                        vis_res = analyze_image_vision(
                            img_bytes,
                            filename=f"{doc.filename}_p{p_num}",
                            user_question="Transcribe all visible text on this page completely and accurately."
                        )
                        if vis_res.get("success") and vis_res.get("text"):
                            doc.page_texts[p_num] = vis_res["text"]
                            ocr_success = True
                    timings["vision_ms"] = round((time.perf_counter() - t_vis) * 1000.0, 2)
                    if ocr_success:
                        doc.has_ocr_applied = True
                        doc.chunks = chunk_document(doc)
                        new_idx = DocumentIndex(doc)
                        self.active_documents[doc.file_id] = (doc, new_idx)
                        valid_pairs = [(d, DocumentIndex(d)) if d.file_id == doc.file_id else (d, idx) for d, idx in valid_pairs]
                        retriever = DocumentRetriever([idx for _, idx in valid_pairs])
                        retrieved_chunks = retriever.retrieve(analysis)

                if not retrieved_chunks:
                    # Scanned PDF with no text: note explicitly
                    timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                    return DocumentQAResult(
                        status="partial",
                        answer=f"The uploaded document **{doc.filename}** appears to be a scanned PDF containing image data with little extractable text. Please submit a clearer searchable PDF or high-resolution image for OCR processing.",
                        citations=[],
                        sources=[doc.to_dict()],
                        intent=analysis.intent.value,
                        deterministic=True,
                        timings_ms=timings,
                        metadata={"is_scanned": True, "has_ocr_applied": doc.has_ocr_applied}
                    )

        if not retrieved_chunks:
            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            return DocumentQAResult(
                status="success",
                answer="I couldn't find that information in the uploaded material.",
                citations=[],
                sources=[doc.to_dict() for doc, _ in valid_pairs],
                intent=analysis.intent.value,
                deterministic=True,
                timings_ms=timings
            )

        # 6. Full Document Hierarchical Summarization
        if analysis.intent == QueryIntent.SUMMARY and len(retrieved_chunks) >= 6:
            t_syn = time.perf_counter()
            primary_doc = valid_pairs[0][0]
            summary_ans = hierarchical_summarize(primary_doc.filename, retrieved_chunks)
            timings["synthesis_ms"] = round((time.perf_counter() - t_syn) * 1000.0, 2)
            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            return DocumentQAResult(
                status="success",
                answer=summary_ans,
                citations=[{"source_id": primary_doc.source_id, "filename": primary_doc.filename, "valid": True}],
                sources=[primary_doc.to_dict()],
                chunks_used=[c.to_dict() for c in retrieved_chunks],
                intent="SUMMARY",
                deterministic=False,
                timings_ms=timings
            )

        # 7. Grounded Answer Generation
        t_syn = time.perf_counter()
        raw_answer = generate_grounded_answer(
            question=question,
            chunks=retrieved_chunks,
            is_summary=(analysis.intent in (QueryIntent.SUMMARY, QueryIntent.SECTION_SUMMARY))
        )
        timings["synthesis_ms"] = round((time.perf_counter() - t_syn) * 1000.0, 2)

        # 8. Citation Validation
        t_cit = time.perf_counter()
        validated_ans, citations_found = validate_citations(raw_answer, retrieved_chunks)
        timings["citation_validation_ms"] = round((time.perf_counter() - t_cit) * 1000.0, 2)
        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)

        return DocumentQAResult(
            status="success",
            answer=validated_ans,
            citations=citations_found,
            sources=[doc.to_dict() for doc, _ in valid_pairs],
            chunks_used=[c.to_dict() for c in retrieved_chunks],
            intent=analysis.intent.value,
            deterministic=False,
            timings_ms=timings,
            metadata={
                "chunks_retrieved": len(retrieved_chunks),
                "target_pages": analysis.target_pages,
                "target_sections": analysis.target_sections
            }
        )

    def summarize_file(self, file_id: str, session_id: Optional[str] = None) -> DocumentQAResult:
        """Executes a structured hierarchical summary of the file."""
        return self.query_file(file_id=file_id, question="Summarize this document and list key findings", session_id=session_id)


# Global Singleton Pipeline
document_pipeline = DocumentIntelligencePipeline()
