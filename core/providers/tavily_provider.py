import os
import re
import json
import time
import threading
import urllib.request
import urllib.error
from typing import Dict, Any, Optional, List
from core.providers.base import mask_credential

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from urllib3.connection import HTTPSConnection

class TavilyProvider:
    """
    Centralized Tavily Search API Provider with persistent HTTP connection pooling,
    early URL normalization, and high-resolution sub-stage profiling.
    Endpoint: https://api.tavily.com/search
    Environment variable: TAVILY_API_KEY
    """

    SEARCH_URL = "https://api.tavily.com/search"

    SEARCH_KEYWORDS = [
        'latest', 'current', 'today', 'now', 'recent', 'recently',
        'this week', 'this month', 'breaking', 'news', 'update',
        'currently', 'who is the current', 'who won', 'what happened',
        'current price', 'recently released', 'latest update',
        'weather', 'stock', 'score', 'match', 'ipl', 'cricket',
        'football', '2025', '2026', 'chief minister', 'prime minister', 'president'
    ]

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("TAVILY_API_KEY", "").strip()
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self._session: Optional[requests.Session] = None
        self._lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        if self._session is None:
            with self._lock:
                if self._session is None:
                    session = requests.Session()
                    adapter = HTTPAdapter(
                        pool_connections=10,
                        pool_maxsize=10,
                        pool_block=True
                    )
                    session.mount("https://", adapter)
                    session.mount("http://", adapter)
                    self._session = session
        return self._session

    def _reset_session(self):
        """Discards existing session and connection pool on connection reset / fatal transport drop."""
        with self._lock:
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def reload_config(self, api_key: Optional[str] = None):
        with self._lock:
            if api_key is not None:
                self.api_key = api_key.strip()
            else:
                self.api_key = os.environ.get("TAVILY_API_KEY", "").strip()
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 8)

    def requires_realtime_search(self, query: str, history: Optional[List[Dict[str, str]]] = None) -> bool:
        from core.research.query_optimizer import QueryOptimizer
        return QueryOptimizer.is_freshness_required(query, history=history)

    @staticmethod
    def normalize_url(url: str) -> str:
        """
        Strips tracking parameters (utm_*, fbclid, etc.) and trailing fragments.
        """
        if not url:
            return ""
        # Remove fragment
        url = url.split("#")[0]
        # Remove common tracking query params
        url = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', url)
        url = url.rstrip('?&')
        return url.rstrip('/')

    def search_web(
        self,
        query: str,
        max_results: int = 4,
        timeout: Optional[Any] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Canonical web search interface for NEXUS.
        """
        return self.search(
            query=query,
            max_results=max_results,
            timeout=timeout,
            deadline=deadline,
            request_id=request_id,
            mutate_state=mutate_state
        )

    def search(self, *args, **kwargs):
        from core.providers.base import assert_network_egress_allowed
        assert_network_egress_allowed("TavilyProvider")
        return self._search_internal(*args, **kwargs)

    def _search_internal(
        self,
        query: str,
        search_depth: str = "basic",
        max_results: int = 4,
        include_answer: bool = False,
        timeout: Optional[Any] = None,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Executes real-time web search via Tavily Search API with persistent HTTP pooling,
        automatic connection reset recovery, bounded retries (max 3 total), and explicit status classification.
        Distinguishes: SEARCH_SUCCESS, SEARCH_FAILED, SEARCH_EMPTY, SEARCH_TIMEOUT, SEARCH_PROVIDER_ERROR.
        """
        t_start = time.perf_counter()

        if not self.is_available():
            self.last_error = "TAVILY_API_KEY is not configured in .env"
            return {
                "success": False,
                "status": "SEARCH_PROVIDER_ERROR",
                "results": [],
                "error": self.last_error,
                "attempts": 0,
                "transport_recovered": False,
                "retryable": False,
                "latency_breakdown": {"prep_ms": 0, "network_ms": 0, "parsing_ms": 0, "total_ms": 0}
            }

        # 1. Query Preparation
        t_prep_start = time.perf_counter()
        clean_query = query.strip()
        payload = {
            "api_key": self.api_key,
            "query": clean_query,
            "search_depth": search_depth,
            "include_answer": include_answer,
            "include_raw_content": False,
            "max_results": max_results
        }
        prep_ms = round((time.perf_counter() - t_prep_start) * 1000, 2)

        # 2. Connection Pooled Network Request with Cooperative Deadline & Cancellation
        base_timeout = timeout if timeout is not None else (
            float(os.environ.get("NEXUS_TAVILY_CONNECT_TIMEOUT", "2.0")),
            float(os.environ.get("NEXUS_TAVILY_READ_TIMEOUT", "3.0"))
        )
        max_attempts = int(os.environ.get("NEXUS_TAVILY_MAX_ATTEMPTS", "3"))
        attempts = 0
        transport_recovered = False
        last_error_msg = ""
        search_status = "SEARCH_FAILED"
        res = None
        network_ms = 0.0
        conn_created: List[bool] = []

        for attempt_idx in range(max_attempts):
            if request_id:
                from core.concurrency import cancellation_registry, RequestCanceledException
                if cancellation_registry.is_canceled(request_id):
                    raise RequestCanceledException(f"Request {request_id} canceled before Tavily attempt {attempt_idx + 1}.")

            if deadline is not None:
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    last_error_msg = last_error_msg or f"Tavily monotonic deadline expired (rem={rem:.3f}s <= 0.0s)"
                    search_status = "SEARCH_TIMEOUT"
                    break
                if isinstance(base_timeout, tuple):
                    attempt_timeout = (min(float(base_timeout[0]), rem), min(float(base_timeout[1]), rem))
                else:
                    attempt_timeout = min(float(base_timeout), rem)
            else:
                if isinstance(base_timeout, tuple):
                    attempt_timeout = (float(base_timeout[0]), float(base_timeout[1]))
                else:
                    attempt_timeout = float(base_timeout)

            attempts += 1
            session = self._get_session()

            conn_created = []
            orig_connect = HTTPSConnection.connect
            def _track_connect(conn_self):
                conn_created.append(True)
                return orig_connect(conn_self)

            HTTPSConnection.connect = _track_connect
            t_net_start = time.perf_counter()
            try:
                from core.research.telemetry import get_current_trace
                trace = get_current_trace()
                if trace is not None:
                    trace.tavily_calls += 1
                    trace.tavily_real = True

                res = session.post(
                    self.SEARCH_URL,
                    json=payload,
                    headers={"Content-Type": "application/json", "Accept-Encoding": "gzip, deflate"},
                    timeout=attempt_timeout
                )
                network_ms = round((time.perf_counter() - t_net_start) * 1000, 2)
            except (ConnectionResetError, ConnectionAbortedError) as reset_ex:
                network_ms = round((time.perf_counter() - t_net_start) * 1000, 2)
                last_error_msg = f"Connection reset (WinError {getattr(reset_ex, 'winerror', 'reset')}): {str(reset_ex)}"
                search_status = "SEARCH_FAILED"
                self._reset_session()
                if attempt_idx < max_attempts - 1:
                    if deadline is None or (deadline - time.monotonic()) > 0.3:
                        time.sleep(0.3)
                        transport_recovered = True
                        continue
                break
            except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout, requests.exceptions.Timeout) as timeout_ex:
                network_ms = round((time.perf_counter() - t_net_start) * 1000, 2)
                last_error_msg = f"Tavily request timed out: {str(timeout_ex)[:120]}"
                search_status = "SEARCH_TIMEOUT"
                if attempt_idx < max_attempts - 1:
                    if deadline is None or (deadline - time.monotonic()) > 0.3:
                        time.sleep(0.3)
                        continue
                break
            except requests.exceptions.ConnectionError as conn_ex:
                network_ms = round((time.perf_counter() - t_net_start) * 1000, 2)
                err_text = str(conn_ex)
                is_reset = "10054" in err_text or "forcibly closed" in err_text or "RemoteDisconnected" in err_text or "reset" in err_text.lower()
                if is_reset:
                    self._reset_session()
                last_error_msg = f"Tavily transport error: {err_text[:120]}"
                search_status = "SEARCH_FAILED"
                if attempt_idx < max_attempts - 1:
                    if deadline is None or (deadline - time.monotonic()) > 0.3:
                        time.sleep(0.3)
                        if is_reset:
                            transport_recovered = True
                        continue
                break
            except Exception as ex:
                network_ms = round((time.perf_counter() - t_net_start) * 1000, 2)
                last_error_msg = f"Unexpected Tavily error: {str(ex)[:120]}"
                search_status = "SEARCH_FAILED"
                break
            finally:
                HTTPSConnection.connect = orig_connect

            if res is not None:
                # HTTP 432 / Usage limit quota errors (Strictly non-retryable, 0 retries)
                is_quota_limit = (res.status_code == 432) or ("exceeds your plan" in res.text.lower()) or ("usage limit" in res.text.lower())
                if is_quota_limit:
                    self.last_error = f"Tavily quota exceeded (HTTP {res.status_code}): {res.text[:100]}"
                    total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                    return {
                        "success": False,
                        "status": "QUOTA_EXCEEDED",
                        "status_code": res.status_code,
                        "error_category": "quota_exceeded",
                        "results": [],
                        "error": "Live web search is temporarily unavailable because the search provider usage limit has been reached.",
                        "details": self.last_error,
                        "attempts": attempts,
                        "transport_recovered": transport_recovered,
                        "retryable": False,
                        "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": 0, "total_ms": total_ms}
                    }

                # Non-retryable client errors (400, 401, 403, 404)
                if res.status_code in [400, 401, 403, 404]:
                    self.last_error = f"Tavily client error (HTTP {res.status_code}): {res.text[:100]}"
                    total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                    return {
                        "success": False,
                        "status": "SEARCH_PROVIDER_ERROR",
                        "status_code": res.status_code,
                        "results": [],
                        "error": "Live web search is temporarily unavailable.",
                        "details": self.last_error,
                        "attempts": attempts,
                        "transport_recovered": transport_recovered,
                        "retryable": False,
                        "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": 0, "total_ms": total_ms}
                    }
                # Transient server errors (429, 500, 502, 503, 504)
                elif res.status_code in [429, 500, 502, 503, 504]:
                    last_error_msg = f"Tavily HTTP {res.status_code}: {res.text[:100]}"
                    search_status = "SEARCH_PROVIDER_ERROR"
                    if attempt_idx < max_attempts - 1:
                        if deadline is None or (deadline - time.monotonic()) > 0.3:
                            time.sleep(0.3)
                            continue
                    break
                elif res.status_code == 200:
                    search_status = "SEARCH_SUCCESS"
                    break
                else:
                    last_error_msg = f"Tavily HTTP {res.status_code}: {res.text[:100]}"
                    search_status = "SEARCH_PROVIDER_ERROR"
                    break

        if res is None or res.status_code != 200:
            err_detail = last_error_msg or "Live web search is temporarily unavailable. I couldn't verify current information."
            if mutate_state:
                self.last_error = err_detail
            total_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "success": False,
                "status": search_status,
                "results": [],
                "error": "Live web search is temporarily unavailable. I couldn't verify current information.",
                "details": err_detail,
                "attempts": attempts,
                "transport_recovered": transport_recovered,
                "retryable": False,
                "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": 0, "total_ms": total_ms}
            }

        tcp_reused = (len(conn_created) == 0)
        tls_reused = tcp_reused

        try:
            # 3. Parsing & URL Normalization
            t_parse_start = time.perf_counter()
            body = res.json()
            raw_results = body.get("results", [])

            if not raw_results:
                total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                return {
                    "success": False,
                    "status": "SEARCH_EMPTY",
                    "query": clean_query,
                    "results": [],
                    "error": "No web search results returned for query.",
                    "attempts": attempts,
                    "transport_recovered": transport_recovered,
                    "tcp_reused": tcp_reused,
                    "tls_reused": tls_reused,
                    "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": 0, "total_ms": total_ms}
                }
            
            seen_urls = set()
            formatted_results = []
            for r in raw_results:
                raw_url = self.normalize_url(r.get("url", ""))
                if not raw_url or raw_url in seen_urls:
                    continue
                seen_urls.add(raw_url)

                domain = "Web Source"
                try:
                    domain = raw_url.split('/')[2].replace('www.', '')
                except Exception:
                    pass

                snippet_text = (r.get("content", "") or "").strip()[:400]
                formatted_results.append({
                    "title": r.get("title", "Source").strip(),
                    "url": raw_url,
                    "snippet": snippet_text,
                    "content": snippet_text,
                    "source": domain,
                    "domain": domain,
                    "published_at": r.get("published_date") or r.get("published_at"),
                    "published_date": r.get("published_date") or r.get("published_at"),
                    "score": r.get("score")
                })
            parsing_ms = round((time.perf_counter() - t_parse_start) * 1000, 2)

            if not formatted_results:
                total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                return {
                    "success": False,
                    "status": "SEARCH_EMPTY",
                    "query": clean_query,
                    "results": [],
                    "error": "All search results filtered out as empty or duplicate.",
                    "attempts": attempts,
                    "transport_recovered": transport_recovered,
                    "tcp_reused": tcp_reused,
                    "tls_reused": tls_reused,
                    "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": parsing_ms, "total_ms": total_ms}
                }

            total_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(total_ms / 1000, 2)
            if request_id:
                from core.concurrency import cancellation_registry, RequestCanceledException
                if cancellation_registry.is_canceled(request_id):
                    raise RequestCanceledException(f"Request {request_id} canceled before Tavily acceptance.")
            if deadline is not None and time.monotonic() > deadline:
                return {
                    "success": False,
                    "status": "SEARCH_TIMEOUT",
                    "query": clean_query,
                    "results": [],
                    "error": "Tavily overall deadline exceeded before result acceptance.",
                    "attempts": attempts,
                    "transport_recovered": transport_recovered,
                    "tcp_reused": tcp_reused,
                    "tls_reused": tls_reused,
                    "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": parsing_ms, "total_ms": total_ms}
                }
            if mutate_state:
                self.last_latency_ms = total_ms
                self.last_success_time = time.time()
                self.last_error = None
            print(f"[SEARCH] Tavily: success {elapsed_sec}s")

            return {
                "success": True,
                "status": "SEARCH_SUCCESS",
                "query": clean_query,
                "answer": body.get("answer"),
                "results": formatted_results,
                "latency_ms": total_ms,
                "attempts": attempts,
                "transport_recovered": transport_recovered,
                "tcp_reused": tcp_reused,
                "tls_reused": tls_reused,
                "latency_breakdown": {
                    "prep_ms": prep_ms,
                    "network_ms": network_ms,
                    "parsing_ms": parsing_ms,
                    "total_ms": total_ms
                }
            }
        except Exception as e:
            if mutate_state:
                self.last_error = str(e)
            total_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "success": False,
                "status": "SEARCH_FAILED",
                "results": [],
                "error": "Live web search is temporarily unavailable. I couldn't verify current information.",
                "details": str(e),
                "attempts": attempts,
                "transport_recovered": transport_recovered,
                "retryable": False,
                "latency_breakdown": {"prep_ms": prep_ms, "network_ms": network_ms, "parsing_ms": 0, "total_ms": total_ms}
            }

    def health_check(self) -> Dict[str, Any]:
        start = time.time()
        if not self.is_available():
            return {
                "provider": "Tavily",
                "status": "UNCONFIGURED",
                "latency_ms": None,
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": None,
                "last_error": "TAVILY_API_KEY is not set in .env"
            }

        # Bounded lightweight search query (connect 3s, read 5s)
        res = self.search("test ping", max_results=1, timeout=(3.0, 5.0))
        latency = round((time.time() - start) * 1000, 2)
        if res.get("success"):
            status_val = "DEGRADED" if res.get("transport_recovered") else "HEALTHY"
            return {
                "provider": "Tavily",
                "status": status_val,
                "latency_ms": latency,
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)),
                "last_error": None
            }
        else:
            if res.get("status") == "QUOTA_EXCEEDED" or res.get("status_code") == 432:
                return {
                    "provider": "Tavily",
                    "status": "DEGRADED",
                    "health_state": "QUOTA_EXCEEDED",
                    "latency_ms": latency,
                    "masked_key": mask_credential(self.api_key),
                    "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                    "last_error": "Tavily search usage limit reached (HTTP 432)"
                }
            return {
                "provider": "Tavily",
                "status": "ERROR",
                "latency_ms": latency,
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                "last_error": res.get("error")
            }


tavily_provider = TavilyProvider()

