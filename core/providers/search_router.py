import os
import re
import time
import inspect
import urllib.parse
import threading
import concurrent.futures
from typing import Dict, Any, Optional, List, Tuple, Callable

from core.logger.logger import logger
from core.providers.tavily_provider import TavilyProvider, tavily_provider
from core.providers.serper_provider import SerperProvider, serper_provider
from core.providers.brave_provider import BraveProvider, brave_provider
from core.providers.duckduckgo_provider import DuckDuckGoProvider, duckduckgo_provider
from core.providers.searxng_provider import (
    SearxNGProvider,
    searxng_provider,
    score_result_relevance,
    classify_relevance_tier,
)
from core.concurrency.cancellation_registry import cancellation_registry, RequestCanceledException

try:
    from services.research.speed_optimizer import is_searxng_result_sufficient
except ImportError:
    is_searxng_result_sufficient = lambda *args, **kwargs: True

try:
    from flask import has_request_context, request as flask_req
except ImportError:
    has_request_context = lambda: False
    flask_req = None

try:
    from core.research.query_optimizer import QueryOptimizer
except ImportError:
    QueryOptimizer = None

# Verified free-tier search providers allowlist
FREE_SEARCH_PROVIDERS = {"searxng", "duckduckgo", "serper", "xkiro"}

DEFAULT_SEARCH_TIMEOUT: float = 4.5
MIN_SEARCH_TIMEOUT: float = 1.5
MAX_SEARCH_TIMEOUT: float = 10.0


def clamp_search_timeout(
    timeout_val: Any,
    default: float = DEFAULT_SEARCH_TIMEOUT,
    min_val: float = MIN_SEARCH_TIMEOUT,
    max_val: float = MAX_SEARCH_TIMEOUT
) -> float:
    """
    Server-side validation and clamping of client-supplied timeout values [1.5s, 10.0s].
    Rejects or safely normalizes malformed, non-numeric, negative, infinite, or NaN values to default (4.5s).
    """
    if timeout_val is None:
        raw_env = os.environ.get("SEARCH_PROVIDER_TIMEOUT")
        if raw_env is not None:
            try:
                t = float(raw_env)
                if t != t or t <= 0 or t == float("inf"):
                    return default
                return max(min_val, min(max_val, t))
            except (ValueError, TypeError):
                return default
        return default
    try:
        t = float(timeout_val)
        if t != t or t <= 0 or t == float("inf"):
            return default
        return max(min_val, min(max_val, t))
    except (ValueError, TypeError):
        return default


def resolve_provider_callable_args(
    prov_obj: Any,
    prov_name: str,
    query: str,
    max_results: int,
    timeout: float,
    search_profile: str = "fast",
) -> Tuple[Optional[Callable], Tuple[Any, ...], Dict[str, Any], Optional[str]]:
    """
    Safely resolves the target callable and compatible argument binding for a provider before invocation.

    Inspects callable signature with inspect.signature() and Signature.bind() without executing
    the provider method. Selects the most feature-rich compatible argument set:
    - search(query, max_results=..., timeout=..., profile=...)
    - search(query, max_results=..., timeout=..., search_profile=...)
    - search(query, max_results=..., timeout=...)
    - search(query, max_results=...)
    - search_web(query, max_results=...)
    - search_web(query)

    For uninspectable callables, uses the canonical provider interface without blind retries.
    Returns: (target_callable, args_tuple, kwargs_dict, error_message)
    """
    if hasattr(prov_obj, "search") and callable(getattr(prov_obj, "search")):
        target_func = getattr(prov_obj, "search")
        method_name = "search"
    elif hasattr(prov_obj, "search_web") and callable(getattr(prov_obj, "search_web")):
        target_func = getattr(prov_obj, "search_web")
        method_name = "search_web"
    else:
        return None, (), {}, f"Provider {prov_name} has no search method"

    # Build candidate argument dictionaries in priority order
    if method_name == "search":
        if prov_name == "searxng":
            sx_timeout = min(timeout, 2.0)
            candidates = [
                {"max_results": max_results, "timeout": sx_timeout, "profile": search_profile},
                {"max_results": max_results, "timeout": sx_timeout, "search_profile": search_profile},
                {"max_results": max_results, "timeout": sx_timeout},
                {"max_results": max_results},
                {},
            ]
        else:
            candidates = [
                {"max_results": max_results, "timeout": timeout},
                {"max_results": max_results},
                {},
            ]
    else:  # search_web
        candidates = [
            {"max_results": max_results},
            {},
        ]

    # Non-executing signature inspection
    try:
        sig = inspect.signature(target_func)
    except (ValueError, TypeError):
        sig = None

    if sig is not None:
        for cand in candidates:
            try:
                bound = sig.bind(query, **cand)
                return target_func, bound.args, bound.kwargs, None
            except TypeError:
                continue

        # If none of the candidate kwargs bound, try binding query alone
        try:
            bound = sig.bind(query)
            return target_func, bound.args, bound.kwargs, None
        except TypeError:
            pass

        return None, (), {}, f"Provider {prov_name} signature does not accept search query arguments"

    # Uninspectable callable (e.g. C-extension, built-in, or custom wrapper without inspectable signature):
    # Use canonical default arguments directly without runtime trial-and-error
    primary_kwargs = candidates[0] if candidates else {}
    return target_func, (query,), primary_kwargs, None


