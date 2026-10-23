"""
NEXUS Exa Research Provider Module
==================================
Reusable provider integration for Exa Neural/Web Search API.
Designed for the NEXUS Deep Research system with robust error handling,
standardized result normalization, cost tracking, and strict credential isolation.

Endpoint:
  - POST https://api.exa.ai/search

Environment:
  - EXA_API_KEY
"""

import os
import json
import time
import logging
import threading
from typing import Dict, Any, Optional, List, Union
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

# Attempt to load dotenv if available
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger("nexus.research.exa")


# =====================================================================
# CUSTOM EXCEPTIONS
# =====================================================================

class ExaError(Exception):
    """Base exception for all Exa provider errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_data: Optional[Any] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.response_data = response_data

    def __str__(self):
        if self.status_code:
            return f"[{self.status_code}] {self.message}"
        return self.message


class ExaAuthError(ExaError):
    """Raised when authentication fails (HTTP 401 / missing API key)."""
    pass


class ExaForbiddenError(ExaError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class ExaRateLimitError(ExaError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class ExaAPIError(ExaError):
    """Raised when the Exa API returns a server error (HTTP 5xx) or general error body."""
    pass


class ExaTimeoutError(ExaError):
    """Raised when a request to Exa times out."""
    pass


class ExaNetworkError(ExaError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class ExaResponseError(ExaError):
    """Raised when the API returns malformed JSON or unexpected schema."""
    pass


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_credential(key: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """
    Safely masks an API key for logs and debug output without leaking secrets.
    Example: 'd481978f-b31e-46ba-9ff9-b1dba37bdc25' -> 'd481...dc25'
    """
    if not key or not isinstance(key, str):
        return "<NOT_SET>"
    clean = key.strip()
    if len(clean) <= (visible_prefix + visible_suffix + 2):
        return "***"
    return f"{clean[:visible_prefix]}...{clean[-visible_suffix:]}"


# =====================================================================
# EXA PROVIDER IMPLEMENTATION
# =====================================================================

class ExaProvider:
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
        self.timeout = timeout or self.DEFAULT_TIMEOUT

        self._session: Optional[requests.Session] = None
        self._session_lock = threading.Lock()

        # Telemetry & Diagnostics
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self.last_cost_dollars: Optional[Dict[str, Any]] = None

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

    def _get_session(self) -> requests.Session:
        """Returns a thread-safe pooled requests.Session with exponential backoff retries."""
        if self._session is None:
            with self._session_lock:
                if self._session is None:
                    s = requests.Session()
                    retry_strategy = Retry(
                        total=3,
                        backoff_factor=0.5,
                        status_forcelist=[502, 503, 504],
                        raise_on_status=False
                    )
                    adapter = HTTPAdapter(
                        pool_connections=10,
                        pool_maxsize=20,
                        max_retries=retry_strategy
                    )
                    s.mount("https://", adapter)
                    s.mount("http://", adapter)
                    self._session = s
        return self._session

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
        status = response.status_code
        error_msg = f"HTTP {status}"
        parsed_data = None

        try:
            parsed_data = response.json()
            if isinstance(parsed_data, dict):
                # Formats: {"error": "..."}, {"message": "..."}, {"detail": "..."}
                if "error" in parsed_data:
                    err_val = parsed_data["error"]
                    if isinstance(err_val, dict):
                        error_msg = err_val.get("message") or str(err_val)
                    else:
                        error_msg = str(err_val)
                elif "message" in parsed_data:
                    error_msg = str(parsed_data["message"])
                elif "detail" in parsed_data:
                    error_msg = str(parsed_data["detail"])
        except Exception:
            text_body = response.text.strip()
            if text_body:
                error_msg = text_body[:300]

        self.last_error = f"HTTP {status}: {error_msg}"

        if status == 401:
            raise ExaAuthError(f"Exa authentication failed (HTTP 401): {error_msg}", status_code=status, response_data=parsed_data)
        elif status == 403:
            raise ExaForbiddenError(f"Exa access forbidden (HTTP 403): {error_msg}", status_code=status, response_data=parsed_data)
        elif status == 429:
            raise ExaRateLimitError(f"Exa rate limit or quota exceeded (HTTP 429): {error_msg}", status_code=status, response_data=parsed_data)
        elif 500 <= status < 600:
            raise ExaAPIError(f"Exa server error (HTTP {status}): {error_msg}", status_code=status, response_data=parsed_data)
        else:
            raise ExaAPIError(f"Exa request failed (HTTP {status}): {error_msg}", status_code=status, response_data=parsed_data)

    def _execute_request(
        self,
        method: str,
        endpoint: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None
    ) -> Dict[str, Any]:
        """Executes an HTTP request against the Exa API with timing and structured exception mapping."""
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = self._build_headers()
        req_timeout = timeout or self.timeout
        session = self._get_session()

        start_time = time.time()
        try:
            if method.upper() == "GET":
                response = session.get(url, headers=headers, timeout=req_timeout)
            else:
                response = session.post(url, headers=headers, json=payload, timeout=req_timeout)

            self.last_latency_ms = round((time.time() - start_time) * 1000, 2)

            if not response.ok:
                self._handle_response_error(response)

            try:
                data = response.json()
            except Exception as json_err:
                raise ExaResponseError(
                    f"Invalid JSON received from Exa ({endpoint}): {str(json_err)}",
                    status_code=response.status_code
                )

            if not isinstance(data, dict):
                raise ExaResponseError(
                    f"Malformed response schema from Exa ({endpoint}): expected object, got {type(data).__name__}",
                    status_code=response.status_code
                )

            self.last_success_time = time.time()
            self.last_error = None
            return data

        except requests.exceptions.Timeout as te:
            self.last_error = f"Timeout after {req_timeout}s"
            raise ExaTimeoutError(f"Exa request to {endpoint} timed out after {req_timeout} seconds.") from te
        except requests.exceptions.ConnectionError as ce:
            self.last_error = f"Connection error: {str(ce)[:120]}"
            raise ExaNetworkError(f"Failed to connect to Exa API: {str(ce)}") from ce
        except (ExaError, ValueError):
            raise
        except Exception as ex:
            self.last_error = str(ex)
            raise ExaAPIError(f"Unexpected error communicating with Exa ({endpoint}): {str(ex)}") from ex

    # =================================================================
    # SEARCH WEB
    # =================================================================

    def search_web(
        self,
        query: str,
        max_results: int = 5,
        timeout: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Performs web search via Exa Search API (POST /search).

        Args:
            query: The search query string (must be non-empty).
            max_results: Maximum number of results to return (range 1-25, default 5).
            timeout: Optional custom timeout in seconds.

        Returns:
            Normalized dictionary containing results matching the NEXUS Research Engine schema:
            {
                "success": True,
                "provider": "exa",
                "query": str,
                "results": [
                    {
                        "title": str,
                        "url": str,
                        "snippet": Optional[str],
                        "source": str,
                        "published_date": Optional[str],
                        "query": str,
                        "provider": "exa",
                        "author": Optional[str],
                        "id": Optional[str],
                        "score": Optional[float]
                    }
                ],
                "count": int,
                "cost_dollars": Optional[Dict[str, Any]],
                "costDollars": Optional[Dict[str, Any]],
                "request_id": Optional[str]
            }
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
            timeout=timeout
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
