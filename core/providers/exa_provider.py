"""
NEXUS Exa Provider Module
=========================
Consolidated provider integration for Exa Neural/Web Search API.
Designed for the NEXUS system with robust error handling, connection pooling,
standardized result normalization, cost tracking, and strict credential isolation.

Endpoint:
  - POST https://api.exa.ai/search

Environment:
  - EXA_API_KEY
"""

import os
import time
import logging
from typing import Dict, Any, Optional, List, Union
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
from core.providers.base import BaseSearchProvider

# Attempt to load dotenv if available (skipped in test mode)
if os.environ.get("NEXUS_TEST_MODE") != "1":
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

logger = logging.getLogger("nexus.providers.exa")


# =====================================================================
# CUSTOM EXCEPTIONS (Preserving full backwards compatibility)
# =====================================================================

class ExaError(BaseProviderError):
    """Base exception for all Exa provider errors."""
    pass


class ExaAuthError(ProviderAuthError, ExaError):
    """Raised when authentication fails (HTTP 401 / missing API key)."""
    pass


class ExaForbiddenError(ProviderForbiddenError, ExaError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class ExaRateLimitError(ProviderRateLimitError, ExaError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class ExaAPIError(ProviderAPIError, ExaError):
    """Raised when the Exa API returns a server error (HTTP 5xx) or general error body."""
    pass


class ExaTimeoutError(ProviderTimeoutError, ExaError):
    """Raised when a request to Exa times out."""
    pass


class ExaNetworkError(ProviderNetworkError, ExaError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class ExaResponseError(ProviderResponseError, ExaError):
    """Raised when the API returns malformed JSON or unexpected schema."""
    pass


EXA_ERROR_CLASSES = {
    "auth": ExaAuthError,
    "forbidden": ExaForbiddenError,
    "rate_limit": ExaRateLimitError,
    "api": ExaAPIError,
    "timeout": ExaTimeoutError,
    "network": ExaNetworkError,
    "response": ExaResponseError,
}


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_credential(key: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """
    Safely masks an API key for logs and debug output without leaking secrets.
    Example: 'd481978f-b31e-46ba-9ff9-b1dba37bdc25' -> 'd481...dc25'
    """
    return mask_provider_credential(key, visible_prefix=visible_prefix, visible_suffix=visible_suffix)


# =====================================================================
# EXA PROVIDER IMPLEMENTATION
# =====================================================================

class ExaProvider(BaseSearchProvider):
    """
    High-reliability provider client for Exa Search API.
    Provides connection pooling, request validation, standardized normalization,
    and cost telemetry preservation.
    """

    DEFAULT_BASE_URL = "https://api.exa.ai"
    DEFAULT_TIMEOUT = 25

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None
    ):
        self._api_key = api_key
        self.base_url = (base_url or os.environ.get("EXA_BASE_URL") or self.DEFAULT_BASE_URL).rstrip('/')
        self.timeout = int(timeout or self.DEFAULT_TIMEOUT)

        self._client = BaseHTTPClient(
            base_url=self.base_url,
            timeout=float(self.timeout),
            pool_connections=10,
            pool_maxsize=20,
            max_retries=0,
            provider_name="exa"
        )

        # Telemetry & Diagnostics
        self.last_cost_dollars: Optional[Dict[str, Any]] = None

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

    @property
    def total_requests(self) -> int:
        return self._client.total_requests

    @property
    def total_successes(self) -> int:
        return self._client.total_successes

    @property
    def total_failures(self) -> int:
        return self._client.total_failures

    def _get_api_key(self) -> str:
        """Resolves the active API key or raises ExaAuthError."""
        key = self._api_key or os.environ.get("EXA_API_KEY")
        if not key or not str(key).strip():
            raise ExaAuthError(
                "EXA_API_KEY is not configured. Set the environment variable 'EXA_API_KEY' or pass api_key to the provider."
            )
        return str(key).strip()

    def is_available(self) -> bool:
        """Returns True if an API key is present in configuration or environment."""
        try:
            k = self._get_api_key()
            return bool(k and len(k) > 5)
        except ExaAuthError:
            return False

    def health_check(self) -> Dict[str, Any]:
        """Performs a safe health check without leaking secrets."""
        if not self.is_available():
            return {"status": "unconfigured", "message": "EXA_API_KEY not configured"}
        return {"status": "configured", "provider": "exa"}

    def reload_config(self, api_key: Optional[str] = None):
        """Reloads active configuration and closes existing session."""
        if api_key is not None:
            self._api_key = api_key.strip()
        else:
            self._api_key = os.environ.get("EXA_API_KEY", "").strip()
        self._client.close()

    def _get_session(self) -> requests.Session:
        """Returns a thread-safe pooled requests.Session with exponential backoff retries."""
        return self._client._get_session()

    def _build_headers(self) -> Dict[str, str]:
        """Builds standard Exa request headers with authentication."""
        api_key = self._get_api_key()
        return {
            "x-api-key": api_key,
            "Content-Type": "application/json",
            "User-Agent": "NEXUS-AI-Assistant/2.4.0 (ResearchEngine/Exa)"
        }

    def _handle_response_error(self, response: requests.Response) -> None:
        """Parses error responses and raises structured Exa exceptions without leaking secrets."""
        self._client.handle_response_error(
            response=response,
            provider_name="exa",
            error_classes=EXA_ERROR_CLASSES
        )

    def _execute_request(
        self,
        method: str,
        endpoint: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[Union[float, int, tuple]] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """Executes an HTTP request against the Exa API with timing and structured exception mapping."""
        headers = self._build_headers()
        data = self._client.execute_request(
            method=method,
            endpoint_or_url=endpoint,
            headers=headers,
            payload=payload,
            timeout=timeout if timeout is not None else self.timeout,
            provider_name="exa",
            error_classes=EXA_ERROR_CLASSES,
            raw_text=False,
            deadline=deadline,
            request_id=request_id,
            mutate_state=mutate_state
        )
        return data  # type: ignore

    # =================================================================
    # SEARCH WEB (Research Engine Schema)
    # =================================================================

    def search_web(
        self,
        query: str,
        max_results: int = 5,
        timeout: Optional[Union[float, int, tuple]] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Performs web search via Exa Search API (POST /search).

        Args:
            query: The search query string (must be non-empty).
            max_results: Maximum number of results to return (range 1-25, default 5).
            timeout: Optional custom timeout in seconds.

        Returns:
            Normalized dictionary containing results matching the NEXUS Research Engine schema.
        """
        if not query or not isinstance(query, str) or not query.strip():
            raise ValueError("Search query must be a non-empty string.")

        safe_query = query.strip()
        safe_max_results = max(1, min(int(max_results), 25))

        payload = {
            "query": safe_query,
            "numResults": safe_max_results
        }

        data = self._execute_request(
            method="POST",
            endpoint="/search",
            payload=payload,
            timeout=timeout,
            deadline=deadline,
            request_id=request_id,
            mutate_state=mutate_state
        )

        raw_results = data.get("results", [])
        normalized_results = []

        if isinstance(raw_results, list):
            for item in raw_results:
                if not isinstance(item, dict):
                    continue

                raw_url = (item.get("url") or item.get("id") or "").strip()
                if not raw_url:
                    continue

                # URL Validation: must be valid http or https
                parsed = urlparse(raw_url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    continue

                domain = parsed.netloc.replace("www.", "").lower()
                title = (item.get("title") or "").strip()
                if not title:
                    title = domain or raw_url

                # Exa basic search does not return snippet/text unless contents requested; preserve empty/null safely
                raw_snippet = item.get("snippet") or item.get("text") or item.get("highlight")
                snippet = raw_snippet.strip() if (isinstance(raw_snippet, str) and raw_snippet.strip()) else None

                published_date = item.get("publishedDate") or item.get("published_date")
                author = item.get("author")
                item_id = item.get("id")
                score = item.get("score")

                normalized_results.append({
                    "title": title,
                    "url": raw_url,
                    "snippet": snippet,
                    "source": domain or (author or "exa"),
                    "published_date": published_date,
                    "publishedDate": published_date,
                    "query": safe_query,
                    "provider": "exa",
                    "author": author,
                    "id": item_id,
                    "score": score
                })

        cost_dollars = data.get("costDollars") or data.get("cost_dollars")
        if cost_dollars and isinstance(cost_dollars, dict):
            self.last_cost_dollars = cost_dollars

        request_id = data.get("requestId") or data.get("request_id")

        return {
            "success": True,
            "provider": "exa",
            "query": safe_query,
            "results": normalized_results,
            "count": len(normalized_results),
            "cost_dollars": cost_dollars,
            "costDollars": cost_dollars,
            "request_id": request_id,
            "requestId": request_id
        }

    # =================================================================
    # SEARCH (BaseSearchProvider Schema)
    # =================================================================

    def search(self, query: str, max_results: int = 4, timeout: Optional[float] = None, **kwargs) -> Dict[str, Any]:
        """
        Executes search and returns normalized result structure compatible with BaseSearchProvider.
        """
        t_start = time.perf_counter()
        clean_query = (query or "").strip()

        if not self.is_available():
            return {
                "provider": "exa",
                "success": False,
                "status": "NOT_CONFIGURED",
                "query": clean_query,
                "results": [],
                "error": "EXA_API_KEY is not configured.",
                "latency_ms": 0.0,
                "attempts": 0
            }

        try:
            req_to = timeout if timeout is not None else self.timeout
            res = self.search_web(
                query=clean_query,
                max_results=max_results,
                timeout=req_to,
                deadline=kwargs.get("deadline"),
                request_id=kwargs.get("request_id"),
                mutate_state=kwargs.get("mutate_state", True)
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)

            formatted = []
            for item in res.get("results", [])[:max_results]:
                formatted.append({
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "domain": item.get("source", ""),
                    "published_date": item.get("published_date"),
                    "content": item.get("snippet") or "",
                    "score": item.get("score") if item.get("score") is not None else 0.90
                })

            return {
                "provider": "exa",
                "success": True,
                "status": "SEARCH_SUCCESS",
                "query": clean_query,
                "results": formatted,
                "latency_ms": elapsed_ms,
                "attempts": 1
            }

        except ExaTimeoutError as te:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "provider": "exa",
                "success": False,
                "status": "SEARCH_TIMEOUT",
                "query": clean_query,
                "results": [],
                "error": str(te),
                "latency_ms": elapsed_ms,
                "attempts": 1
            }
        except ExaError as ee:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "provider": "exa",
                "success": False,
                "status": "SEARCH_PROVIDER_ERROR",
                "status_code": ee.status_code,
                "query": clean_query,
                "results": [],
                "error": str(ee),
                "latency_ms": elapsed_ms,
                "attempts": 1
            }
        except Exception as ex:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "provider": "exa",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "error": f"Exa error: {str(ex)[:100]}",
                "latency_ms": elapsed_ms,
                "attempts": 1
            }

    def __repr__(self) -> str:
        masked_key = mask_credential(self._api_key or os.environ.get("EXA_API_KEY"))
        return f"<ExaProvider base_url='{self.base_url}' api_key='{masked_key}' timeout={self.timeout}>"


# =====================================================================
# SINGLETON INSTANCE & CONVENIENCE EXPORTS
# =====================================================================

exa_provider = ExaProvider()


def get_provider() -> ExaProvider:
    """Returns the shared ExaProvider singleton instance."""
    return exa_provider


def search_web(
    query: str,
    max_results: int = 5,
    timeout: Optional[int] = None
) -> Dict[str, Any]:
    """Convenience functional wrapper for exa_provider.search_web."""
    return exa_provider.search_web(
        query=query,
        max_results=max_results,
        timeout=timeout
    )
