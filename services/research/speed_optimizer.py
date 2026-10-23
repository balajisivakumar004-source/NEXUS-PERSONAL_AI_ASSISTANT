"""
NEXUS Research Speed Optimizer & Parallel Pipeline
==================================================
Centralized latency-first orchestration engine for NEXUS Research.

Key capabilities:
1. Strict per-mode latency budgets:
     - QUICK:        1–3s budget (max 1 subquery, 6 results, parallel workers = 4)
     - MULTI-SOURCE: 3–7s budget (max 2 subqueries, 10 results, parallel workers = 6)
     - DEEP:         8–15s budget (max 4 subqueries, 18 results, parallel workers = 8)
2. SearXNG Fast Profile Optimization with Engine Health Tracking and Cooldown.
3. Relevance-Aware Quality Gate:
     - Deterministic semantic relevance scoring (title, snippet, phrases, keywords).
     - Filters low-relevance/spam results before sufficiency evaluation.
4. Primary-First Fallback Strategy:
     - Run SearXNG (FAST profile) first.
     - Evaluate quality & relevance thresholds:
         * Quick: 2 relevant res / 2 dom, avg rel >= 0.45, top rel >= 0.60
         * Multi: 3 relevant res / 3 dom, avg rel >= 0.45, top rel >= 0.60
         * Deep:  5 relevant res / 4 dom, avg rel >= 0.40, top rel >= 0.55
     - If sufficient -> continue immediately (0 fallback calls).
     - If insufficient -> launch fallback providers with bounded timeout.
5. Snippet-First Evaluation (`should_fetch_full_page`): Skips heavy fetches when snippets
   are rich, informative, or when latency budget is low.
6. Bounded Concurrent Page Fetching with strict per-page timeouts.
7. Thread-Safe In-Memory Search Cache (300s TTL) & Canonical Page-Content Cache.
8. Time-Budget Awareness (deadline tracking with graceful fallback to collected evidence).
9. Detailed Timing & Speed Telemetry for profiling and bottlenecks.
"""

import os
import re
import time
import urllib.parse
import threading
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from typing import Dict, Any, Optional, List, Tuple, Set, Callable

from core.logger.logger import logger
from services.research.free_tier_policy import is_free_mode_enabled, is_free_provider_route, policy_manager
from core.providers.searxng_provider import score_result_relevance, classify_relevance_tier


# =====================================================================
# 1. CENTRALIZED LATENCY & PIPELINE CONFIGURATIONS
# =====================================================================

SEARXNG_QUICK_BUDGET_SEC: float = 2.0
SEARXNG_MULTI_BUDGET_SEC: float = 2.5
SEARXNG_DEEP_BUDGET_SEC: float = 3.5

