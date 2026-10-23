"""
NEXUS Document Intelligence & Understanding Service
===================================================
Production-grade Document Intelligence Pipeline interface for NEXUS.
Integrates safe multi-format parsing, structure-aware chunking, in-memory
indexing, question-directed retrieval, deterministic table operations,
and grounded answering with validated citations.

Maintains 100% backward compatibility for all existing NEXUS endpoints and callers.
"""

import os
import re
import json
import time
import base64
from typing import Dict, Any, Optional, List, Tuple

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData,
    DocumentQAResult,
    FILE_QA_MAX_RETRIEVED_CHUNKS,
    FILE_QA_MAX_CONTEXT_CHARS
)
from core.document.pipeline import document_pipeline
from core.document.detector import detect_file_type as detect_pipeline_file_type


class DocumentService:
    """
    Advanced Document Intelligence & Understanding Service for NEXUS.
    Silently inspects and indexes user-provided files:
    PDF, TXT, MD, DOC, DOCX, CSV, XLS, XLSX, PNG, JPG, JPEG, WEBP, and PPTX.
    
    Principles:
    1. READ ONLY WHAT IS NEEDED: question-directed retrieval retrieves only the relevant pages/chunks.
    2. ANSWER ONLY WHAT WAS ASKED: concise, grounded explanations without unprompted essays.
    3. CITE EXACTLY WHERE IT CAME FROM: verified citations ([F1, p.4], [F2, Revenue!B14]).
    """

    ACK_MESSAGE = "Got it 😊 I've understood the file. Ask me anything about it."
    UNCLEAR_MESSAGE = "I'm not able to read that part clearly. If you send a clearer image, I'll take another look. 😊"

    def __init__(self):
        self.pipeline = document_pipeline
        # In-memory session tracking for backward compatibility
        self.session_documents: Dict[str, Dict[str, Any]] = {}
        # Multi-file tracking by conversation: conversation_id -> [file_id1, file_id2, ...]
        self.session_file_ids: Dict[str, List[str]] = {}

    def get_gemini_api_key(self) -> str:
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("LLM_API_KEY") or ""
        if not key:
            env_file = os.path.abspath(os.path.join(os.path.dirname(__file__), '../.env'))
            if os.path.exists(env_file):
                try:
                    with open(env_file, 'r', encoding='utf-8') as f:
                        for line in f:
                            line = line.strip()
                            if line and not line.startswith('#') and '=' in line:
                                k, v = line.split('=', 1)
                                if k.strip() in ['GEMINI_API_KEY', 'LLM_API_KEY'] and v.strip():
                                    key = v.strip()
                                    os.environ['GEMINI_API_KEY'] = key
                                    break
                except Exception:
                    pass
        return key

    def decode_file_bytes(self, file_data: Any) -> Tuple[bytes, str]:
        """
        Decodes base64 string, data URL, or bytes to raw bytes and MIME type.
        """
        if isinstance(file_data, bytes):
            return file_data, "application/octet-stream"

        mime_type = "application/octet-stream"
        clean_str = str(file_data or "").strip()
        if clean_str.startswith("data:"):
            match = re.match(r'data:([^;]+);base64,(.*)', clean_str, re.DOTALL)
            if match:
                mime_type = match.group(1).lower()
                clean_str = match.group(2)

        clean_str = re.sub(r'\s+', '', clean_str)
        raw_bytes = base64.b64decode(clean_str)
        return raw_bytes, mime_type

    def detect_file_type(self, file_name: Optional[str], mime_type: str, file_bytes: bytes) -> str:
        """
        Public file type detection helper.
        """
        fmt, _, _ = detect_pipeline_file_type(file_bytes, filename=file_name, mime_type=mime_type)
        return fmt

    def is_generic_upload_prompt(self, question: Optional[str]) -> bool:
        """
        Determines whether the incoming prompt is just an upload trigger/placeholder
        without an explicit question asked by the user.
        """
        if not question:
            return True
        q = question.strip().lower()
        if not q:
            return True

        generic_triggers = [
            "understand this file.",
            "understand this file",
            "understand this",
            "read this file",
            "read this image",
            "read this document",
            "upload",
            "uploaded",
            "file upload",
            "attached file",
            "attached document",
            "attached image",
            "[attached file",
            "[attached document",
            "[attached image",
            "[uploaded:",
            "here is a file",
            "here is an image",
            "here is my file",
            "analyze this file",
            "process this file",
            "file uploaded",
            "understand and explain"
        ]

        if any(q == g or q.startswith(g) for g in generic_triggers):
            words = re.findall(r'\w+', q)
            # If user included an actual question along with the upload
            if len(words) > 5 and any(w in words for w in ["what", "explain", "why", "how", "who", "which", "page", "resistor", "circuit", "table", "graph", "chart", "diagram", "read"]):
                return False
            return True

        return False

    def has_active_document(self, conversation_id: Optional[str] = None) -> bool:
        session_key = conversation_id or "default_session"
        files = self.session_file_ids.get(session_key, [])
        return bool(files or session_key in self.session_documents)

    def get_active_document(self, conversation_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        session_key = conversation_id or "default_session"
        return self.session_documents.get(session_key)

    def clear_session_document(self, conversation_id: Optional[str] = None):
        session_key = conversation_id or "default_session"
        if session_key in self.session_documents:
            del self.session_documents[session_key]
        if session_key in self.session_file_ids:
            del self.session_file_ids[session_key]
        self.pipeline.clear_session(session_key)

    def is_file_related_query(self, query: Optional[str], conversation_id: Optional[str] = None) -> bool:
        """
        Determines whether the user's message is asking about an attached or active document/image.
        """
        if not query:
            return True
        q = query.strip().lower()
        if not q:
            return True

        session_key = conversation_id or "default_session"
        has_active = self.has_active_document(session_key)

        file_phrases = [
            "this image", "that image", "the image", "uploaded image", "in that image", "in this image",
            "this file", "that file", "the file", "uploaded file", "this document", "that document",
            "the document", "in this document", "in that document", "in this file", "in that file",
            "this pdf", "that pdf", "the pdf", "this doc", "that doc", "what is in", "what is this",
            "summarize", "summary", "summarise", "what does it say", "explain it", "what is it about",
            "describe", "what is written", "read text", "extract text", "who is in this",
            "what is shown", "what is on page", "cat", "photo", "picture", "screenshot", "diagram", "chart",
            "table", "sheet", "revenue", "row", "column", "cell", "compare both", "between both files"
        ]

        if any(phrase in q for phrase in file_phrases):
            return True

        if has_active:
            referential_words = ["it", "this", "that", "these", "those", "here", "above", "shown", "content", "topic", "details", "page", "section"]
            words = set(re.findall(r'\b[a-z]+\b', q))
            if any(rw in words for rw in referential_words):
                return True
            if len(words) <= 8 and not any(cmd in words for cmd in ["weather", "temperature", "forecast", "news", "alarm", "call", "sms"]):
                return True

        return False

    def ingest_file(
        self,
        file_bytes: bytes,
        filename: Optional[str] = None,
        mime_type: Optional[str] = None,
        source_id: str = "F1",
        file_id: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> Tuple[ParsedDocument, Dict[str, float]]:
        """Direct file ingestion method."""
        return self.pipeline.ingest_file(
            file_bytes=file_bytes,
            filename=filename,
            mime_type=mime_type,
            source_id=source_id,
            file_id=file_id,
            session_id=session_id
        )

    def query_file(
        self,
        file_id: str,
        question: str,
        session_id: Optional[str] = None
    ) -> DocumentQAResult:
        """Direct file query method."""
        return self.pipeline.query_file(file_id=file_id, question=question, session_id=session_id)

    def query_files(
        self,
        file_ids: List[str],
        question: str,
        session_id: Optional[str] = None
    ) -> DocumentQAResult:
        """Direct multi-file query method."""
        return self.pipeline.query_files(file_ids=file_ids, question=question, session_id=session_id)

    def summarize_file(
        self,
        file_id: str,
        session_id: Optional[str] = None
    ) -> DocumentQAResult:
        """Direct file summarization method."""
        return self.pipeline.summarize_file(file_id=file_id, session_id=session_id)

    def process_file_query(
        self,
        file_data: Optional[Any] = None,
        file_name: Optional[str] = None,
        file_type: Optional[str] = None,
        user_question: Optional[str] = None,
        conversation_id: Optional[str] = None,
        file_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Master entry point for Document Intelligence:
        1. On file upload: Ingests, safe-parses, chunks, and indexes.
           - If prompt is generic upload: responds with ACK_MESSAGE and retains file in session.
           - If question was asked: performs question-directed retrieval and answers immediately.
        2. On follow-up questions: Retrieves from active session file(s) and answers.
        3. Supports single and multi-file contexts with verified citations.
        """
        session_key = conversation_id or "default_session"
        question_text = (user_question or "").strip()
        is_generic = self.is_generic_upload_prompt(question_text)

        # 1. Resolve raw bytes from VaultService or payload if new file passed
        raw_bytes = None
        detected_mime = "application/octet-stream"

        if file_id and not file_data:
            # Check if file_id is already loaded in pipeline active documents
            if file_id in self.pipeline.active_documents:
                pass  # Ready to query
            else:
                try:
                    from core.vault_service import vault_service
                    v_file = vault_service.get_file(file_id)
                    if v_file:
                        file_name = file_name or v_file.get("name")
                        detected_mime = v_file.get("mime_type") or detected_mime
                        v_path = vault_service._validate_safe_path(v_file["storage_filename"])
                        if os.path.exists(v_path):
                            with open(v_path, "rb") as vf:
                                raw_bytes = vf.read()
                except Exception as e:
                    print(f"[DocumentService] Vault lookup note: {e}")

        if raw_bytes is None and file_data:
            try:
                raw_bytes, detected_mime = self.decode_file_bytes(file_data)
            except Exception as e:
                return {
                    "success": False,
                    "error": f"Failed to decode file: {e}",
                    "reply": f"Sorry, I had trouble opening that file: {e}",
                    "has_content": False
                }

        # 2. Ingest New File if bytes provided
        if raw_bytes is not None:
            clean_name = file_name or "document"
            # Multi-file source ID allocation (F1, F2, F3...)
            existing_session_files = self.session_file_ids.get(session_key, [])
            source_num = len(existing_session_files) + 1
            src_id = f"F{source_num}"
            active_file_id = file_id or f"doc_{int(time.time())}_{source_num}"

            try:
                parsed_doc, ingest_timings = self.pipeline.ingest_file(
                    file_bytes=raw_bytes,
                    filename=clean_name,
                    mime_type=detected_mime,
                    source_id=src_id,
                    file_id=active_file_id,
                    session_id=session_key
                )
            except Exception as ex:
                return {
                    "success": False,
                    "error": str(ex),
                    "reply": f"Sorry, I could not process '{clean_name}': {ex}",
                    "has_content": False
                }

            # Update session tracking
            if session_key not in self.session_file_ids:
                self.session_file_ids[session_key] = []
            if active_file_id not in self.session_file_ids[session_key]:
                self.session_file_ids[session_key].append(active_file_id)

            # Store in session_documents for backward compatibility
            self.session_documents[session_key] = {
                "file_id": active_file_id,
                "source_id": src_id,
                "name": clean_name,
                "type": parsed_doc.file_type,
                "total_pages": parsed_doc.total_pages,
                "page_map": parsed_doc.page_texts,
                "chunks_count": len(parsed_doc.chunks),
                "is_scanned": parsed_doc.is_scanned
            }

            # If user just uploaded without an explicit question, acknowledge politely
            if is_generic or not question_text:
                return {
                    "success": True,
                    "reply": self.ACK_MESSAGE,
                    "file_name": clean_name,
                    "file_type": parsed_doc.file_type,
                    "file_id": active_file_id,
                    "source_id": src_id,
                    "pages": parsed_doc.total_pages,
                    "has_content": True,
                    "timings_ms": ingest_timings
                }

        # 3. Determine active files to query
        target_file_ids = []
        if file_id and file_id in self.pipeline.active_documents:
            target_file_ids = [file_id]
        elif session_key in self.session_file_ids and self.session_file_ids[session_key]:
            target_file_ids = self.session_file_ids[session_key]
        elif self.pipeline.active_documents:
            # Most recent file
            target_file_ids = [list(self.pipeline.active_documents.keys())[-1]]

        if not target_file_ids:
            return {
                "success": False,
                "error": "No active document in session.",
                "reply": "Please provide a file or document for me to understand.",
                "has_content": False
            }

        if is_generic or not question_text:
            return {
                "success": True,
                "reply": self.ACK_MESSAGE,
                "has_content": True
            }

        # 4. Dispatch Question to Pipeline
        qa_result = self.pipeline.query_files(
            file_ids=target_file_ids,
            question=question_text,
            session_id=session_key
        )

        primary_doc_info = self.session_documents.get(session_key, {})

        return {
            "success": qa_result.status == "success",
            "reply": qa_result.answer,
            "answer": qa_result.answer,
            "citations": qa_result.citations,
            "sources": qa_result.sources,
            "chunks_used": qa_result.chunks_used,
            "intent": qa_result.intent,
            "deterministic": qa_result.deterministic,
            "file_name": primary_doc_info.get("name", "document"),
            "file_type": primary_doc_info.get("type", "document"),
            "file_id": target_file_ids[0] if target_file_ids else None,
            "has_content": True,
            "timings_ms": qa_result.timings_ms,
            "metadata": qa_result.metadata,
            "error": qa_result.error
        }


# Global Singleton Instance
document_service = DocumentService()


# Module-level convenience functions for backward compatibility
def process_file_query(*args, **kwargs):
    return document_service.process_file_query(*args, **kwargs)

def has_active_document(*args, **kwargs):
    return document_service.has_active_document(*args, **kwargs)

def get_session_document(*args, **kwargs):
    return document_service.get_session_document(*args, **kwargs)

def clear_session_document(*args, **kwargs):
    return document_service.clear_session_document(*args, **kwargs)

def is_file_related_query(*args, **kwargs):
    return document_service.is_file_related_query(*args, **kwargs)