class SearchCache:
    """
    Lightweight, thread-safe in-memory search cache with TTL.
    Prevents repetitive external network calls for identical queries.
    """

    def __init__(self, default_ttl_seconds: int = 60):
        self.default_ttl = default_ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _normalize_key(self, query: str) -> str:
        return re.sub(r'\s+', ' ', query.strip().lower())

    def get(self, query: str) -> Optional[Dict[str, Any]]:
        key = self._normalize_key(query)
        with self._lock:
            entry = self._cache.get(key)
            if entry and (time.time() - entry["timestamp"] < entry["ttl"]):
                return entry["data"]
            elif entry:
                del self._cache[key]
        return None

    def set(self, query: str, data: Dict[str, Any], ttl_seconds: Optional[int] = None):
        key = self._normalize_key(query)
        ttl = ttl_seconds or self.default_ttl
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "ttl": ttl,
                "data": data
            }

    def clear(self):
        with self._lock:
            self._cache.clear()


class SearchMetrics:
    """
    Thread-safe Metrics tracker for Multi-Search Router.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.total_requests = 0
        self.provider_attempts: Dict[str, int] = {}
        self.provider_successes: Dict[str, int] = {}
        self.provider_failures: Dict[str, int] = {}
        self.provider_timeouts: Dict[str, int] = {}

    def record_attempt(self, provider: str):
        with self._lock:
            self.total_requests += 1
            self.provider_attempts[provider] = self.provider_attempts.get(provider, 0) + 1

    def record_success(self, provider: str):
        with self._lock:
            self.provider_successes[provider] = self.provider_successes.get(provider, 0) + 1

    def record_failure(self, provider: str, is_timeout: bool = False):
        with self._lock:
            if is_timeout:
                self.provider_timeouts[provider] = self.provider_timeouts.get(provider, 0) + 1
            else:
                self.provider_failures[provider] = self.provider_failures.get(provider, 0) + 1

    def get_metrics_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total_requests": self.total_requests,
                "attempts": dict(self.provider_attempts),
                "successes": dict(self.provider_successes),
                "failures": dict(self.provider_failures),
                "timeouts": dict(self.provider_timeouts)
            }


class SearchHeartbeat:
    """
    Lightweight, safely stoppable recurring progress heartbeat generator.
    Emits periodic heartbeat ticks (default every ~500ms) to a progress callback
    during active search provider operations.

    Safety & Reliability Guarantees:
    - Dedicated daemon worker thread (SearchHeartbeatWorker) to prevent blocking shutdown.
    - Deterministic, bounded stop via threading.Event.
    - Prevents heartbeat emissions once stop() has been initiated.
    - Isolates and swallows any callback exceptions to prevent corrupting the search operation.
    - Clean bounded thread join (0.2s) to prevent resource leaks and duplicate workers.
    - Note: In non-streaming HTTP endpoints (e.g. standard JSON POST responses), heartbeats
      notify local monitors/listeners but do not stream raw chunks across HTTP transport.
    """

    def __init__(self, callback: Optional[Any], interval: float = 0.5):
        self.callback = callback
        self.interval = max(0.1, float(interval))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            if not self.callback or self._thread is not None:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="SearchHeartbeatWorker",
                daemon=True
            )
            self._thread.start()

    def _run(self):
        while not self._stop_event.wait(self.interval):
            if self._stop_event.is_set():
                break
            try:
                if self.callback and not self._stop_event.is_set():
                    self.callback("heartbeat")
            except Exception:
                pass  # Callback errors must never crash or leak search execution

    def stop(self):
        with self._lock:
            if not self._stop_event.is_set():
                self._stop_event.set()
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=0.2)
            self._thread = None


class SearchProviderRouter:
    """
    Centralized Multi-Search Engine Router for NEXUS.
    Coordinates parallel execution across Tavily, Serper, Brave, and DuckDuckGo.
    Provides automatic deduplication, relevance ranking, bounded timeouts, and graceful failure.
    """

    def __init__(
        self,
        tavily: Optional[TavilyProvider] = None,
        serper: Optional[SerperProvider] = None,
        brave: Optional[BraveProvider] = None,
        duckduckgo: Optional[DuckDuckGoProvider] = None,
        searxng: Optional[SearxNGProvider] = None,
        primary_provider: Optional[Any] = None,
        alternate_provider: Optional[Any] = None,
        tertiary_provider: Optional[Any] = None,
        **kwargs
    ):
        self._thread_local = threading.local()
        # Explicit commercial opt-in configuration parameter
        self.enable_commercial_search = kwargs.get("enable_commercial_search")

        # Support legacy / alias injection for backward compatibility
        if primary_provider is not None:
            ptype = (getattr(primary_provider, "provider_type", None) or getattr(primary_provider, "provider_name", "") or "").lower()
            if isinstance(primary_provider, TavilyProvider) or ptype == "tavily":
                tavily = tavily or primary_provider
            
        if alternate_provider is not None:
            ptype = (getattr(alternate_provider, "provider_type", None) or getattr(alternate_provider, "provider_name", "") or "").lower()
            if ptype == "brave":
                brave = brave or alternate_provider
            elif ptype == "serper":
                serper = serper or alternate_provider
            elif ptype == "searxng":
                searxng = searxng or alternate_provider
            else:
                duckduckgo = duckduckgo or alternate_provider

        # If a caller explicitly injected primary_provider/alternate_provider,
        # do not default searxng to unconfigured global searxng unless explicitly passed
        if searxng is None and (primary_provider is not None or alternate_provider is not None):
            self.searxng = None
        else:
            self.searxng = searxng or searxng_provider

        self.tavily = tavily or tavily_provider
        self.serper = serper or serper_provider
        self.brave = brave or brave_provider
        self.duckduckgo = duckduckgo or duckduckgo_provider
        if primary_provider is not None:
            self.primary_provider = primary_provider
        else:
            self.primary_provider = self.searxng or self.duckduckgo
        self.alternate_provider = alternate_provider or self.duckduckgo or self.brave
        self.alternate_search = self.alternate_provider
        self.tertiary_provider = tertiary_provider

        # Provider registry
        self.providers: Dict[str, Any] = {
            "searxng": self.searxng,
            "tavily": self.tavily,
            "serper": self.serper,
            "brave": self.brave,
            "duckduckgo": self.duckduckgo
        }
        if alternate_provider is not None:
            self.providers["alternate_search"] = alternate_provider

        self.cache = SearchCache(default_ttl_seconds=int(os.environ.get("SEARCH_CACHE_TTL", "60")))
        self.metrics = SearchMetrics()
        self._lock = threading.Lock()

    def set_request_timeout(self, timeout_seconds: float):
        """Sets thread-local search timeout forwarded from caller/request boundary."""
        self._thread_local.request_timeout = timeout_seconds

    def clear_request_timeout(self):
        """Clears thread-local search timeout."""
        if hasattr(self._thread_local, "request_timeout"):
            delattr(self._thread_local, "request_timeout")

    def set_progress_callback(self, callback: Any):
        """Sets thread-local progress/heartbeat callback."""
        self._thread_local.on_progress = callback

    def clear_progress_callback(self):
        """Clears thread-local progress/heartbeat callback."""
        if hasattr(self._thread_local, "on_progress"):
            delattr(self._thread_local, "on_progress")

    def is_commercial_search_enabled(self) -> bool:
        """
        Checks if commercial search dispatch (Tavily, Serper, Brave) is explicitly enabled.
        By default (out-of-the-box), commercial search is strictly DISABLED per Option 3C.
        Requires explicit opt-in via ENABLE_COMMERCIAL_SEARCH=true (or 1/yes/on/enabled)
        or explicit constructor parameter enable_commercial_search=True.

        Commercial API keys alone NEVER activate commercial search.
        Injecting primary_provider or alternate_provider NEVER activates commercial search.
        """
        env_opt = os.environ.get("ENABLE_COMMERCIAL_SEARCH", "").strip().lower()
        if env_opt in ("1", "true", "yes", "on", "enabled"):
            return True
        if env_opt in ("0", "false", "no", "off", "disabled"):
            return False
        if self.enable_commercial_search is not None:
            return bool(self.enable_commercial_search)
        return False

    def reload_config(self):
        with self._lock:
            if self.searxng and hasattr(self.searxng, "reload_config"):
                self.searxng.reload_config()
            if self.tavily and hasattr(self.tavily, "reload_config"):
                self.tavily.reload_config()
            if self.serper and hasattr(self.serper, "reload_config"):
                self.serper.reload_config()
            if self.brave and hasattr(self.brave, "reload_config"):
                self.brave.reload_config()
            if self.duckduckgo and hasattr(self.duckduckgo, "reload_config"):
                self.duckduckgo.reload_config()
            if self.alternate_search and hasattr(self.alternate_search, "reload_config"):
                self.alternate_search.reload_config()

    def health_check(self) -> Dict[str, Any]:
        """
        Evaluates health of primary and fallback search providers under Option 3C hybrid policy.
        Returns aggregate status ('HEALTHY', 'DEGRADED', 'FAILED', or 'UNCONFIGURED'),
        failover availability, and latency/metrics.
        """
        comm_enabled = self.is_commercial_search_enabled()
        tavily_health = self.tavily.health_check() if (self.tavily and hasattr(self.tavily, "health_check")) else {"status": "UNCONFIGURED", "available": False}
        
        alt_candidate = getattr(self, "alternate_search", None) or getattr(self, "alternate_provider", None) or self.brave or self.duckduckgo or self.serper
        alt_health = alt_candidate.health_check() if (alt_candidate and hasattr(alt_candidate, "health_check")) else {"status": "UNCONFIGURED", "available": False}
        
        sx_health = self.searxng.health_check() if (self.searxng and hasattr(self.searxng, "health_check")) else {"status": "UNCONFIGURED", "available": False}
        ddg_health = self.duckduckgo.health_check() if (self.duckduckgo and hasattr(self.duckduckgo, "health_check")) else {"status": "HEALTHY", "available": True}

        tavily_ok = tavily_health.get("status") == "HEALTHY" or tavily_health.get("available", False)
        alt_ok = alt_health.get("status") == "HEALTHY" or alt_health.get("available", False)
        sx_ok = sx_health.get("status") == "HEALTHY" or sx_health.get("available", False)
        ddg_ok = ddg_health.get("status") == "HEALTHY" or ddg_health.get("available", False)
        
        failover_available = bool(alt_ok or ddg_ok)
        
        if comm_enabled and tavily_ok:
            status = "HEALTHY"
            detail = "Primary commercial search provider operational"
        elif not comm_enabled and (sx_ok or ddg_ok):
            status = "HEALTHY"
            detail = "Free search tier operational (Option 3C default)"
        elif alt_ok or ddg_ok or sx_ok:
            status = "HEALTHY"
            detail = f"Primary search degraded, failover active via {alt_health.get('provider', 'alternate/free')}"
        else:
            status = "DEGRADED"
            detail = "All search providers unavailable or unconfigured"
            
        return {
            "status": status,
            "provider": "search_router",
            "commercial_enabled": comm_enabled,
            "primary": tavily_health,
            "alternate": alt_health,
            "searxng": sx_health,
            "duckduckgo": ddg_health,
            "failover_available": failover_available,
            "detail": detail,
            "metrics": self.metrics.get_metrics_snapshot() if hasattr(self, "metrics") else {}
        }

    @staticmethod
    def normalize_url(url: str) -> str:
        """Strips query trackers, hash, protocol, and trailing slash for robust deduplication."""
        if not url:
            return ""
        u = url.split("#")[0]
        u = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', u)
        u = u.rstrip('?&').rstrip('/')
        return u

    @staticmethod
    def is_live_query(query: str) -> bool:
        """Determines if query explicitly requires fresh real-time search, bypassing cache."""
        q = query.lower()
        triggers = [
            'breaking', 'live', 'now', 'today', 'latest news', 'current price',
            'just in', 'real-time', 'score', 'match', 'stock', 'weather today'
        ]
        return any(t in q for t in triggers)

    @classmethod
    def rank_and_deduplicate(cls, raw_results: List[Dict[str, Any]], query: str, max_results: int = 8) -> List[Dict[str, Any]]:
        """
        Deduplicates results by canonical URL and ranks by domain trust, keyword match, and provider score.
        """
        if not raw_results:
            return []

        query_terms = set(re.findall(r'\b\w{3,}\b', query.lower()))
        seen: Dict[str, Dict[str, Any]] = {}

        for r in raw_results:
            raw_url = r.get("url", "").strip()
            if not raw_url:
                continue

            # Standardized clean URL
            norm_url = cls.normalize_url(raw_url)
            canon_key = re.sub(r'^https?://(www\.)?', '', norm_url.lower()).rstrip('/')

            title = (r.get("title") or "Source").strip()
            snippet = (r.get("snippet") or r.get("content") or "").strip()
            source = r.get("source") or r.get("domain") or "Web Source"

            # Domain authority bonus
            score = float(r.get("score") or 0.85)
            host = source.lower()
            if any(host.endswith(sfx) for sfx in ['.gov', '.gov.in', '.nic.in', '.edu', '.org']):
                score += 0.15
            if any(auth in host for auth in ['reuters', 'bloomberg', 'bbc', 'thehindu', 'ndtv', 'techcrunch', 'nature', 'arxiv', 'github']):
                score += 0.10

            # Query keyword relevance bonus
            combined_text = f"{title.lower()} {snippet.lower()}"
            matched_terms = sum(1 for term in query_terms if term in combined_text)
            if query_terms:
                score += (matched_terms / len(query_terms)) * 0.15

            # Calculate Deterministic Relevance
            rel_score = r.get("relevance_score")
            if rel_score is None:
                rel_score = score_result_relevance(query, {
                    "title": title,
                    "snippet": snippet,
                    "url": raw_url,
                    "domain": source
                })

            cand = {
                "title": title,
                "url": raw_url,
                "snippet": snippet,
                "content": snippet,
                "source": source,
                "domain": source,
                "published_date": r.get("published_date") or r.get("published_at"),
                "published_at": r.get("published_date") or r.get("published_at"),
                "score": round(score, 3),
                "relevance_score": rel_score,
                "relevance_tier": classify_relevance_tier(rel_score),
                "engine": r.get("engine") or "search_router"
            }

            if canon_key not in seen or cand["score"] > seen[canon_key]["score"]:
                seen[canon_key] = cand

        unique_list = list(seen.values())
        unique_list.sort(key=lambda x: (x.get("relevance_score", 0.0), x["score"]), reverse=True)
        return unique_list[:max_results]

    def search(
        self,
        query: str,
        max_results: int = 6,
        bypass_cache: bool = False,
        timeout: Optional[Any] = None,
        request_id: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
        on_progress: Optional[Any] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Executes parallel multi-search across available search engines with Option 3C hybrid policy:
        - Free-first default (SearXNG -> DuckDuckGo)
        - Commercial search disabled by default; requires ENABLE_COMMERCIAL_SEARCH=true opt-in
        - Server-side clamped timeouts [1.5s, 10.0s] (default: 4.5s)
        - Graceful automatic failover on quota (HTTP 432), rate limits (429), or errors
        - Non-blocking missing keys and cancellation registry enforcement
        """
        t_start = time.perf_counter()
        clean_query = QueryOptimizer.sanitize_query_privacy(query.strip()) if QueryOptimizer else query.strip()

        # Extract and clamp timeout server-side [1.5s, 10.0s] (default 4.5s)
        # Checked in order: explicit argument -> thread-local request timeout -> headers dict -> Flask request context
        raw_timeout = timeout
        if raw_timeout is None:
            raw_timeout = getattr(self._thread_local, "request_timeout", None)
        if raw_timeout is None and headers:
            raw_timeout = headers.get("X-Search-Timeout") or headers.get("x-search-timeout")
        if raw_timeout is None and has_request_context and has_request_context():
            try:
                raw_timeout = flask_req.headers.get("X-Search-Timeout")
            except Exception:
                pass
        req_timeout = clamp_search_timeout(raw_timeout)

        # Resolve progress callback: explicit parameter -> thread-local callback
        prog_cb = on_progress or getattr(self._thread_local, "on_progress", None)

        if request_id and cancellation_registry:
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Search request {request_id} was canceled before provider execution")
                pass

        print(f"[SEARCH] Query: {clean_query} (timeout={req_timeout}s)")

        # 1. Check Search Cache
        is_live = self.is_live_query(clean_query)
        if not is_live and not bypass_cache:
            cached = self.cache.get(clean_query)
            if cached:
                cached_res = dict(cached)
                cached_res["from_cache"] = True
                cached_res["elapsed_sec"] = round(time.perf_counter() - t_start, 3)
                print(f"[SEARCH] Cache hit for: {clean_query[:50]}")
                return cached_res

        # 2. Option 3C Search Execution with Heartbeat Lifecycle
        heartbeat = SearchHeartbeat(callback=prog_cb, interval=0.5) if prog_cb else None
        if heartbeat:
            heartbeat.start()
        try:
            return self._execute_search_pipeline(
                clean_query=clean_query,
                max_results=max_results,
                bypass_cache=bypass_cache,
                req_timeout=req_timeout,
                request_id=request_id,
                commercial_enabled=self.is_commercial_search_enabled(),
                prog_cb=prog_cb,
                t_start=t_start
            )
        finally:
            if heartbeat:
                heartbeat.stop()

    def _execute_search_pipeline(
        self,
        clean_query: str,
        max_results: int,
        bypass_cache: bool,
        req_timeout: float,
        request_id: Optional[str],
        commercial_enabled: bool,
        prog_cb: Optional[Any],
        t_start: float
    ) -> Dict[str, Any]:
        """
        Internal execution pipeline for Option 3C hybrid search strategy:
        SearXNG -> Commercial (if enabled) -> Tertiary -> DuckDuckGo fallback.
        """
        raw_results: List[Dict[str, Any]] = []
        attempted_providers: List[str] = []
        successful_providers: List[str] = []
        failed_providers: List[Dict[str, Any]] = []
        fallback_triggered = False

        def _emit_progress(stage: str):
            if prog_cb:
                try:
                    prog_cb(stage)
                except Exception:
                    pass

        def _execute_provider(name: str, prov_obj: Any, p_profile: str = "fast"):
            if request_id:
                try:
                    from core.concurrency.cancellation_registry import cancellation_registry, RequestCanceledException
                    if cancellation_registry.is_canceled(request_id):
                        raise RequestCanceledException(f"Search request {request_id} was canceled during execution")
                except ImportError:
                    pass
            self.metrics.record_attempt(name)
            p_start = time.perf_counter()

            target_func, call_args, call_kwargs, err = resolve_provider_callable_args(
                prov_obj=prov_obj,
                prov_name=name,
                query=clean_query,
                max_results=max_results,
                timeout=req_timeout,
                search_profile=p_profile,
            )
            if target_func is None:
                p_sec = round(time.perf_counter() - p_start, 2)
                return name, {"success": False, "status": "NOT_SUPPORTED", "error": err or f"Provider {name} has no search method"}, p_sec

            try:
                res = target_func(*call_args, **call_kwargs)
                p_sec = round(time.perf_counter() - p_start, 2)
                return name, res, p_sec
            except Exception as ex:
                try:
                    from core.concurrency.cancellation_registry import RequestCanceledException
                    if isinstance(ex, RequestCanceledException):
                        raise
                except ImportError:
                    pass
                p_sec = round(time.perf_counter() - p_start, 2)
                logger.error("SEARCH_ROUTER", f"Provider {name} search execution failed: {ex}")
                return name, {"success": False, "status": "SEARCH_FAILED", "error": str(ex)}, p_sec

        # 2a. Attempt SearXNG Primary (Fast Profile - Free Tier)
        _emit_progress("searxng_search")
        searxng_sufficient = False
        if self.searxng and self.searxng.is_available():
            attempted_providers.append("searxng")
            _, sx_res, _ = _execute_provider("searxng", self.searxng, p_profile="fast")
            if sx_res.get("success") and sx_res.get("results"):
                self.metrics.record_success("searxng")
                successful_providers.append("searxng")
                sx_items = sx_res.get("results", [])
                raw_results.extend(sx_items)

                # Check relevance-aware quality sufficiency
                if is_searxng_result_sufficient(sx_items, mode="quick", query=clean_query):
                    searxng_sufficient = True
            elif sx_res.get("status") == "SEARCH_EMPTY":
                self.metrics.record_success("searxng")
                failed_providers.append({
                    "provider": "searxng",
                    "status": "SEARCH_EMPTY",
                    "error": sx_res.get("error", "Empty results")
                })
            else:
                is_timeout = (sx_res.get("status") == "SEARCH_TIMEOUT")
                self.metrics.record_failure("searxng", is_timeout=is_timeout)
                failed_providers.append({
                    "provider": "searxng",
                    "status": sx_res.get("status", "FAILED"),
                    "error": sx_res.get("error", "Unknown error")
                })

        # 2b. Attempt Primary Commercial Provider (Tavily) ONLY IF explicitly enabled
        if not searxng_sufficient and commercial_enabled:
            _emit_progress("commercial_search_tavily")
            if self.tavily and self.tavily.is_available():
                attempted_providers.append("tavily")
                _, tav_res, _ = _execute_provider("tavily", self.tavily)
                if tav_res.get("success") and tav_res.get("results"):
                    self.metrics.record_success("tavily")
                    successful_providers.append("tavily")
                    raw_results.extend(tav_res.get("results", []))
                elif tav_res.get("status") == "SEARCH_EMPTY":
                    self.metrics.record_success("tavily")
                    failed_providers.append({
                        "provider": "tavily",
                        "status": "SEARCH_EMPTY",
                        "status_code": tav_res.get("status_code"),
                        "error_category": tav_res.get("error_category"),
                        "error": tav_res.get("error", "Empty results")
                    })
                else:
                    is_timeout = (tav_res.get("status") == "SEARCH_TIMEOUT")
                    self.metrics.record_failure("tavily", is_timeout=is_timeout)
                    failed_providers.append({
                        "provider": "tavily",
                        "status": tav_res.get("status", "FAILED"),
                        "status_code": tav_res.get("status_code"),
                        "error_category": tav_res.get("error_category"),
                        "error": tav_res.get("error", "Unknown error")
                    })

        # 2c. Fallback to Secondary/Alternate Commercial Providers if primary commercial yielded no results
        if not raw_results and commercial_enabled:
            secondary_candidates: List[tuple] = []
            
            alt_obj = getattr(self, "alternate_search", None) or getattr(self, "alternate_provider", None)
            if alt_obj and alt_obj != self.tavily and alt_obj != self.duckduckgo and getattr(alt_obj, "is_available", lambda: True)():
                alt_name = getattr(alt_obj, "provider_type", None)
                if isinstance(alt_name, str):
                    alt_name = alt_name.lower()
                else:
                    alt_name = "alternate_search"
                if alt_name != "duckduckgo":
                    secondary_candidates.append((alt_name, alt_obj))
            else:
                if self.brave and self.brave.is_available():
                    secondary_candidates.append(("brave", self.brave))
                if self.serper and self.serper.is_available():
                    secondary_candidates.append(("serper", self.serper))

            if secondary_candidates:
                fallback_triggered = True
                _emit_progress("commercial_search_secondary")
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(secondary_candidates))) as executor:
                    futures = {
                        executor.submit(_execute_provider, name, prov): name
                        for name, prov in secondary_candidates
                    }
                    try:
                        for future in concurrent.futures.as_completed(futures, timeout=req_timeout + 0.5):
                            name = futures[future]
                            attempted_providers.append(name)
                            try:
                                p_name, p_res, p_sec = future.result()
                                if p_res.get("success") and p_res.get("results"):
                                    self.metrics.record_success(p_name)
                                    successful_providers.append(p_name)
                                    raw_results.extend(p_res.get("results", []))
                                elif p_res.get("status") == "SEARCH_EMPTY":
                                    self.metrics.record_success(p_name)
                                    failed_providers.append({
                                        "provider": p_name,
                                        "status": "SEARCH_EMPTY",
                                        "status_code": p_res.get("status_code"),
                                        "error": p_res.get("error", "Empty results")
                                    })
                                else:
                                    is_timeout = (p_res.get("status") == "SEARCH_TIMEOUT")
                                    self.metrics.record_failure(p_name, is_timeout=is_timeout)
                                    failed_providers.append({
                                        "provider": p_name,
                                        "status": p_res.get("status", "FAILED"),
                                        "status_code": p_res.get("status_code"),
                                        "error": p_res.get("error", "Unknown error")
                                    })
                            except Exception as ex:
                                self.metrics.record_failure(name)
                                failed_providers.append({"provider": name, "status": "EXCEPTION", "error": str(ex)})
                    except concurrent.futures.TimeoutError:
                        for future in futures:
                            if not future.done():
                                name = futures[future]
                                self.metrics.record_failure(name, is_timeout=True)
                                failed_providers.append({"provider": name, "status": "SEARCH_TIMEOUT", "error": f"Timeout after {req_timeout}s"})

        # 2d. Tertiary Provider (if configured and secondary failed)
        if not raw_results and getattr(self, "tertiary_provider", None):
            fallback_triggered = True
            _emit_progress("tertiary_search")
            tert_obj = self.tertiary_provider
            tert_name = getattr(tert_obj, "provider_name", "tertiary")
            attempted_providers.append(tert_name)
            _, tert_res, _ = _execute_provider(tert_name, tert_obj)
            if tert_res.get("success") and tert_res.get("results"):
                self.metrics.record_success(tert_name)
                successful_providers.append(tert_name)
                raw_results.extend(tert_res.get("results", []))
            else:
                failed_providers.append({
                    "provider": tert_name,
                    "status": tert_res.get("status", "FAILED"),
                    "error": tert_res.get("error", "Failed")
                })

        # 2e. Free Fallback Tier: DuckDuckGo (Always available fallback for free-only and commercial failover)
        if not raw_results and self.duckduckgo and self.duckduckgo.is_available() and "duckduckgo" not in attempted_providers:
            if attempted_providers:
                fallback_triggered = True
            _emit_progress("duckduckgo_search")
            ddg_name, ddg_res, ddg_sec = _execute_provider("duckduckgo", self.duckduckgo)
            attempted_providers.append("duckduckgo")
            if ddg_res.get("success") and ddg_res.get("results"):
                self.metrics.record_success("duckduckgo")
                successful_providers.append("duckduckgo")
                raw_results.extend(ddg_res.get("results", []))
            else:
                failed_providers.append({
                    "provider": "duckduckgo",
                    "status": ddg_res.get("status", "FAILED"),
                    "error": ddg_res.get("error", "Failed")
                })

        # 3. Result Deduplication & Ranking
        final_ranked = self.rank_and_deduplicate(raw_results, clean_query, max_results=max_results)
        elapsed_sec = round(time.perf_counter() - t_start, 2)
        total_ms = round(elapsed_sec * 1000, 2)

        relevant_items = [r for r in final_ranked if float(r.get("relevance_score", 0.0)) >= 0.35]
        avg_rel = round(sum(float(r.get("relevance_score", 0.0)) for r in final_ranked) / max(1, len(final_ranked)), 3) if final_ranked else 0.0
        top_rel = max((float(r.get("relevance_score", 0.0)) for r in final_ranked), default=0.0)

        print(f"[SEARCH] Results: {len(final_ranked)} (relevant={len(relevant_items)}, avg_rel={avg_rel}, fallback={fallback_triggered})")

        primary_success = successful_providers[0] if successful_providers else (attempted_providers[0] if attempted_providers else "unknown")
        if final_ranked:
            response_payload = {
                "success": True,
                "status": "SEARCH_SUCCESS",
                "provider": primary_success,
                "provider_failover": fallback_triggered,
                "query": clean_query,
                "results": final_ranked,
                "sources": final_ranked,
                "count": len(final_ranked),
                "relevant_count": len(relevant_items),
                "irrelevant_count": len(final_ranked) - len(relevant_items),
                "avg_relevance": avg_rel,
                "top_relevance": top_rel,
                "attempted_providers": attempted_providers,
                "successful_providers": successful_providers,
                "failed_providers": failed_providers,
                "fallback_triggered": fallback_triggered,
                "from_cache": False,
                "latency_ms": total_ms,
                "elapsed_sec": elapsed_sec
            }
            if not bypass_cache:
                self.cache.set(clean_query, response_payload, ttl_seconds=60)
            return response_payload
        else:
            is_quota = any(
                p.get("status") in ("QUOTA_EXCEEDED", "QUOTA_LIMIT_REACHED") or p.get("status_code") == 432
                for p in failed_providers
            )
            remote_failures = [
                p for p in failed_providers
                if p.get("provider") != "searxng" and p.get("status") in ("SEARCH_FAILED", "SEARCH_PROVIDER_ERROR", "SEARCH_TIMEOUT", "EXCEPTION", "QUOTA_EXCEEDED", "FAILED")
            ]

            if not fallback_triggered and is_quota:
                err_status = "QUOTA_EXCEEDED"
                err_cat = "quota_exceeded"
                err_msg = "Live web search is temporarily unavailable because the search provider usage limit has been reached."
            elif remote_failures:
                err_status = "SEARCH_FAILED"
                err_cat = "search_failure"
                err_msg = "Live web search is temporarily unavailable. Please try again later."
            else:
                err_status = "SEARCH_EMPTY" if attempted_providers else "NOT_CONFIGURED"
                err_cat = "search_empty" if attempted_providers else None
                err_msg = "Live web search is temporarily unavailable. No verified real-time sources were found for that query." if attempted_providers else "Live web search is temporarily unavailable. Please try again later."

            return {
                "success": False,
                "status": err_status,
                "status_code": 432 if is_quota else None,
                "error_category": err_cat,
                "provider": primary_success,
                "provider_failover": fallback_triggered,
                "query": clean_query,
                "results": [],
                "sources": [],
                "count": 0,
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "error": err_msg,
                "attempted_providers": attempted_providers,
                "successful_providers": successful_providers,
                "failed_providers": failed_providers,
                "fallback_triggered": fallback_triggered,
                "from_cache": False,
                "latency_ms": total_ms,
                "elapsed_sec": elapsed_sec
            }


search_provider_router = SearchProviderRouter()
