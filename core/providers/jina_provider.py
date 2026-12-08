"""
NEXUS Jina Reader Provider Module
=================================
Consolidated extraction fallback provider using Jina Reader API (https://r.jina.ai/).
Converts web pages into clean Markdown when primary page extraction fails.
Strictly used as an EXTRACTION FALLBACK ONLY (never for search routing).

Endpoint:
  - GET https://r.jina.ai/<target-url>

Headers:
  - Authorization: Bearer JINA_API_KEY
  - Accept: text/plain

Environment:
  - JINA_API_KEY (read server-side only, never leaked or printed)
"""

import os
import re
import time
import logging
from typing import Dict, Any, Optional, List, Tuple, Union
from urllib.parse import urlparse

import requests

from core.providers.client_base import (
    BaseHTTPClient,
    BaseProviderError,
    ProviderAuthError,
    ProviderForbiddenError,
    ProviderRateLimitError,
    ProviderAPIError,
    ProviderTimeoutError,
    ProviderNetworkError,
    ProviderResponseError,
    mask_provider_credential,
)

# Attempt to load dotenv if available (skipped in test mode)
if os.environ.get("NEXUS_TEST_MODE") != "1":
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

logger = logging.getLogger("nexus.providers.jina")


# =====================================================================
# CUSTOM EXCEPTIONS (Preserving backwards compatibility)
# =====================================================================

class JinaError(BaseProviderError):
    """Base exception for all Jina Reader provider errors."""
    pass


class JinaAuthError(ProviderAuthError, JinaError):
    """Raised when authentication fails (HTTP 401 / missing API key)."""
    pass


