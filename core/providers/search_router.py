import os
import re
import time
import urllib.parse
import threading
import concurrent.futures
from typing import Dict, Any, Optional, List

from core.logger.logger import logger
from core.providers.tavily_provider import TavilyProvider, tavily_provider
from core.providers.serper_provider import SerperProvider, serper_provider
from core.providers.brave_provider import BraveProvider, brave_provider
from core.providers.duckduckgo_provider import DuckDuckGoProvider, duckduckgo_provider
from core.providers.searxng_provider import SearxNGProvider, searxng_provider

# Verified free-tier search providers allowlist
FREE_SEARCH_PROVIDERS = {"searxng", "duckduckgo", "serper", "xkiro"}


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
        searxng: Optional[SearxNGProvider] = None
    ):
        # Local zero-cost SearXNG provider
        self.searxng = searxng or searxng_provider
        self.tavily = tavily or tavily_provider
        self.serper = serper or serper_provider
        self.brave = brave or brave_provider
        self.duckduckgo = duckduckgo or duckduckgo_provider

        # Provider registry
        self.providers: Dict[str, Any] = {
            "searxng": self.searxng,
            "tavily": self.tavily,
            "serper": self.serper,
            "brave": self.brave,
            "duckduckgo": self.duckduckgo
        }

        self.cache = SearchCache(default_ttl_seconds=int(os.environ.get("SEARCH_CACHE_TTL", "60")))
        self.metrics = SearchMetrics()
        self._lock = threading.Lock()

    def reload_config(self):
        with self._lock:
            self.searxng.reload_config()
            self.tavily.reload_config()
            self.serper.reload_config()
            self.brave.reload_config()
            self.duckduckgo.reload_config()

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
            from core.providers.searxng_provider import score_result_relevance, classify_relevance_tier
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
        timeout: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes parallel multi-search across available search engines with controlled concurrency.
        """
        t_start = time.perf_counter()
        clean_query = query.strip()
        req_timeout = timeout or float(os.environ.get("SEARCH_PROVIDER_TIMEOUT", "5.0"))

        print(f"[SEARCH] Query: {clean_query}")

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

        # 2. Primary-First Search Execution (SearXNG Fast first)
        raw_results: List[Dict[str, Any]] = []
        attempted_providers: List[str] = []
        successful_providers: List[str] = []
        failed_providers: List[Dict[str, Any]] = []
        fallback_triggered = False

        def _execute_provider(name: str, prov_obj: Any, p_profile: str = "fast"):
            self.metrics.record_attempt(name)
            p_start = time.perf_counter()
            try:
                if name == "searxng":
                    res = prov_obj.search(clean_query, max_results=max_results, timeout=min(req_timeout, 2.0), profile=p_profile)
                else:
                    res = prov_obj.search(clean_query, max_results=max_results, timeout=req_timeout)
                p_sec = round(time.perf_counter() - p_start, 2)
                return name, res, p_sec
            except Exception as ex:
                p_sec = round(time.perf_counter() - p_start, 2)
                return name, {"success": False, "status": "SEARCH_FAILED", "error": str(ex)}, p_sec

        # 2a. Attempt SearXNG Primary (Fast Profile)
        searxng_sufficient = False
        if self.searxng.is_available():
            attempted_providers.append("searxng")
            _, sx_res, _ = _execute_provider("searxng", self.searxng, p_profile="fast")
            if sx_res.get("success") and sx_res.get("results"):
                self.metrics.record_success("searxng")
                successful_providers.append("searxng")
                sx_items = sx_res.get("results", [])
                raw_results.extend(sx_items)

                # Check relevance-aware quality sufficiency
                from services.research.speed_optimizer import is_searxng_result_sufficient
                if is_searxng_result_sufficient(sx_items, mode="quick", query=clean_query):
                    searxng_sufficient = True
            else:
                is_timeout = (sx_res.get("status") == "SEARCH_TIMEOUT")
                self.metrics.record_failure("searxng", is_timeout=is_timeout)
                failed_providers.append({
                    "provider": "searxng",
                    "status": sx_res.get("status", "FAILED"),
                    "error": sx_res.get("error", "Unknown error")
                })

        # 2b. Fallback to Secondary Providers ONLY if SearXNG is insufficient
        if not searxng_sufficient:
            fallback_triggered = True
            fallback_candidates: List[tuple] = []
            if self.tavily.is_available():
                fallback_candidates.append(("tavily", self.tavily))
            if self.serper.is_available():
                fallback_candidates.append(("serper", self.serper))
            if self.brave.is_available():
                fallback_candidates.append(("brave", self.brave))

            if not fallback_candidates and not raw_results:
                fallback_candidates.append(("duckduckgo", self.duckduckgo))

            if fallback_candidates:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(fallback_candidates))) as executor:
                    futures = {
                        executor.submit(_execute_provider, name, prov): name
                        for name, prov in fallback_candidates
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
                                else:
                                    is_timeout = (p_res.get("status") == "SEARCH_TIMEOUT")
                                    self.metrics.record_failure(p_name, is_timeout=is_timeout)
                                    failed_providers.append({
                                        "provider": p_name,
                                        "status": p_res.get("status", "FAILED"),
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

        # 2c. Final fallback to DuckDuckGo if everything failed
        if not raw_results and "duckduckgo" not in attempted_providers:
            fallback_triggered = True
            ddg_name, ddg_res, ddg_sec = _execute_provider("duckduckgo", self.duckduckgo)
            attempted_providers.append("duckduckgo")
            if ddg_res.get("success") and ddg_res.get("results"):
                self.metrics.record_success("duckduckgo")
                successful_providers.append("duckduckgo")
                raw_results.extend(ddg_res.get("results", []))

        # 3. Result Deduplication & Ranking
        final_ranked = self.rank_and_deduplicate(raw_results, clean_query, max_results=max_results)
        elapsed_sec = round(time.perf_counter() - t_start, 2)
        total_ms = round(elapsed_sec * 1000, 2)

        relevant_items = [r for r in final_ranked if float(r.get("relevance_score", 0.0)) >= 0.35]
        avg_rel = round(sum(float(r.get("relevance_score", 0.0)) for r in final_ranked) / max(1, len(final_ranked)), 3) if final_ranked else 0.0
        top_rel = max((float(r.get("relevance_score", 0.0)) for r in final_ranked), default=0.0)

        print(f"[SEARCH] Results: {len(final_ranked)} (relevant={len(relevant_items)}, avg_rel={avg_rel}, fallback={fallback_triggered})")

        if final_ranked:
            response_payload = {
                "success": True,
                "status": "SEARCH_SUCCESS",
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
            return {
                "success": False,
                "status": "SEARCH_EMPTY" if attempted_providers else "NOT_CONFIGURED",
                "query": clean_query,
                "results": [],
                "sources": [],
                "count": 0,
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "error": "Live web search is temporarily unavailable. I couldn't verify current real-time information.",
                "attempted_providers": attempted_providers,
                "successful_providers": successful_providers,
                "failed_providers": failed_providers,
                "fallback_triggered": fallback_triggered,
                "from_cache": False,
                "latency_ms": total_ms,
                "elapsed_sec": elapsed_sec
            }


search_provider_router = SearchProviderRouter()
