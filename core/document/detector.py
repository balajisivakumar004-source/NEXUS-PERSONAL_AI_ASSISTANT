"""
NEXUS Document Intelligence Pipeline: Robust File Type Detection
================================================================
Combines file extension, MIME type, and binary magic-byte header inspection.
Accurately differentiates ZIP-based Office OpenXML formats (DOCX, XLSX, PPTX),
OLE2 Compound Document formats (DOC, XLS), image types, and text/CSV formats.
Gracefully validates size limits and rejects corrupted or unsupported files.
"""

import os
import io
import re
import csv
import zipfile
from typing import Tuple, Optional, Dict, Any

from core.document.types import MAX_FILE_SIZE_BYTES, MAX_FILE_SIZE_MB


SUPPORTED_EXTENSIONS = {
    "pdf": "pdf",
    "txt": "txt",
    "text": "txt",
    "log": "txt",
    "md": "md",
    "markdown": "md",
    "doc": "doc",
    "docx": "docx",
    "csv": "csv",
    "tsv": "csv",
    "xls": "xls",
    "xlsx": "xlsx",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "webp": "image",
    "bmp": "image",
    "pptx": "pptx",
    "ppt": "pptx"
}


def detect_file_type(
    file_bytes: bytes,
    filename: Optional[str] = None,
    mime_type: Optional[str] = None
) -> Tuple[str, str, Optional[str]]:
    """
    Robust multi-tiered file type detection.
    Returns:
        (detected_format, normalized_mime_type, error_message)
    Where detected_format is one of:
        'pdf', 'docx', 'doc', 'txt', 'md', 'csv', 'xls', 'xlsx', 'image', 'pptx'
    If validation fails or file is unsupported/corrupt, returns:
        ('unknown', '', error_message)
    """
    # 1. Size Validation
    if not file_bytes or len(file_bytes) == 0:
        return "unknown", "", "File is empty (0 bytes)."

    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        mb_size = round(len(file_bytes) / (1024 * 1024), 2)
        return "unknown", "", f"File exceeds maximum allowed size ({mb_size}MB > {MAX_FILE_SIZE_MB}MB limit)."

    ext = ""
    if filename and "." in filename:
        ext = filename.rsplit(".", 1)[-1].lower()

    mime = (mime_type or "").lower().strip()

    # 2. Magic Byte Header Inspection (Highest Precision)
    # PDF
    if file_bytes.startswith(b"%PDF"):
        return "pdf", "application/pdf", None

    # PNG
    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png", None

    # JPEG
    if len(file_bytes) > 3 and file_bytes[0] == 0xFF and file_bytes[1] == 0xD8 and file_bytes[2] == 0xFF:
        return "image", "image/jpeg", None

    # WEBP
    if file_bytes.startswith(b"RIFF") and len(file_bytes) >= 16 and b"WEBP" in file_bytes[:16]:
        return "image", "image/webp", None

    # BMP
    if file_bytes.startswith(b"BM"):
        return "image", "image/bmp", None

    # ZIP-based OpenXML formats: DOCX, XLSX, PPTX
    if file_bytes.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
                namelist = zf.namelist()
                # Check for Word
                if any(n.startswith("word/") for n in namelist):
                    return "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", None
                # Check for Excel
                if any(n.startswith("xl/") for n in namelist):
                    return "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", None
                # Check for PowerPoint
                if any(n.startswith("ppt/") for n in namelist):
                    return "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", None
                
                # Check [Content_Types].xml
                if "[Content_Types].xml" in namelist:
                    ct_xml = zf.read("[Content_Types].xml").decode("utf-8", errors="ignore").lower()
                    if "wordprocessingml" in ct_xml:
                        return "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", None
                    if "spreadsheetml" in ct_xml:
                        return "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", None
                    if "presentationml" in ct_xml:
                        return "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", None
        except Exception:
            # Corrupted ZIP
            return "unknown", "", "Corrupted ZIP/Office OpenXML container."

    # OLE2 Compound Document formats: DOC, XLS
    if file_bytes.startswith(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"):
        # Inspect binary byte signatures for Word vs Excel
        if b"Workbook" in file_bytes or b"Book" in file_bytes or ext in ["xls", "xla"]:
            return "xls", "application/vnd.ms-excel", None
        if b"WordDocument" in file_bytes or ext in ["doc", "dot"]:
            return "doc", "application/msword", None
        # Fallback to extension if present
        if ext == "xls":
            return "xls", "application/vnd.ms-excel", None
        if ext == "doc":
            return "doc", "application/msword", None
        return "doc", "application/msword", None

    # 3. Text / Markdown / CSV Inspection
    # Test UTF-8 / ASCII decode
    text_sample = None
    for enc in ["utf-8", "utf-8-sig", "latin-1", "cp1252"]:
        try:
            decoded = file_bytes[:16384].decode(enc)
            # Check for high null-byte density (binary masquerading as text)
            if decoded.count("\x00") > 5:
                continue
            text_sample = decoded
            break
        except UnicodeDecodeError:
            continue

    if text_sample is not None:
        # Check if CSV/TSV
        if ext in ["csv", "tsv"] or "csv" in mime:
            return "csv", "text/csv", None

        # Check if Markdown
        if ext in ["md", "markdown"] or "markdown" in mime:
            return "md", "text/markdown", None

        # Check content markers for markdown
        has_md_headers = bool(re.search(r"(?m)^#{1,6}\s+\S+", text_sample))
        has_md_tables = bool(re.search(r"\|[^\n]+\|[^\n]+\|\n\|[\s:-|]+\|", text_sample))
        if (has_md_headers or has_md_tables) and ext not in ["txt", "log"]:
            return "md", "text/markdown", None

        # Check CSV structure by sniffer heuristic
        if ext == "" and len(text_sample.splitlines()) > 2:
            try:
                sample_lines = "\n".join(text_sample.splitlines()[:5])
                dialect = csv.Sniffer().sniff(sample_lines, delimiters=",\t|;")
                if dialect.delimiter in [",", "\t", ";", "|"]:
                    # Ensure regular column count across sample lines
                    counts = [line.count(dialect.delimiter) for line in sample_lines.splitlines() if line.strip()]
                    if len(counts) >= 2 and len(set(counts)) == 1 and counts[0] >= 1:
                        return "csv", "text/csv", None
            except Exception:
                pass

        # Plain Text
        return "txt", "text/plain", None

    # 4. Fallback based on extension if supported
    if ext in SUPPORTED_EXTENSIONS:
        fmt = SUPPORTED_EXTENSIONS[ext]
        return fmt, mime or f"application/{fmt}", None

    return "unknown", mime, f"Unsupported or unrecognizable file format: '{filename or 'unknown'}'."