class JinaForbiddenError(ProviderForbiddenError, JinaError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class JinaRateLimitError(ProviderRateLimitError, JinaError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class JinaAPIError(ProviderAPIError, JinaError):
    """Raised when the Jina API returns a server error (HTTP 5xx) or general error body."""
    pass


class JinaTimeoutError(ProviderTimeoutError, JinaError):
    """Raised when a request to Jina Reader times out."""
    pass


class JinaNetworkError(ProviderNetworkError, JinaError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class JinaResponseError(ProviderResponseError, JinaError):
    """Raised when the response is empty or malformed."""
    pass


JINA_ERROR_CLASSES = {
    "auth": JinaAuthError,
    "forbidden": JinaForbiddenError,
    "rate_limit": JinaRateLimitError,
    "api": JinaAPIError,
    "timeout": JinaTimeoutError,
    "network": JinaNetworkError,
    "response": JinaResponseError,
}


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_credential(key: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """
    Safely masks an API key for logs and debug output without leaking secrets.
    Example: 'jina_7ef128...' -> 'jina...ef12'
    """
    if not key or not isinstance(key, str):
        return "<NOT_SET>"
    key_str = key.strip()
    if len(key_str) <= (visible_prefix + visible_suffix):
        return "***"
    return f"{key_str[:visible_prefix]}...{key_str[-visible_suffix:]}"


# =====================================================================
# JINA RESPONSE PARSER
# =====================================================================

def parse_jina_text_response(raw_text: str, target_url: str) -> Dict[str, Any]:
    """
    Conservatively parses Jina Reader plain-text response header fields:
      Title: ...
      URL Source: ...
      Published Time: ...
      Markdown Content:
      <body content>

    Returns a dict with parsed metadata and the isolated page body content.
    If parsing does not match header structure, the raw text is preserved safely as content.
    """
    if not raw_text or not isinstance(raw_text, str):
        return {
            "title": None,
            "url_source": target_url,
            "extracted_published_date": None,
            "content": ""
        }

    text = raw_text.strip()
    title: Optional[str] = None
    url_source: Optional[str] = target_url
    extracted_published_date: Optional[str] = None
    body_content: str = text

    # Check for Markdown Content: separator
    md_split = re.split(r'(?i)\n(?:Markdown Content|MarkdownContent):\s*\n?', text, maxsplit=1)
    if len(md_split) == 2:
        header_part = md_split[0]
        body_content = md_split[1].strip()

        # Parse header fields
        for line in header_part.split('\n'):
            line_str = line.strip()
            if not line_str:
                continue

            title_m = re.match(r'(?i)^Title:\s*(.+)$', line_str)
            if title_m:
                title = title_m.group(1).strip()
                continue

            url_m = re.match(r'(?i)^URL Source:\s*(.+)$', line_str)
            if url_m:
                url_source = url_m.group(1).strip()
                continue

            pub_m = re.match(r'(?i)^Published Time:\s*(.+)$', line_str)
            if pub_m:
                extracted_published_date = pub_m.group(1).strip()
                continue
    else:
        # Check individual header patterns at beginning of text if no explicit Markdown Content header
        lines = text.split('\n')
        consumed_idx = 0
        for idx, line in enumerate(lines[:10]):
            line_str = line.strip()
            if not line_str:
                consumed_idx = idx + 1
                continue
            title_m = re.match(r'(?i)^Title:\s*(.+)$', line_str)
            if title_m:
                title = title_m.group(1).strip()
                consumed_idx = idx + 1
                continue
            url_m = re.match(r'(?i)^URL Source:\s*(.+)$', line_str)
            if url_m:
                url_source = url_m.group(1).strip()
                consumed_idx = idx + 1
                continue
            pub_m = re.match(r'(?i)^Published Time:\s*(.+)$', line_str)
            if pub_m:
                extracted_published_date = pub_m.group(1).strip()
                consumed_idx = idx + 1
                continue
            if consumed_idx > 0:
                break

        if consumed_idx > 0:
            body_content = '\n'.join(lines[consumed_idx:]).strip()

    return {
        "title": title,
        "url_source": url_source or target_url,
        "extracted_published_date": extracted_published_date,
        "content": body_content
    }


# =====================================================================
# JINA READER PROVIDER CLASS
# =====================================================================

class JinaReaderProvider:
    """
    NEXUS Provider for Jina Reader API (https://r.jina.ai/).
    Used exclusively as an extraction fallback when primary page fetching fails.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = "https://r.jina.ai",
        timeout: int = 30
    ):
        self._explicit_api_key = api_key
        self.base_url = (base_url or "https://r.jina.ai").rstrip("/")
        self.timeout = max(5, int(timeout))

        self._client = BaseHTTPClient(
            base_url=self.base_url,
            timeout=float(self.timeout),
            pool_connections=10,
            pool_maxsize=20,
            max_retries=2,
            provider_name="jina"
        )
        self._deadline_client = BaseHTTPClient(
            base_url=self.base_url,
            timeout=float(self.timeout),
            pool_connections=10,
            pool_maxsize=20,
            max_retries=0,
            provider_name="jina"
        )

    @property
    def total_requests(self) -> int:
        return self._client.total_requests

    @total_requests.setter
    def total_requests(self, val: int):
        self._client.total_requests = val

    @property
    def total_successes(self) -> int:
        return self._client.total_successes

    @total_successes.setter
    def total_successes(self, val: int):
        self._client.total_successes = val

    @property
    def total_failures(self) -> int:
        return self._client.total_failures

    @total_failures.setter
    def total_failures(self, val: int):
        self._client.total_failures = val

    @property
    def last_latency_ms(self) -> Optional[float]:
        return self._client.last_latency_ms

    @last_latency_ms.setter
    def last_latency_ms(self, val: Optional[float]):
        self._client.last_latency_ms = val

    @property
    def last_success_time(self) -> Optional[float]:
        return self._client.last_success_time

    @last_success_time.setter
    def last_success_time(self, val: Optional[float]):
        self._client.last_success_time = val

    @property
    def last_error(self) -> Optional[str]:
        return self._client.last_error

    @last_error.setter
    def last_error(self, val: Optional[str]):
        self._client.last_error = val

    def get_api_key(self) -> Optional[str]:
        """Resolves JINA_API_KEY securely from constructor or environment."""
        if self._explicit_api_key and self._explicit_api_key.strip():
            return self._explicit_api_key.strip()
        return os.getenv("JINA_API_KEY", "").strip() or None

    def is_configured(self) -> bool:
        """Returns True if a valid JINA_API_KEY is available."""
        key = self.get_api_key()
        return bool(key and len(key) > 5)

    def is_available(self) -> bool:
        """Alias for is_configured for provider consistency."""
        return self.is_configured()

    def reload_config(self, api_key: Optional[str] = None):
        """Reloads active configuration and closes existing session."""
        if api_key is not None:
            self._explicit_api_key = api_key.strip()
        else:
            self._explicit_api_key = None
        self._client.close()
        self._deadline_client.close()

    def _get_session(self) -> requests.Session:
        """Returns thread-safe pooled requests.Session."""
        return self._client._get_session()

    def _build_headers(self) -> Dict[str, str]:
        """Builds HTTP headers with server-side bearer authentication."""
        key = self.get_api_key()
        if not key:
            raise JinaAuthError("JINA_API_KEY is not configured in the backend environment.")
        return {
            "Authorization": f"Bearer {key}",
            "Accept": "text/plain",
            "User-Agent": "NEXUS-Research-Engine/2.4 (Deep-Research-Fallback)"
        }

    # -----------------------------------------------------------------
    # READ SINGLE URL
    # -----------------------------------------------------------------
    def read_url(
        self,
        url: str,
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Fetches and extracts Markdown content from a target URL via Jina Reader.

        Args:
            url: The web page URL to read (must be valid http/https string).
            timeout: Optional custom timeout in seconds (default 30s).

        Returns:
            Normalized dictionary compatible with NEXUS Research Engine.
        """
        if not url or not isinstance(url, str) or not url.strip():
            self._client.total_requests += 1
            self._client.total_failures += 1
            self._client.last_error = "Target URL must be a non-empty string."
            return {
                "success": False,
                "url": url or "",
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": "Target URL must be a non-empty string.",
                "extractor": "jina",
                "status_code": None
            }

        safe_url = url.strip()
        parsed = urlparse(safe_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            self._client.total_requests += 1
            self._client.total_failures += 1
            self._client.last_error = f"Invalid URL scheme or netloc: {safe_url}"
            return {
                "success": False,
                "url": safe_url,
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": f"Invalid URL scheme or netloc: {safe_url}",
                "extractor": "jina",
                "status_code": None
            }

        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Request {request_id} canceled before Jina fetch.")

        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return {
                    "success": False,
                    "url": safe_url,
                    "title": None,
                    "content": "",
                    "published_date": None,
                    "extracted_published_date": None,
                    "error": f"Jina fetch deadline expired (rem={rem:.3f}s <= 0.0s).",
                    "extractor": "jina",
                    "status_code": None
                }

        req_timeout = timeout if timeout is not None else float(self.timeout)
        jina_endpoint = f"{self.base_url}/{safe_url}"

        try:
            headers = self._build_headers()
        except JinaAuthError as ae:
            self._client.total_requests += 1
            self._client.total_failures += 1
            self._client.last_error = str(ae)
            return {
                "success": False,
                "url": safe_url,
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": str(ae),
                "extractor": "jina",
                "status_code": 401
            }

        try:
            active_client = self._deadline_client if deadline is not None else self._client
            raw_text = active_client.execute_request(
                method="GET",
                endpoint_or_url=jina_endpoint,
                headers=headers,
                timeout=req_timeout,
                provider_name="jina",
                error_classes=JINA_ERROR_CLASSES,
                raw_text=True,
                deadline=deadline,
                request_id=request_id
            )
            raw_text = str(raw_text)

            if len(raw_text.strip()) < 30:
                self._client.total_failures += 1
                self._client.last_error = "Empty or unusable content returned from Jina Reader."
                return {
                    "success": False,
                    "url": safe_url,
                    "title": None,
                    "content": "",
                    "published_date": None,
                    "extracted_published_date": None,
                    "error": "Empty or unusable content returned from Jina Reader.",
                    "extractor": "jina",
                    "status_code": 200
                }

            parsed_data = parse_jina_text_response(raw_text, safe_url)
            body_content = parsed_data.get("content", "")

            if len(body_content.strip()) < 30:
                self._client.total_failures += 1
                self._client.last_error = "Extracted body content too short or empty."
                return {
                    "success": False,
                    "url": safe_url,
                    "title": parsed_data.get("title"),
                    "content": "",
                    "published_date": None,
                    "extracted_published_date": parsed_data.get("extracted_published_date"),
                    "error": "Extracted body content too short or empty.",
                    "extractor": "jina",
                    "status_code": 200
                }

            return {
                "success": True,
                "url": safe_url,
                "title": parsed_data.get("title"),
                "content": body_content,
                "published_date": None,
                "extracted_published_date": parsed_data.get("extracted_published_date"),
                "error": None,
                "extractor": "jina",
                "status_code": 200
            }

        except JinaTimeoutError:
            return {
                "success": False,
                "url": safe_url,
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": f"Jina request timed out after {req_timeout}s",
                "extractor": "jina",
                "status_code": 408
            }
        except JinaError as je:
            return {
                "success": False,
                "url": safe_url,
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": str(je),
                "extractor": "jina",
                "status_code": je.status_code
            }
        except Exception as ex:
            return {
                "success": False,
                "url": safe_url,
                "title": None,
                "content": "",
                "published_date": None,
                "extracted_published_date": None,
                "error": f"Unexpected error: {str(ex)[:120]}",
                "extractor": "jina",
                "status_code": None
            }

    # -----------------------------------------------------------------
    # READ MULTIPLE URLS (CONCURRENT)
    # -----------------------------------------------------------------
    def read_urls(
        self,
        urls: List[str],
        timeout: Optional[int] = None,
        max_workers: int = 4
    ) -> List[Dict[str, Any]]:
        """Fetches and extracts multiple URLs in parallel using ThreadPoolExecutor."""
        if not urls:
            return []

        from concurrent.futures import ThreadPoolExecutor, as_completed

        results_map: Dict[str, Dict[str, Any]] = {}
        workers = max(1, min(len(urls), max_workers))

        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_url = {
                executor.submit(self.read_url, u, timeout): u
                for u in urls
            }
            for future in as_completed(future_to_url):
                target_u = future_to_url[future]
                try:
                    res = future.result()
                    results_map[target_u] = res
                except Exception as ex:
                    results_map[target_u] = {
                        "success": False,
                        "url": target_u,
                        "title": None,
                        "content": "",
                        "published_date": None,
                        "extracted_published_date": None,
                        "error": str(ex),
                        "extractor": "jina",
                        "status_code": None
                    }

        return [results_map.get(u) or self.read_url(u) for u in urls]

    # -----------------------------------------------------------------
    # STATUS & TELEMETRY
    # -----------------------------------------------------------------
    def get_status(self) -> Dict[str, Any]:
        """Returns provider health and telemetry status without leaking secrets."""
        key = self.get_api_key()
        return {
            "provider": "jina_reader",
            "configured": bool(key),
            "api_key_masked": mask_credential(key),
            "base_url": self.base_url,
            "timeout": self.timeout,
            "total_requests": self.total_requests,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
            "last_latency_ms": self.last_latency_ms,
            "last_error": self.last_error,
            "last_success_time": self.last_success_time
        }


# =====================================================================
# GLOBAL SINGLETON & CONVENIENCE WRAPPER
# =====================================================================

jina_reader_provider = JinaReaderProvider()


def read_url(
    url: str,
    timeout: Optional[int] = None,
    provider: Optional[JinaReaderProvider] = None
) -> Dict[str, Any]:
    """Convenience function to extract page content via Jina Reader."""
    active = provider or jina_reader_provider
    return active.read_url(url=url, timeout=timeout)