SEARXNG_QUALITY_THRESHOLDS: Dict[str, Dict[str, Any]] = {
    "quick": {
        "min_results": 2,
        "min_domains": 2,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "fast": {
        "min_results": 2,
        "min_domains": 2,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "standard": {
        "min_results": 3,
        "min_domains": 3,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "multi": {
        "min_results": 3,
        "min_domains": 3,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "multi-source": {
        "min_results": 3,
        "min_domains": 3,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "multi_source": {
        "min_results": 3,
        "min_domains": 3,
        "min_avg_relevance": 0.45,
        "min_top_relevance": 0.60
    },
    "deep": {
        "min_results": 5,
        "min_domains": 4,
        "min_avg_relevance": 0.40,
        "min_top_relevance": 0.55
    },
    "comprehensive": {
        "min_results": 5,
        "min_domains": 4,
        "min_avg_relevance": 0.40,
        "min_top_relevance": 0.55
    }
}

# Multi-Source fetch & latency budgets (Hard Deadlines)
MULTI_MAX_FULL_FETCHES: int = 2
MULTI_MIN_GOOD_SOURCES: int = 3
MULTI_FETCH_CONCURRENCY: int = 3
MULTI_FETCH_HARD_BUDGET_SEC: float = 2.5
MULTI_MAX_FETCHES: int = MULTI_MAX_FULL_FETCHES
MULTI_MIN_GOOD_FETCHES: int = MULTI_MIN_GOOD_SOURCES
MULTI_FETCH_TIMEOUT_SEC: float = MULTI_FETCH_HARD_BUDGET_SEC

# Deep Research fetch & latency budgets (Hard Deadlines)
DEEP_MAX_FULL_FETCHES: int = 4
DEEP_MIN_GOOD_SOURCES: int = 5
DEEP_FETCH_CONCURRENCY: int = 4
DEEP_FETCH_HARD_BUDGET_SEC: float = 4.0
DEEP_MAX_FETCHES: int = DEEP_MAX_FULL_FETCHES
DEEP_MIN_GOOD_FETCHES: int = DEEP_MIN_GOOD_SOURCES
DEEP_FETCH_TIMEOUT_SEC: float = DEEP_FETCH_HARD_BUDGET_SEC

# Context Budgets
MULTI_MAX_CONTEXT_CHARS_PER_SOURCE: int = 1000
DEEP_MAX_CONTEXT_CHARS_PER_SOURCE: int = 1500
MULTI_TOTAL_CONTEXT_CHARS: int = 3500
DEEP_TOTAL_CONTEXT_CHARS: int = 6000

# Synthesis & Total Pipeline Hard Budgets
MULTI_SYNTHESIS_HARD_BUDGET_SEC: float = 3.5
DEEP_SYNTHESIS_HARD_BUDGET_SEC: float = 5.0
MULTI_SYNTHESIS_TIMEOUT_SEC: float = MULTI_SYNTHESIS_HARD_BUDGET_SEC
DEEP_SYNTHESIS_TIMEOUT_SEC: float = DEEP_SYNTHESIS_HARD_BUDGET_SEC

# Deep Research Tail-Latency Stabilization Budgets
DEEP_PLANNING_HARD_BUDGET_SEC: float = 0.5
DEEP_SEARCH_HARD_BUDGET_SEC: float = 3.5
DEEP_SYNTHESIS_RESERVE_SEC: float = 5.3
FINALIZATION_RESERVE_SEC: float = 0.5
MIN_NETWORK_FALLBACK_REMAINING_SEC: float = 1.5

MULTI_MAX_OUTPUT_TOKENS: int = 500
DEEP_MAX_OUTPUT_TOKENS: int = 900

MULTI_HARD_TOTAL_BUDGET_SEC: float = 12.0
DEEP_HARD_TOTAL_BUDGET_SEC: float = 15.0
MULTI_TOTAL_BUDGET_SEC: float = MULTI_HARD_TOTAL_BUDGET_SEC
DEEP_TOTAL_BUDGET_SEC: float = DEEP_HARD_TOTAL_BUDGET_SEC

# Quick Research Hard Budgets & Context Limits
QUICK_HARD_TOTAL_BUDGET_SEC: float = 6.0
QUICK_SYNTHESIS_HARD_BUDGET_SEC: float = 2.5
QUICK_TOTAL_CONTEXT_CHARS: int = 1800
QUICK_MAX_CONTEXT_PER_SOURCE: int = 500
QUICK_MAX_OUTPUT_TOKENS: int = 300
QUICK_EVIDENCE_CACHE_TTL_SEC: int = 300

QUICK_RESEARCH_CONFIG: Dict[str, Any] = {
    "mode": "quick",
    "max_subqueries": 1,
    "max_search_results": 5,
    "max_fetch_sources": 1,
    "min_good_sources": 2,
    "min_domains": 2,
    "fetch_concurrency": 2,
    "search_timeout_sec": 2.0,
    "fetch_timeout_sec": 1.5,
    "fetch_hard_budget_sec": 1.5,
    "max_context_chars_per_source": QUICK_MAX_CONTEXT_PER_SOURCE,
    "max_total_context_chars": QUICK_TOTAL_CONTEXT_CHARS,
    "synthesis_timeout_sec": QUICK_SYNTHESIS_HARD_BUDGET_SEC,
    "synthesis_hard_budget_sec": QUICK_SYNTHESIS_HARD_BUDGET_SEC,
    "total_budget_sec": QUICK_HARD_TOTAL_BUDGET_SEC,
    "parallel_workers": 3,
    "min_snippet_chars_skip_fetch": 80,
    "max_chars_per_source": QUICK_MAX_CONTEXT_PER_SOURCE,
}

MULTI_SOURCE_CONFIG: Dict[str, Any] = {
    "mode": "standard",
    "max_subqueries": 2,
    "max_search_results": 10,
    "max_fetch_sources": MULTI_MAX_FULL_FETCHES,
    "min_good_sources": MULTI_MIN_GOOD_SOURCES,
    "min_domains": 3,
    "fetch_concurrency": MULTI_FETCH_CONCURRENCY,
    "search_timeout_sec": 2.5,
    "fetch_timeout_sec": MULTI_FETCH_HARD_BUDGET_SEC,
    "fetch_hard_budget_sec": MULTI_FETCH_HARD_BUDGET_SEC,
    "max_context_chars_per_source": MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
    "max_total_context_chars": MULTI_TOTAL_CONTEXT_CHARS,
    "synthesis_timeout_sec": MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    "synthesis_hard_budget_sec": MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    "total_budget_sec": MULTI_HARD_TOTAL_BUDGET_SEC,
    "parallel_workers": 4,
    "min_snippet_chars_skip_fetch": 120,
    "max_chars_per_source": MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
}

DEEP_RESEARCH_CONFIG: Dict[str, Any] = {
    "mode": "deep",
    "max_subqueries": 4,
    "max_search_results": 18,
    "max_fetch_sources": DEEP_MAX_FULL_FETCHES,
    "min_good_sources": DEEP_MIN_GOOD_SOURCES,
    "min_domains": 4,
    "fetch_concurrency": DEEP_FETCH_CONCURRENCY,
    "search_timeout_sec": 3.0,
    "fetch_timeout_sec": DEEP_FETCH_HARD_BUDGET_SEC,
    "fetch_hard_budget_sec": DEEP_FETCH_HARD_BUDGET_SEC,
    "max_context_chars_per_source": DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
    "max_total_context_chars": DEEP_TOTAL_CONTEXT_CHARS,
    "synthesis_timeout_sec": DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    "synthesis_hard_budget_sec": DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    "total_budget_sec": DEEP_HARD_TOTAL_BUDGET_SEC,
    "parallel_workers": 6,
    "min_snippet_chars_skip_fetch": 180,
    "max_chars_per_source": DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
}

RESEARCH_CONFIGS: Dict[str, Dict[str, Any]] = {
    "quick": QUICK_RESEARCH_CONFIG,
    "fast": QUICK_RESEARCH_CONFIG,
    "standard": MULTI_SOURCE_CONFIG,
    "multi": MULTI_SOURCE_CONFIG,
    "multi-source": MULTI_SOURCE_CONFIG,
    "multi_source": MULTI_SOURCE_CONFIG,
    "deep": DEEP_RESEARCH_CONFIG,
    "comprehensive": DEEP_RESEARCH_CONFIG
}


def get_research_config(mode: str) -> Dict[str, Any]:
    """Retrieves normalized performance config for the requested depth mode."""
    normalized = (mode or "standard").lower().strip()
    return RESEARCH_CONFIGS.get(normalized, MULTI_SOURCE_CONFIG)


# =====================================================================
# 2. THREAD-SAFE IN-MEMORY CACHES
# =====================================================================

class SearchCache:
    """
    Thread-safe in-memory cache with TTL for search queries.
    Prevents redundant external search requests.
    """
    def __init__(self, ttl_seconds: int = 300):
        self.ttl = ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _make_key(query: str, provider: str = "all") -> str:
        clean_q = re.sub(r'\s+', ' ', (query or "").strip().lower())
        return f"{str(provider).lower()}:{clean_q}"

    def get(self, query: str, provider: str = "all", bypass_cache: bool = False) -> Optional[Any]:
        if bypass_cache:
            return None
        key = self._make_key(query, provider)
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if entry:
                if now - entry["timestamp"] < entry.get("ttl", self.ttl):
                    return entry["data"]
                del self._cache[key]
        return None

    def set(
        self,
        query: str,
        data_or_provider: Any = None,
        data: Any = None,
        provider: str = "all",
        ttl: Optional[int] = None,
        **kwargs
    ):
        if "data" in kwargs:
            data = kwargs["data"]
        if "provider" in kwargs:
            provider = kwargs["provider"]

        if data is not None:
            if provider != "all":
                prov = provider
                val = data
            elif isinstance(data_or_provider, str):
                prov = data_or_provider
                val = data
            else:
                prov = "all"
                val = data
        elif provider != "all":
            prov = provider
            val = data_or_provider
        else:
            val = data_or_provider
            prov = "all"

        key = self._make_key(query, prov)
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "ttl": ttl or self.ttl,
                "data": val
            }

    def clear(self):
        with self._lock:
            self._cache.clear()


class PageContentCache:
    """
    Thread-safe in-memory cache for fetched & cleaned webpage content.
    Ensures a canonical URL is never fetched more than once across queries or subqueries.
    """
    def __init__(self, ttl_seconds: int = 900):
        self.ttl = ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _canon_key(url: str) -> str:
        if not url:
            return ""
        try:
            parsed = urllib.parse.urlparse(url.strip().lower())
            netloc = parsed.netloc
            if netloc.startswith("www."):
                netloc = netloc[4:]
            path = parsed.path.rstrip("/")
            return f"{parsed.scheme}://{netloc}{path}"
        except Exception:
            return url.strip().lower().rstrip("/")

    def get(self, canonical_url: str) -> Optional[Any]:
        if not canonical_url:
            return None
        key = self._canon_key(canonical_url)
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if entry:
                if now - entry["timestamp"] < self.ttl:
                    return entry["data"]
                del self._cache[key]
        return None

    def set(self, canonical_url: str, content_data: Any):
        if not canonical_url:
            return
        key = self._canon_key(canonical_url)
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "data": content_data
            }

    def clear(self):
        with self._lock:
            self._cache.clear()


class ResearchEvidenceCache:
    """
    Thread-safe in-memory cache for Multi-Source and Deep research results.
    Strictly namespaced by (mode, config_version, normalized_query) with freshness-aware TTL:
      - Recency queries (2026, 2025, latest, recent, today, news) -> 120s TTL
      - Baseline queries -> 300s TTL
    """
    def __init__(self, ttl_seconds: int = 300, config_version: str = "v2"):
        self.ttl = ttl_seconds
        self.config_version = config_version
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _is_recency_query(query: str) -> bool:
        q_lower = (query or "").lower()
        recency_indicators = ("2026", "2025", "latest", "recent", "today", "news", "current", "newest", "update")
        return any(ind in q_lower for ind in recency_indicators)

    def _make_key(self, mode: str, query: str) -> str:
        clean_m = (mode or "standard").strip().lower()
        clean_q = re.sub(r'\s+', ' ', (query or "").strip().lower())
        return f"{clean_m}:{self.config_version}:{clean_q}"

    def get(self, mode: str, query: str, bypass_cache: bool = False) -> Optional[Dict[str, Any]]:
        if bypass_cache:
            return None
        key = self._make_key(mode, query)
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if entry:
                if now - entry["timestamp"] < entry.get("ttl", self.ttl):
                    return entry["data"]
                del self._cache[key]
        return None

    def set(self, mode: str, query: str, data: Dict[str, Any], ttl: Optional[int] = None):
        key = self._make_key(mode, query)
        calculated_ttl = ttl or (120 if self._is_recency_query(query) else self.ttl)
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "ttl": calculated_ttl,
                "data": data
            }

    def clear(self):
        with self._lock:
            self._cache.clear()


# Global Singleton Caches
global_search_cache = SearchCache(ttl_seconds=int(os.environ.get("SEARCH_CACHE_TTL_SEC", "300")))
global_page_cache = PageContentCache(ttl_seconds=int(os.environ.get("PAGE_CACHE_TTL_SEC", "900")))
global_research_evidence_cache = ResearchEvidenceCache(ttl_seconds=int(os.environ.get("RESEARCH_EVIDENCE_CACHE_TTL_SEC", "300")))


# =====================================================================
# 3. TIME BUDGET GUARD
# =====================================================================

class TimeBudgetGuard:
    """
    Tracks elapsed time and strict deadlines per research request.
    Allows stages to gracefully stop when the budget is running low.
    """
    def __init__(
        self,
        total_budget_sec: Optional[float] = None,
        mode: Optional[str] = None,
        custom_budget_sec: Optional[float] = None,
        start_time: Optional[float] = None
    ):
        self.start_time = start_time or time.time()
        if custom_budget_sec is not None:
            self.total_budget_sec = float(custom_budget_sec)
        elif total_budget_sec is not None:
            self.total_budget_sec = float(total_budget_sec)
        elif mode:
            cfg = get_research_config(mode)
            self.total_budget_sec = float(cfg.get("total_budget_sec", 10.0))
        else:
            self.total_budget_sec = 10.0
        self.deadline = self.start_time + self.total_budget_sec
        self.stage_timings_ms: Dict[str, float] = {}

    def elapsed_sec(self) -> float:
        return max(0.0, time.time() - self.start_time)

    def elapsed_ms(self) -> float:
        return round(self.elapsed_sec() * 1000.0, 2)

    def remaining_sec(self) -> float:
        return max(0.0, self.deadline - time.time())

    def remaining_seconds(self) -> float:
        return self.remaining_sec()

    def is_exhausted(self, min_required_sec: float = 0.1) -> bool:
        return self.remaining_sec() < min_required_sec

    def is_budget_exhausted(self, min_required_sec: float = 0.1) -> bool:
        return self.is_exhausted(min_required_sec)

    def record_stage(self, stage_name: str, duration_ms: float):
        self.stage_timings_ms[stage_name] = round(duration_ms, 2)


# =====================================================================
# 4. INTELLIGENT EARLY STOPPING & RELEVANCE QUALITY THRESHOLDS
# =====================================================================

def extract_clean_domain(url: str) -> str:
    """Extracts a clean lowercase domain name without www prefix."""
    try:
        netloc = urllib.parse.urlparse(url).netloc.lower()
        if netloc.startswith("www."):
            return netloc[4:]
        return netloc or "unknown"
    except Exception:
        return "unknown"


def is_searxng_result_sufficient(
    results: List[Dict[str, Any]],
    mode: str = "standard",
    query: str = ""
) -> bool:
    """
    Deterministically checks whether SearXNG results meet both coverage and
    semantic relevance quality floors to prevent accepting fast but irrelevant results.
    """
    if not results:
        return False

    norm_mode = (mode or "standard").lower().strip()
    threshold = SEARXNG_QUALITY_THRESHOLDS.get(norm_mode, SEARXNG_QUALITY_THRESHOLDS["standard"])
    min_res = threshold.get("min_results", 3)
    min_dom = threshold.get("min_domains", 3)
    min_avg_rel = threshold.get("min_avg_relevance", 0.45)
    min_top_rel = threshold.get("min_top_relevance", 0.60)

    # Score relevance for all results
    scored_results = []
    for r in results:
        r_copy = dict(r)
        if "relevance_score" not in r_copy or r_copy.get("relevance_score") is None:
            r_copy["relevance_score"] = score_result_relevance(query, r_copy) if query else float(r_copy.get("score", 0.50))
        scored_results.append(r_copy)

    # Filter strictly relevant results (score >= 0.35)
    relevant_usable = [
        r for r in scored_results
        if r.get("url") and len((r.get("snippet") or r.get("content") or "").strip()) >= 5 and float(r.get("relevance_score", 0.0)) >= 0.35
    ]

    domains = {
        r.get("domain") or extract_clean_domain(r.get("url", ""))
        for r in relevant_usable
        if (r.get("domain") or r.get("url"))
    }

    if not relevant_usable:
        return False

    avg_rel = sum(float(r.get("relevance_score", 0.0)) for r in relevant_usable) / len(relevant_usable)
    top_rel = max(float(r.get("relevance_score", 0.0)) for r in relevant_usable)

    # Check criteria
    has_count = len(relevant_usable) >= min_res
    has_diversity = len(domains) >= min_dom
    has_avg_rel = (avg_rel >= min_avg_rel) or (not query)
    has_top_rel = (top_rel >= min_top_rel) or (not query)

    # For Quick mode: 1 high-scoring primary source (>= 0.75) across 1-2 domains can also satisfy
    if norm_mode in ("quick", "fast"):
        primary_sources = [r for r in relevant_usable if r.get("is_primary_source") or float(r.get("relevance_score", 0.0)) >= 0.75]
        if primary_sources and top_rel >= 0.75 and len(domains) >= 1 and len(relevant_usable) >= 2:
            return True

    return has_count and has_diversity and has_avg_rel and has_top_rel


def has_enough_sources(
    sources: List[Dict[str, Any]],
    mode: str = "standard",
    question: str = ""
) -> bool:
    """
    Deterministically checks if the accumulated candidate sources meet the sufficiency floor.
    Once met, additional subquery and provider expansions are stopped early.
    """
    if not sources:
        return False

    cfg = get_research_config(mode)
    min_good = cfg.get("min_good_sources", 3)
    min_doms = cfg.get("min_domains", 2)

    usable = [s for s in sources if float(s.get("score", 65.0)) >= 50.0]
    high_quality = [s for s in sources if float(s.get("score", 65.0)) >= 75.0]
    domains = {s.get("domain") or extract_clean_domain(s.get("url", "")) for s in usable if (s.get("domain") or s.get("url"))}
    primary_sources = [s for s in usable if s.get("is_primary_source", False)]

    if mode in ("quick", "fast"):
        return (len(usable) >= 2 and len(domains) >= 2) or (len(primary_sources) >= 1 and len(high_quality) >= 1)

    elif mode in ("standard", "multi", "multi-source", "multi_source"):
        if len(usable) >= min_good and len(domains) >= min_doms:
            return True
        if len(high_quality) >= 2 and len(primary_sources) >= 1 and len(domains) >= 2:
            return True
        return False

    else:  # deep
        if len(usable) >= min_good and len(domains) >= min_doms:
            if len(primary_sources) >= 1 or len(high_quality) >= 3:
                return True
        if len(high_quality) >= 4 and len(domains) >= 3:
            return True
        return False


def should_fetch_full_page(
    source_item: Dict[str, Any],
    remaining_budget_sec: float,
    mode: str = "standard"
) -> bool:
    """
    Determines whether a source requires full webpage extraction or if its snippet is sufficient.
    Skips full page fetching when snippet is rich or remaining budget is low.
    """
    if remaining_budget_sec <= 1.8:
        return False

    snippet = (source_item.get("snippet") or source_item.get("content") or "").strip()
    snippet_len = len(snippet)

    cfg = get_research_config(mode)
    threshold = cfg.get("min_snippet_chars_skip_fetch", 160)

    is_primary = source_item.get("is_primary_source", False)
    source_type = source_item.get("source_type", "general")
    if is_primary or source_type in ("official", "academic", "standards"):
        if remaining_budget_sec >= 1.0:
            return True

    if snippet_len < 80:
        return True

    if snippet_len >= threshold:
        return False

    return True


# =====================================================================
# 5. PRIMARY-FIRST PARALLEL SEARCH ORCHESTRATION WITH RELEVANCE GATE
# =====================================================================

def execute_parallel_search(
    subqueries: List[str],
    provider_search_fn: Callable[[str, str, int, float], Dict[str, Any]],
    active_providers: List[str],
    results_per_query: int,
    mode: str = "standard",
    budget_guard: Optional[TimeBudgetGuard] = None,
    dedup_fn: Optional[Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]] = None,
    score_fn: Optional[Callable[[List[Dict[str, Any]], str], List[Dict[str, Any]]]] = None,
    question: str = "",
    bypass_cache: bool = False
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    """
    Executes search using PRIMARY-FIRST SearXNG strategy with relevance gate:
      1. Checks cache for subqueries (unless bypass_cache=True).
      2. Runs SearXNG (FAST profile) first.
      3. Scores semantic relevance for each returned result.
      4. If SearXNG yields sufficient RELEVANT results across diverse domains:
         -> Returns immediately without launching fallback providers (fallback_triggered=False).
      5. If SearXNG is insufficient or relevance is poor:
         -> Launches fallback providers (Serper/xKiro/Exa) with bounded timeouts (fallback_triggered=True).
    """
    t_start = time.perf_counter()
    cfg = get_research_config(mode)
    parallel_workers = cfg.get("parallel_workers", 6)
    search_timeout = cfg.get("search_timeout_sec", 2.5)

    raw_results: List[Dict[str, Any]] = []
    telemetry: Dict[str, Any] = {
        "providers_requested": list(active_providers),
        "providers_succeeded": set(),
        "providers_failed": set(),
        "results_by_provider": {p: 0 for p in active_providers},
        "search_by_provider_ms": {p: 0.0 for p in active_providers},
        "searxng_ms": 0.0,
        "searxng_total_ms": 0.0,
        "searxng_fast_ms": 0.0,
        "searxng_deep_ms": 0.0,
        "fallback_search_ms": 0.0,
        "engine_count_requested": 0,
        "engine_failures": 0,
        "engine_cooldowns": 0,
        "fallback_triggered": False,
        "unresponsive_engines": [],
        "cache_hits": 0,
        "cache_hit": False,
        "early_stop_triggered": False,
        "stop_reason": "completed",
        "subqueries_executed": 0,
        "provider_calls_saved": 0
    }

    # 1. Check Search Cache for Subqueries (unless bypassed)
    cached_candidates: List[Dict[str, Any]] = []
    uncached_queries: List[str] = []

    for sq in subqueries:
        cached_items = global_search_cache.get(sq, bypass_cache=bypass_cache) if not bypass_cache else None
        if cached_items:
            telemetry["cache_hits"] += 1
            telemetry["cache_hit"] = True
            for item in cached_items:
                c_item = dict(item)
                c_item["query"] = sq
                c_item["from_cache"] = True
                cached_candidates.append(c_item)
        else:
            uncached_queries.append(sq)

    if cached_candidates:
        raw_results.extend(cached_candidates)
        if dedup_fn and score_fn:
            scored_cached = score_fn(dedup_fn(raw_results), question)
            if has_enough_sources(scored_cached, mode=mode, question=question):
                telemetry["early_stop_triggered"] = True
                telemetry["stop_reason"] = "cache_sufficient"
                search_total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                telemetry["search_ms"] = search_total_ms
                return raw_results, telemetry, {
                    "enabled": True,
                    "stop_reason": "cache_sufficient",
                    "subqueries_planned": len(subqueries),
                    "subqueries_executed": 0,
                    "provider_calls_saved": len(subqueries) * len(active_providers)
                }

    queries_to_run = uncached_queries if uncached_queries else subqueries
    primary_prov = "searxng" if "searxng" in active_providers else (active_providers[0] if active_providers else "searxng")
    fallback_providers = [p for p in active_providers if p != primary_prov]

    telemetry["subqueries_executed"] = len(queries_to_run)

    # 2. PHASE 1: Primary Search (SearXNG)
    searxng_tasks = [(sq, primary_prov) for sq in queries_to_run]
    searxng_results_accum: List[Dict[str, Any]] = []

    def _worker(sq: str, prov: str) -> Tuple[str, str, Optional[Dict[str, Any]], float, Optional[Exception]]:
        w_start = time.perf_counter()
        timeout_budget = search_timeout
        if budget_guard:
            timeout_budget = min(search_timeout, max(0.5, budget_guard.remaining_sec() - 0.5))
        try:
            res = provider_search_fn(prov, sq, results_per_query, timeout_budget)
            dur_ms = round((time.perf_counter() - w_start) * 1000.0, 2)
            return sq, prov, res, dur_ms, None
        except Exception as ex:
            dur_ms = round((time.perf_counter() - w_start) * 1000.0, 2)
            return sq, prov, None, dur_ms, ex

    with ThreadPoolExecutor(max_workers=min(len(searxng_tasks), parallel_workers)) as executor:
        future_to_task = {executor.submit(_worker, sq, prov): (sq, prov) for sq, prov in searxng_tasks}

        for future in as_completed(future_to_task):
            sq, prov = future_to_task[future]
            try:
                sq_res, prov_name, search_res, dur_ms, err = future.result()
            except Exception as e:
                sq_res, prov_name, search_res, dur_ms, err = sq, prov, None, 0.0, e

            telemetry["search_by_provider_ms"][prov_name] = round(
                telemetry["search_by_provider_ms"].get(prov_name, 0.0) + dur_ms, 2
            )
            telemetry["searxng_ms"] = round(telemetry["searxng_ms"] + dur_ms, 2)
            telemetry["searxng_total_ms"] = telemetry["searxng_ms"]
            telemetry["searxng_fast_ms"] = telemetry["searxng_ms"]

            if err is not None:
                telemetry["providers_failed"].add(prov_name)
                continue

            if search_res:
                if "engine_count_requested" in search_res:
                    telemetry["engine_count_requested"] = search_res["engine_count_requested"]
                if "engine_failures" in search_res:
                    telemetry["engine_failures"] = search_res["engine_failures"]
                if "engine_cooldowns" in search_res:
                    telemetry["engine_cooldowns"] = search_res["engine_cooldowns"]
                if "unresponsive_engines" in search_res:
                    telemetry["unresponsive_engines"] = search_res["unresponsive_engines"]

            items = search_res.get("results", []) if search_res else []
            if items:
                telemetry["providers_succeeded"].add(prov_name)
                telemetry["results_by_provider"][prov_name] = telemetry["results_by_provider"].get(prov_name, 0) + len(items)
                if not bypass_cache:
                    global_search_cache.set(sq_res, items, provider=prov_name)

                for item in items:
                    url = (item.get("url") or "").strip()
                    if not url:
                        continue
                    # Relevance calculation
                    rel_score = item.get("relevance_score")
                    if rel_score is None:
                        rel_score = score_result_relevance(question or sq_res, item)
                    
                    entry = {
                        "title": (item.get("title") or "").strip(),
                        "url": url,
                        "snippet": (item.get("snippet") or item.get("content") or "").strip(),
                        "source": (item.get("source") or item.get("domain") or "").strip(),
                        "domain": item.get("domain") or extract_clean_domain(url),
                        "published_date": item.get("published_date") or item.get("publishedDate") or item.get("pubdate"),
                        "thumbnail_url": item.get("thumbnail_url") or item.get("thumbnailUrl") or item.get("faviconUrl"),
                        "query": sq_res,
                        "provider": prov_name,
                        "providers": [prov_name],
                        "score": float(item.get("score", 65.0)),
                        "relevance_score": rel_score,
                        "relevance_tier": classify_relevance_tier(rel_score),
                        "engine": item.get("engine") or "searxng"
                    }
                    searxng_results_accum.append(entry)
                    raw_results.append(entry)

    # 3. Check if SearXNG alone satisfies relevance & coverage quality floor
    searxng_sufficient = is_searxng_result_sufficient(searxng_results_accum, mode=mode, query=question)
    if dedup_fn and score_fn and raw_results:
        scored_now = score_fn(dedup_fn(raw_results), question)
        if has_enough_sources(scored_now, mode=mode, question=question) and is_searxng_result_sufficient(raw_results, mode=mode, query=question):
            searxng_sufficient = True

    if searxng_sufficient:
        telemetry["early_stop_triggered"] = True
        telemetry["stop_reason"] = "searxng_primary_sufficient"
        telemetry["fallback_triggered"] = False
        telemetry["provider_calls_saved"] = len(queries_to_run) * len(fallback_providers)
        search_total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        telemetry["search_ms"] = search_total_ms

        return raw_results, telemetry, {
            "enabled": True,
            "stop_reason": "searxng_primary_sufficient",
            "subqueries_planned": len(subqueries),
            "subqueries_executed": telemetry["subqueries_executed"],
            "provider_calls_saved": telemetry["provider_calls_saved"]
        }

    # 4. PHASE 2: Fallback Providers Execution (triggered when SearXNG is insufficient or relevance is poor)
    if fallback_providers and (not budget_guard or not budget_guard.is_exhausted(min_required_sec=0.8)):
        telemetry["fallback_triggered"] = True
        fb_tasks = []
        providers_to_fallback = fallback_providers[:1] if mode in ("quick", "fast", "standard", "multi") else fallback_providers

        for sq in queries_to_run:
            for fb in providers_to_fallback:
                fb_tasks.append((sq, fb))

        with ThreadPoolExecutor(max_workers=min(len(fb_tasks), parallel_workers)) as fb_executor:
            future_to_fb = {fb_executor.submit(_worker, sq, prov): (sq, prov) for sq, prov in fb_tasks}

            for future in as_completed(future_to_fb):
                sq, prov = future_to_fb[future]
                try:
                    sq_res, prov_name, search_res, dur_ms, err = future.result()
                except Exception as e:
                    sq_res, prov_name, search_res, dur_ms, err = sq, prov, None, 0.0, e

                telemetry["search_by_provider_ms"][prov_name] = round(
                    telemetry["search_by_provider_ms"].get(prov_name, 0.0) + dur_ms, 2
                )
                telemetry["fallback_search_ms"] = round(telemetry["fallback_search_ms"] + dur_ms, 2)

                if err is not None:
                    telemetry["providers_failed"].add(prov_name)
                    continue

                items = search_res.get("results", []) if search_res else []
                if items:
                    telemetry["providers_succeeded"].add(prov_name)
                    telemetry["results_by_provider"][prov_name] = telemetry["results_by_provider"].get(prov_name, 0) + len(items)
                    if not bypass_cache:
                        global_search_cache.set(sq_res, items, provider=prov_name)

                    for item in items:
                        url = (item.get("url") or "").strip()
                        if not url:
                            continue
                        rel_score = item.get("relevance_score")
                        if rel_score is None:
                            rel_score = score_result_relevance(question or sq_res, item)

                        raw_results.append({
                            "title": (item.get("title") or "").strip(),
                            "url": url,
                            "snippet": (item.get("snippet") or item.get("content") or "").strip(),
                            "source": (item.get("source") or item.get("domain") or "").strip(),
                            "domain": item.get("domain") or extract_clean_domain(url),
                            "published_date": item.get("published_date") or item.get("publishedDate") or item.get("pubdate"),
                            "thumbnail_url": item.get("thumbnail_url") or item.get("thumbnailUrl") or item.get("faviconUrl"),
                            "query": sq_res,
                            "provider": prov_name,
                            "providers": [prov_name],
                            "score": float(item.get("score", 65.0)),
                            "relevance_score": rel_score,
                            "relevance_tier": classify_relevance_tier(rel_score),
                            "engine": item.get("engine") or prov_name
                        })

                    if dedup_fn and score_fn and len(raw_results) >= cfg.get("min_good_sources", 3):
                        scored_now = score_fn(dedup_fn(raw_results), question)
                        if has_enough_sources(scored_now, mode=mode, question=question):
                            telemetry["early_stop_triggered"] = True
                            telemetry["stop_reason"] = "fallback_evidence_sufficient"
                            for pending in future_to_fb:
                                if not pending.done():
                                    pending.cancel()
                                    telemetry["provider_calls_saved"] += 1
                            break

    search_total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    telemetry["search_ms"] = search_total_ms
    telemetry["providers_succeeded"] = sorted(list(telemetry.get("providers_succeeded", [])))
    telemetry["providers_failed"] = sorted(list(telemetry.get("providers_failed", [])))

    stopping_info = {
        "enabled": True,
        "stop_reason": telemetry["stop_reason"],
        "subqueries_planned": len(subqueries),
        "subqueries_executed": telemetry["subqueries_executed"],
        "provider_calls_saved": telemetry["provider_calls_saved"]
    }

    return raw_results, telemetry, stopping_info


# =====================================================================
# 6. BOUNDED PARALLEL PAGE EXTRACTION & SYNTHESIS WITH ISOLATED EXECUTORS
# =====================================================================

_RESEARCH_FETCH_EXECUTOR: Optional[ThreadPoolExecutor] = None
_RESEARCH_SYNTHESIS_EXECUTOR: Optional[ThreadPoolExecutor] = None
_QUICK_SYNTHESIS_EXECUTOR: Optional[ThreadPoolExecutor] = None
_EXECUTORS_LOCK = threading.Lock()

def get_research_fetch_executor() -> ThreadPoolExecutor:
    """Isolated bounded executor for parallel webpage extraction (max 10 workers)."""
    global _RESEARCH_FETCH_EXECUTOR
    with _EXECUTORS_LOCK:
        if _RESEARCH_FETCH_EXECUTOR is None or getattr(_RESEARCH_FETCH_EXECUTOR, '_shutdown', False):
            _RESEARCH_FETCH_EXECUTOR = ThreadPoolExecutor(
                max_workers=10,
                thread_name_prefix="nexus_fetch"
            )
        return _RESEARCH_FETCH_EXECUTOR


def get_research_synthesis_executor() -> ThreadPoolExecutor:
    """Isolated bounded executor for Multi-Source and Deep Research synthesis (max 6 workers)."""
    global _RESEARCH_SYNTHESIS_EXECUTOR
    with _EXECUTORS_LOCK:
        if _RESEARCH_SYNTHESIS_EXECUTOR is None or getattr(_RESEARCH_SYNTHESIS_EXECUTOR, '_shutdown', False):
            _RESEARCH_SYNTHESIS_EXECUTOR = ThreadPoolExecutor(
                max_workers=6,
                thread_name_prefix="nexus_synth"
            )
        return _RESEARCH_SYNTHESIS_EXECUTOR


def get_quick_synthesis_executor() -> ThreadPoolExecutor:
    """Isolated bounded executor for Quick Research synthesis (max 6 workers)."""
    global _QUICK_SYNTHESIS_EXECUTOR
    with _EXECUTORS_LOCK:
        if _QUICK_SYNTHESIS_EXECUTOR is None or getattr(_QUICK_SYNTHESIS_EXECUTOR, '_shutdown', False):
            _QUICK_SYNTHESIS_EXECUTOR = ThreadPoolExecutor(
                max_workers=6,
                thread_name_prefix="nexus_quick_synth"
            )
        return _QUICK_SYNTHESIS_EXECUTOR


def get_persistent_research_executor() -> ThreadPoolExecutor:
    """Backwards-compatible alias for fetch executor."""
    return get_research_fetch_executor()


def get_executor_telemetry(executor: ThreadPoolExecutor, name: str = "executor") -> Dict[str, Any]:
    """Inspects live worker pool queue and active counts."""
    active_count = len(getattr(executor, "_threads", []))
    work_queue = getattr(executor, "_work_queue", None)
    pending_count = work_queue.qsize() if work_queue and hasattr(work_queue, "qsize") else 0
    return {
        "executor_name": name,
        "executor_max_workers": getattr(executor, "_max_workers", 0),
        "executor_active_workers": active_count,
        "executor_pending_jobs": pending_count
    }


def execute_with_queue_telemetry(
    executor: ThreadPoolExecutor,
    executor_name: str,
    fn: Callable[[], Any],
    timeout_sec: float
) -> Tuple[Any, float, float, Optional[Exception]]:
    """
    Executes fn inside executor while accurately measuring queue wait latency vs actual execution latency.
    Returns: (result, queue_wait_ms, exec_ms, error)
    """
    t_submit = time.perf_counter()
    queue_wait_ms = 0.0
    exec_ms = 0.0

    def _instrumented():
        nonlocal queue_wait_ms, exec_ms
        t_start = time.perf_counter()
        queue_wait_ms = round((t_start - t_submit) * 1000.0, 2)
        try:
            res = fn()
            exec_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return res
        except Exception:
            exec_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            raise

    future = executor.submit(_instrumented)
    try:
        val = future.result(timeout=max(0.05, timeout_sec))
        return val, queue_wait_ms, exec_ms, None
    except concurrent.futures.TimeoutError as te:
        future.cancel()
        return None, queue_wait_ms, round((time.perf_counter() - t_submit) * 1000.0, 2), te
    except Exception as ex:
        return None, queue_wait_ms, exec_ms, ex


def remaining_time(deadline: float) -> float:
    """Returns remaining seconds before monotonic deadline, bounded at 0.0."""
    return max(0.0, deadline - time.monotonic())


def execute_parallel_fetches(
    sources: List[Dict[str, Any]],
    max_fetch: int,
    fetch_page_fn: Callable[[str, float], Optional[str]],
    mode: str = "standard",
    budget_guard: Optional[TimeBudgetGuard] = None,
    canonicalize_fn: Optional[Callable[[str], str]] = None,
    fetch_budget_sec: Optional[float] = None
) -> Tuple[List[Dict[str, Any]], int, int, Dict[str, Any]]:
    """
    Fetches candidate source pages with bounded parallelism, strict monotonic hard deadline,
    and first-success early completion (stops waiting once minimum good sources are acquired).
    Uses a persistent thread pool to eliminate blocking on ThreadPoolExecutor shutdown.
    """
    t_start = time.perf_counter()
    t_mono_start = time.monotonic()
    cfg = get_research_config(mode)
    
    hard_budget = fetch_budget_sec if fetch_budget_sec is not None else cfg.get(
        "fetch_hard_budget_sec", 
        MULTI_FETCH_HARD_BUDGET_SEC if mode not in ("deep", "comprehensive") else DEEP_FETCH_HARD_BUDGET_SEC
    )
    fetch_deadline = t_mono_start + hard_budget
    min_good_sources = cfg.get("min_good_sources", MULTI_MIN_GOOD_SOURCES if mode not in ("deep", "comprehensive") else DEEP_MIN_GOOD_SOURCES)
    max_fetch_cap = min(max_fetch, cfg.get("max_fetch_sources", MULTI_MAX_FULL_FETCHES if mode not in ("deep", "comprehensive") else DEEP_MAX_FULL_FETCHES))

    stats = {
        "pages_fetched": 0,
        "pages_failed": 0,
        "cache_hits": 0,
        "fetch_ms": 0.0,
        "fetch_budget_ms": round(hard_budget * 1000.0, 2),
        "fetch_actual_ms": 0.0,
        "fetch_deadline_hit": False,
        "fetch_returned_early": False,
        "running_fetches_ignored": 0,
        "fetch_attempted": 0,
        "fetch_successful": 0,
        "fetch_cancelled": 0,
        "fetch_timed_out": 0,
        "snippet_only_sources": 0,
        "full_page_sources": 0,
        "early_fetch_stop": False
    }

    if not sources:
        return [], 0, 0, stats

    urls_to_fetch_items: List[Dict[str, Any]] = []
    fetched_results: List[Dict[str, Any]] = []

    # First pass: check page cache or snippet sufficiency
    for s in sources:
        url = s.get("url", "")
        canon = canonicalize_fn(url) if canonicalize_fn else url

        # Check Cache
        cached_content = global_page_cache.get(canon)
        if cached_content:
            stats["cache_hits"] += 1
            stats["pages_fetched"] += 1
            stats["full_page_sources"] += 1
            s["content"] = cached_content["content"]
            s["extractor"] = "cache"
            s["fetch_success"] = True
            s["evidence_origin"] = "full_page"
            fetched_results.append(s)
            continue

        # Check if full fetch is required
        rem_budget = remaining_time(fetch_deadline)
        if not should_fetch_full_page(s, rem_budget, mode=mode):
            s["content"] = s.get("snippet", "")
            s["extractor"] = "snippet_direct"
            s["fetch_success"] = True
            s["evidence_origin"] = "search_snippet"
            stats["snippet_only_sources"] += 1
            fetched_results.append(s)
            continue

        if len(urls_to_fetch_items) < max_fetch_cap:
            urls_to_fetch_items.append(s)
        else:
            s["content"] = s.get("snippet", "")
            s["extractor"] = "snippet_direct"
            s["fetch_success"] = True
            s["evidence_origin"] = "search_snippet"
            stats["snippet_only_sources"] += 1
            fetched_results.append(s)

    stats["fetch_attempted"] = len(urls_to_fetch_items)
    usable_sources_count = sum(
        1 for s in fetched_results
        if len((s.get("content") or s.get("snippet") or "").strip()) >= 30
    )

    # Second pass: fetch remaining URLs in parallel with persistent executor
    if urls_to_fetch_items and usable_sources_count < min_good_sources and remaining_time(fetch_deadline) > 0.05:
        cancel_event = threading.Event()

        def _fetch_worker(src_item: Dict[str, Any], deadline: float, cancel_evt: threading.Event) -> Tuple[Dict[str, Any], Optional[str], Optional[Exception]]:
            if cancel_evt.is_set() or remaining_time(deadline) <= 0.02:
                return src_item, None, Exception("cancelled_or_deadline")
            u = src_item.get("url", "")
            timeout_b = min(hard_budget, max(0.2, remaining_time(deadline)))
            try:
                content = fetch_page_fn(u, timeout_b)
                return src_item, content, None
            except Exception as e:
                return src_item, None, e

        executor = get_research_fetch_executor()
        future_to_src = {
            executor.submit(_fetch_worker, item, fetch_deadline, cancel_event): item
            for item in urls_to_fetch_items
        }

        completed_items = set()
        
        while future_to_src and remaining_time(fetch_deadline) > 0:
            rem_sec = remaining_time(fetch_deadline)
            done, not_done = concurrent.futures.wait(
                future_to_src.keys(),
                timeout=min(0.2, rem_sec),
                return_when=concurrent.futures.FIRST_COMPLETED
            )
            for fut in done:
                if fut in future_to_src:
                    src_item = future_to_src.pop(fut)
                    completed_items.add(id(src_item))

                    try:
                        src_res, content, err = fut.result()
                    except Exception as ex:
                        src_res, content, err = src_item, None, ex

                    u = src_res.get("url", "")
                    canon = canonicalize_fn(u) if canonicalize_fn else u

                    if not err and content and len(content.strip()) >= 40:
                        src_res["content"] = content.strip()
                        src_res["extractor"] = src_res.get("extractor") or "parallel_fetch"
                        src_res["fetch_success"] = True
                        src_res["evidence_origin"] = "full_page"
                        stats["pages_fetched"] += 1
                        stats["full_page_sources"] += 1
                        usable_sources_count += 1
                        if canonicalize_fn:
                            global_page_cache.set(canon, {"content": src_res["content"]})
                    else:
                        src_res["content"] = src_res.get("snippet", "")
                        src_res["extractor"] = "snippet_fallback"
                        src_res["fetch_success"] = False
                        src_res["evidence_origin"] = "search_snippet"
                        src_res["fetch_error"] = str(err) if err else "empty_content"
                        stats["pages_failed"] += 1
                        if "timed out" in str(err).lower() or "timeout" in str(err).lower():
                            stats["fetch_timed_out"] += 1

                    fetched_results.append(src_res)

                    if usable_sources_count >= min_good_sources:
                        stats["fetch_returned_early"] = True
                        stats["early_fetch_stop"] = True
                        break

            if usable_sources_count >= min_good_sources:
                break

        if remaining_time(fetch_deadline) <= 0.05:
            stats["fetch_deadline_hit"] = True

        # Signal cancellation for running futures & detach safely without blocking
        cancel_event.set()
        for fut in list(future_to_src.keys()):
            fut.cancel()
            src_item = future_to_src.pop(fut)
            stats["running_fetches_ignored"] += 1
            stats["fetch_cancelled"] += 1
            if id(src_item) not in completed_items:
                src_item["content"] = src_item.get("snippet", "")
                src_item["extractor"] = "snippet_fallback"
                src_item["fetch_success"] = False
                src_item["evidence_origin"] = "search_snippet"
                src_item["fetch_error"] = "fetch_cancelled_or_deadline"
                fetched_results.append(src_item)
    elif urls_to_fetch_items:
        # Already had enough good sources from cache/snippets
        stats["early_fetch_stop"] = True
        stats["fetch_returned_early"] = True
        for item in urls_to_fetch_items:
            item["content"] = item.get("snippet", "")
            item["extractor"] = "snippet_direct"
            item["fetch_success"] = True
            item["evidence_origin"] = "search_snippet"
            stats["snippet_only_sources"] += 1
            fetched_results.append(item)

    stats["fetch_successful"] = stats["pages_fetched"]
    actual_dur_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    stats["fetch_ms"] = actual_dur_ms
    stats["fetch_actual_ms"] = actual_dur_ms
    if actual_dur_ms >= (hard_budget * 1000.0) or remaining_time(fetch_deadline) <= 0.05:
        stats["fetch_deadline_hit"] = True

    return fetched_results, stats["pages_fetched"], stats["pages_failed"], stats


# =====================================================================
# 7. QUERY-RELEVANT CONTEXT EXTRACTION & COMPRESSION
# =====================================================================

BOILERPLATE_CLEANING_PATTERNS = [
    re.compile(r'(?i)\b(cookie policy|privacy policy|terms of service|terms of use|all rights reserved|subscribe to newsletter|sign in to continue|advertisement|share this article|follow us on twitter|accept cookies|manage preferences)\b.*'),
    re.compile(r'(?i)\b(skip to content|navigation menu|toggle navigation|main menu|footer menu)\b.*')
]

def clean_source_boilerplate(text: str) -> str:
    """Removes navigation, footer, and cookie banner noise."""
    if not text:
        return ""
    lines = text.splitlines()
    clean_lines = []
    for line in lines:
        l_strip = line.strip()
        if not l_strip:
            continue
        if len(l_strip) < 120 and any(p.search(l_strip) for p in BOILERPLATE_CLEANING_PATTERNS):
            continue
        clean_lines.append(l_strip)
    return "\n".join(clean_lines)


def score_paragraph_relevance(paragraph: str, query: str) -> float:
    """Deterministically scores a paragraph against query keywords and technical units."""
    if not paragraph or not query:
        return 0.0

    p_lower = paragraph.lower()
    q_words = [w for w in re.findall(r'\b[a-z0-9_\-]{3,}\b', query.lower()) if len(w) >= 3]
    if not q_words:
        return 1.0

    overlap = sum(1 for w in q_words if w in p_lower)
    overlap_score = min(30.0, overlap * 6.0)

    # Unit / Metric matches bonus
    unit_matches = len(re.findall(r'\b(?:\d+(?:\.\d+)?)\s*(?:wh/kg|w/kg|mah|ah|gw|mw|kw|kwh|v|mv|c|°c|%|nm|μm|mm|cm|kg|tons?|\$|usd|billion|million)\b', p_lower))
    unit_score = min(20.0, unit_matches * 5.0)

    # Date signal bonus
    date_matches = 1 if any(y in p_lower for y in ("2024", "2025", "2026", "2027", "2030")) else 0
    date_score = date_matches * 5.0

    # Density / Length penalty if too short
    length_penalty = -10.0 if len(paragraph) < 40 else 0.0

    return round(overlap_score + unit_score + date_score + length_penalty + 10.0, 2)


def compress_research_context(
    evidence_pack: List[Dict[str, Any]],
    query: str,
    mode: str = "standard"
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Compresses evidence pack by extracting query-relevant passages per source,
    enforcing per-source limits and total context budget, while deduplicating
    repeated paragraphs across sources and preserving exact citation mapping.
    """
    t_start = time.perf_counter()
    cfg = get_research_config(mode)
    max_per_source = cfg.get("max_context_chars_per_source", MULTI_MAX_CONTEXT_CHARS_PER_SOURCE if mode not in ("deep", "comprehensive") else DEEP_MAX_CONTEXT_CHARS_PER_SOURCE)
    max_total = cfg.get("max_total_context_chars", MULTI_TOTAL_CONTEXT_CHARS if mode not in ("deep", "comprehensive") else DEEP_TOTAL_CONTEXT_CHARS)

    initial_chars = 0
    compressed_pack: List[Dict[str, Any]] = []
    seen_paragraph_signatures: Set[str] = set()
    duplicate_paras_removed = 0

    for item in evidence_pack:
        raw_text = str(item.get("content") or item.get("snippet") or "").strip()
        initial_chars += len(raw_text)

        cleaned_text = clean_source_boilerplate(raw_text)
        paragraphs = [p.strip() for p in re.split(r'\n\s*\n', cleaned_text) if p.strip()]
        if not paragraphs:
            paragraphs = [cleaned_text] if cleaned_text else []

        # Deduplicate paragraphs & score relevance
        scored_paras = []
        for idx, para in enumerate(paragraphs):
            sig = re.sub(r'[^a-z0-9]', '', para.lower()[:100])
            if sig and len(sig) > 20 and sig in seen_paragraph_signatures:
                duplicate_paras_removed += 1
                continue
            if sig and len(sig) > 20:
                seen_paragraph_signatures.add(sig)
            score = score_paragraph_relevance(para, query)
            scored_paras.append((score, idx, para))

        scored_paras.sort(key=lambda x: x[0], reverse=True)

        selected_paras = []
        curr_chars = 0
        for score, orig_idx, para in scored_paras:
            if curr_chars + len(para) + 2 > max_per_source:
                if not selected_paras:
                    selected_paras.append((orig_idx, para[:max_per_source]))
                break
            selected_paras.append((orig_idx, para))
            curr_chars += len(para) + 2

        # Restore original reading order
        selected_paras.sort(key=lambda x: x[0])
        compact_text = "\n\n".join(p[1] for p in selected_paras) if selected_paras else raw_text[:max_per_source]

        item_copy = dict(item)
        item_copy["compact_content"] = compact_text
        compressed_pack.append(item_copy)

    # Check total budget constraint
    total_chars = sum(len(it.get("compact_content", "")) for it in compressed_pack)
    if total_chars > max_total and compressed_pack:
        scale = max_total / float(total_chars)
        for it in compressed_pack:
            cur_compact = it.get("compact_content", "")
            allowed = max(250, int(len(cur_compact) * scale))
            it["compact_content"] = cur_compact[:allowed]

    final_chars = sum(len(it.get("compact_content", "")) for it in compressed_pack)
    dur_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

    stats = {
        "context_chars_before": initial_chars,
        "context_chars_after": final_chars,
        "compression_ratio": round(final_chars / max(1, initial_chars), 3),
        "compression_ms": dur_ms,
        "sources_compressed": len(compressed_pack),
        "duplicate_paragraphs_removed": duplicate_paras_removed
    }

    return compressed_pack, stats
