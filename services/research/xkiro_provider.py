"""
NEXUS xKiro Research Provider Module
====================================
Reusable provider integration for xKiro API (models, search, fetch, chat completions).
Designed for the NEXUS Deep Research system with high-reliability connection pooling,
safe validation, individual fetch error tracking, and strict credential isolation.

Endpoints:
  - GET  https://api.xkiro.com/v1/models
  - POST https://api.xkiro.com/v1/search
  - POST https://api.xkiro.com/v1/fetch
  - POST https://api.xkiro.com/v1/chat/completions

Verified Models:
  - Chat:   mistralai/ministral-14b
  - Search: xkiro/web-search
  - Fetch:  xkiro/web-fetch
"""

import os
import re
import json
import time
import logging
import threading
from typing import Dict, Any, Optional, List, Union, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

# Attempt to load dotenv if available (skipped in test mode)
if os.environ.get("NEXUS_TEST_MODE") != "1":
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

logger = logging.getLogger("nexus.research.xkiro")


# =====================================================================
# CUSTOM EXCEPTIONS
# =====================================================================

class XKiroError(Exception):
    """Base exception for all xKiro provider errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_data: Optional[Any] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.response_data = response_data

    def __str__(self):
        if self.status_code:
            return f"[{self.status_code}] {self.message}"
        return self.message


class XKiroAuthError(XKiroError):
    """Raised when authentication fails (HTTP 401 / missing key)."""
    pass


class XKiroForbiddenError(XKiroError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class XKiroRateLimitError(XKiroError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class XKiroAPIError(XKiroError):
    """Raised when the xKiro API returns a server error (HTTP 5xx) or error body."""
    pass


class XKiroTimeoutError(XKiroError):
    """Raised when a request to xKiro times out."""
    pass


class XKiroNetworkError(XKiroError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class XKiroResponseError(XKiroError):
    """Raised when the API returns malformed JSON or unexpected schema."""
    pass


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_credential(key: Optional[str], visible_prefix: int = 6, visible_suffix: int = 0) -> str:
    """Safely masks secret API keys for logging and telemetry without leaking secrets."""
    if not key or not isinstance(key, str):
        return "Not configured"
    clean_key = key.strip()
    if not clean_key or clean_key.startswith("YOUR_"):
        return "Not configured"
    length = len(clean_key)
    if length <= visible_prefix:
        return "********"
    prefix = clean_key[:visible_prefix]
    suffix = clean_key[-visible_suffix:] if visible_suffix > 0 else ""
    return f"{prefix}********{suffix}"


# =====================================================================
# XKIRO PROVIDER IMPLEMENTATION
# =====================================================================

class XKiroProvider:
    """
    Reusable client for the xKiro API suite supporting:
      - Listing available models (`get_models`)
      - Real-time web search (`search_web`)
      - Parallel web page scraping & content extraction (`fetch_pages`)
      - LLM Chat completions (`chat`)
    """

    DEFAULT_BASE_URL = "https://api.xkiro.com/v1"
    DEFAULT_CHAT_MODEL = "mistralai/ministral-14b"
    DEFAULT_SEARCH_MODEL = "xkiro/web-search"
    DEFAULT_FETCH_MODEL = "xkiro/web-fetch"

    # Default timeouts in seconds
    DEFAULT_TIMEOUTS = {
        "models": 30,
        "search": 45,
        "fetch": 60,
        "chat": 60,
        "default": 30
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeouts: Optional[Dict[str, int]] = None
    ):
        """
        Initializes the xKiro Provider.
        Reads XKIRO_API_KEY from the environment if not explicitly provided.
        """
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = os.environ.get("XKIRO_API_KEY", "").strip()
        self.base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")
        
        self.timeouts = dict(self.DEFAULT_TIMEOUTS)
        if timeouts:
            self.timeouts.update(timeouts)

        self._session: Optional[requests.Session] = None
        self._lock = threading.Lock()
        
        # Telemetry & state
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None

    def _get_session(self) -> requests.Session:
        """Thread-safe connection pooled requests Session with automatic retry adapter."""
        if self._session is None:
            with self._lock:
                if self._session is None:
                    session = requests.Session()
                    adapter = HTTPAdapter(
                        pool_connections=10,
                        pool_maxsize=10,
                        max_retries=Retry(
                            total=2,
                            backoff_factor=0.3,
                            status_forcelist=[502, 503, 504],
                            allowed_methods=["GET", "POST"]
                        )
                    )
                    session.mount("https://", adapter)
                    session.mount("http://", adapter)
                    self._session = session
        return self._session

    def _build_headers(self) -> Dict[str, str]:
        """Builds standard authorization and content headers."""
        if not self.api_key:
            raise XKiroAuthError(
                "xKiro API key is missing. Please set XKIRO_API_KEY in your environment or .env file."
            )
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "NEXUS-AI-Assistant/2.4.0 (ResearchEngine)"
        }

    def _handle_response_error(self, response: requests.Response) -> None:
        """Parses error responses and raises structured XKiro exceptions."""
        status = response.status_code
        error_msg = f"HTTP {status}"
        parsed_data = None

        try:
            parsed_data = response.json()
            if isinstance(parsed_data, dict):
                # Standard error formats: {"error": {"message": "..."}} or {"detail": "..."} or {"message": "..."}
                if "error" in parsed_data:
                    err_val = parsed_data["error"]
                    if isinstance(err_val, dict):
                        error_msg = err_val.get("message") or str(err_val)
                    else:
                        error_msg = str(err_val)
                elif "detail" in parsed_data:
                    error_msg = str(parsed_data["detail"])
                elif "message" in parsed_data:
                    error_msg = str(parsed_data["message"])
        except Exception:
            text_body = response.text.strip()
            if text_body:
                error_msg = text_body[:300]

        self.last_error = f"HTTP {status}: {error_msg}"

        if status == 401:
            raise XKiroAuthError(f"xKiro authentication failed (HTTP 401): {error_msg}", status_code=status, response_data=parsed_data)
        elif status == 403:
            raise XKiroForbiddenError(f"xKiro access forbidden (HTTP 403): {error_msg}", status_code=status, response_data=parsed_data)
        elif status == 429:
            raise XKiroRateLimitError(f"xKiro rate limit / quota exceeded (HTTP 429): {error_msg}", status_code=status, response_data=parsed_data)
        elif 500 <= status < 600:
            raise XKiroAPIError(f"xKiro server error (HTTP {status}): {error_msg}", status_code=status, response_data=parsed_data)
        else:
            raise XKiroAPIError(f"xKiro request failed (HTTP {status}): {error_msg}", status_code=status, response_data=parsed_data)

    def _execute_request(
        self,
        method: str,
        endpoint: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        timeout_key: str = "default",
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """Executes an HTTP request against the xKiro API with timing and error translation."""
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Request {request_id} canceled before xKiro dispatch.")

        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = self._build_headers()
        raw_timeout = timeout if timeout is not None else self.timeouts.get(timeout_key, self.timeouts["default"])
        if isinstance(raw_timeout, tuple):
            req_timeout: Union[float, Tuple[float, float]] = (float(raw_timeout[0]), float(raw_timeout[1]))
        else:
            req_timeout = float(raw_timeout)

        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                raise XKiroTimeoutError(f"xKiro monotonic deadline expired before dispatch (rem={rem:.3f}s <= 0.0s).")
            if isinstance(req_timeout, tuple):
                req_timeout = (min(req_timeout[0], rem), min(req_timeout[1], rem))
            else:
                req_timeout = min(req_timeout, rem)

        session = self._get_session()

        start_time = time.time()
        try:
            if method.upper() == "GET":
                response = session.get(url, headers=headers, timeout=req_timeout)
            else:
                response = session.post(url, headers=headers, json=payload, timeout=req_timeout)

            latency_ms = round((time.time() - start_time) * 1000, 2)
            if mutate_state:
                self.last_latency_ms = latency_ms

            if not response.ok:
                self._handle_response_error(response)

            try:
                data = response.json()
            except Exception as json_err:
                raise XKiroResponseError(
                    f"Invalid JSON received from xKiro ({endpoint}): {str(json_err)}",
                    status_code=response.status_code
                )

            if mutate_state:
                self.last_success_time = time.time()
                self.last_error = None
            return data

        except requests.exceptions.Timeout as te:
            if mutate_state:
                self.last_error = f"Timeout after {req_timeout}s"
            raise XKiroTimeoutError(f"xKiro request to {endpoint} timed out after {req_timeout} seconds.") from te
        except requests.exceptions.ConnectionError as ce:
            if mutate_state:
                self.last_error = f"Connection error: {str(ce)[:120]}"
            raise XKiroNetworkError(f"Failed to connect to xKiro API: {str(ce)}") from ce
        except (XKiroError, ValueError):
            raise
        except Exception as ex:
            if mutate_state:
                self.last_error = str(ex)
            raise XKiroAPIError(f"Unexpected error communicating with xKiro ({endpoint}): {str(ex)}") from ex

    # =================================================================
    # 1. GET MODELS
    # =================================================================

    def get_models(self, timeout: Optional[int] = None) -> Dict[str, Any]:
        """
        Retrieves the list of available models on xKiro.

        Endpoint: GET /models
        Returns:
            Parsed JSON dictionary containing `{"object": "list", "data": [...]}`.
        """
        return self._execute_request(
            method="GET",
            endpoint="/models",
            timeout=timeout,
            timeout_key="models"
        )

    # =================================================================
    # 2. WEB SEARCH
    # =================================================================

    def search_web(
        self,
        query: str,
        max_results: int = 5,
        model: str = DEFAULT_SEARCH_MODEL,
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Performs real-time web search via xKiro Web Search API.

        Endpoint: POST /search
        Payload:
            {
                "model": "xkiro/web-search",
                "query": "<query>",
                "max_results": <max_results>
            }

        Args:
            query: The search query string (must be non-empty).
            max_results: Maximum number of results to return (range 1-20, default 5).
            model: Search model identifier (default 'xkiro/web-search').
            timeout: Optional custom timeout in seconds.

        Returns:
            Normalized dictionary containing results and usage metadata:
            {
                "success": True,
                "id": str,
                "model": str,
                "query": str,
                "results": [
                    {
                        "title": str,
                        "url": str,
                        "snippet": str,
                        "source": str,
                        "publishedDate": Optional[str],
                        "thumbnailUrl": Optional[str],
                        "faviconUrl": Optional[str]
                    }
                ],
                "usage": {"searches": int, "remainingToday": int},
                "remaining_today": Optional[int]
            }
        """
        if not query or not isinstance(query, str) or not query.strip():
            raise ValueError("Search query must be a non-empty string.")

        safe_query = query.strip()
        safe_max_results = max(1, min(int(max_results), 20))

        payload = {
            "model": model or self.DEFAULT_SEARCH_MODEL,
            "query": safe_query,
            "max_results": safe_max_results
        }

        data = self._execute_request(
            method="POST",
            endpoint="/search",
            payload=payload,
            timeout=timeout,
            timeout_key="search",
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
                normalized_results.append({
                    "title": (item.get("title") or "").strip(),
                    "url": (item.get("url") or "").strip(),
                    "snippet": (item.get("snippet") or item.get("content") or "").strip(),
                    "source": (item.get("source") or "").strip(),
                    "publishedDate": item.get("publishedDate"),
                    "thumbnailUrl": item.get("thumbnailUrl") or item.get("faviconUrl"),
                    "faviconUrl": item.get("faviconUrl")
                })

        usage_info = data.get("usage", {})
        remaining_today = None
        if isinstance(usage_info, dict):
            remaining_today = usage_info.get("remainingToday")

        return {
            "success": True,
            "id": data.get("id", ""),
            "model": data.get("model", model),
            "query": safe_query,
            "results": normalized_results,
            "count": len(normalized_results),
            "usage": usage_info,
            "remaining_today": remaining_today
        }

    # =================================================================
    # 3. WEB FETCH
    # =================================================================

    def fetch_pages(
        self,
        urls: Union[str, List[str]],
        max_content_tokens: int = 5000,
        model: str = DEFAULT_FETCH_MODEL,
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Fetches and extracts full page contents from a list of URLs via xKiro Web Fetch API.

        Endpoint: POST /fetch
        Payload:
            {
                "model": "xkiro/web-fetch",
                "urls": ["https://..."],
                "max_content_tokens": 5000
            }

        Validation:
            - URLs must be valid http/https URLs.
            - Max 10 URLs per request.
            - Individual page errors are preserved without crashing the full fetch.

        Args:
            urls: A single URL string or a list of URL strings.
            max_content_tokens: Token budget per page (default 5000).
            model: Fetch model identifier (default 'xkiro/web-fetch').
            timeout: Optional custom timeout in seconds.

        Returns:
            Normalized dictionary containing page results and usage metadata:
            {
                "success": True,
                "id": str,
                "model": str,
                "results": [
                    {
                        "url": str,
                        "title": str,
                        "content": str,
                        "publishedDate": Optional[str],
                        "error": Optional[str],
                        "success": bool
                    }
                ],
                "usage": {"fetches": int, "remainingToday": int},
                "remaining_today": Optional[int]
            }
        """
        if isinstance(urls, str):
            urls = [urls]

        if not urls or not isinstance(urls, list):
            raise ValueError("URLs must be a non-empty list of URL strings.")

        # Validate and sanitize URLs
        valid_urls = []
        for u in urls:
            if not isinstance(u, str):
                continue
            u_clean = u.strip()
            if not u_clean:
                continue
            parsed = urlparse(u_clean)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                valid_urls.append(u_clean)

        if not valid_urls:
            raise ValueError("No valid HTTP/HTTPS URLs provided for web fetch.")

        # Limit to max 10 URLs per request
        safe_urls = valid_urls[:10]
        safe_max_tokens = max(100, min(int(max_content_tokens), 20000))

        payload = {
            "model": model or self.DEFAULT_FETCH_MODEL,
            "urls": safe_urls,
            "max_content_tokens": safe_max_tokens
        }

        data = self._execute_request(
            method="POST",
            endpoint="/fetch",
            payload=payload,
            timeout=timeout,
            timeout_key="fetch",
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
                item_error = item.get("error")
                normalized_results.append({
                    "url": (item.get("url") or "").strip(),
                    "title": (item.get("title") or "").strip(),
                    "content": (item.get("content") or "").strip(),
                    "publishedDate": item.get("publishedDate"),
                    "error": item_error,
                    "success": item_error is None
                })

        usage_info = data.get("usage", {})
        remaining_today = None
        if isinstance(usage_info, dict):
            remaining_today = usage_info.get("remainingToday")

        return {
            "success": True,
            "id": data.get("id", ""),
            "model": data.get("model", model),
            "results": normalized_results,
            "count": len(normalized_results),
            "successful_fetches": sum(1 for r in normalized_results if r["success"]),
            "failed_fetches": sum(1 for r in normalized_results if not r["success"]),
            "usage": usage_info,
            "remaining_today": remaining_today
        }

    # =================================================================
    # 4. CHAT COMPLETION
    # =================================================================

    def chat(
        self,
        messages: Union[str, List[Dict[str, str]]],
        model: str = DEFAULT_CHAT_MODEL,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        timeout: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Executes a chat completion request against xKiro models.

        Endpoint: POST /chat/completions
        Verified Free Model: `mistralai/ministral-14b`

        Args:
            messages: A prompt string or list of message objects `[{"role": "user", "content": "..."}]`.
            model: Model identifier (default 'mistralai/ministral-14b').
            temperature: Sampling temperature (range 0.0 - 2.0, default 0.2).
            max_tokens: Optional token output limit.
            timeout: Optional custom timeout in seconds.

        Returns:
            Normalized dictionary containing:
            {
                "success": True,
                "id": str,
                "model": str,
                "content": str,
                "role": "assistant",
                "finish_reason": str,
                "usage": {"prompt_tokens": int, "completion_tokens": int, "total_tokens": int},
                "raw": dict
            }
        """
        if isinstance(messages, str):
            if not messages.strip():
                raise ValueError("Chat message prompt must not be empty.")
            msg_list = [{"role": "user", "content": messages.strip()}]
        elif isinstance(messages, list):
            if not messages:
                raise ValueError("Chat messages list must not be empty.")
            msg_list = []
            for m in messages:
                if not isinstance(m, dict) or "content" not in m:
                    raise ValueError("Each message must be a dictionary with 'role' and 'content'.")
                msg_list.append({
                    "role": m.get("role", "user"),
                    "content": str(m.get("content", ""))
                })
        else:
            raise ValueError("Messages must be a string or a list of message dictionaries.")

        safe_temp = max(0.0, min(float(temperature), 2.0))

        payload: Dict[str, Any] = {
            "model": model or self.DEFAULT_CHAT_MODEL,
            "messages": msg_list,
            "temperature": safe_temp
        }
        if max_tokens is not None and int(max_tokens) > 0:
            payload["max_tokens"] = int(max_tokens)

        data = self._execute_request(
            method="POST",
            endpoint="/chat/completions",
            payload=payload,
            timeout=timeout,
            timeout_key="chat"
        )

        choices = data.get("choices", [])
        assistant_content = ""
        finish_reason = "stop"

        if isinstance(choices, list) and len(choices) > 0:
            first_choice = choices[0]
            if isinstance(first_choice, dict):
                msg = first_choice.get("message", {})
                if isinstance(msg, dict):
                    assistant_content = msg.get("content", "") or ""
                finish_reason = first_choice.get("finish_reason", "stop")

        usage_info = data.get("usage", {})

        return {
            "success": True,
            "id": data.get("id", ""),
            "model": data.get("model", model),
            "content": assistant_content,
            "role": "assistant",
            "finish_reason": finish_reason,
            "usage": usage_info,
            "raw": data
        }

    # =================================================================
    # 5. HEALTH & STATUS
    # =================================================================

    def is_available(self) -> bool:
        """Returns True if the provider has an active API key configured."""
        return bool(self.api_key and not self.api_key.startswith("YOUR_"))

    def health_check(self) -> Dict[str, Any]:
        """
        Performs a lightweight health check of the xKiro provider
        without leaking credentials.
        """
        masked = mask_credential(self.api_key)
        available = self.is_available()

        if not available:
            return {
                "provider": "xkiro",
                "status": "UNCONFIGURED",
                "available": False,
                "api_key": masked,
                "error": "XKIRO_API_KEY is not configured"
            }

        try:
            models_data = self.get_models(timeout=15)
            model_count = len(models_data.get("data", [])) if isinstance(models_data.get("data"), list) else 0
            return {
                "provider": "xkiro",
                "status": "HEALTHY",
                "available": True,
                "api_key": masked,
                "latency_ms": self.last_latency_ms,
                "models_count": model_count,
                "error": None
            }
        except Exception as ex:
            return {
                "provider": "xkiro",
                "status": "ERROR",
                "available": False,
                "api_key": masked,
                "latency_ms": self.last_latency_ms,
                "error": str(ex)
            }


# =====================================================================
# MODULE-LEVEL SINGLETON & HELPER FUNCTIONS
# =====================================================================

xkiro_provider = XKiroProvider()


def get_models(api_key: Optional[str] = None) -> Dict[str, Any]:
    """Module-level helper to list xKiro models."""
    if api_key:
        return XKiroProvider(api_key=api_key).get_models()
    return xkiro_provider.get_models()


def search_web(
    query: str,
    max_results: int = 5,
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """Module-level helper for xKiro web search."""
    if api_key:
        return XKiroProvider(api_key=api_key).search_web(query, max_results=max_results)
    return xkiro_provider.search_web(query, max_results=max_results)


def fetch_pages(
    urls: Union[str, List[str]],
    max_content_tokens: int = 5000,
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """Module-level helper for xKiro web page fetching."""
    if api_key:
        return XKiroProvider(api_key=api_key).fetch_pages(urls, max_content_tokens=max_content_tokens)
    return xkiro_provider.fetch_pages(urls, max_content_tokens=max_content_tokens)


def chat(
    messages: Union[str, List[Dict[str, str]]],
    model: str = XKiroProvider.DEFAULT_CHAT_MODEL,
    temperature: float = 0.2,
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """Module-level helper for xKiro chat completion."""
    if api_key:
        return XKiroProvider(api_key=api_key).chat(messages, model=model, temperature=temperature)
    return xkiro_provider.chat(messages, model=model, temperature=temperature)
