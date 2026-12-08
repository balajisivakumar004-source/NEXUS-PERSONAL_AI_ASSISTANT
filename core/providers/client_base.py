"""
NEXUS Search Provider Client Base Module
========================================
Shared base HTTP client, typed provider exception hierarchy, credential masking,
connection pooling, and telemetry tracking for NEXUS search and reader providers.
"""

import os
import time
import json
import logging
import threading
from typing import Dict, Any, Optional, Union, Type, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from core.providers.base import assert_network_egress_allowed

logger = logging.getLogger("nexus.providers.client_base")


# =====================================================================
# SHARED PROVIDER EXCEPTION HIERARCHY
# =====================================================================

class BaseProviderError(Exception):
    """Base exception for all search and extraction provider client errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_data: Optional[Any] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.response_data = response_data

    def __str__(self) -> str:
        if self.status_code:
            return f"[{self.status_code}] {self.message}"
        return self.message


class ProviderAuthError(BaseProviderError):
    """Raised when authentication fails (HTTP 401 or missing API key)."""
    pass


class ProviderForbiddenError(BaseProviderError):
    """Raised when access is forbidden or permissions are insufficient (HTTP 403)."""
    pass


class ProviderRateLimitError(BaseProviderError):
    """Raised when rate limit or quota is exceeded (HTTP 429)."""
    pass


class ProviderAPIError(BaseProviderError):
    """Raised when the provider API returns a server error (HTTP 5xx) or general error body."""
    pass


class ProviderTimeoutError(BaseProviderError):
    """Raised when a request to the provider times out."""
    pass


class ProviderNetworkError(BaseProviderError):
    """Raised on network connectivity, DNS, or transport errors."""
    pass


class ProviderResponseError(BaseProviderError):
    """Raised when the provider API returns malformed JSON or unexpected schema."""
    pass


# =====================================================================
# CREDENTIAL MASKING HELPER
# =====================================================================

def mask_provider_credential(key: Optional[str], visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    """
    Safely masks an API key for logs and debug output without leaking secrets.
    Returns '<NOT_SET>' if key is empty or placeholder.
    Example: '63e84447a5507b8cca9987aed3960fef5133e78b' -> '63e8...e78b'
    """
    if not key or not isinstance(key, str):
        return "<NOT_SET>"
    clean = key.strip()
    if not clean or clean.startswith("YOUR_"):
        return "<NOT_SET>"
    if len(clean) <= (visible_prefix + visible_suffix + 2):
        return "***"
    return f"{clean[:visible_prefix]}...{clean[-visible_suffix:]}"


# =====================================================================
# BASE HTTP CLIENT IMPLEMENTATION
# =====================================================================

class BaseHTTPClient:
    """
    Thread-safe, pooled HTTP client with retry backoff, latency telemetry,
    error payload extraction, and typed exception mapping.
    """

    DEFAULT_TIMEOUT: float = 25.0
    DEFAULT_POOL_CONNECTIONS: int = 10
    DEFAULT_POOL_MAXSIZE: int = 20
    DEFAULT_MAX_RETRIES: int = 3
    DEFAULT_BACKOFF_FACTOR: float = 0.5
    DEFAULT_STATUS_FORCELIST: Tuple[int, ...] = (502, 503, 504)

    @staticmethod
    def _normalize_timeout(timeout: Optional[Union[float, int, Tuple[float, float]]], fallback: Union[float, Tuple[float, float]]) -> Union[float, Tuple[float, float]]:
        val = timeout if timeout is not None else fallback
        if isinstance(val, tuple):
            return (float(val[0]), float(val[1]))
        return float(val)

    @staticmethod
    def _clamp_timeout_to_deadline(req_timeout: Union[float, Tuple[float, float]], deadline: Optional[float]) -> Union[float, Tuple[float, float]]:
        if deadline is None:
            return req_timeout
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            raise ProviderTimeoutError(f"Monotonic deadline expired before HTTP dispatch (rem={rem:.3f}s <= 0.0s)")
        if isinstance(req_timeout, tuple):
            return (min(float(req_timeout[0]), rem), min(float(req_timeout[1]), rem))
        return min(float(req_timeout), rem)

    def __init__(
        self,
        base_url: str = "",
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        pool_connections: Optional[int] = None,
        pool_maxsize: Optional[int] = None,
        max_retries: Optional[int] = None,
        backoff_factor: Optional[float] = None,
        provider_name: str = "provider"
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.timeout = self._normalize_timeout(timeout, self.DEFAULT_TIMEOUT)
        self.pool_connections = pool_connections or self.DEFAULT_POOL_CONNECTIONS
        self.pool_maxsize = pool_maxsize or self.DEFAULT_POOL_MAXSIZE
        self.max_retries = max_retries if max_retries is not None else self.DEFAULT_MAX_RETRIES
        self.backoff_factor = backoff_factor if backoff_factor is not None else self.DEFAULT_BACKOFF_FACTOR
        self.provider_name = provider_name

        self._session: Optional[requests.Session] = None
        self._lock = threading.Lock()

        # Telemetry
        self.total_requests = 0
        self.total_successes = 0
        self.total_failures = 0
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None

    def _get_session(self) -> requests.Session:
        """Returns a thread-safe pooled requests.Session with exponential backoff retries."""
        if self._session is None:
            with self._lock:
                if self._session is None:
                    session = requests.Session()
                    retry_strategy = Retry(
                        total=self.max_retries,
                        backoff_factor=self.backoff_factor,
                        status_forcelist=list(self.DEFAULT_STATUS_FORCELIST),
                        raise_on_status=False
                    )
                    adapter = HTTPAdapter(
                        pool_connections=self.pool_connections,
                        pool_maxsize=self.pool_maxsize,
                        max_retries=retry_strategy
                    )
                    session.mount("https://", adapter)
                    session.mount("http://", adapter)
                    self._session = session
        return self._session

    def close(self) -> None:
        """Closes the underlying session and resets state."""
        with self._lock:
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    @staticmethod
    def parse_error_payload(response: requests.Response) -> Tuple[str, Optional[Any]]:
        """Extracts readable error message and optional parsed JSON payload from error response."""
        status = response.status_code
        error_msg = f"HTTP {status}"
        parsed_data = None

        try:
            parsed_data = response.json()
            if isinstance(parsed_data, dict):
                if "message" in parsed_data:
                    error_msg = str(parsed_data["message"])
                elif "error" in parsed_data:
                    err_val = parsed_data["error"]
                    if isinstance(err_val, dict):
                        error_msg = err_val.get("message") or str(err_val)
                    else:
                        error_msg = str(err_val)
                elif "detail" in parsed_data:
                    error_msg = str(parsed_data["detail"])
        except Exception:
            text_body = response.text.strip() if response.text else ""
            if text_body:
                error_msg = text_body[:300]

        return error_msg, parsed_data

    def handle_response_error(
        self,
        response: requests.Response,
        provider_name: Optional[str] = None,
        error_classes: Optional[Dict[str, Type[BaseProviderError]]] = None,
        mutate_state: bool = True
    ) -> None:
        """Parses response error and raises typed provider exception."""
        p_name = (provider_name or self.provider_name).capitalize()
        error_msg, parsed_data = self.parse_error_payload(response)
        status = response.status_code
        if mutate_state:
            with self._lock:
                self.last_error = f"HTTP {status}: {error_msg}"

        ec = error_classes or {}
        auth_err = ec.get("auth", ProviderAuthError)
        forbidden_err = ec.get("forbidden", ProviderForbiddenError)
        rate_limit_err = ec.get("rate_limit", ProviderRateLimitError)
        api_err = ec.get("api", ProviderAPIError)

        if status == 401:
            raise auth_err(
                f"{p_name} authentication failed (HTTP 401): {error_msg}",
                status_code=status,
                response_data=parsed_data
            )
        elif status == 403:
            raise forbidden_err(
                f"{p_name} access forbidden (HTTP 403): {error_msg}",
                status_code=status,
                response_data=parsed_data
            )
        elif status == 429:
            raise rate_limit_err(
                f"{p_name} rate limit or quota exceeded (HTTP 429): {error_msg}",
                status_code=status,
                response_data=parsed_data
            )
        elif 500 <= status < 600:
            raise api_err(
                f"{p_name} server error (HTTP {status}): {error_msg}",
                status_code=status,
                response_data=parsed_data
            )
        else:
            raise api_err(
                f"{p_name} request failed (HTTP {status}): {error_msg}",
                status_code=status,
                response_data=parsed_data
            )

    def execute_request(
        self,
        method: str,
        endpoint_or_url: str,
        headers: Dict[str, str],
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[Union[float, int, Tuple[float, float]]] = None,
        provider_name: Optional[str] = None,
        error_classes: Optional[Dict[str, Type[BaseProviderError]]] = None,
        raw_text: bool = False,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Union[Dict[str, Any], str]:
        """
        Executes HTTP request with network egress assertion, cooperative cancellation/deadline
        admission, latency measurement, and typed exception mapping.
        """
        p_name = provider_name or self.provider_name
        assert_network_egress_allowed(p_name)

        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Request {request_id} canceled before {p_name} dispatch.")

        ec = error_classes or {}
        timeout_err = ec.get("timeout", ProviderTimeoutError)
        network_err = ec.get("network", ProviderNetworkError)
        response_err = ec.get("response", ProviderResponseError)
        api_err = ec.get("api", ProviderAPIError)

        try:
            req_timeout = self._clamp_timeout_to_deadline(
                self._normalize_timeout(timeout, self.timeout),
                deadline
            )
        except ProviderTimeoutError as te:
            raise timeout_err(str(te)) from te

        if endpoint_or_url.startswith("http://") or endpoint_or_url.startswith("https://"):
            full_url = endpoint_or_url
        else:
            full_url = f"{self.base_url}/{endpoint_or_url.lstrip('/')}"

        session = self._get_session()
        if mutate_state:
            with self._lock:
                self.total_requests += 1
        start_time = time.time()

        try:
            if method.upper() == "GET":
                response = session.get(full_url, headers=headers, timeout=req_timeout)
            else:
                response = session.post(full_url, headers=headers, json=payload, timeout=req_timeout)

            latency_ms = round((time.time() - start_time) * 1000, 2)
            if mutate_state:
                with self._lock:
                    self.last_latency_ms = latency_ms

            if not response.ok:
                if mutate_state:
                    with self._lock:
                        self.total_failures += 1
                self.handle_response_error(
                    response,
                    provider_name=p_name,
                    error_classes=error_classes,
                    mutate_state=mutate_state
                )

            if raw_text:
                result_text = response.text or ""
                if mutate_state:
                    with self._lock:
                        self.total_successes += 1
                        self.last_success_time = time.time()
                        self.last_error = None
                return result_text

            try:
                data = response.json()
            except Exception as json_err:
                if mutate_state:
                    with self._lock:
                        self.total_failures += 1
                        self.last_error = f"Invalid JSON received: {str(json_err)}"
                raise response_err(
                    f"Invalid JSON received from {p_name} ({endpoint_or_url}): {str(json_err)}",
                    status_code=response.status_code
                )

            if not isinstance(data, dict):
                if mutate_state:
                    with self._lock:
                        self.total_failures += 1
                        self.last_error = f"Malformed response schema: expected object, got {type(data).__name__}"
                raise response_err(
                    f"Malformed response schema from {p_name} ({endpoint_or_url}): expected object, got {type(data).__name__}",
                    status_code=response.status_code
                )

            if mutate_state:
                with self._lock:
                    self.total_successes += 1
                    self.last_success_time = time.time()
                    self.last_error = None
            return data

        except requests.exceptions.Timeout as te:
            if mutate_state:
                with self._lock:
                    self.total_failures += 1
                    self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                    self.last_error = f"Timeout after {req_timeout}s"
            raise timeout_err(
                f"{p_name.capitalize()} request to {endpoint_or_url} timed out after {req_timeout} seconds."
            ) from te
        except requests.exceptions.ConnectionError as ce:
            if mutate_state:
                with self._lock:
                    self.total_failures += 1
                    self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                    self.last_error = f"Connection error: {str(ce)[:120]}"
            raise network_err(
                f"Failed to connect to {p_name.capitalize()} API: {str(ce)}"
            ) from ce
        except BaseProviderError:
            raise
        except ValueError:
            raise
        except Exception as ex:
            if mutate_state:
                with self._lock:
                    self.total_failures += 1
                    self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                    self.last_error = str(ex)
            raise api_err(
                f"Unexpected error communicating with {p_name.capitalize()} ({endpoint_or_url}): {str(ex)}"
            ) from ex
