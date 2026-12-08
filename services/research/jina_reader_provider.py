"""
NEXUS Jina Reader Provider Module (Compatibility Re-export)
===========================================================
Re-exports consolidated Jina Reader provider client, text parser, exceptions,
and helpers from core.providers.jina_provider for research engine consumers.
"""

from core.providers.jina_provider import (
    JinaReaderProvider,
    jina_reader_provider,
    read_url,
    parse_jina_text_response,
    mask_credential,
    JinaError,
    JinaAuthError,
    JinaForbiddenError,
    JinaRateLimitError,
    JinaAPIError,
    JinaTimeoutError,
    JinaNetworkError,
    JinaResponseError,
)

__all__ = [
    "JinaReaderProvider",
    "jina_reader_provider",
    "read_url",
    "parse_jina_text_response",
    "mask_credential",
    "JinaError",
    "JinaAuthError",
    "JinaForbiddenError",
    "JinaRateLimitError",
    "JinaAPIError",
    "JinaTimeoutError",
    "JinaNetworkError",
    "JinaResponseError",
]
