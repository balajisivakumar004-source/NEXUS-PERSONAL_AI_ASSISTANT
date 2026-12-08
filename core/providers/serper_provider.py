"""
NEXUS Serper Search Provider Module
====================================
Consolidated provider integration for Google Serper API.
Supports both BaseSearchProvider contract (for multi-search routing)
and Research Engine contract (for deep and quick research engines).

Endpoints:
  - POST https://google.serper.dev/search

Environment:
  - SERPER_API_KEY
  - SERPER_BASE_URL (optional)
"""

import os
import re
import json
import time
import logging
import threading
from typing import Dict, Any, Optional, List, Union
from urllib.parse import urlparse

import requests

from core.providers.base import BaseSearchProvider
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

logger = logging.getLogger("nexus.providers.serper")


# =====================================================================
# CUSTOM EXCEPTIONS (Preserving full backwards compatibility)
# =====================================================================

class SerperError(BaseProviderError):
    """Base exception for all Serper provider errors."""
    pass


class SerperAuthError(ProviderAuthError, SerperError):
    """Raised when authentication fails (HTTP 401 / missing API key)."""
    pass


class SerperForbiddenError(ProviderForbiddenError, SerperError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class SerperRateLimitError(ProviderRateLimitError, SerperError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class SerperAPIError(ProviderAPIError, SerperError):
    """Raised when the Serper API returns a server error (HTTP 5xx) or general error body."""
    pass


class SerperTimeoutError(ProviderTimeoutError, SerperError):
    """Raised when a request to Serper times out."""
    pass


class SerperNetworkError(ProviderNetworkError, SerperError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class SerperResponseError(ProviderResponseError, SerperError):
    """Raised when the API returns malformed JSON or unexpected schema."""
    pass


SERPER_ERROR_CLASSES = {
    "auth": SerperAuthError,
    "forbidden": SerperForbiddenError,
    "rate_limit": SerperRateLimitError,
    "api": SerperAPIError,
    "timeout": SerperTimeoutError,
    "network": SerperNetworkError,
    "response": SerperResponseError,
}


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_credential(key: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """
    Safely masks an API key for logs and debug output without leaking secrets.
    Example: '63e84447a5507b8cca9987aed3960fef5133e78b' -> '63e8...e78b'
    """
    return mask_provider_credential(key, visible_prefix=visible_prefix, visible_suffix=visible_suffix)


# =====================================================================
# CONSOLIDATED SERPER PROVIDER IMPLEMENTATION
# =====================================================================

class SerperProvider(BaseSearchProvider):
    """
    High-reliability consolidated provider client for Google Serper API.
    Satisfies both BaseSearchProvider (search router) and Research Engine schemas.
    """

    ENDPOINT = "https://google.serper.dev/search"
    DEFAULT_BASE_URL = "https://google.serper.dev"
    DEFAULT_TIMEOUT = 25

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None
    ):
        self.api_key = api_key.strip() if api_key is not None else os.environ.get("SERPER_API_KEY", "").strip()
        self._api_key = self.api_key  # Research Engine compatibility
        self.base_url = (base_url or os.environ.get("SERPER_BASE_URL") or self.DEFAULT_BASE_URL).rstrip('/')
        self.timeout = int(timeout or self.DEFAULT_TIMEOUT)

        self._client = BaseHTTPClient(
            base_url=self.base_url,
            timeout=float(self.timeout),
            pool_connections=10,
            pool_maxsize=20,
            max_retries=0,
            provider_name="serper"
        )

        self.last_credits: Optional[int] = None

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
        """Resolves active API key or raises SerperAuthError."""
        key = self.api_key if self.api_key is not None else os.environ.get("SERPER_API_KEY", "")
        if not key or not str(key).strip():
            raise SerperAuthError(
                "SERPER_API_KEY is not configured. Set the environment variable 'SERPER_API_KEY' or pass api_key to the provider."
            )
        return str(key).strip()

    def is_available(self) -> bool:
        """Returns True if an API key is present and configured."""
        try:
            k = self._get_api_key()
            return bool(k and not k.startswith("YOUR_") and len(k) > 5)
        except SerperAuthError:
            return False

    def is_configured(self) -> bool:
        """Alias for is_available for consistency across providers."""
        return self.is_available()

    def health_check(self) -> Dict[str, Any]:
        """Performs a safe active or passive health check."""
        if not self.is_available():
            return {"status": "unconfigured", "message": "SERPER_API_KEY not configured"}
        return {"status": "configured", "provider": "serper"}

    def reload_config(self, api_key: Optional[str] = None):
        """Reloads API key and resets underlying session."""
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = os.environ.get("SERPER_API_KEY", "").strip()
        self._api_key = self.api_key
        self._client.close()

    def _get_session(self) -> requests.Session:
        """Returns thread-safe pooled requests.Session."""
        return self._client._get_session()

    def _build_headers(self) -> Dict[str, str]:
        """Builds standard Serper request headers with authentication."""
        api_key = self._get_api_key()
        return {
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "User-Agent": "NEXUS-AI-Assistant/2.4.0 (ResearchEngine/Serper)"
        }

    def _handle_response_error(self, response: requests.Response) -> None:
        """Parses error responses and raises structured Serper exceptions."""
        self._client.handle_response_error(
            response=response,
            provider_name="serper",
            error_classes=SERPER_ERROR_CLASSES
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
        """Executes HTTP request against Serper API with timing and structured exception mapping."""
        headers = self._build_headers()
        data = self._client.execute_request(
            method=method,
            endpoint_or_url=endpoint,
            headers=headers,
            payload=payload,
            timeout=timeout if timeout is not None else self.timeout,
            provider_name="serper",
            error_classes=SERPER_ERROR_CLASSES,
            raw_text=False,
            deadline=deadline,
            request_id=request_id,
            mutate_state=mutate_state
        )
        return data  # type: ignore

    @staticmethod
    def normalize_url(url: str) -> str:
        """Normalizes URL by stripping fragments, tracking parameters, and trailing slashes."""
        if not url:
            return ""
        url = url.split("#")[0]
        url = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', url)
        url = url.rstrip('?&')
        return url.rstrip('/')

    # =================================================================
    # SEARCH WEB (Rich Research Engine Schema - Raises on Error)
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
        Performs Google Web Search via Serper API (POST /search).
        Raises ValueError on empty query, SerperAuthError on missing/invalid key,
        and other SerperError subclasses on failure.
        """
        if not query or not isinstance(query, str) or not query.strip():
            raise ValueError("Search query must be a non-empty string.")

        safe_query = query.strip()
        safe_max_results = max(1, min(int(max_results), 25))

        payload = {
            "q": safe_query,
            "num": safe_max_results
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

        raw_organic = data.get("organic", [])
        normalized_results = []

        if isinstance(raw_organic, list):
            for item in raw_organic:
                if not isinstance(item, dict):
                    continue

                raw_url = (item.get("link") or item.get("url") or "").strip()
                if not raw_url:
                    continue

                parsed = urlparse(raw_url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    continue

                domain = parsed.netloc.replace("www.", "").lower()
                title = (item.get("title") or "").strip()
                if not title:
                    title = domain or raw_url

                raw_snippet = item.get("snippet") or item.get("text")
                snippet = raw_snippet.strip() if (isinstance(raw_snippet, str) and raw_snippet.strip()) else None

                published_date = item.get("date") or item.get("publishedDate") or item.get("published_date") or None
                position = item.get("position")

                normalized_results.append({
                    "title": title,
                    "url": raw_url,
                    "snippet": snippet,
                    "source": domain or "serper",
                    "published_date": published_date,
                    "publishedDate": published_date,
                    "query": safe_query,
                    "provider": "serper",
                    "position": position
                })

        credits_used = data.get("credits")
        if credits_used is not None:
            try:
                self.last_credits = int(credits_used)
            except (ValueError, TypeError):
                self.last_credits = credits_used

        people_also_ask = data.get("peopleAlsoAsk")
        related_searches = data.get("relatedSearches")
        search_params = data.get("searchParameters")

        return {
            "success": True,
            "provider": "serper",
            "query": safe_query,
            "results": normalized_results,
            "count": len(normalized_results),
            "credits": credits_used,
            "people_also_ask": people_also_ask,
            "peopleAlsoAsk": people_also_ask,
            "related_searches": related_searches,
            "relatedSearches": related_searches,
            "search_parameters": search_params,
            "searchParameters": search_params
        }

    # =================================================================
    # SEARCH (BaseSearchProvider Schema - Catches and returns status)
    # =================================================================

    def search(
        self,
        query: str,
        max_results: int = 4,
        timeout: Optional[float] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Executes web search and returns normalized result structure compatible
        with BaseSearchProvider and the NEXUS Search Router.
        """
        t_start = time.perf_counter()
        clean_query = (query or "").strip()

        if not self.is_available():
            return {
                "provider": "serper",
                "success": False,
                "status": "NOT_CONFIGURED",
                "query": clean_query,
                "results": [],
                "error": "SERPER_API_KEY is not configured.",
                "latency_ms": 0.0,
                "attempts": 0
            }

        req_timeout = timeout if timeout is not None else float(os.environ.get("SEARCH_PROVIDER_TIMEOUT", "5.0"))

        try:
            res = self.search_web(
                query=clean_query,
                max_results=max_results,
                timeout=req_timeout,
                deadline=kwargs.get("deadline"),
                request_id=kwargs.get("request_id"),
                mutate_state=kwargs.get("mutate_state", True)
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)

            formatted = []
            seen_urls = set()

            for item in res.get("results", [])[:max_results]:
                url = self.normalize_url(item.get("url", ""))
                if not url or url.lower() in seen_urls:
                    continue
                seen_urls.add(url.lower())

                domain = "source"
                try:
                    domain = url.split('/')[2].replace('www.', '')
                except Exception:
                    pass

                snippet = (item.get("snippet") or "").strip()[:400]
                title = (item.get("title") or "Source").strip()

                formatted.append({
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "content": snippet,
                    "source": domain,
                    "domain": domain,
                    "published_date": item.get("published_date"),
                    "published_at": item.get("published_date"),
                    "score": 0.95
                })

            print(f"[SEARCH] Serper: success {elapsed_sec}s")
            return {
                "provider": "serper",
                "success": True,
                "status": "SEARCH_SUCCESS",
                "query": clean_query,
                "results": formatted,
                "latency_ms": elapsed_ms,
                "attempts": 1
            }

        except SerperTimeoutError:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)
            print(f"[SEARCH] Serper: timeout {elapsed_sec}s")
            return {
                "provider": "serper",
                "success": False,
                "status": "SEARCH_TIMEOUT",
                "query": clean_query,
                "results": [],
                "error": f"Serper timed out after {req_timeout}s",
                "latency_ms": elapsed_ms,
                "attempts": 1
            }
        except SerperError as se:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)
            print(f"[SEARCH] Serper: failed HTTP {se.status_code} ({elapsed_sec}s)")
            return {
                "provider": "serper",
                "success": False,
                "status": "SEARCH_PROVIDER_ERROR",
                "status_code": se.status_code,
                "query": clean_query,
                "results": [],
                "error": str(se),
                "latency_ms": elapsed_ms,
                "attempts": 1
            }
        except Exception as ex:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)
            print(f"[SEARCH] Serper: error {str(ex)[:60]} ({elapsed_sec}s)")
            return {
                "provider": "serper",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "error": f"Serper error: {str(ex)[:100]}",
                "latency_ms": elapsed_ms,
                "attempts": 1
            }

    def __repr__(self) -> str:
        masked_key = mask_credential(self.api_key)
        return f"<SerperProvider base_url='{self.base_url}' api_key='{masked_key}' timeout={self.timeout}>"


# =====================================================================
# SINGLETON INSTANCE & CONVENIENCE EXPORTS
# =====================================================================

serper_provider = SerperProvider()


def get_provider() -> SerperProvider:
    """Returns the shared SerperProvider singleton instance."""
    return serper_provider


def search_web(
    query: str,
    max_results: int = 5,
    timeout: Optional[int] = None
) -> Dict[str, Any]:
    """Convenience functional wrapper for serper_provider.search_web."""
    return serper_provider.search_web(
        query=query,
        max_results=max_results,
        timeout=timeout
    )
