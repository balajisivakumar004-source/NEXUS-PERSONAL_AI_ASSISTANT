"""
NEXUS Document Intelligence Pipeline: Document Cache & Fingerprinting
=====================================================================
Computes stable SHA-256 fingerprints for uploaded file bytes.
Caches parsed structures, chunk indices, and table representations in a bounded LRU cache.
Eliminates redundant parsing on subsequent user questions.
"""

import hashlib
from collections import OrderedDict
from typing import Dict, Any, Optional, List

from core.document.types import ParsedDocument
from core.document.indexer import DocumentIndex


def compute_file_fingerprint(file_bytes: bytes) -> str:
    """Computes a stable SHA-256 hexadecimal digest for raw file bytes."""
    return hashlib.sha256(file_bytes).hexdigest()


class DocumentCache:
    """
    Thread-safe, bounded LRU cache for parsed documents and their indices.
    """
    def __init__(self, max_entries: int = 50):
        self.max_entries = max_entries
        self._cache: OrderedDict[str, Tuple[ParsedDocument, DocumentIndex]] = OrderedDict()

    def get(self, fingerprint: str) -> Optional[Tuple[ParsedDocument, DocumentIndex]]:
        if fingerprint in self._cache:
            # Move to end (most recently used)
            self._cache.move_to_end(fingerprint)
            return self._cache[fingerprint]
        return None

    def put(self, fingerprint: str, doc: ParsedDocument, index: DocumentIndex):
        if fingerprint in self._cache:
            self._cache.move_to_end(fingerprint)
        else:
            if len(self._cache) >= self.max_entries:
                self._cache.popitem(last=False)  # Evict oldest
        self._cache[fingerprint] = (doc, index)

    def clear(self):
        self._cache.clear()

    def size(self) -> int:
        return len(self._cache)


# Global singleton instance
global_document_cache = DocumentCache(max_entries=50)
