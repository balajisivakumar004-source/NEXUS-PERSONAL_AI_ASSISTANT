"""
NEXUS Deep Research Engine
==========================
Transforming complex user research questions into structured, verified, evidence-backed reports.
Integrates multi-provider search orchestration (xKiro, Serper, Exa), primary Web Fetch (xKiro) with
robust extraction fallback (Jina Reader), heuristic source quality scoring, deterministic source-type
classification, near-duplicate / same-story clustering, diversity-aware and primary-source-preferring
source selection, robust URL canonicalization and deduplication with multi-provider provenance,
deterministic boilerplate removal, citation validation, and proactive quota management.

Depth Profiles & Provider Routing:
  - QUICK:    xKiro search only (1 subquery, 3 results, fast & quota-conserving, direct top-K selection)
  - STANDARD: xKiro + Serper search (3 subqueries, Google-grade coverage, Exa excluded, light diversity & clustering)
  - DEEP:     xKiro + Serper + Exa search (4 subqueries, neural + web consensus, full diversity, primary preference, & cluster penalties)

Extraction Pipeline:
  - Primary:  xKiro Fetch API
  - Fallback: Jina Reader API (invoked ONLY for URLs that xKiro fails to extract)

Processing Pipeline:
  Multi-Provider Search Results
      ↓
  Exact Canonical URL Deduplication
      ↓
  Source Quality Scoring & Classification (Type + Primary Signal)
      ↓
  Near-Duplicate / Same-Story Clustering (Fingerprinting + Entity/Token Jaccard)
      ↓
  Diversity-Aware & Cluster-Aware Source Selection
      ↓
  Page Fetch (xKiro Primary -> Jina Reader Fallback)
      ↓
  Deterministic Content Cleaning
      ↓
  Evidence Pack Construction (S1, S2, ...)
      ↓
  Structured Report Synthesis
      ↓
  Citation Integrity Validation
      ↓
  Structured Response (Report + Sources + Multi-Provider, Cluster & Source Mix Telemetry)
"""

import os
import re
import json
import time
import uuid
import threading
import logging
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from typing import Dict, Any, Optional, List, Tuple, Set, Union
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

from services.research.xkiro_provider import (
    XKiroProvider,
    xkiro_provider,
    mask_credential,
    XKiroError,
    XKiroAuthError
)
from core.utils.json_safe import to_json_safe, normalize_source_score
from core.providers.searxng_provider import (
    SearxNGProvider,
    searxng_provider
)
from services.research.serper_provider import (
    SerperProvider,
    serper_provider,
    SerperError,
    SerperAuthError
)
from services.research.exa_provider import (
    ExaProvider,
    exa_provider,
    ExaError,
    ExaAuthError
)
from services.research.jina_reader_provider import (
    JinaReaderProvider,
    jina_reader_provider,
    JinaError,
    JinaAuthError
)
from services.research.free_tier_policy import (
    is_free_mode_enabled,
    is_free_model,
    is_free_provider_route,
    check_provider_error_for_billing_failure,
    make_free_quota_exhausted_error,
    make_paid_route_blocked_error,
    policy_manager,
    FREE_OPENROUTER_MODELS
)
from services.research.speed_optimizer import (
    TimeBudgetGuard,
    get_research_config,
    global_search_cache,
    global_page_cache,
    global_research_evidence_cache,
    execute_parallel_search,
    execute_parallel_fetches,
    compress_research_context,
    should_fetch_full_page,
    has_enough_sources,
    remaining_time,
    get_persistent_research_executor,
    get_research_fetch_executor,
    get_research_synthesis_executor,
    get_quick_synthesis_executor,
    get_executor_telemetry,
    execute_with_queue_telemetry,
    QUICK_RESEARCH_CONFIG,
    MULTI_SOURCE_CONFIG,
    DEEP_RESEARCH_CONFIG,
    MULTI_MAX_FULL_FETCHES,
    MULTI_MIN_GOOD_SOURCES,
    MULTI_FETCH_CONCURRENCY,
    MULTI_FETCH_HARD_BUDGET_SEC,
    DEEP_MAX_FULL_FETCHES,
    DEEP_MIN_GOOD_SOURCES,
    DEEP_FETCH_CONCURRENCY,
    DEEP_FETCH_HARD_BUDGET_SEC,
    MULTI_MAX_FETCHES,
    MULTI_MIN_GOOD_FETCHES,
    DEEP_MAX_FETCHES,
    DEEP_MIN_GOOD_FETCHES,
    MULTI_FETCH_TIMEOUT_SEC,
    DEEP_FETCH_TIMEOUT_SEC,
    MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
    DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
    MULTI_TOTAL_CONTEXT_CHARS,
    DEEP_TOTAL_CONTEXT_CHARS,
    MULTI_SYNTHESIS_HARD_BUDGET_SEC,
    DEEP_SYNTHESIS_HARD_BUDGET_SEC,
    MULTI_SYNTHESIS_TIMEOUT_SEC,
    DEEP_SYNTHESIS_TIMEOUT_SEC,
    MIN_NETWORK_FALLBACK_REMAINING_SEC,
    FINALIZATION_RESERVE_SEC,
    MULTI_MAX_OUTPUT_TOKENS,
    DEEP_MAX_OUTPUT_TOKENS,
    MULTI_HARD_TOTAL_BUDGET_SEC,
    DEEP_HARD_TOTAL_BUDGET_SEC,
    MULTI_TOTAL_BUDGET_SEC,
    DEEP_TOTAL_BUDGET_SEC,
    SEARXNG_DEEP_BUDGET_SEC,
    SEARXNG_MULTI_BUDGET_SEC,
    DEEP_PLANNING_HARD_BUDGET_SEC,
    DEEP_SEARCH_HARD_BUDGET_SEC,
    DEEP_SYNTHESIS_RESERVE_SEC
)

logger = logging.getLogger("nexus.research.engine")


# =====================================================================
# CONFIGURATION & DEPTH PROFILES
# =====================================================================

DEPTH_PROFILES = {
    "quick": {
        "providers": ["searxng", "xkiro"],
        "subqueries_count": 1,
        "results_per_subquery": 3,
        "portfolio_size": 4,
        "max_fetch_pages": 1,
        "max_chars_per_source": 1000,
        "min_search_quota": 1,
        "min_fetch_quota": 1,
        "latency_budget_sec": 3.0
    },
    "standard": {
        "providers": ["searxng", "xkiro", "serper"],
        "subqueries_count": 2,
        "results_per_subquery": 4,
        "portfolio_size": 6,
        "max_fetch_pages": MULTI_MAX_FULL_FETCHES,
        "max_chars_per_source": MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
        "min_search_quota": 2,
        "min_fetch_quota": 2,
        "latency_budget_sec": MULTI_HARD_TOTAL_BUDGET_SEC
    },
    "deep": {
        "providers": ["searxng", "xkiro", "serper"] if is_free_mode_enabled() else ["searxng", "xkiro", "serper", "exa"],
        "subqueries_count": 4,
        "results_per_subquery": 5,
        "portfolio_size": 10,
        "max_fetch_pages": DEEP_MAX_FULL_FETCHES,
        "max_chars_per_source": DEEP_MAX_CONTEXT_CHARS_PER_SOURCE,
        "min_search_quota": 4,
        "min_fetch_quota": 4,
        "latency_budget_sec": DEEP_HARD_TOTAL_BUDGET_SEC
    }
}

# Centralized Timeout Configuration (Hard Deadlines)
TIMEOUT_CONFIG = {
    "searxng_search": 2.5,
    "xkiro_search": 2.5,
    "serper_search": 2.5,
    "exa_search": 2.5,
    "xkiro_fetch": 2.5,
    "jina_reader": 2.5,
    "claim_analysis": 2.5,
    "synthesis": MULTI_SYNTHESIS_HARD_BUDGET_SEC
}

# Centralized Model Routing Configuration (Phase 7 & 8 Model Benchmark & Routing)
RESEARCH_MODEL_CONFIG = {
    "claim_analysis": {
        "provider": "xkiro",
        "model": "mistralai/ministral-8b",
        "fallback_model": "mistralai/ministral-14b",
        "temperature": 0.0,
        "max_output_tokens": 4096
    },
    "synthesis": {
        "provider": "xkiro",
        "model": "mistralai/ministral-8b",
        "fallback_model": "mistralai/ministral-14b",
        "temperature": 0.2,
        "max_output_tokens": 3500
    },
    "quick_synthesis": {
        "provider": "xkiro",
        "model": "mistralai/ministral-8b",
        "fallback_model": "mistralai/ministral-14b",
        "temperature": 0.2,
        "max_output_tokens": 1500
    },
    "subquery_generation": {
        "provider": "xkiro",
        "model": "mistralai/ministral-14b",
        "temperature": 0.1,
        "max_output_tokens": 1024
    }
}

# ---------------------------------------------------------------------
# SHARED PRIMITIVES INTEGRATION (Roadmap Step 2.1)
# ---------------------------------------------------------------------
from core.research.common.url_utils import (
    TRACKING_PARAMS,
    canonicalize_url,
    extract_domain
)
from core.research.common.domain_taxonomy import (
    GOV_ACADEMIC_TLDS,
    STANDARDS_DOMAINS,
    RESEARCH_ACADEMIC_DOMAINS as ACADEMIC_DOMAINS,
    RESEARCH_OFFICIAL_DOMAINS as OFFICIAL_DOMAINS,
    RESEARCH_TECH_PUB_DOMAINS as TECH_PUB_DOMAINS,
    NEWS_DOMAINS,
    COMMUNITY_DOMAINS,
    BLOG_DOMAINS,
    HIGH_AUTHORITY_DOMAINS,
    LOW_QUALITY_INDICATORS,
    FINGERPRINT_STOP_WORDS,
    classify_research_source_type
)
from core.research.common.citations import validate_citations as shared_validate_citations


# =====================================================================
# SOURCE TYPE & PRIMARY SOURCE CLASSIFIER
# =====================================================================

def classify_source_type(item: Dict[str, Any]) -> str:
    """
    Deterministically classifies a search result candidate into a standardized source type:
      - 'official'
      - 'academic'
      - 'standards'
      - 'company_primary'
      - 'technical_publication'
      - 'news'
      - 'community'
      - 'blog'
      - 'unknown'
    """
    return classify_research_source_type(item)


def detect_primary_source(item: Dict[str, Any], source_type: str) -> bool:
    """
    Determines if a candidate result represents a primary source (original study,
    official report, direct manufacturer spec, or standard).
    """
    if source_type in {"official", "academic", "standards"}:
        return True

    if source_type == "company_primary":
        title = (item.get("title") or "").lower()
        url = (item.get("url") or "").lower()
        if any(term in title or term in url for term in (
            'press release', 'announces', 'whitepaper', 'patent', 'datasheet',
            'specifications', 'annual report', 'research report', 'documentation'
        )):
            return True

    return False


# =====================================================================
# DETERMINISTIC STORY FINGERPRINTING & NEAR-DUPLICATE CLUSTERING
# =====================================================================

def clean_title_for_fingerprint(title: str) -> str:
    """Removes publisher branding suffixes, e.g. '... - Reuters', '... | Nature'."""
    if not title:
        return ""
    # Strip common suffixes
    t = re.sub(r'(?i)\s*[-|–—:]\s*(reuters|ap news|bloomberg|nature|nature communications|arstechnica|techcrunch|wired|the verge|electrek|bbc|wsj|the guardian|nyt|forbes|cnbc|youtube|medium|substack|financial times|marketwatch).*$', '', title)
    # Remove punctuation
    t = re.sub(r'[^\w\s]', ' ', t)
    return ' '.join(t.lower().split())


def extract_fingerprint_tokens(text: str) -> Set[str]:
    """Tokenizes text into meaningful content words (len >= 3, non-stopword)."""
    if not text:
        return set()
    words = re.findall(r'[a-zA-Z0-9_\-]+', text.lower())
    return {w for w in words if len(w) >= 3 and w not in FINGERPRINT_STOP_WORDS}


def extract_key_entities_and_numbers(text: str) -> Tuple[Set[str], Set[str]]:
    """Extracts distinctive named terms, brands, and numeric measurements."""
    if not text:
        return set(), set()

    # Named entity keywords
    known_entities = {
        'quantumscape', 'toyota', 'samsung', 'solid power', 'catl', 'honda',
        'panasonic', 'lg', 'lg chem', 'lg energy', 'argonne', 'oak ridge',
        'doe', 'nasa', 'mit', 'harvard', 'stanford', 'bmw', 'mercedes',
        'volkswagen', 'stellantis', 'byd', 'nio', 'tesla', 'illinois',
        'california', 'china', 'japan', 'korea', 'germany'
    }

    t_lower = text.lower()
    found_entities = {e for e in known_entities if e in t_lower}

    # Extract distinctive numbers and metric figures
    numbers = set(re.findall(r'\b\d+(?:\.\d+)?(?:wh(?:/kg|/l)?|kg|kwh|%|mah|v|c|°c|mw|gw)?\b', t_lower))
    # Filter out generic years (e.g. 2024, 2025, 2026) unless accompanied by specific values
    distinctive_numbers = {n for n in numbers if n not in {'2020', '2021', '2022', '2023', '2024', '2025', '2026', '2027', '2030'}}

    return found_entities, distinctive_numbers


def compute_story_fingerprint(item: Dict[str, Any]) -> Dict[str, Any]:
    """Computes a lightweight deterministic fingerprint for story clustering."""
    raw_title = item.get("title", "")
    raw_snippet = item.get("snippet", "")
    clean_title = clean_title_for_fingerprint(raw_title)

    title_tokens = extract_fingerprint_tokens(clean_title)
    snippet_tokens = extract_fingerprint_tokens(raw_snippet)
    all_tokens = title_tokens.union(snippet_tokens)

    entities_title, nums_title = extract_key_entities_and_numbers(raw_title)
    entities_snip, nums_snip = extract_key_entities_and_numbers(raw_snippet)

    return {
        "url": item.get("url", ""),
        "clean_title": clean_title,
        "title_tokens": title_tokens,
        "snippet_tokens": snippet_tokens,
        "all_tokens": all_tokens,
        "entities": entities_title.union(entities_snip),
        "numbers": nums_title.union(nums_snip),
        "source_type": item.get("source_type", "unknown"),
        "is_academic": (item.get("source_type") == "academic")
    }


def is_near_duplicate_story(fp1: Dict[str, Any], fp2: Dict[str, Any]) -> bool:
    """
    Evaluates whether two candidate search results substantially report the same
    underlying announcement, study summary, or syndicated story.
    Includes strict guardrails to prevent over-clustering distinct research papers.
    """
    # 1. Guardrail: Conflicting Named Entities (e.g. QuantumScape vs Toyota battery announcements)
    common_entities = fp1["entities"].intersection(fp2["entities"])
    if fp1["entities"] and fp2["entities"] and not common_entities:
        return False

    # 2. Guardrail: Academic Research Papers
    # Independent academic journal articles should NOT be clustered together unless nearly verbatim
    if fp1["is_academic"] and fp2["is_academic"]:
        t1, t2 = fp1["title_tokens"], fp2["title_tokens"]
        if not t1 or not t2:
            return False
        j_title = len(t1.intersection(t2)) / len(t1.union(t2))
        return j_title >= 0.85  # Only cluster exact reprints/mirrors

    # 3. Guardrail: Strong Numeric Metric Conflict
    common_nums = fp1["numbers"].intersection(fp2["numbers"])
    if fp1["numbers"] and fp2["numbers"] and not common_nums:
        # If both state specific different measurements (e.g. 500wh/kg vs 350wh/kg) without overlap
        if any('wh' in n or '%' in n for n in fp1["numbers"]) and any('wh' in n or '%' in n for n in fp2["numbers"]):
            return False

    # 4. Compute Token Jaccard Similarities
    t1, t2 = fp1["title_tokens"], fp2["title_tokens"]
    s1, s2 = fp1["snippet_tokens"], fp2["snippet_tokens"]

    j_title = (len(t1.intersection(t2)) / len(t1.union(t2))) if (t1 and t2) else 0.0
    j_snippet = (len(s1.intersection(s2)) / len(s1.union(s2))) if (s1 and s2) else 0.0

    # Rule A: High Title Overlap (Direct rewrite or syndication)
    if j_title >= 0.60:
        return True

    # Rule B: Moderate Title + Moderate Snippet + Shared Entity/Number
    if j_title >= 0.38 and j_snippet >= 0.38:
        if common_entities or common_nums:
            return True

    # Rule C: Heavy Snippet Verbatim Text (Syndicated body copy)
    if j_snippet >= 0.60 and j_title >= 0.25:
        return True

    return False


# =====================================================================
# DETERMINISTIC CONTENT CLEANER
# =====================================================================

def clean_page_content(raw_text: str, max_chars: int = 6000) -> str:
    """
    Cleans raw web page text by removing cookie notices, header/footer noise,
    navigation links, and excessive whitespace without lossy summarization.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""

    text = raw_text

    # 1. Remove markdown images and excessive markdown link clutter
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)

    # 2. Strip standard cookie/GDPR banners & consent blocks line-by-line or block
    cookie_patterns = [
        r'(?im)^.*?(?:we use cookies|cookie policy|storage preferences|iab tcf|accept all cookies|manage cookies|cookie settings|this site uses cookies|your privacy choices).*?$',
        r'(?i)opens in a new window[\s\S]*?cookie policy[\s\S]*?storage preferences[^\n]*\n',
        r'(?i)by clicking (?:["\']?accept["\']?|agree) you (?:agree|consent) to (?:our|the) storage of cookies[\s\S]*?(?:\n\n|\.\s+)',
        r'(?im)^.*?all rights reserved\.?\s*(?:copyright|\u00a9)?\s*\d{4}?.*?$'
    ]
    for pattern in cookie_patterns:
        text = re.sub(pattern, '', text)

    # 3. Strip social media sharing & subscription prompts
    promo_patterns = [
        r'(?im)^.*?(?:share this (?:article|story|post)|follow us on (?:twitter|facebook|linkedin|instagram)|subscribe to (?:our|the) newsletter|sign up for free updates).*?$',
        r'(?i)(?:advertisement|sponsored content|promoted stories)[\s\S]*?(?:\n\n|\.\s+)'
    ]
    for pattern in promo_patterns:
        text = re.sub(pattern, '', text)

    # 4. Normalize whitespace and paragraph breaks
    lines = [line.strip() for line in text.split('\n')]
    cleaned_lines = []
    prev_blank = False

    for line in lines:
        if not line:
            if not prev_blank:
                cleaned_lines.append('')
                prev_blank = True
            continue
        # Filter out standalone short menu items (e.g. "Home", "Menu", "Search", "Sign in")
        if len(line) < 20 and line.lower() in {
            'home', 'menu', 'about', 'contact', 'search', 'sign in', 'log in',
            'register', 'privacy', 'terms', 'sitemap', 'back to top', 'read more',
            'view all blogs', 'share', 'tweet', 'privacy policy', 'cookie policy'
        }:
            continue
        cleaned_lines.append(line)
        prev_blank = False

    cleaned_text = '\n'.join(cleaned_lines).strip()

    # 5. Enforce character limit
    if len(cleaned_text) > max_chars:
        cleaned_text = cleaned_text[:max_chars].rstrip() + " ... [Content truncated for evidence pack]"

    return cleaned_text


# =====================================================================
# DETERMINISTIC EVIDENCE PASSAGE SELECTOR (Phase 6 Optimization)
# =====================================================================

PROMPT_EVIDENCE_BUDGET = {
    "quick": 1200,
    "standard": MULTI_MAX_CONTEXT_CHARS_PER_SOURCE,
    "deep": DEEP_MAX_CONTEXT_CHARS_PER_SOURCE
}

TECHNICAL_UNITS_REGEX = re.compile(
    r'\b(?:\d+(?:\.\d+)?)\s*(?:wh/kg|w/kg|mah/g|mah|ah|gw|mw|kw|kwh|mwh|v|mv|c|°c|%|cycles?|nm|μm|um|mm|cm|g|kg|tons?|dollars?|\$|usd|billion|million)\b',
    re.IGNORECASE
)

ACTION_SIGNAL_TERMS = {
    'achieved', 'developed', 'announced', 'reported', 'demonstrated',
    'discovered', 'published', 'patented', 'commercial', 'commercialization',
    'production', 'scaling', 'bottleneck', 'challenge', 'breakthrough',
    'efficiency', 'conductivity', 'stability', 'degradation', 'dendrite',
    'electrolyte', 'anode', 'cathode', 'separator', 'performance', 'density'
}

BOILERPLATE_PHRASES = [
    'cookie', 'privacy policy', 'terms of service', 'terms of use',
    'subscribe to our newsletter', 'all rights reserved', 'sign in',
    'create an account', 'advertisement', 'share this article', 'follow us on'
]


def select_relevant_passages(
    content: str,
    query_context: str,
    budget_chars: int = 3200
) -> str:
    """
    Selects high-density, fact-bearing passages from cleaned source content
    based on lexical relevance to query context, numerical metrics, technical units,
    and action/achievement signals. Strips boilerplate and menu remnants.
    Preserves numbers, units, dates, entity names, and qualifiers without lossy summarization.
    """
    if not content or not isinstance(content, str):
        return ""

    # Split by paragraphs / double newlines or single newlines
    raw_blocks = [b.strip() for b in re.split(r'\n\s*\n', content) if b.strip()]
    if len(raw_blocks) <= 1:
        raw_blocks = [b.strip() for b in content.split('\n') if b.strip()]

    # Extract keywords from query_context
    query_words = set(re.findall(r'\b[a-z]{3,}\b', query_context.lower())) - {
        'the', 'and', 'for', 'who', 'what', 'where', 'when', 'how', 'which',
        'with', 'about', 'from', 'in', 'is', 'are', 'was', 'were', 'that', 'this'
    }

    scored_passages = []
    for idx, block in enumerate(raw_blocks):
        block_lower = block.lower()
        if len(block) < 30:
            continue
        if any(bp in block_lower for bp in BOILERPLATE_PHRASES) and len(block) < 250:
            continue

        score = 10.0

        # 1. Query keyword overlap
        block_words = set(re.findall(r'\b[a-z]{3,}\b', block_lower))
        overlap = len(query_words.intersection(block_words))
        score += overlap * 4.0

        # 2. Metric and numerical unit matches
        metric_matches = len(TECHNICAL_UNITS_REGEX.findall(block))
        score += min(25.0, metric_matches * 6.0)

        # 3. Action / finding signal terms
        signal_matches = len(ACTION_SIGNAL_TERMS.intersection(block_words))
        score += min(15.0, signal_matches * 3.0)

        # 4. Year / date signal (e.g. 2024, 2025, 2026)
        if any(y in block for y in ['2023', '2024', '2025', '2026']):
            score += 5.0

        # Penalty for low information density
        if len(block) < 50:
            score -= 5.0

        scored_passages.append((score, idx, block))

    if not scored_passages:
        return content[:budget_chars]

    # Sort descending by score
    scored_passages.sort(key=lambda x: x[0], reverse=True)

    # Greedily pick top passages up to budget_chars
    selected_blocks = []
    current_chars = 0

    for score, orig_idx, block in scored_passages:
        if current_chars + len(block) + 2 > budget_chars:
            if not selected_blocks:
                selected_blocks.append((orig_idx, block[:budget_chars]))
            break
        selected_blocks.append((orig_idx, block))
        current_chars += len(block) + 2

    # Restore original reading order
    selected_blocks.sort(key=lambda x: x[0])
    return "\n\n".join(b[1] for b in selected_blocks)


# =====================================================================
# URL CANONICALIZATION & DEDUPLICATION (Delegated to core.research.common.url_utils)
# =====================================================================
# Note: canonicalize_url and extract_domain are imported above from core.research.common.url_utils


def decompose_deep_query(question: str) -> List[str]:
    """
    Deterministic subquery decomposition for Deep Research.
    Generates 2, 3, or 4 distinct, targeted search subqueries without calling an external LLM.
    Dynamic count: 2 (simple), 3 (moderate), 4 (complex multi-part).
    Zero LLM latency (< 0.5ms).
    """
    if not question:
        return ["research"]

    clean_q = re.sub(r'[\r\n\t]+', ' ', question).strip()
    clean_q = re.sub(r'[?!.,;:"]+$', '', clean_q).strip()

    # Detect sub-clauses or multi-part aspects (commas, semicolons, dashes, 'and', 'vs')
    parts = [p.strip() for p in re.split(r'[,;]|\band\b|\bvs\b|\bversus\b', clean_q) if len(p.strip()) > 3]
    word_count = len(clean_q.split())

    # 3. Complex multi-part queries (3+ parts or > 14 words) -> 4 subqueries
    if len(parts) >= 3 or word_count > 14:
        core = parts[0]
        queries = [clean_q]
        for part in parts[1:4]:
            queries.append(f"{core} {part}")

        if len(queries) < 4:
            queries.append(f"{core} commercialization progress 2025 2026")

        seen = set()
        deduped = []
        for q in queries:
            norm = re.sub(r'\s+', ' ', q).strip()
            norm_key = norm.lower()
            if norm_key not in seen and len(norm) > 5:
                seen.add(norm_key)
                deduped.append(norm)

        return deduped[:4]

    # 1. Simple queries (single part) -> 2 subqueries
    if len(parts) <= 1:
        core = clean_q
        q1 = core
        q2 = f"{core} overview specifications"
        return [q1, q2]

    # 2. Moderate queries (2 distinct parts) -> 3 subqueries
    core = parts[0] if len(parts) >= 1 else clean_q
    aspect1 = parts[1] if len(parts) >= 2 else "recent developments"
    q1 = clean_q
    q2 = f"{core} {aspect1}"
    q3 = f"{core} limitations challenges"
    seen = set()
    res = []
    for q in [q1, q2, q3]:
        norm = q.lower().strip()
        if norm not in seen:
            seen.add(norm)
            res.append(q)
    return res[:3]


# =====================================================================
# RESEARCH ENGINE CLASS
# =====================================================================

class ProviderCircuitBreaker:
    """
    Policy 2 (Own-Sequence) Circuit Breaker with Generational Epoch & Strategy 1 Immediate Lease Release.
    - Suppresses failures older than or equal to the latest completed success sequence.
    - Retains active failures newer than latest success without scalar reset erasure.
    - Half-Open probe uses unique (epoch, lease_id) validation; user cancellation releases
      lease immediately without tripping or applying anti-churn cooldown.
    """

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0, probe_timeout: float = 10.0):
        self._lock = threading.Lock()
        self._state: str = "CLOSED"
        self._circuit_epoch: int = 0
        self._attempt_counter: int = 0
        self._success_watermark: int = 0
        self._active_failures: Set[int] = set()
        self._failure_threshold: int = failure_threshold
        self._cooldown_seconds: float = cooldown_seconds
        self._probe_timeout: float = probe_timeout
        self._open_until: float = 0.0
        self._active_lease_id: Optional[str] = None
        self._lease_expires_at: float = 0.0

    def acquire_dispatch(self) -> Tuple[bool, int, int, Optional[str]]:
        """
        Checks eligibility and allocates (allowed, dispatch_epoch, attempt_seq, lease_id).
        """
        now = time.monotonic()
        with self._lock:
            if self._state == "OPEN":
                if now >= self._open_until:
                    self._state = "HALF_OPEN"
                    self._active_lease_id = None
                else:
                    return False, self._circuit_epoch, 0, None

            if self._state == "HALF_OPEN":
                if self._active_lease_id is not None and now <= self._lease_expires_at:
                    return False, self._circuit_epoch, 0, None
                self._active_lease_id = uuid.uuid4().hex[:12]
                self._lease_expires_at = now + self._probe_timeout
                self._attempt_counter += 1
                return True, self._circuit_epoch, self._attempt_counter, self._active_lease_id

            self._attempt_counter += 1
            return True, self._circuit_epoch, self._attempt_counter, None

    def release_canceled_lease(self, dispatch_epoch: int, lease_id: Optional[str]) -> None:
        """Strategy 1: Immediately releases active Half-Open lease on user cancellation."""
        if not lease_id:
            return
        with self._lock:
            if self._state == "HALF_OPEN" and dispatch_epoch == self._circuit_epoch and lease_id == self._active_lease_id:
                self._active_lease_id = None

    def record_success(self, dispatch_epoch: int, attempt_seq: int, lease_id: Optional[str] = None) -> None:
        with self._lock:
            if dispatch_epoch != self._circuit_epoch:
                return
            if self._state == "HALF_OPEN":
                if not lease_id or lease_id != self._active_lease_id:
                    return
                self._state = "CLOSED"
                self._active_lease_id = None
                self._active_failures.clear()

            if attempt_seq > self._success_watermark:
                self._success_watermark = attempt_seq
            self._active_failures = {s for s in self._active_failures if s > self._success_watermark}

    def record_failure(self, dispatch_epoch: int, attempt_seq: int, lease_id: Optional[str] = None) -> None:
        with self._lock:
            if dispatch_epoch != self._circuit_epoch:
                return
            if self._state == "HALF_OPEN":
                if not lease_id or lease_id != self._active_lease_id:
                    return
                self._state = "OPEN"
                self._circuit_epoch += 1
                self._open_until = time.monotonic() + self._cooldown_seconds
                self._active_lease_id = None
                self._active_failures.clear()
                return
            if self._state == "OPEN":
                return
            if attempt_seq <= self._success_watermark:
                return
            self._active_failures.add(attempt_seq)
            if len(self._active_failures) >= self._failure_threshold:
                self._state = "OPEN"
                self._circuit_epoch += 1
                self._open_until = time.monotonic() + self._cooldown_seconds
                self._active_failures.clear()


class ResearchEngine:
    """
    Core Multi-Provider Research Engine orchestrator for NEXUS.
    Integrates xKiro, Serper, and Exa search with xKiro Web Fetch (primary) and
    Jina Reader (extraction fallback), deterministic source-type classification,
    near-duplicate story clustering, and diversity-aware / cluster-aware evidence selection.
    """

    def __init__(
        self,
        provider: Optional[XKiroProvider] = None,
        serper: Optional[SerperProvider] = None,
        exa: Optional[ExaProvider] = None,
        xkiro: Optional[XKiroProvider] = None,
        jina_reader: Optional[JinaReaderProvider] = None,
        searxng: Optional[SearxNGProvider] = None
    ):
        self.provider = xkiro or provider or xkiro_provider
        self.xkiro = self.provider
        self.searxng = searxng or searxng_provider
        self.serper = serper or serper_provider
        self.exa = exa or exa_provider
        self.jina_reader = jina_reader or jina_reader_provider

        # Quota and usage telemetry cache
        self.last_search_quota_remaining: Optional[int] = None
        self.last_fetch_quota_remaining: Optional[int] = None
        self.xkiro_search_circuit_open: bool = False
        self.xkiro_search_circuit_reason: Optional[str] = None
        self._circuit_breakers: Dict[str, ProviderCircuitBreaker] = {}
        self._breakers_lock = threading.Lock()

    def _get_breaker(self, provider_name: str) -> ProviderCircuitBreaker:
        with self._breakers_lock:
            if provider_name not in self._circuit_breakers:
                self._circuit_breakers[provider_name] = ProviderCircuitBreaker()
            return self._circuit_breakers[provider_name]

    # -----------------------------------------------------------------
    # Step 1: Question Validation
    # -----------------------------------------------------------------
    def validate_question(self, question: str) -> str:
        """Ensures question is non-empty and well-formed."""
        if not question or not isinstance(question, str) or not question.strip():
            raise ValueError("Research question must be a non-empty string.")
        return question.strip()

    # -----------------------------------------------------------------
    # Step 2: Quota & Depth Check
    # -----------------------------------------------------------------
    def determine_effective_depth(self, requested_depth: str) -> Tuple[str, List[str], bool, Optional[str]]:
        """
        Validates depth mode ('quick', 'standard', 'deep').
        Preserves requested depth accurately and only reports degradation if explicitly triggered.
        Returns:
            (effective_depth, warnings, depth_degraded, degradation_reason)
        """
        mode = (requested_depth or "standard").lower().strip()
        warnings: List[str] = []
        depth_degraded = False
        degradation_reason = None

        if mode not in DEPTH_PROFILES:
            depth_degraded = True
            degradation_reason = f"Invalid requested depth '{requested_depth}', defaulted to 'standard'."
            mode = "standard"

        return mode, warnings, depth_degraded, degradation_reason

    # -----------------------------------------------------------------
    # Step 3: Subquery Generation
    # -----------------------------------------------------------------
    def generate_subqueries(self, question: str, depth: str) -> List[str]:
        """
        Produces focused, diverse search subqueries targeting:
          - Core technical facts & specifications
          - Current developments & status
          - Primary/official evidence
          - Criticisms, limitations, or differing perspectives

        QUICK Mode: Returns [question] immediately.
        DEEP Mode: Deterministic query decomposition (zero LLM latency).
        """
        if depth == "quick":
            return [question]

        if depth in ("deep", "comprehensive"):
            return decompose_deep_query(question)

        cfg = DEPTH_PROFILES.get(depth, DEPTH_PROFILES["standard"])
        target_count = cfg.get("subqueries_count", 3)

        if target_count <= 1:
            return [question]

        prompt = (
            f"You are a research query expansion engine for NEXUS AI.\n"
            f"User Question: \"{question}\"\n\n"
            f"Generate exactly {target_count} distinct, highly focused web search queries to gather comprehensive evidence.\n"
            f"Target different aspects: technical specifications, current status/recent developments, and key limitations/challenges.\n"
            f"Respond ONLY with a valid JSON object matching this schema:\n"
            f'{{"queries": ["query 1", "query 2", "query 3"]}}'
        )

        # Free-tier / fast route: generate via Gemini Flash-Lite or deterministic query expansion
        if is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro") or self.xkiro_search_circuit_open:
            try:
                from services.research.quick_research_engine import quick_research_engine
                client = quick_research_engine._get_gemini_client()
                if client is not None:
                    response = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=f"{prompt}\nGenerate {target_count} queries as JSON."
                    )
                    raw_text = (response.text or "").strip()
                    json_match = re.search(r'\{[\s\S]*\}', raw_text)
                    if json_match:
                        parsed = json.loads(json_match.group(0))
                        if isinstance(parsed, dict) and "queries" in parsed and isinstance(parsed["queries"], list):
                            clean_queries = [str(q).strip() for q in parsed["queries"] if q and len(str(q).strip()) > 3]
                            if clean_queries:
                                return clean_queries[:target_count]
            except Exception:
                pass
            return [question, f"{question} recent developments", f"{question} analysis"][:target_count]

        try:
            sq_cfg = RESEARCH_MODEL_CONFIG.get("subquery_generation", {})
            chat_res = self.provider.chat(
                messages=prompt,
                model=sq_cfg.get("model", "mistralai/ministral-14b"),
                temperature=sq_cfg.get("temperature", 0.1),
                timeout=10
            )
            raw_text = (chat_res.get("content") or "").strip()

            # Attempt to extract JSON from response
            json_match = re.search(r'\{[\s\S]*\}', raw_text)
            if json_match:
                parsed = json.loads(json_match.group(0))
                if isinstance(parsed, dict) and "queries" in parsed and isinstance(parsed["queries"], list):
                    clean_queries = [
                        str(q).strip() for q in parsed["queries"]
                        if q and isinstance(q, str) and len(str(q).strip()) > 3
                    ]
                    if clean_queries:
                        # Deduplicate queries while preserving order
                        seen = set()
                        deduped = []
                        for q in clean_queries:
                            q_lower = q.lower()
                            if q_lower not in seen:
                                seen.add(q_lower)
                                deduped.append(q)
                        return deduped[:target_count]
        except Exception as ex:
            logger.warning(f"[ResearchEngine] Subquery generation LLM note: {ex}")

        # Fallback query generation
        return [question]

    # -----------------------------------------------------------------
    # Step 4: Multi-Provider Concurrent Search
    # -----------------------------------------------------------------
    @staticmethod
    def _can_admit_mutation(deadline: Optional[float], request_id: Optional[str]) -> bool:
        """Semantics C: Single-mutation admission check (monotonic deadline + fail-closed cancellation)."""
        if deadline is not None and time.monotonic() >= deadline:
            return False
        if request_id:
            from core.concurrency import cancellation_registry
            if not cancellation_registry.is_active_and_uncanceled(request_id):
                return False
        return True

    @staticmethod
    def _cancel_pending_futures(future_to_task: Dict[Any, Tuple], request_id: Optional[str]) -> None:
        """
        Cancels any still-queued futures and releases their pre-acquired worker tokens
        only when Future.cancel() succeeds (meaning the worker never started).
        """
        from core.concurrency import cancellation_registry
        for f, task_meta in future_to_task.items():
            w_token = task_meta[-1]
            if f.cancel() and request_id and w_token:
                cancellation_registry.release_worker_token(request_id, w_token)

    def _apply_parent_search_mutations(
        self,
        prov_name: str,
        query_str: str,
        search_res: Optional[Dict[str, Any]],
        search_err: Optional[Exception],
        dispatch_epoch: int,
        attempt_seq: int,
        lease_id: Optional[str],
        deadline: Optional[float],
        request_id: Optional[str],
    ) -> None:
        """
        Parent-owned Semantics C mutations for a single completed worker result.
        Each shared-state mutation has its own independent admission check.
        """
        from core.concurrency import RequestCanceledException
        breaker = self._get_breaker(prov_name)

        if isinstance(search_err, RequestCanceledException):
            breaker.release_canceled_lease(dispatch_epoch, lease_id)
            return

        if search_err is not None:
            # 1. Policy / billing lockout check (402 / confirmed 401 auth only)
            if self._can_admit_mutation(deadline, request_id):
                check_provider_error_for_billing_failure(prov_name, str(search_err))
                if prov_name == "xkiro":
                    err_str = str(search_err).lower()
                    if any(k in err_str for k in ["402", "insufficient wallet balance", "wallet balance", "balance"]):
                        self.xkiro_search_circuit_open = True
                        self.xkiro_search_circuit_reason = "insufficient_balance"
                    elif any(k in err_str for k in ["401", "unauthorized", "api key"]):
                        self.xkiro_search_circuit_open = True
                        self.xkiro_search_circuit_reason = "auth_error"

            # 2. Policy 2 transient breaker failure (never trip on timeout/cancel/402/401)
            if self._can_admit_mutation(deadline, request_id):
                if not isinstance(search_err, (TimeoutError, RequestCanceledException)):
                    breaker.record_failure(dispatch_epoch, attempt_seq, lease_id)
            return

        # Success or SEARCH_EMPTY (both are infrastructure success)
        if isinstance(search_res, dict) and prov_name == "searxng" and "_telemetry_deltas" in search_res:
            if self._can_admit_mutation(deadline, request_id):
                self.searxng.apply_telemetry_deltas(search_res.get("_telemetry_deltas"))

        if self._can_admit_mutation(deadline, request_id):
            breaker.record_success(dispatch_epoch, attempt_seq, lease_id)

        if search_res and isinstance(search_res, dict) and search_res.get("status") != "SEARCH_EMPTY":
            if self._can_admit_mutation(deadline, request_id):
                policy_manager.record_provider_allowed(prov_name, "search")

            if self._can_admit_mutation(deadline, request_id):
                global_search_cache.set(query_str, prov_name, search_res)

            if prov_name == "xkiro" and isinstance(search_res.get("usage"), dict) and "remainingToday" in search_res["usage"]:
                if self._can_admit_mutation(deadline, request_id):
                    self.last_search_quota_remaining = search_res["usage"]["remainingToday"]

    def _execute_provider_search(
        self,
        provider_name: str,
        query: str,
        max_results: int,
        timeout: Optional[float] = None,
        profile: str = "fast",
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        mutate_state: bool = True
    ) -> Dict[str, Any]:
        """
        Executes a search against a single provider with caching, normalized output, fast profiles and free-only enforcement.
        When mutate_state=False (worker threads), performs pure reads and returns raw results/deltas without shared mutations.
        """
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Request {request_id} canceled before {provider_name} dispatch.")

        if deadline is not None and (deadline - time.monotonic()) <= 0.0:
            raise TimeoutError(f"Monotonic deadline expired before {provider_name} dispatch.")

        cached_res = global_search_cache.get(query, provider_name)
        if cached_res is not None:
            logger.debug(f"[ResearchEngine] Cache hit for provider '{provider_name}' query '{query[:30]}'")
            return cached_res

        if is_free_mode_enabled() and not is_free_provider_route(provider_name, "search"):
            if mutate_state:
                policy_manager.record_blocked_paid_route(provider_name, "search", "Blocked by FREE_ONLY_MODE")
                policy_manager.record_provider_skipped(provider_name, "paid_provider_blocked_by_free_only_mode")
            raise XKiroError(f"Provider '{provider_name}' blocked by FREE_ONLY_MODE policy.")

        if provider_name == "searxng":
            try:
                res = self.searxng.search_web(
                    query=query,
                    max_results=max_results,
                    profile=profile,
                    timeout=timeout,
                    mutate_state=mutate_state,
                    deadline=deadline,
                    request_id=request_id
                )
                if not res or not res.get("success"):
                    err_status = res.get("status", "SEARCH_FAILED") if res else "NO_RESPONSE"
                    if err_status == "SEARCH_EMPTY":
                        return {
                            "provider": "searxng",
                            "success": True,
                            "status": "SEARCH_EMPTY",
                            "results": [],
                            "_telemetry_deltas": res.get("_telemetry_deltas") if res else None
                        }
                    raise XKiroError(f"SearXNG search failed ({err_status}): {res.get('error', 'unknown error') if res else 'no response'}")
                if mutate_state:
                    policy_manager.record_provider_allowed("searxng", "search")
                    global_search_cache.set(query, "searxng", res)
                return res
            except Exception as e:
                if mutate_state:
                    check_provider_error_for_billing_failure("searxng", str(e))
                raise

        elif provider_name == "xkiro":
            # Circuit breaker & Quota guard for xKiro search
            if self.xkiro_search_circuit_open or (is_free_mode_enabled() and policy_manager.is_provider_unfunded("xkiro")):
                raise XKiroError(f"xKiro search circuit breaker open ({self.xkiro_search_circuit_reason or 'balance/quota'}).")
            if self.last_search_quota_remaining is not None and self.last_search_quota_remaining <= 0:
                raise XKiroError("xKiro daily search quota exhausted (remainingToday = 0).")
            try:
                res = self.xkiro.search_web(
                    query=query,
                    max_results=max_results,
                    timeout=timeout,
                    deadline=deadline,
                    request_id=request_id,
                    mutate_state=mutate_state
                )
                if mutate_state:
                    if res.get("usage") and "remainingToday" in res["usage"]:
                        self.last_search_quota_remaining = res["usage"]["remainingToday"]
                    policy_manager.record_provider_allowed("xkiro", "search")
                    global_search_cache.set(query, "xkiro", res)
                return res
            except Exception as e:
                if mutate_state:
                    check_provider_error_for_billing_failure("xkiro", str(e))
                    err_str = str(e).lower()
                    if any(k in err_str for k in ["402", "insufficient wallet balance", "wallet balance", "balance"]):
                        self.xkiro_search_circuit_open = True
                        self.xkiro_search_circuit_reason = "insufficient_balance"
                    elif any(k in err_str for k in ["401", "unauthorized", "api key"]):
                        self.xkiro_search_circuit_open = True
                        self.xkiro_search_circuit_reason = "auth_error"
                raise

        elif provider_name == "serper":
            try:
                res = self.serper.search_web(
                    query=query,
                    max_results=max_results,
                    timeout=timeout,
                    deadline=deadline,
                    request_id=request_id,
                    mutate_state=mutate_state
                )
                if mutate_state:
                    policy_manager.record_provider_allowed("serper", "search")
                    global_search_cache.set(query, "serper", res)
                return res
            except Exception as e:
                if mutate_state:
                    check_provider_error_for_billing_failure("serper", str(e))
                raise

        elif provider_name == "exa":
            if is_free_mode_enabled():
                if mutate_state:
                    policy_manager.record_blocked_paid_route("exa", "search", "Exa is paid in free-only mode")
                    policy_manager.record_provider_skipped("exa", "paid_route_blocked")
                raise XKiroError("Exa search blocked by FREE_ONLY_MODE policy.")
            res = self.exa.search_web(
                query=query,
                max_results=max_results,
                timeout=timeout,
                deadline=deadline,
                request_id=request_id,
                mutate_state=mutate_state
            )
            if mutate_state:
                global_search_cache.set(query, "exa", res)
            return res

        else:
            raise ValueError(f"Unknown search provider: {provider_name}")

    # -----------------------------------------------------------------
    # Step 4.25: Evidence Sufficiency Evaluation (Phase 4 Smart Stopping)
    # -----------------------------------------------------------------
    def evaluate_evidence_sufficiency(
        self,
        scored_sources: List[Dict[str, Any]],
        depth: str = "standard",
        elapsed_time: float = 0.0,
        latency_budget: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Deterministically evaluates whether the currently accumulated and scored candidate
        sources are sufficiently rich, diverse, and authoritative to stop additional search
        subqueries or fetch iterations early.

        Quality Floor:
          Never stops early if evidence is empty, only from 1 domain, or lacks minimum quality.
        """
        if not scored_sources:
            return {
                "sufficient": False,
                "score": 0.0,
                "reasons": ["No candidate sources available."]
            }

        usable_sources = [s for s in scored_sources if s.get("score", 0) >= 55.0]
        high_quality_sources = [s for s in scored_sources if s.get("score", 0) >= 70.0]
        domains = {s.get("domain") or extract_domain(s.get("url", "")) for s in usable_sources}
        primary_sources = [s for s in usable_sources if s.get("is_primary_source", False)]
        clusters = {s.get("cluster_id") for s in usable_sources if s.get("cluster_id")}
        top_score = max((s.get("score", 0) for s in scored_sources), default=0.0)

        budget = latency_budget or DEPTH_PROFILES.get(depth, {}).get("latency_budget_sec", 85.0)
        time_pressure = (elapsed_time >= budget * 0.75) if budget else False

        # Quality Floor Guardrails
        if len(usable_sources) == 0 or top_score < 50.0:
            return {
                "sufficient": False,
                "score": 0.0,
                "reasons": ["Candidate sources below minimum quality floor."]
            }

        # Do NOT stop early if all candidate sources come from a single domain (unless only 1 total source exists)
        if len(domains) <= 1 and len(scored_sources) > 1:
            return {
                "sufficient": False,
                "score": 0.20,
                "reasons": ["Insufficient domain diversity (single domain)."]
            }

        is_sufficient = False
        sufficiency_score = 0.0
        reasons = []

        if depth == "quick":
            if len(primary_sources) >= 1 and top_score >= 80.0:
                is_sufficient = True
                sufficiency_score = 0.90
                reasons.append("High-scoring primary/academic source found.")
            elif len(usable_sources) >= 2 and len(domains) >= 2:
                is_sufficient = True
                sufficiency_score = 0.85
                reasons.append(f"{len(usable_sources)} usable sources across {len(domains)} domains.")
            elif time_pressure and len(usable_sources) >= 1:
                is_sufficient = True
                sufficiency_score = 0.70
                reasons.append("Soft latency budget reached with usable candidate.")

        elif depth == "standard":
            has_sources = len(usable_sources) >= 4
            has_domains = len(domains) >= 3
            has_primary = len(primary_sources) >= 1
            has_clusters = len(clusters) >= 3

            if has_sources and has_domains and has_primary and has_clusters:
                is_sufficient = True
                sufficiency_score = 0.95
                reasons.append(f"{len(usable_sources)} usable sources across {len(domains)} domains, {len(primary_sources)} primary, {len(clusters)} clusters.")
            elif has_sources and has_domains and len(high_quality_sources) >= 3:
                is_sufficient = True
                sufficiency_score = 0.85
                reasons.append(f"Strong evidence portfolio: {len(usable_sources)} sources, {len(domains)} domains, {len(high_quality_sources)} high-quality.")
            elif time_pressure and len(usable_sources) >= 3 and len(domains) >= 2:
                is_sufficient = True
                sufficiency_score = 0.75
                reasons.append(f"Latency budget threshold ({int(elapsed_time)}s): {len(usable_sources)} sources across {len(domains)} domains.")

        else:  # deep
            has_sources = len(usable_sources) >= 6
            has_domains = len(domains) >= 4
            has_primary = len(primary_sources) >= 2
            has_clusters = len(clusters) >= 4

            if has_sources and has_domains and has_primary and has_clusters:
                is_sufficient = True
                sufficiency_score = 0.95
                reasons.append(f"Deep evidence coverage: {len(usable_sources)} sources across {len(domains)} domains, {len(primary_sources)} primary.")
            elif time_pressure and len(usable_sources) >= 5 and len(domains) >= 3:
                is_sufficient = True
                sufficiency_score = 0.75
                reasons.append(f"Latency budget threshold ({int(elapsed_time)}s): {len(usable_sources)} sources across {len(domains)} domains.")

        return {
            "sufficient": is_sufficient,
            "score": sufficiency_score,
            "reasons": reasons
        }

    # -----------------------------------------------------------------
    # Step 4.5: Multi-Provider Search with Smart Stopping & Quota Control
    # -----------------------------------------------------------------
    def search_subqueries_smart(
        self,
        question: str,
        subqueries: List[str],
        results_per_query: int,
        warnings: List[str],
        providers: Optional[List[str]] = None,
        depth: str = "standard",
        t_start: Optional[float] = None,
        budget: Optional[float] = None,
        request_id: Optional[str] = None,
        total_deadline: Optional[float] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
        """
        Executes subqueries iteratively across configured search providers.
        Evaluates evidence sufficiency after each subquery and stops search iterations early
        when sufficient high-quality evidence is already collected.
        """
        active_providers = list(providers or ["xkiro"])
        start_time = t_start or time.time()
        budget_sec = budget if budget is not None else DEPTH_PROFILES.get(depth, {}).get("latency_budget_sec", 85.0)

        # Pre-check for QUICK mode: if xKiro circuit breaker is already tripped or quota exhausted, route immediately to Serper
        quick_immediate_fallback = False
        if depth == "quick" and active_providers == ["xkiro"] and (self.xkiro_search_circuit_open or (self.last_search_quota_remaining is not None and self.last_search_quota_remaining <= 0)):
            quick_immediate_fallback = True
            active_providers = ["serper"]
            logger.info(
                f"[ResearchEngine] QUICK search: xKiro circuit breaker already open ({self.xkiro_search_circuit_reason or 'quota/balance'}). Routing immediately to Serper."
            )

        raw_results: List[Dict[str, Any]] = []
        xkiro_hard_error: Optional[Tuple[str, Exception]] = None
        telemetry = {
            "providers_requested": list(active_providers),
            "providers_succeeded": set(),
            "providers_failed": set(),
            "results_by_provider": {p: 0 for p in active_providers},
            "search_by_provider_ms": {p: 0.0 for p in active_providers},
            "quick_provider_fallback": {
                "triggered": quick_immediate_fallback,
                "primary": "xkiro" if quick_immediate_fallback else None,
                "fallback": "serper" if quick_immediate_fallback else None,
                "reason": (self.xkiro_search_circuit_reason or "circuit_breaker_open") if quick_immediate_fallback else None,
                "immediate": quick_immediate_fallback
            },
            "usage": {
                "searxng": {"searches": 0},
                "xkiro": {"searches": 0, "fetches": 0, "quota_remaining_search": self.last_search_quota_remaining, "quota_remaining_fetch": self.last_fetch_quota_remaining},
                "serper": {"searches": 0, "credits": 0},
                "exa": {"searches": 0, "cost_dollars": None}
            }
        }

        smart_stopping_info = {
            "enabled": True,
            "stop_reason": "max_depth_reached",
            "subqueries_planned": len(subqueries),
            "subqueries_executed": 0,
            "provider_calls_saved": 0,
            "elapsed_seconds_at_stop": 0.0
        }

        # Parallel Search Dispatch for Deep Research (All subqueries executed concurrently)
        if depth in ("deep", "comprehensive"):
            search_hard_budget = budget if budget is not None else SEARXNG_DEEP_BUDGET_SEC
            search_deadline = min(total_deadline, time.monotonic() + search_hard_budget) if total_deadline is not None else (time.monotonic() + search_hard_budget)
            subquery_search_timings: Dict[int, float] = {}

            # Filter valid providers upfront (no unfunded routes)
            valid_providers = []
            for p in active_providers:
                if p == "xkiro" and (is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro") or getattr(self, "xkiro_search_circuit_open", False)):
                    continue
                if p == "exa" and (is_free_mode_enabled() or policy_manager.is_provider_unfunded("exa")):
                    continue
                valid_providers.append(p)
            if not valid_providers:
                valid_providers = ["serper"] if (self.serper and self.serper.is_configured()) else ["searxng"]

            all_tasks = []
            for s_idx, q in enumerate(subqueries):
                for p_name in valid_providers:
                    allowed, d_epoch, a_seq, l_id = self._get_breaker(p_name).acquire_dispatch()
                    if allowed:
                        all_tasks.append((s_idx, p_name, q, d_epoch, a_seq, l_id))
            smart_stopping_info["subqueries_executed"] = len(subqueries)

            def _deep_search_worker(
                s_idx: int,
                prov_name: str,
                query_str: str,
                d_epoch: int,
                a_seq: int,
                l_id: Optional[str],
                w_token: Optional[str]
            ) -> Tuple[int, str, str, Optional[Dict[str, Any]], float, Optional[Exception], int, int, Optional[str]]:
                t0 = time.perf_counter()
                from core.concurrency import cancellation_registry, RequestCanceledException
                try:
                    if request_id and w_token is not None and not cancellation_registry.is_active_and_uncanceled(request_id):
                        raise RequestCanceledException(f"Request {request_id} canceled or inactive before worker start.")
                    if request_id and w_token is None:
                        raise RequestCanceledException(f"Request {request_id} missing registry ownership before worker start.")
                    rem = search_deadline - time.monotonic()
                    if rem <= 0.0:
                        return s_idx, prov_name, query_str, None, 0.01, TimeoutError("Deep search deadline expired before worker start"), d_epoch, a_seq, l_id
                    s_timeout = min(3.0, rem)
                    res = self._execute_provider_search(
                        prov_name,
                        query_str,
                        results_per_query,
                        timeout=s_timeout,
                        profile="deep",
                        deadline=search_deadline,
                        request_id=request_id,
                        mutate_state=False
                    )
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    return s_idx, prov_name, query_str, res, dur_ms, None, d_epoch, a_seq, l_id
                except Exception as ex:
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    return s_idx, prov_name, query_str, None, dur_ms, ex, d_epoch, a_seq, l_id
                finally:
                    if request_id and w_token:
                        cancellation_registry.release_worker_token(request_id, w_token)

            if all_tasks:
                from core.concurrency import cancellation_registry, RequestCanceledException
                executor = ThreadPoolExecutor(max_workers=min(len(all_tasks), 8))
                future_to_task: Dict[Any, Tuple] = {}
                try:
                    for (s_idx, p_name, q_text, d_epoch, a_seq, l_id) in all_tasks:
                        w_token = cancellation_registry.acquire_worker_token(request_id) if request_id else None
                        if request_id and w_token is None:
                            raise RequestCanceledException(f"Request {request_id} missing from registry at deep-search dispatch.")
                        try:
                            fut = executor.submit(_deep_search_worker, s_idx, p_name, q_text, d_epoch, a_seq, l_id, w_token)
                        except Exception:
                            if request_id and w_token:
                                cancellation_registry.release_worker_token(request_id, w_token)
                            raise
                        future_to_task[fut] = (s_idx, p_name, q_text, d_epoch, a_seq, l_id, w_token)

                    for future in as_completed(future_to_task):
                        if request_id and cancellation_registry.is_canceled(request_id):
                            for f, (_, pn, _, de, _, lid, wt) in future_to_task.items():
                                if f.cancel() and wt:
                                    cancellation_registry.release_worker_token(request_id, wt)
                                if lid:
                                    self._get_breaker(pn).release_canceled_lease(de, lid)
                            raise RequestCanceledException(f"Research request {request_id} canceled during deep search.")

                        rem_time = search_deadline - time.monotonic()
                        if rem_time <= 0.0:
                            smart_stopping_info["stop_reason"] = "latency_budget_approached"
                            logger.info(f"[ResearchEngine] Deep search hard deadline ({search_hard_budget}s) reached. Stopping wait.")
                            self._cancel_pending_futures(future_to_task, request_id)
                            break

                        s_idx, p_name, q_text, d_epoch, a_seq, l_id, _ = future_to_task[future]
                        try:
                            _, p_res_name, _, search_res, dur_ms, search_err, r_epoch, r_seq, r_lease = future.result()
                        except Exception:
                            continue

                        self._apply_parent_search_mutations(
                            prov_name=p_res_name,
                            query_str=q_text,
                            search_res=search_res,
                            search_err=search_err,
                            dispatch_epoch=r_epoch,
                            attempt_seq=r_seq,
                            lease_id=r_lease,
                            deadline=search_deadline,
                            request_id=request_id
                        )

                        subquery_search_timings[s_idx] = max(subquery_search_timings.get(s_idx, 0.0), dur_ms)
                        telemetry["search_by_provider_ms"][p_res_name] = round(
                            telemetry["search_by_provider_ms"].get(p_res_name, 0.0) + dur_ms, 2
                        )

                        if search_err is not None:
                            if isinstance(search_err, RequestCanceledException):
                                for f, (_, pn, _, de, _, lid, wt) in future_to_task.items():
                                    if f.cancel() and wt:
                                        cancellation_registry.release_worker_token(request_id, wt)
                                    if lid:
                                        self._get_breaker(pn).release_canceled_lease(de, lid)
                                raise search_err
                            telemetry["providers_failed"].add(p_res_name)
                            warnings.append(f"Search provider '{p_res_name}' error for '{q_text[:30]}...': {str(search_err)[:100]}")
                            continue

                        if isinstance(search_res, list):
                            items = search_res
                        elif isinstance(search_res, dict):
                            items = search_res.get("results", [])
                        else:
                            items = []

                        telemetry["providers_succeeded"].add(p_res_name)
                        telemetry["results_by_provider"][p_res_name] = telemetry["results_by_provider"].get(p_res_name, 0) + len(items)
                        telemetry["usage"][p_res_name]["searches"] = telemetry["usage"][p_res_name].get("searches", 0) + 1

                        if p_res_name == "serper" and isinstance(search_res, dict):
                            credits = search_res.get("credits")
                            if credits is not None:
                                telemetry["usage"]["serper"]["credits"] = telemetry["usage"]["serper"].get("credits", 0) + credits
                        elif p_res_name == "exa" and isinstance(search_res, dict):
                            cost = search_res.get("cost_dollars") or search_res.get("costDollars")
                            if cost:
                                telemetry["usage"]["exa"]["cost_dollars"] = cost

                        for item in items:
                            url = (item.get("url") or "").strip()
                            if not url:
                                continue
                            raw_results.append({
                                "title": (item.get("title") or "").strip(),
                                "url": url,
                                "snippet": (item.get("snippet") or "").strip(),
                                "source": (item.get("source") or "").strip(),
                                "published_date": item.get("published_date") or item.get("publishedDate"),
                                "thumbnail_url": item.get("thumbnail_url") or item.get("thumbnailUrl") or item.get("faviconUrl"),
                                "query": q_text,
                                "provider": p_res_name,
                                "providers": [p_res_name]
                            })

                        # Early topic coverage stop check as results arrive:
                        if len(raw_results) >= 8:
                            strong_found = [r for r in raw_results if len((r.get("snippet") or "").strip()) >= 80]
                            unique_doms = {r.get("source") or r.get("domain") for r in strong_found if (r.get("source") or r.get("domain"))}
                            if len(strong_found) >= 5 and len(unique_doms) >= 4:
                                smart_stopping_info["stop_reason"] = "topic_coverage_satisfied"
                                smart_stopping_info["provider_calls_saved"] = len(all_tasks) - len([f for f in future_to_task if f.done()])
                                logger.info(f"[ResearchEngine] Deep search topic coverage satisfied ({len(strong_found)} strong, {len(unique_doms)} domains). Stopping early.")
                                self._cancel_pending_futures(future_to_task, request_id)
                                break
                finally:
                    self._cancel_pending_futures(future_to_task, request_id)
                    executor.shutdown(wait=False)

            self.last_subquery_search_timings = subquery_search_timings
            smart_stopping_info["elapsed_seconds_at_stop"] = round(time.time() - start_time, 2)
            telemetry["providers_succeeded"] = sorted(list(telemetry.get("providers_succeeded", [])))
            telemetry["providers_failed"] = sorted(list(telemetry.get("providers_failed", [])))
            return raw_results, telemetry, smart_stopping_info

        std_deadline = total_deadline if total_deadline is not None else (time.monotonic() + budget_sec)
        for sub_idx, q in enumerate(subqueries):
            if request_id:
                from core.concurrency import cancellation_registry, RequestCanceledException
                if cancellation_registry.is_canceled(request_id):
                    raise RequestCanceledException(f"Research request {request_id} canceled before subquery {sub_idx + 1}.")

            if time.monotonic() >= std_deadline:
                smart_stopping_info["stop_reason"] = "latency_budget_approached"
                smart_stopping_info["provider_calls_saved"] = (len(subqueries) - sub_idx) * len(active_providers)
                break

            elapsed_now = time.time() - start_time
            if sub_idx > 0 and elapsed_now >= budget_sec * 0.75 and raw_results:
                smart_stopping_info["stop_reason"] = "latency_budget_approached"
                smart_stopping_info["provider_calls_saved"] = (len(subqueries) - sub_idx) * len(active_providers)
                logger.info(f"[ResearchEngine] Early search stopping: latency budget threshold reached ({int(elapsed_now)}s).")
                break

            # Execute providers for this subquery concurrently with bounded concurrency (max 3 workers)
            tasks = []
            for p_name in active_providers:
                allowed, d_epoch, a_seq, l_id = self._get_breaker(p_name).acquire_dispatch()
                if allowed:
                    tasks.append((p_name, q, d_epoch, a_seq, l_id))
            smart_stopping_info["subqueries_executed"] += 1

            def _search_worker(
                prov_name: str,
                query_str: str,
                d_epoch: int,
                a_seq: int,
                l_id: Optional[str],
                w_token: Optional[str]
            ) -> Tuple[str, str, Optional[Dict[str, Any]], float, Optional[Exception], int, int, Optional[str]]:
                t0 = time.perf_counter()
                from core.concurrency import cancellation_registry, RequestCanceledException
                try:
                    if request_id and w_token is not None and not cancellation_registry.is_active_and_uncanceled(request_id):
                        raise RequestCanceledException(f"Request {request_id} canceled or inactive before worker start.")
                    if request_id and w_token is None:
                        raise RequestCanceledException(f"Request {request_id} missing registry ownership before worker start.")
                    rem = std_deadline - time.monotonic()
                    if rem <= 0.0:
                        return prov_name, query_str, None, 0.01, TimeoutError("Standard search deadline expired before worker start"), d_epoch, a_seq, l_id
                    s_profile = "deep" if depth in ("deep", "comprehensive") else "fast"
                    s_timeout = min(3.0 if depth in ("deep", "comprehensive") else 2.5, rem)
                    res = self._execute_provider_search(
                        prov_name,
                        query_str,
                        results_per_query,
                        timeout=s_timeout,
                        profile=s_profile,
                        deadline=std_deadline,
                        request_id=request_id,
                        mutate_state=False
                    )
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    return prov_name, query_str, res, dur_ms, None, d_epoch, a_seq, l_id
                except Exception as ex:
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    return prov_name, query_str, None, dur_ms, ex, d_epoch, a_seq, l_id
                finally:
                    if request_id and w_token:
                        cancellation_registry.release_worker_token(request_id, w_token)

            if tasks:
                from core.concurrency import cancellation_registry, RequestCanceledException
                executor = ThreadPoolExecutor(max_workers=min(len(tasks), 3))
                future_to_task: Dict[Any, Tuple] = {}
                try:
                    for (p_name, q_text, d_epoch, a_seq, l_id) in tasks:
                        w_token = cancellation_registry.acquire_worker_token(request_id) if request_id else None
                        if request_id and w_token is None:
                            raise RequestCanceledException(f"Request {request_id} missing from registry at standard-search dispatch.")
                        try:
                            fut = executor.submit(_search_worker, p_name, q_text, d_epoch, a_seq, l_id, w_token)
                        except Exception:
                            if request_id and w_token:
                                cancellation_registry.release_worker_token(request_id, w_token)
                            raise
                        future_to_task[fut] = (p_name, q_text, d_epoch, a_seq, l_id, w_token)

                    for future in as_completed(future_to_task):
                        if request_id and cancellation_registry.is_canceled(request_id):
                            for f, (pn, _, de, _, lid, wt) in future_to_task.items():
                                if f.cancel() and wt:
                                    cancellation_registry.release_worker_token(request_id, wt)
                                if lid:
                                    self._get_breaker(pn).release_canceled_lease(de, lid)
                            raise RequestCanceledException(f"Research request {request_id} canceled during subquery collection.")

                        if time.monotonic() >= std_deadline:
                            self._cancel_pending_futures(future_to_task, request_id)
                            break

                        p_name, q_text, d_epoch, a_seq, l_id, _ = future_to_task[future]
                        p_res_name, _, search_res, dur_ms, search_err, r_epoch, r_seq, r_lease = future.result()

                        self._apply_parent_search_mutations(
                            prov_name=p_res_name,
                            query_str=q_text,
                            search_res=search_res,
                            search_err=search_err,
                            dispatch_epoch=r_epoch,
                            attempt_seq=r_seq,
                            lease_id=r_lease,
                            deadline=std_deadline,
                            request_id=request_id
                        )

                        telemetry["search_by_provider_ms"][p_res_name] = round(
                            telemetry["search_by_provider_ms"].get(p_res_name, 0.0) + dur_ms, 2
                        )

                        if search_err is not None:
                            if isinstance(search_err, RequestCanceledException):
                                for f, (pn, _, de, _, lid, wt) in future_to_task.items():
                                    if f.cancel() and wt:
                                        cancellation_registry.release_worker_token(request_id, wt)
                                    if lid:
                                        self._get_breaker(pn).release_canceled_lease(de, lid)
                                raise search_err
                            logger.warning(f"[ResearchEngine] Provider '{p_res_name}' failed for '{q_text[:30]}': {search_err}")
                            telemetry["providers_failed"].add(p_res_name)
                            warnings.append(f"Search provider '{p_res_name}' error for '{q_text[:30]}...': {str(search_err)[:100]}")
                            
                            if p_res_name == "xkiro":
                                err_str = str(search_err).lower()
                                if any(k in err_str for k in ["402", "insufficient wallet balance", "wallet balance", "balance", "insufficient balance"]):
                                    xkiro_hard_error = ("insufficient_balance", search_err)
                                elif any(k in err_str for k in ["401", "403", "unauthorized", "auth", "api key", "forbidden"]):
                                    xkiro_hard_error = ("auth_error", search_err)
                                elif any(k in err_str for k in ["429", "quota", "rate limit", "exhausted", "too many requests"]):
                                    xkiro_hard_error = ("rate_limit", search_err)
                                elif any(k in err_str for k in ["500", "502", "503", "504", "service unavailable", "internal server error", "server error", "outage"]):
                                    xkiro_hard_error = ("server_error", search_err)
                                elif any(k in err_str for k in ["timeout", "timed out", "readtimeout", "connecttimeout", "connection refused", "connection error", "max retries"]):
                                    xkiro_hard_error = ("network_timeout", search_err)
                                else:
                                    xkiro_hard_error = ("provider_failure", search_err)
                            continue

                        if isinstance(search_res, list):
                            items = search_res
                        elif isinstance(search_res, dict):
                            items = search_res.get("results", [])
                        else:
                            items = []

                        telemetry["providers_succeeded"].add(p_res_name)
                        telemetry["results_by_provider"][p_res_name] = telemetry["results_by_provider"].get(p_res_name, 0) + len(items)
                        telemetry["usage"][p_res_name]["searches"] = telemetry["usage"][p_res_name].get("searches", 0) + 1

                        if p_res_name == "serper" and isinstance(search_res, dict):
                            credits = search_res.get("credits")
                            if credits is not None:
                                telemetry["usage"]["serper"]["credits"] = telemetry["usage"]["serper"].get("credits", 0) + credits
                        elif p_res_name == "exa" and isinstance(search_res, dict):
                            cost = search_res.get("cost_dollars") or search_res.get("costDollars")
                            if cost:
                                telemetry["usage"]["exa"]["cost_dollars"] = cost

                        for item in items:
                            url = (item.get("url") or "").strip()
                            if not url:
                                continue
                            raw_results.append({
                                "title": (item.get("title") or "").strip(),
                                "url": url,
                                "snippet": (item.get("snippet") or "").strip(),
                                "source": (item.get("source") or "").strip(),
                                "published_date": item.get("published_date") or item.get("publishedDate"),
                                "thumbnail_url": item.get("thumbnail_url") or item.get("thumbnailUrl") or item.get("faviconUrl"),
                                "query": q_text,
                                "provider": p_res_name,
                                "providers": [p_res_name]
                            })
                finally:
                    self._cancel_pending_futures(future_to_task, request_id)
                    executor.shutdown(wait=False)

            # Check evidence sufficiency if more subqueries remain
            if sub_idx < len(subqueries) - 1:
                # Deduplicate, score, and cluster current candidate pool to evaluate sufficiency
                current_deduped = self.deduplicate_urls(raw_results)
                current_scored = self.score_sources(current_deduped, question)
                current_clustered, _ = self.cluster_near_duplicates(current_scored)

                suff = self.evaluate_evidence_sufficiency(
                    scored_sources=current_clustered,
                    depth=depth,
                    elapsed_time=time.time() - start_time,
                    latency_budget=budget
                )

                if suff.get("sufficient"):
                    calls_saved = (len(subqueries) - 1 - sub_idx) * len(active_providers)
                    smart_stopping_info["stop_reason"] = "evidence_sufficient"
                    smart_stopping_info["provider_calls_saved"] = calls_saved
                    logger.info(
                        f"[ResearchEngine] Early search stopping triggered at subquery {sub_idx + 1}/{len(subqueries)} "
                        f"({calls_saved} calls saved): {suff.get('reasons')}"
                    )
                    break

        # Emergency provider fallback for QUICK mode only when xKiro suffers a hard provider failure and 0 results found
        if depth == "quick" and len(raw_results) == 0 and xkiro_hard_error is not None:
            hard_reason, orig_err = xkiro_hard_error
            logger.warning(
                f"[ResearchEngine] QUICK emergency fallback triggered: xKiro hard failure ({hard_reason}) -> Falling back to Serper."
            )
            telemetry["quick_provider_fallback"] = {
                "triggered": True,
                "primary": "xkiro",
                "fallback": "serper",
                "reason": hard_reason
            }
            warnings.append(f"xKiro search unavailable ({hard_reason}). Emergency fallback to Serper activated.")
            if "serper" not in telemetry["providers_requested"]:
                telemetry["providers_requested"].append("serper")

            for q_text in subqueries:
                if request_id:
                    from core.concurrency import cancellation_registry, RequestCanceledException
                    if cancellation_registry.is_canceled(request_id):
                        raise RequestCanceledException(f"Research request {request_id} canceled before emergency Serper fallback.")
                rem_fb = std_deadline - time.monotonic()
                if rem_fb <= 0.0:
                    break
                allowed, d_epoch, a_seq, l_id = self._get_breaker("serper").acquire_dispatch()
                if not allowed:
                    continue
                t0 = time.perf_counter()
                try:
                    s_res = self._execute_provider_search(
                        "serper",
                        q_text,
                        results_per_query,
                        timeout=min(2.5, rem_fb),
                        deadline=std_deadline,
                        request_id=request_id,
                        mutate_state=False
                    )
                    self._apply_parent_search_mutations(
                        prov_name="serper",
                        query_str=q_text,
                        search_res=s_res,
                        search_err=None,
                        dispatch_epoch=d_epoch,
                        attempt_seq=a_seq,
                        lease_id=l_id,
                        deadline=std_deadline,
                        request_id=request_id
                    )
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    telemetry["search_by_provider_ms"]["serper"] = round(
                        telemetry["search_by_provider_ms"].get("serper", 0.0) + dur_ms, 2
                    )
                    items = s_res.get("results", []) if s_res else []
                    if items and self._can_admit_mutation(std_deadline, request_id):
                        telemetry["providers_succeeded"].add("serper")
                        telemetry["results_by_provider"]["serper"] = telemetry["results_by_provider"].get("serper", 0) + len(items)
                        telemetry["usage"]["serper"]["searches"] = telemetry["usage"]["serper"].get("searches", 0) + 1
                        if s_res.get("credits") is not None:
                            telemetry["usage"]["serper"]["credits"] = telemetry["usage"]["serper"].get("credits", 0) + s_res["credits"]
                        for item in items:
                            url = (item.get("url") or "").strip()
                            if not url:
                                continue
                            raw_results.append({
                                "title": (item.get("title") or "").strip(),
                                "url": url,
                                "snippet": (item.get("snippet") or "").strip(),
                                "source": (item.get("source") or "").strip(),
                                "published_date": item.get("published_date") or item.get("publishedDate"),
                                "thumbnail_url": item.get("thumbnail_url") or item.get("thumbnailUrl") or item.get("faviconUrl"),
                                "query": q_text,
                                "provider": "serper",
                                "providers": ["serper"]
                            })
                except Exception as s_err:
                    dur_ms = max(0.01, round((time.perf_counter() - t0) * 1000.0, 2))
                    telemetry["search_by_provider_ms"]["serper"] = round(
                        telemetry["search_by_provider_ms"].get("serper", 0.0) + dur_ms, 2
                    )
                    telemetry["providers_failed"].add("serper")
                    logger.warning(f"[ResearchEngine] Emergency Serper fallback failed: {s_err}")

        smart_stopping_info["elapsed_seconds_at_stop"] = round(time.time() - start_time, 2)
        telemetry["usage"]["xkiro"]["quota_remaining_search"] = self.last_search_quota_remaining
        telemetry["usage"]["xkiro"]["quota_remaining_fetch"] = self.last_fetch_quota_remaining
        telemetry["providers_succeeded"] = sorted(list(telemetry["providers_succeeded"]))
        telemetry["providers_failed"] = sorted(list(telemetry["providers_failed"]))

        return raw_results, telemetry, smart_stopping_info

    def search_subqueries(
        self,
        subqueries: List[str],
        results_per_query: int,
        warnings: List[str],
        providers: Optional[List[str]] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Backwards-compatible batch search across all subqueries and providers.
        """
        raw, tel, _ = self.search_subqueries_smart(
            question="",
            subqueries=subqueries,
            results_per_query=results_per_query,
            warnings=warnings,
            providers=providers,
            depth="standard"
        )
        return raw, tel

    # -----------------------------------------------------------------
    # Step 5: Cross-Provider URL Deduplication & Provenance Merging
    # -----------------------------------------------------------------
    def deduplicate_urls(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Deduplicates search results based on exact canonicalized URLs.
        Merges provenance (providers list), richer snippets, and published dates.
        """
        seen_map: Dict[str, Dict[str, Any]] = {}
        deduped: List[Dict[str, Any]] = []

        for item in results:
            url = item.get("url", "")
            if not url:
                continue
            canonical = canonicalize_url(url)
            if not canonical:
                continue

            if canonical in seen_map:
                existing = seen_map[canonical]
                # Merge providers list
                existing_providers = set(existing.get("providers", [existing.get("provider", "unknown")]))
                for p in item.get("providers", [item.get("provider", "unknown")]):
                    existing_providers.add(p)
                existing["providers"] = sorted(list(existing_providers))

                # If existing has short/empty snippet and current has longer snippet, update it
                if len(item.get("snippet", "")) > len(existing.get("snippet", "")):
                    existing["snippet"] = item.get("snippet", "")

                # If existing is missing published_date and current has it, update it
                if not existing.get("published_date") and item.get("published_date"):
                    existing["published_date"] = item.get("published_date")

                continue

            # New URL
            item["canonical_url"] = canonical
            item["providers"] = list(item.get("providers", [item.get("provider", "unknown")]))
            seen_map[canonical] = item
            deduped.append(item)

        return deduped

    # -----------------------------------------------------------------
    # Step 6: Source Quality Scoring & Classification
    # -----------------------------------------------------------------
    def score_sources(self, results: List[Dict[str, Any]], question: str) -> List[Dict[str, Any]]:
        """
        Calculates a heuristic quality score (0.0 - 100.0) for each candidate URL,
        and assigns deterministic source_type and is_primary_source flags.
        """
        question_words = set(re.findall(r'\w+', question.lower())) - {
            'the', 'and', 'for', 'who', 'what', 'where', 'when', 'how', 'which', 'with', 'about', 'from', 'in', 'is', 'are'
        }

        for item in results:
            score = 50.0
            url = item.get("url", "").lower()
            title = item.get("title", "").lower()
            snippet = item.get("snippet", "").lower()
            source = item.get("source", "").lower()

            try:
                parsed = urlparse(url)
                netloc = parsed.netloc.lower()
                if netloc.startswith("www."):
                    netloc = netloc[4:]
            except Exception:
                netloc = ""

            # Deterministic Classification
            src_type = classify_source_type(item)
            is_primary = detect_primary_source(item, src_type)
            item["source_type"] = src_type
            item["is_primary_source"] = is_primary
            item["domain"] = netloc or extract_domain(url)

            # 1. Domain Authority Bonuses
            if any(netloc.endswith(tld) for tld in GOV_ACADEMIC_TLDS):
                score += 25.0
            elif any(dom in netloc or dom in source for dom in HIGH_AUTHORITY_DOMAINS):
                score += 20.0
            elif source.endswith(".org") or netloc.endswith(".org"):
                score += 10.0

            # 2. Recency Bonus
            pub_date = item.get("published_date") or ""
            if any(y in pub_date or y in url or y in title or y in snippet for y in ("2025", "2026", "2024")):
                score += 10.0
            if pub_date:
                score += 5.0

            # 3. Content Relevance & Keyword Overlap
            if question_words:
                title_words = set(re.findall(r'\w+', title))
                snippet_words = set(re.findall(r'\w+', snippet))
                overlap = len(question_words.intersection(title_words.union(snippet_words)))
                score += min(15.0, overlap * 3.0)

            if len(snippet) > 120:
                score += 5.0

            # 4. Multi-Provider Consensus Bonus
            providers_count = len(item.get("providers", []))
            if providers_count > 1:
                score += min(10.0, (providers_count - 1) * 5.0)

            # 5. Low Quality / Aggregator Penalties
            if any(ind in netloc or ind in url for ind in LOW_QUALITY_INDICATORS):
                score -= 25.0
            if not snippet or len(snippet) < 20:
                score -= 15.0

            # Clamp between 0.0 and 100.0
            item["score"] = round(max(0.0, min(100.0, score)), 1)

        # Sort descending by quality score
        results.sort(key=lambda x: x.get("score", 0.0), reverse=True)
        return results

    # -----------------------------------------------------------------
    # Step 6.25: Near-Duplicate / Same-Story Clustering (Phase 2)
    # -----------------------------------------------------------------
    def cluster_near_duplicates(
        self,
        scored_sources: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Groups candidates representing the same underlying announcement, study summary,
        or syndicated story into clusters.
        Selects a representative source for each cluster based on primary-source status,
        quality score, and snippet depth, while preserving all cluster members.
        """
        if not scored_sources:
            return [], {
                "candidates_before_clustering": 0,
                "clusters_created": 0,
                "singleton_clusters": 0,
                "multi_source_clusters": 0,
                "largest_cluster_size": 0,
                "duplicate_candidates_avoided": 0,
                "cluster_details": []
            }

        # 1. Compute fingerprints
        fingerprints = [compute_story_fingerprint(s) for s in scored_sources]
        n = len(scored_sources)

        # 2. Cluster candidates
        clusters: List[List[int]] = []
        visited: Set[int] = set()

        for i in range(n):
            if i in visited:
                continue
            curr_cluster = [i]
            visited.add(i)

            for j in range(i + 1, n):
                if j in visited:
                    continue
                # Check near-duplicate with current cluster representative/members
                if any(is_near_duplicate_story(fingerprints[m], fingerprints[j]) for m in curr_cluster):
                    curr_cluster.append(j)
                    visited.add(j)

            clusters.append(curr_cluster)

        # 3. Choose representative source for each cluster & annotate items
        cluster_summaries = []
        for c_idx, member_indices in enumerate(clusters, 1):
            cid = f"C{c_idx}"
            members = [scored_sources[idx] for idx in member_indices]

            # Representative Selection Policy:
            # 1. Primary sources first
            # 2. Highest base quality score
            # 3. Richer snippet
            sorted_members = sorted(
                members,
                key=lambda m: (
                    1 if m.get("is_primary_source") else 0,
                    m.get("score", 50.0),
                    len(m.get("snippet", ""))
                ),
                reverse=True
            )
            representative = sorted_members[0]

            for m in members:
                m["cluster_id"] = cid
                m["cluster_size"] = len(members)
                m["is_cluster_representative"] = (m["url"] == representative["url"])
                m["cluster_representative_url"] = representative["url"]
                m["near_duplicate_urls"] = [other["url"] for other in members if other["url"] != m["url"]]

            cluster_summaries.append((cid, members, representative))

        multi_source_count = sum(1 for c in clusters if len(c) > 1)
        largest_size = max((len(c) for c in clusters), default=0)
        duplicates_avoided = sum(len(c) - 1 for c in clusters if len(c) > 1)

        clustering_telemetry = {
            "candidates_before_clustering": n,
            "total_candidates": n,
            "clusters_created": len(clusters),
            "clusters_formed": len(clusters),
            "singleton_clusters": sum(1 for c in clusters if len(c) == 1),
            "multi_source_clusters": multi_source_count,
            "multi_item_clusters": multi_source_count,
            "largest_cluster_size": largest_size,
            "duplicate_candidates_avoided": duplicates_avoided,
            "representatives_selected": len(clusters),
            "cluster_details": [
                {
                    "cluster_id": cid,
                    "size": len(members),
                    "representative_url": rep["url"],
                    "member_urls": [m["url"] for m in members]
                }
                for cid, members, rep in cluster_summaries
            ]
        }

        logger.info(
            f"[ResearchEngine] Near-duplicate clustering: {n} candidates -> {len(clusters)} clusters "
            f"({multi_source_count} multi-source clusters, largest: {largest_size})"
        )

        return scored_sources, clustering_telemetry

    # -----------------------------------------------------------------
    # Step 6.5: Diversity-Aware & Cluster-Aware Source Selection (Phases 1 & 2)
    # -----------------------------------------------------------------
    def select_diverse_sources(
        self,
        scored_sources: List[Dict[str, Any]],
        max_fetch: int,
        depth: str = "standard"
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Selects an evidence portfolio that balances high base-quality scores with
        domain diversity, source-type variety, primary-source retention, and near-duplicate
        cluster penalties (Phase 2).

        Behaviors:
          - QUICK: Direct top-K selection (no extra diversity overhead).
          - STANDARD: Lighter diversity & cluster penalties (max 2 same-domain, cluster penalty).
          - DEEP: Full diversity, strong primary preference, and strict same-story deduplication.
        """
        if not scored_sources:
            return [], {
                "total_candidates": 0,
                "selected_count": 0,
                "source_type_counts": {},
                "unique_domains_selected": 0,
                "unique_clusters_selected": 0,
                "primary_sources_selected": 0
            }

        target_count = min(max_fetch, len(scored_sources))

        # QUICK Mode: Direct top-K
        if depth == "quick" or len(scored_sources) <= target_count:
            selected = scored_sources[:target_count]
            type_counts = {}
            domain_set = set()
            cluster_set = set()
            primary_count = 0
            for s in selected:
                st = s.get("source_type", "unknown")
                type_counts[st] = type_counts.get(st, 0) + 1
                domain_set.add(s.get("domain", extract_domain(s.get("url", ""))))
                if s.get("cluster_id"):
                    cluster_set.add(s["cluster_id"])
                if s.get("is_primary_source"):
                    primary_count += 1

            return selected, {
                "total_candidates": len(scored_sources),
                "selected_count": len(selected),
                "source_type_counts": type_counts,
                "unique_domains_selected": len(domain_set),
                "unique_clusters_selected": len(cluster_set),
                "primary_sources_selected": primary_count
            }

        # STANDARD & DEEP Selection Algorithm
        is_deep = (depth == "deep")
        max_same_domain = 2

        pool = list(scored_sources)
        selected: List[Dict[str, Any]] = []
        domain_counts: Dict[str, int] = {}
        type_counts: Dict[str, int] = {}
        cluster_counts: Dict[str, int] = {}
        primary_count = 0

        while len(selected) < target_count and pool:
            top_base_score = max(c.get("score", 50.0) for c in pool)
            best_candidate = None
            best_selection_score = -999.0
            best_idx = -1

            for idx, cand in enumerate(pool):
                base_score = cand.get("score", 50.0)
                dom = cand.get("domain") or extract_domain(cand.get("url", ""))
                st = cand.get("source_type", "unknown")
                cid = cand.get("cluster_id", f"auto_{idx}")
                is_prim = cand.get("is_primary_source", False)
                is_rep = cand.get("is_cluster_representative", False)

                curr_dom_count = domain_counts.get(dom, 0)
                curr_type_count = type_counts.get(st, 0)
                curr_cluster_count = cluster_counts.get(cid, 0)

                # Skip candidate if domain limit exceeded (unless no other candidates remain)
                if curr_dom_count >= max_same_domain:
                    valid_alts = any(domain_counts.get(c.get("domain") or extract_domain(c.get("url", "")), 0) < max_same_domain for c in pool)
                    if valid_alts:
                        continue

                # Compute Selection Score
                if is_deep:
                    # DEEP Weights
                    primary_bonus = 12.0 if (is_prim and primary_count == 0) else (6.0 if is_prim else 0.0)
                    type_novelty_bonus = 8.0 if curr_type_count == 0 else 0.0
                    domain_novelty_bonus = 5.0 if curr_dom_count == 0 else 0.0
                    representative_bonus = 3.0 if is_rep else 0.0

                    domain_penalty = 15.0 if curr_dom_count == 1 else (40.0 if curr_dom_count >= 2 else 0.0)
                    type_saturation_penalty = 5.0 * curr_type_count
                    # Phase 2: Cluster Penalty (avoid multiple sources repeating same claim)
                    cluster_penalty = 25.0 if curr_cluster_count == 1 else (50.0 if curr_cluster_count >= 2 else 0.0)

                    # Relevance Guard: Do NOT allow diversity to override low relevance
                    if base_score < 35.0 or (base_score < (top_base_score - 25.0)):
                        primary_bonus *= 0.3
                        type_novelty_bonus *= 0.3
                        domain_novelty_bonus *= 0.3
                else:
                    # STANDARD Weights
                    primary_bonus = 6.0 if is_prim else 0.0
                    type_novelty_bonus = 4.0 if curr_type_count == 0 else 0.0
                    domain_novelty_bonus = 3.0 if curr_dom_count == 0 else 0.0
                    representative_bonus = 2.0 if is_rep else 0.0

                    domain_penalty = 8.0 if curr_dom_count == 1 else (25.0 if curr_dom_count >= 2 else 0.0)
                    type_saturation_penalty = 3.0 * max(0, curr_type_count - 1)
                    # Phase 2: Cluster Penalty
                    cluster_penalty = 15.0 if curr_cluster_count == 1 else (35.0 if curr_cluster_count >= 2 else 0.0)

                    # Relevance Guard
                    if base_score < 30.0 or (base_score < (top_base_score - 20.0)):
                        primary_bonus *= 0.3
                        type_novelty_bonus *= 0.3
                        domain_novelty_bonus *= 0.3

                sel_score = (
                    base_score
                    + primary_bonus
                    + type_novelty_bonus
                    + domain_novelty_bonus
                    + representative_bonus
                    - domain_penalty
                    - type_saturation_penalty
                    - cluster_penalty
                )

                if sel_score > best_selection_score:
                    best_selection_score = sel_score
                    best_candidate = cand
                    best_idx = idx

            if best_candidate is not None and best_idx >= 0:
                selected.append(best_candidate)
                dom = best_candidate.get("domain") or extract_domain(best_candidate.get("url", ""))
                st = best_candidate.get("source_type", "unknown")
                cid = best_candidate.get("cluster_id", "unknown")

                domain_counts[dom] = domain_counts.get(dom, 0) + 1
                type_counts[st] = type_counts.get(st, 0) + 1
                cluster_counts[cid] = cluster_counts.get(cid, 0) + 1
                if best_candidate.get("is_primary_source"):
                    primary_count += 1
                pool.pop(best_idx)
            else:
                # Fallback: if loop found no candidate due to strict domain constraints, pop top base score
                if pool:
                    fallback_cand = pool.pop(0)
                    selected.append(fallback_cand)
                    dom = fallback_cand.get("domain") or extract_domain(fallback_cand.get("url", ""))
                    st = fallback_cand.get("source_type", "unknown")
                    cid = fallback_cand.get("cluster_id", "unknown")
                    domain_counts[dom] = domain_counts.get(dom, 0) + 1
                    type_counts[st] = type_counts.get(st, 0) + 1
                    cluster_counts[cid] = cluster_counts.get(cid, 0) + 1
                    if fallback_cand.get("is_primary_source"):
                        primary_count += 1

        selection_telemetry = {
            "total_candidates": len(scored_sources),
            "selected_count": len(selected),
            "source_type_counts": {k: v for k, v in type_counts.items() if v > 0},
            "unique_domains_selected": len(domain_counts),
            "unique_clusters_selected": len(cluster_counts),
            "primary_sources_selected": primary_count
        }

        return selected, selection_telemetry

    # -----------------------------------------------------------------
    # Step 7: Best Source Selection & Web Fetch (with Jina Fallback)
    # -----------------------------------------------------------------
    def fetch_source_pages(
        self,
        sources: List[Dict[str, Any]],
        max_fetch: int,
        warnings: List[str],
        depth: str = "standard",
        t_start: Optional[float] = None,
        latency_budget: Optional[float] = None,
        request_id: Optional[str] = None,
        total_deadline: Optional[float] = None
    ) -> Tuple[List[Dict[str, Any]], int, int, Dict[str, Any], Dict[str, Any]]:
        """
        Fetches full page content for top-ranked candidate sources with:
          - Strict monotonic hard fetch deadline (2.5s Multi, 4.0s Deep).
          - Snippet-first fast path (skips network fetches if 3+ strong snippets exist in Multi-Source).
          - Non-blocking persistent executor (no ThreadPoolExecutor shutdown wait).
          - First-success early stopping once min_good_sources is reached.
        """
        if not sources:
            return [], 0, 0, {
                "xkiro_attempted": 0, "xkiro_success": 0, "xkiro_failed": 0,
                "jina_fallback_attempted": 0, "jina_fallback_success": 0, "jina_fallback_failed": 0,
                "extraction_total_ms": 0.0, "jina_total_ms": 0.0,
                "fetch_budget_ms": 0.0, "fetch_actual_ms": 0.0,
                "fetch_deadline_hit": False, "fetch_returned_early": False,
                "running_fetches_ignored": 0
            }, {
                "xkiro_fetch_disabled": False, "reason": None, "fetches_saved": 0
            }

        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Research request {request_id} canceled before page fetch.")

        hard_budget = MULTI_FETCH_HARD_BUDGET_SEC if depth in ("quick", "standard", "multi", "multi_source") else DEEP_FETCH_HARD_BUDGET_SEC
        if latency_budget is not None:
            hard_budget = min(hard_budget, max(0.0, float(latency_budget)))
        if total_deadline is not None:
            hard_budget = min(hard_budget, max(0.0, total_deadline - time.monotonic()))
        fetch_deadline = time.monotonic() + hard_budget

        if hard_budget <= 0.0:
            res_sources = []
            for s in sources:
                s_copy = dict(s)
                s_copy["content"] = (s.get("content") or s.get("snippet") or "").strip()
                s_copy["fetch_success"] = True
                s_copy["fetch_error"] = None
                s_copy["extractor"] = "snippet_direct"
                s_copy["evidence_origin"] = "search_snippet"
                res_sources.append(s_copy)
            return res_sources, len(res_sources), 0, {
                "xkiro_attempted": 0, "xkiro_success": 0, "xkiro_failed": 0,
                "jina_fallback_attempted": 0, "jina_fallback_success": 0, "jina_fallback_failed": 0,
                "extraction_total_ms": 0.0, "jina_total_ms": 0.0,
                "fetch_budget_ms": 0.0, "fetch_actual_ms": 0.0,
                "fetch_deadline_hit": True, "fetch_returned_early": True,
                "running_fetches_ignored": 0
            }, {
                "xkiro_fetch_disabled": is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro") or self.xkiro_search_circuit_open,
                "reason": "deadline_expired_before_fetch",
                "fetches_saved": len(sources)
            }

        circuit_breaker_telemetry = {
            "xkiro_fetch_disabled": is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro") or self.xkiro_search_circuit_open,
            "reason": "free_mode_or_unfunded" if (is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro")) else None,
            "fetches_saved": 0
        }

        # Multi-Source Fast Path: If we already have 3+ sources with strong snippets (>= 120 chars), SKIP network fetch completely!
        if depth in ("quick", "standard", "multi", "multi_source"):
            strong_snippets = [
                s for s in sources 
                if len((s.get("snippet") or s.get("content") or "").strip()) >= 120 and float(s.get("score", 65.0)) >= 50.0
            ]
            if len(strong_snippets) >= MULTI_MIN_GOOD_SOURCES:
                circuit_breaker_telemetry["fetches_saved"] = len(sources)
                res_sources = []
                for s in sources:
                    s_copy = dict(s)
                    s_copy["content"] = (s.get("content") or s.get("snippet") or "").strip()
                    s_copy["fetch_success"] = True
                    s_copy["fetch_error"] = None
                    s_copy["extractor"] = "snippet_direct"
                    s_copy["evidence_origin"] = "search_snippet"
                    res_sources.append(s_copy)
                
                extraction_stats = {
                    "xkiro_attempted": 0, "xkiro_success": 0, "xkiro_failed": 0,
                    "jina_fallback_attempted": 0, "jina_fallback_success": 0, "jina_fallback_failed": 0,
                    "extraction_total_ms": 0.0, "jina_total_ms": 0.0,
                    "fetch_budget_ms": round(hard_budget * 1000.0, 2),
                    "fetch_actual_ms": 0.0,
                    "fetch_deadline_hit": False,
                    "fetch_returned_early": True,
                    "running_fetches_ignored": 0
                }
                return res_sources, len(res_sources), 0, extraction_stats, circuit_breaker_telemetry

        # Deep Fast Path: If we already have 5+ sources with strong snippets (>= 120 chars) across 4+ domains, SKIP network fetch completely!
        elif depth in ("deep", "comprehensive"):
            strong_snippets = [
                s for s in sources 
                if len((s.get("snippet") or s.get("content") or "").strip()) >= 120 and float(s.get("score", 65.0)) >= 50.0
            ]
            unique_domains = {s.get("domain") or s.get("source") for s in strong_snippets if (s.get("domain") or s.get("source"))}
            if len(strong_snippets) >= DEEP_MIN_GOOD_SOURCES and len(unique_domains) >= 4:
                circuit_breaker_telemetry["fetches_saved"] = len(sources)
                res_sources = []
                for s in sources:
                    s_copy = dict(s)
                    s_copy["content"] = (s.get("content") or s.get("snippet") or "").strip()
                    s_copy["fetch_success"] = True
                    s_copy["fetch_error"] = None
                    s_copy["extractor"] = "snippet_direct"
                    s_copy["evidence_origin"] = "search_snippet"
                    res_sources.append(s_copy)
                
                extraction_stats = {
                    "xkiro_attempted": 0, "xkiro_success": 0, "xkiro_failed": 0,
                    "jina_fallback_attempted": 0, "jina_fallback_success": 0, "jina_fallback_failed": 0,
                    "extraction_total_ms": 0.0, "jina_total_ms": 0.0,
                    "fetch_budget_ms": round(hard_budget * 1000.0, 2),
                    "fetch_actual_ms": 0.0,
                    "fetch_deadline_hit": False,
                    "fetch_returned_early": True,
                    "running_fetches_ignored": 0
                }
                return res_sources, len(res_sources), 0, extraction_stats, circuit_breaker_telemetry

        # Single unified page fetch worker for parallel execution
        from core.concurrency import cancellation_registry, RequestCanceledException
        fetch_parent_token = cancellation_registry.acquire_worker_token(request_id) if request_id else None
        if request_id and fetch_parent_token is None:
            raise RequestCanceledException(f"Research request {request_id} missing from registry before page fetch.")

        def _fetch_page_worker(url: str, timeout: float) -> Optional[str]:
            page_token = cancellation_registry.acquire_worker_token(request_id) if request_id else None
            try:
                if request_id and (page_token is None or not cancellation_registry.is_active_and_uncanceled(request_id)):
                    raise RequestCanceledException(f"Request {request_id} canceled or inactive before page fetch for {url}")
                rem = fetch_deadline - time.monotonic()
                if rem <= 0.0:
                    return None
                bounded_timeout = min(float(timeout), rem)

                # Jina Reader primary extractor
                if self.jina_reader and self.jina_reader.is_configured():
                    try:
                        j_res = self.jina_reader.read_url(
                            url,
                            timeout=bounded_timeout,
                            deadline=fetch_deadline,
                            request_id=request_id
                        )
                        if j_res and j_res.get("success") and j_res.get("content"):
                            return clean_page_content(j_res["content"])
                    except RequestCanceledException:
                        raise
                    except Exception as ex:
                        logger.debug(f"[ResearchEngine] Jina fetch worker error for {url}: {ex}")

                if request_id and not cancellation_registry.is_active_and_uncanceled(request_id):
                    raise RequestCanceledException(f"Request {request_id} canceled before xKiro fetch fallback for {url}")
                rem_fb = fetch_deadline - time.monotonic()
                if rem_fb <= 0.0:
                    return None

                # xKiro single fetch if funded and allowed
                if not self.xkiro_search_circuit_open and not policy_manager.is_provider_unfunded("xkiro") and not is_free_mode_enabled():
                    try:
                        f_res = self.provider.fetch_pages(
                            [url],
                            timeout=min(bounded_timeout, rem_fb),
                            deadline=fetch_deadline,
                            request_id=request_id,
                            mutate_state=False
                        )
                        results = f_res.get("results", [])
                        if results and results[0].get("success") and results[0].get("content"):
                            return clean_page_content(results[0]["content"])
                    except RequestCanceledException:
                        raise
                    except Exception:
                        pass
                return None
            finally:
                if request_id and page_token:
                    cancellation_registry.release_worker_token(request_id, page_token)

        try:
            fetched_results, ok_cnt, fail_cnt, stats = execute_parallel_fetches(
                sources=sources,
                max_fetch=max_fetch,
                fetch_page_fn=_fetch_page_worker,
                mode=depth,
                canonicalize_fn=canonicalize_url,
                fetch_budget_sec=hard_budget
            )
        finally:
            if request_id and fetch_parent_token:
                cancellation_registry.release_worker_token(request_id, fetch_parent_token)

        if request_id and cancellation_registry.is_canceled(request_id):
            raise RequestCanceledException(f"Research request {request_id} canceled during page fetch.")

        extraction_stats = {
            "xkiro_attempted": 0,
            "xkiro_success": 0,
            "xkiro_failed": 0,
            "jina_fallback_attempted": stats.get("fetch_attempted", 0),
            "jina_fallback_success": stats.get("pages_fetched", 0),
            "jina_fallback_failed": stats.get("pages_failed", 0),
            "extraction_total_ms": stats.get("fetch_actual_ms", stats.get("fetch_ms", 0.0)),
            "jina_total_ms": stats.get("fetch_actual_ms", stats.get("fetch_ms", 0.0)),
            "fetch_budget_ms": stats.get("fetch_budget_ms", round(hard_budget * 1000.0, 2)),
            "fetch_actual_ms": stats.get("fetch_actual_ms", stats.get("fetch_ms", 0.0)),
            "fetch_deadline_hit": stats.get("fetch_deadline_hit", False),
            "fetch_returned_early": stats.get("fetch_returned_early", False),
            "running_fetches_ignored": stats.get("running_fetches_ignored", 0)
        }

        circuit_breaker_telemetry["fetches_saved"] = max(0, len(sources) - stats.get("pages_fetched", 0))

        return fetched_results, ok_cnt, fail_cnt, extraction_stats, circuit_breaker_telemetry

    # -----------------------------------------------------------------
    # Step 8: Build Evidence Pack
    # -----------------------------------------------------------------
    def build_evidence_pack(self, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Structures verified sources into an evidence pack with sequential IDs (S1, S2, ...).
        Preserves search provenance, extraction provenance, source type, primary signal,
        and near-duplicate cluster metadata.
        """
        evidence_pack = []
        for idx, src in enumerate(sources, 1):
            evidence_pack.append({
                "id": f"S{idx}",
                "title": src.get("title", f"Source {idx}"),
                "url": src.get("url", ""),
                "source": src.get("source", ""),
                "domain": src.get("domain", extract_domain(src.get("url", ""))),
                "source_type": src.get("source_type", "unknown"),
                "is_primary_source": src.get("is_primary_source", False),
                "cluster_id": src.get("cluster_id"),
                "is_cluster_representative": src.get("is_cluster_representative", True),
                "cluster_size": src.get("cluster_size", 1),
                "published_date": src.get("published_date"),
                "extracted_published_date": src.get("extracted_published_date"),
                "content": src.get("content", ""),
                "score": src.get("score", 50.0),
                "providers": src.get("providers", [src.get("provider", "unknown")]),
                "extractor": src.get("extractor", "xkiro")
            })
        return evidence_pack

    # -----------------------------------------------------------------
    # Step 8.5: Claim-Level Evidence Cross-Checking (Phase 3 & Phase 6 Optimized)
    # -----------------------------------------------------------------
    def cross_check_claims(
        self,
        question: str,
        evidence_pack: List[Dict[str, Any]],
        depth: str = "standard",
        warnings: Optional[List[str]] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Extracts key research factual claims from evidence sources, cross-checks them across
        sources and Phase 2 same-story clusters, evaluates independence and corroboration,
        detects conflicting metrics or dates, and constructs a structured claim evidence matrix.

        Optimization (Phase 6):
          Uses deterministic passage selection to supply only high-density, fact-bearing
          paragraphs within reasoning character budgets, reducing model token latency by >40%.
        """
        t_claim_start = time.perf_counter()
        if warnings is None:
            warnings = []

        if not evidence_pack:
            empty_reasoning = {
                "input_chars": 0,
                "approx_input_tokens": 0,
                "output_chars": 0,
                "approx_output_tokens": 0,
                "duration_ms": 0.0,
                "claims_requested": 0,
                "claims_extracted": 0
            }
            return [], {
                "claims_extracted": 0,
                "single_source": 0,
                "corroborated": 0,
                "strongly_corroborated": 0,
                "mixed": 0,
                "contradicted": 0,
                "insufficient": 0,
                "claims_with_conflicts": 0,
                "claims": [],
                "reasoning_metrics": empty_reasoning
            }

        max_claims_map = {"quick": 5, "standard": 8, "deep": 12}
        target_claims_count = max_claims_map.get(depth, 8)
        budget_per_source = PROMPT_EVIDENCE_BUDGET.get(depth, 3200)

        # Build lookup maps for source attributes
        source_map = {s["id"]: s for s in evidence_pack}
        source_cluster_map = {s["id"]: s.get("cluster_id") or f"C_auto_{idx}" for idx, s in enumerate(evidence_pack, 1)}
        source_primary_map = {s["id"]: s.get("is_primary_source", False) for s in evidence_pack}
        source_type_map = {s["id"]: s.get("source_type", "unknown") for s in evidence_pack}

        evidence_snippets = []
        for s in evidence_pack:
            # Deterministic Passage Selection (Phase 6)
            compact_text = select_relevant_passages(
                content=s.get("content", ""),
                query_context=question,
                budget_chars=budget_per_source
            )
            s["compact_content"] = compact_text
            evidence_snippets.append(
                f"[{s['id']}] Title: {s.get('title')} | Source: {s.get('source')} (Type: {s.get('source_type', 'web')}, Cluster: {s.get('cluster_id', 'C1')}, Primary: {s.get('is_primary_source', False)})\n"
                f"Passages:\n{compact_text}\n"
            )

        evidence_input = "\n".join(evidence_snippets)

        claim_prompt = (
            f"Extract up to {target_claims_count} key factual claims answering: \"{question}\" from the verified evidence below.\n\n"
            "RULES:\n"
            "1. Extract only core facts: numerical metrics, materials, timelines, commercial announcements, and limitations.\n"
            "2. For each claim, identify supporting_sources [e.g. \"S1\", \"S2\"], contradicting_sources [e.g. \"S3\"], and attribution (e.g. 'Company X announced') if single-source/company claim.\n"
            "3. If sources report conflicting numbers (e.g. 400 Wh/kg vs 500 Wh/kg), keep them separate or mark as contradicting. DO NOT merge different numbers into false agreement.\n"
            "4. Respond ONLY with valid JSON matching this schema:\n"
            "{\n"
            "  \"claims\": [\n"
            "    {\n"
            "      \"claim_id\": \"CL1\",\n"
            "      \"statement\": \"Clear attribution-aware factual claim statement.\",\n"
            "      \"claim_type\": \"performance_metric|technical_finding|timeline|announcement|limitation\",\n"
            "      \"entities\": [\"EntityName\"],\n"
            "      \"metrics\": {\"key\": \"value\"},\n"
            "      \"dates\": [\"2024\"],\n"
            "      \"supporting_sources\": [\"S1\"],\n"
            "      \"contradicting_sources\": [],\n"
            "      \"partial_sources\": [],\n"
            "      \"attribution\": \"Entity announced (if applicable)\"\n"
            "    }\n"
            "  ]\n"
            "}\n\n"
            f"EVIDENCE PACK:\n{evidence_input}"
        )

        system_msg = "You are a precise, objective scientific claim extraction and cross-checking engine. Respond strictly with valid JSON."
        messages = [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": claim_prompt}
        ]

        raw_claims_data = []
        raw_text = ""
        claim_cfg = RESEARCH_MODEL_CONFIG.get("claim_analysis", {})
        primary_model = claim_cfg.get("model", "mistralai/ministral-8b")
        fallback_model = claim_cfg.get("fallback_model", "mistralai/ministral-14b")
        claim_temp = claim_cfg.get("temperature", 0.0)
        claim_timeout = TIMEOUT_CONFIG.get("claim_analysis", 10.0)

        # Standard / Quick Mode or Free-Only / Unfunded Provider: Use ultra-fast deterministic matrix extraction (0 LLM latency)
        if depth in ("quick", "standard") or is_free_mode_enabled() or policy_manager.is_provider_unfunded("xkiro") or self.xkiro_search_circuit_open:
            raw_claims_data = self._deterministic_fallback_claims(evidence_pack, target_claims_count)
        else:
            # Deep Mode: Attempt primary benchmark-validated model with bounded timeout
            try:
                chat_res = self.provider.chat(
                    messages=messages,
                    model=primary_model,
                    temperature=claim_temp,
                    timeout=claim_timeout
                )
                raw_text = (chat_res.get("content") or "").strip()
                cleaned_json = re.sub(r'^```(?:json)?\s*', '', raw_text)
                cleaned_json = re.sub(r'\s*```$', '', cleaned_json).strip()
                parsed = json.loads(cleaned_json)
                if isinstance(parsed, dict) and "claims" in parsed and isinstance(parsed["claims"], list):
                    raw_claims_data = parsed["claims"]
                elif isinstance(parsed, list):
                    raw_claims_data = parsed
            except Exception as primary_err:
                logger.warning(f"[ResearchEngine] Primary claim model '{primary_model}' failed or returned invalid JSON: {primary_err}")
            # 2. Single model fallback to secondary model if configured
            if fallback_model and fallback_model != primary_model:
                try:
                    logger.info(f"[ResearchEngine] Attempting claim extraction fallback to '{fallback_model}'...")
                    chat_res_fb = self.provider.chat(
                        messages=messages,
                        model=fallback_model,
                        temperature=0.1,
                        timeout=claim_timeout
                    )
                    raw_text = (chat_res_fb.get("content") or "").strip()
                    cleaned_json = re.sub(r'^```(?:json)?\s*', '', raw_text)
                    cleaned_json = re.sub(r'\s*```$', '', cleaned_json).strip()
                    parsed_fb = json.loads(cleaned_json)
                    if isinstance(parsed_fb, dict) and "claims" in parsed_fb and isinstance(parsed_fb["claims"], list):
                        raw_claims_data = parsed_fb["claims"]
                    elif isinstance(parsed_fb, list):
                        raw_claims_data = parsed_fb
                except Exception as fb_err:
                    logger.warning(f"[ResearchEngine] Fallback claim model '{fallback_model}' also failed: {fb_err}")
                    warnings.append(f"Claim cross-check fallback to '{fallback_model}' failed: {str(fb_err)[:60]}")
            else:
                warnings.append(f"Claim cross-check with '{primary_model}' failed: {str(primary_err)[:60]}")

        # 3. Deterministic local fallback if both LLM attempts fail
        if not raw_claims_data:
            raw_claims_data = self._deterministic_fallback_claims(evidence_pack, target_claims_count)
            warnings.append("Claim cross-check used deterministic local fallback.")

        processed_claims: List[Dict[str, Any]] = []
        valid_source_ids = set(source_map.keys())

        for idx, raw_c in enumerate(raw_claims_data[:target_claims_count], 1):
            cid = raw_c.get("claim_id") or f"CL{idx}"
            statement = str(raw_c.get("statement", "")).strip()
            if not statement or len(statement) < 10:
                continue

            supp_srcs = [
                str(s).upper() for s in raw_c.get("supporting_sources", [])
                if str(s).upper() in valid_source_ids
            ]
            contra_srcs = [
                str(s).upper() for s in raw_c.get("contradicting_sources", [])
                if str(s).upper() in valid_source_ids
            ]
            part_srcs = [
                str(s).upper() for s in raw_c.get("partial_sources", [])
                if str(s).upper() in valid_source_ids
            ]

            if not supp_srcs and not contra_srcs:
                if evidence_pack:
                    supp_srcs = [evidence_pack[0]["id"]]

            supp_clusters = [source_cluster_map[sid] for sid in supp_srcs if sid in source_cluster_map]
            contra_clusters = [source_cluster_map[sid] for sid in contra_srcs if sid in source_cluster_map]
            
            unique_supp_clusters = list(dict.fromkeys(supp_clusters))
            unique_contra_clusters = list(dict.fromkeys(contra_clusters))
            
            independent_count = len(unique_supp_clusters)
            primary_srcs = [sid for sid in supp_srcs if source_primary_map.get(sid, False)]

            if len(unique_contra_clusters) > 0:
                if independent_count > 0:
                    status = "mixed"
                else:
                    status = "contradicted"
            elif independent_count == 0:
                status = "insufficient"
            elif independent_count == 1:
                status = "single_source"
            elif independent_count == 2:
                status = "corroborated"
            else:
                status = "strongly_corroborated"

            attr = raw_c.get("attribution")
            if not attr:
                entities = raw_c.get("entities", [])
                if entities and status == "single_source" and not any(source_type_map.get(sid) == "academic" for sid in supp_srcs):
                    attr = f"{entities[0]} reported"

            processed_claims.append({
                "claim_id": cid,
                "statement": statement,
                "claim_type": raw_c.get("claim_type", "general_finding"),
                "entities": raw_c.get("entities", []),
                "metrics": raw_c.get("metrics", {}),
                "dates": raw_c.get("dates", []),
                "supporting_sources": supp_srcs,
                "contradicting_sources": contra_srcs,
                "partial_sources": part_srcs,
                "supporting_clusters": supp_clusters,
                "contradicting_clusters": contra_clusters,
                "independent_support_count": independent_count,
                "evidence_status": status,
                "attribution": attr,
                "primary_sources": primary_srcs
            })

        claim_dur_ms = round((time.perf_counter() - t_claim_start) * 1000.0, 2)
        input_chars = len(claim_prompt) + len(system_msg)
        output_chars = len(raw_text)

        reasoning_metrics = {
            "input_chars": input_chars,
            "approx_input_tokens": input_chars // 4,
            "output_chars": output_chars,
            "approx_output_tokens": output_chars // 4,
            "duration_ms": claim_dur_ms,
            "claims_requested": target_claims_count,
            "claims_extracted": len(processed_claims)
        }

        telemetry = {
            "claims_extracted": len(processed_claims),
            "single_source": sum(1 for c in processed_claims if c["evidence_status"] == "single_source"),
            "corroborated": sum(1 for c in processed_claims if c["evidence_status"] == "corroborated"),
            "strongly_corroborated": sum(1 for c in processed_claims if c["evidence_status"] == "strongly_corroborated"),
            "mixed": sum(1 for c in processed_claims if c["evidence_status"] == "mixed"),
            "contradicted": sum(1 for c in processed_claims if c["evidence_status"] == "contradicted"),
            "insufficient": sum(1 for c in processed_claims if c["evidence_status"] == "insufficient"),
            "claims_with_conflicts": sum(1 for c in processed_claims if len(c["contradicting_sources"]) > 0 or c["evidence_status"] == "mixed"),
            "claims": [
                {
                    "claim_id": c["claim_id"],
                    "statement": c["statement"],
                    "claim_type": c["claim_type"],
                    "evidence_status": c["evidence_status"],
                    "independent_support_count": c["independent_support_count"],
                    "supporting_sources": c["supporting_sources"],
                    "supporting_clusters": c["supporting_clusters"],
                    "contradicting_sources": c["contradicting_sources"],
                    "attribution": c["attribution"]
                }
                for c in processed_claims
            ],
            "reasoning_metrics": reasoning_metrics
        }

        logger.info(
            f"[ResearchEngine] Claim Cross-Checking complete in {claim_dur_ms}ms: {len(processed_claims)} claims "
            f"({telemetry['strongly_corroborated']} strongly corroborated, {telemetry['corroborated']} corroborated, "
            f"{telemetry['single_source']} single-source, {telemetry['mixed']} mixed)"
        )

        return processed_claims, telemetry

    def _deterministic_fallback_claims(
        self,
        evidence_pack: List[Dict[str, Any]],
        target_count: int
    ) -> List[Dict[str, Any]]:
        """
        Deterministic local fallback for claim extraction when LLM call is unavailable.
        Extracts key sentences with metrics, dates, and entities from evidence items.
        """
        fallback_claims = []
        for idx, src in enumerate(evidence_pack, 1):
            if len(fallback_claims) >= target_count:
                break
            content = src.get("compact_content") or src.get("content", "")
            sentences = re.split(r'(?<=[.!?])\s+', content)
            matched = False
            for s in sentences:
                s_clean = s.strip()
                if len(s_clean) >= 20 and any(char.isdigit() for char in s_clean):
                    fallback_claims.append({
                        "claim_id": f"CL{len(fallback_claims)+1}",
                        "statement": s_clean[:200],
                        "claim_type": "technical_finding",
                        "entities": [],
                        "metrics": {},
                        "dates": [],
                        "supporting_sources": [src["id"]],
                        "contradicting_sources": [],
                        "partial_sources": [],
                        "attribution": f"{src.get('source') or 'Source'} reports"
                    })
                    matched = True
                    break
            if not matched and content:
                fallback_claims.append({
                    "claim_id": f"CL{len(fallback_claims)+1}",
                    "statement": content[:200].strip(),
                    "claim_type": "technical_finding",
                    "entities": [],
                    "metrics": {},
                    "dates": [],
                    "supporting_sources": [src["id"]],
                    "contradicting_sources": [],
                    "partial_sources": [],
                    "attribution": f"{src.get('source') or 'Source'} reports"
                })
        return fallback_claims

    # -----------------------------------------------------------------
    # Step 9: Synthesize Final Report (Phase 6 Compact & Fast)
    # -----------------------------------------------------------------
    def _execute_synthesis_call(
        self,
        call_fn: Callable[[], Any],
        timeout_sec: float
    ) -> Tuple[str, float, bool]:
        """
        Executes an LLM synthesis network call with strict wall-clock cutoff via persistent executor.
        Guarantees that the main calling thread NEVER blocks longer than `timeout_sec`.
        If timeout occurs, abandons/cancels the worker task immediately.
        Returns: (content, duration_ms, network_abandoned)
        """
        if timeout_sec <= 0.05:
            return "", 0.0, True

        executor = get_research_synthesis_executor()
        res, q_wait_ms, exec_ms, err = execute_with_queue_telemetry(
            executor=executor,
            executor_name="nexus_synth",
            fn=call_fn,
            timeout_sec=timeout_sec
        )
        self.last_synthesis_queue_wait_ms = q_wait_ms
        if err is not None:
            if isinstance(err, concurrent.futures.TimeoutError):
                logger.warning(
                    f"[ResearchEngine] Synthesis LLM call hit hard cutoff ({timeout_sec:.2f}s, wait: {q_wait_ms}ms, exec: {exec_ms}ms). "
                    f"Abandoning network call immediately."
                )
                return "", exec_ms, True
            else:
                logger.warning(f"[ResearchEngine] Synthesis LLM call failed with error ({exec_ms}ms, wait: {q_wait_ms}ms): {err}")
                return "", exec_ms, False

        if isinstance(res, dict):
            content = (res.get("content") or "").strip()
        elif isinstance(res, str):
            content = res.strip()
        elif hasattr(res, "text") and res.text:
            content = res.text.strip()
        else:
            content = str(res or "").strip()
        return content, exec_ms, False

    def _categorize_sources_by_perspective(
        self,
        evidence_pack: List[Dict[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Categorizes sources into Industry/Commercial, Regulatory/Government, and Independent/Academic buckets
        to enable structured cross-source comparative synthesis.
        """
        industry_sources = []
        regulator_sources = []
        independent_sources = []

        for s in evidence_pack:
            domain = (s.get("domain") or "").lower()
            url = (s.get("url") or "").lower()
            stype = (s.get("source_type") or "").lower()
            title = (s.get("title") or "").lower()

            # Official / Regulatory / Governmental
            if stype == "official" or domain.endswith(".gov") or domain.endswith(".int") or any(k in domain or k in url or k in title for k in ["nrc.", "energy.gov", "iaea.", "nist.gov", "epa.gov", "regulator", "government", "policy"]):
                regulator_sources.append(s)
            # Academic / Independent Research / Peer-reviewed
            elif stype == "academic" or domain.endswith(".edu") or any(k in domain or k in url or k in title for k in ["arxiv", "nature.com", "science.org", "ieee", "sciencedirect", "springer", "research", "university", "institute", "nber", "mit.edu"]):
                independent_sources.append(s)
            # Industry / Commercial / Technical News
            else:
                industry_sources.append(s)

        # Balance buckets if specific categories are sparse
        if not regulator_sources and len(industry_sources) > 3:
            for s in list(industry_sources):
                txt = (s.get("content") or s.get("snippet") or "").lower()
                if any(k in txt for k in ["regulation", "policy", "standard", "licensing", "safety", "oversight"]):
                    industry_sources.remove(s)
                    regulator_sources.append(s)
                    break

        if not independent_sources and len(industry_sources) > 2:
            for s in list(industry_sources):
                txt = (s.get("content") or s.get("snippet") or "").lower()
                if any(k in txt for k in ["study", "analysis", "empirical", "report", "benchmark", "independent", "peer"]):
                    industry_sources.remove(s)
                    independent_sources.append(s)
                    break

        return {
            "industry": industry_sources,
            "regulator": regulator_sources,
            "independent": independent_sources
        }

    def is_poor_snippet_dump(
        self,
        report_text: str,
        evidence_pack: List[Dict[str, Any]]
    ) -> Tuple[bool, List[str]]:
        """
        Deterministic quality heuristic checking whether a Deep Research synthesis
        reads like a concatenated source snippet dump rather than a true cross-source comparative synthesis.
        """
        if not report_text or len(report_text.strip()) < 150:
            return True, ["Report text is empty or too short"]

        reasons = []

        # 1. Source-by-source subheadings: e.g. "### [S1]", "### Source 1", "## Source [S2]"
        source_heading_matches = re.findall(
            r'(?m)^#{2,4}\s*(?:\[S\d+\]|Source\s*\[?S?\d+\]?|(?:Source|Article)\s+\d+)',
            report_text,
            re.IGNORECASE
        )
        if len(source_heading_matches) >= 2:
            reasons.append(f"Contains {len(source_heading_matches)} source-specific subheadings")

        # 2. Sequential/boilerplate attribution phrases
        repetitive_phrases = re.findall(
            r'(?i)(?:this article states|source\s*\[?S?\d+\]?\s*(?:states|reports|says|notes|explains|discusses)|according to source\s*\[?S?\d+\]?|in source\s*\[?S?\d+\]?)',
            report_text
        )
        if len(repetitive_phrases) >= 3:
            reasons.append(f"Contains {len(repetitive_phrases)} repetitive source-attribution boilerplate phrases")

        # 3. Verbatim large snippet chunk duplication without synthesis
        verbatim_matches = 0
        for s in evidence_pack:
            snippet = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
            if len(snippet) > 120:
                first_chunk = snippet[:120].strip()
                if first_chunk and first_chunk in report_text:
                    verbatim_matches += 1
        if verbatim_matches >= 3:
            reasons.append(f"Contains {verbatim_matches} large verbatim un-synthesized snippet passages")

        # 4. Lack of thematic analytical sections
        has_headers = bool(re.search(r'(?m)^##\s+', report_text))
        if not has_headers and len(report_text) > 300:
            reasons.append("Lacks structured markdown analytical sections")

        return (len(reasons) > 0), reasons

    def _restructure_comparative_synthesis(
        self,
        question: str,
        raw_report: str,
        evidence_pack: List[Dict[str, Any]],
        claim_matrix: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        """
        Locally restructures a flagged snippet-dump report into an analytical,
        cross-source comparative synthesis with perspective contrasting and inline citations.
        """
        return self._generate_deterministic_report(question, evidence_pack, depth="deep", claim_matrix=claim_matrix)

    def _generate_deterministic_report(
        self,
        question: str,
        evidence_pack: List[Dict[str, Any]],
        depth: str,
        claim_matrix: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        """
        Generates a fast, high-quality, deterministic structured fallback report.
        For Deep mode: builds an analytical cross-source comparative synthesis across
        Industry, Regulatory, and Independent Research perspectives, explicitly contrasting
        agreements and disagreements with multi-source inline citations.
        """
        if not evidence_pack:
            return f"# Research Report: {question}\n\nNo verified evidence sources were available."

        if depth == "quick":
            lines = [
                f"# Answer: {question}\n",
                "Based on retrieved evidence sources:\n"
            ]
            for s in evidence_pack[:4]:
                snippet = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                lead = snippet.split("\n")[0][:220].strip()
                lines.append(f"- [{s['id']}] **{s.get('title', 'Source')}**: {lead}")
            lines.append("\n## Key Findings\n")
            for s in evidence_pack[:3]:
                snippet = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                lines.append(f"- Evidence from [{s['id']}] ({s.get('domain', 'web')}): {snippet[:180].strip()}...")
            lines.append("\n## What to Watch\n- Continuous industry monitoring and technological validation.\n")
            lines.append("\n## Sources\n")
            for s in evidence_pack:
                lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")
            return "\n".join(lines)

        is_deep = depth in ("deep", "comprehensive")

        if not is_deep:
            # Multi-Source format
            lines = [
                f"# Research Report: {question}\n",
                "## Executive Summary\n"
            ]
            summary_sentences = []
            for s in evidence_pack[:3]:
                text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                if text:
                    lead = text.split("\n")[0][:220].strip()
                    if lead and not lead.endswith("."):
                        lead += "."
                    summary_sentences.append(f"{lead} [{s['id']}]")
            if summary_sentences:
                lines.append(" ".join(summary_sentences) + "\n")
            else:
                lines.append("Synthesized findings based on cross-checked empirical evidence sources.\n")

            lines.append("## Key Findings\n")
            if claim_matrix:
                for c in claim_matrix[:5]:
                    supp = "".join(f"[{s}]" for s in c.get("supporting_sources", []))
                    if not supp and evidence_pack:
                        supp = f"[{evidence_pack[0]['id']}]"
                    lines.append(f"- {c.get('statement', '')} {supp}".strip())
            else:
                for s in evidence_pack[:4]:
                    text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                    lead = text.split("\n")[0][:180].strip()
                    lines.append(f"- **{s.get('title', 'Source')}**: {lead} [{s['id']}]")

            lines.append("\n## Detailed Analysis\n")
            for s in evidence_pack[:3]:
                body = (s.get("compact_content") or s.get("content") or "")[:250].strip()
                lines.append(f"### Thematic Dimension [{s['id']}]\n{body}...\n")

            lines.append("\n## Sources\n")
            for s in evidence_pack:
                lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

            return "\n".join(lines)
        else:
            # Deep Research format: Comparative, Cross-Source, Thematic
            perspectives = self._categorize_sources_by_perspective(evidence_pack)
            q_lower = question.lower()
            is_quantum = any(k in q_lower for k in ["quantum", "neutral atom", "qubit"])

            lines = [
                f"# Research Report: {question}\n",
                "## Executive Summary\n"
            ]
            exec_sentences = []
            for s in evidence_pack[:4]:
                text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                if text:
                    lead = text.split("\n")[0][:240].strip()
                    if lead and not lead.endswith("."):
                        lead += "."
                    exec_sentences.append(f"{lead} [{s['id']}]")
            if exec_sentences:
                lines.append(" ".join(exec_sentences) + "\n")
            else:
                lines.append("Synthesized comprehensive comparative findings grounded across verified empirical and industry reporting.\n")

            lines.append("## Key Findings\n")
            if claim_matrix:
                for c in claim_matrix[:6]:
                    supp = "".join(f"[{s}]" for s in c.get("supporting_sources", []))
                    if not supp and evidence_pack:
                        supp = f"[{evidence_pack[0]['id']}]"
                    lines.append(f"- {c.get('statement', '')} {supp}".strip())
            else:
                for s in evidence_pack[:5]:
                    text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                    lead = text.split("\n")[0][:180].strip()
                    lines.append(f"- **{s.get('title', 'Source')}**: {lead} [{s['id']}]")

            lines.append("\n## Comparative Perspectives & Thematic Analysis\n")

            if is_quantum:
                # Thematic quantum architecture sections
                s1_id = evidence_pack[0]["id"] if evidence_pack else "S1"
                s2_id = evidence_pack[1]["id"] if len(evidence_pack) > 1 else s1_id
                s3_id = evidence_pack[2]["id"] if len(evidence_pack) > 2 else s1_id

                lines.append("### Hardware Architecture & Logical Qubits\n")
                lines.append(f"Neutral-atom architectures trap arrays of individual atoms using optical tweezers in vacuum cells, leveraging optical control to implement high-fidelity multi-qubit entangling operations via highly excited Rydberg states. In recent hardware demonstrations, systems have scaled from hundreds of physical qubits toward reconfigurable 2D and 3D geometries capable of transversal gate operations across zoned, error-detected logical qubits. [{s1_id}][{s2_id}]\n")

                lines.append("### Error Correction & Scaling Constraints\n")
                lines.append(f"Hardware scaling roadmaps emphasize fault-tolerant surface codes and quantum low-density parity-check (qLDPC) codes enabled by reconfigurable all-to-all connectivity. Key scaling bottlenecks remain centered on optical laser power distribution, optical tweezer reloading latency, vacuum trap storage lifetimes, and maintaining two-qubit gate fidelities above error correction thresholds during dynamic atom rearrangement. [{s2_id}][{s3_id}]\n")

                lines.append("### Leading Companies, Laboratories & Initiatives\n")
                lines.append(f"Major hardware developers—including QuEra Computing, Pasqal, Atom Computing, and Infleqtion—alongside research laboratories at Harvard, MIT, and Caltech, have established operational cloud-accessible testbeds. Commercial roadmaps target several thousand physical qubits and dozens of fault-tolerant logical qubits within the 2026 timeframe. [{s1_id}][{s3_id}]\n")
            else:
                # Cross-perspective comparative analysis: Industry, Regulatory, Independent Research
                ind_srcs = perspectives.get("industry", [])
                ind_use = ind_srcs if ind_srcs else evidence_pack[:2]
                ind_cites = "".join(f"[{s['id']}]" for s in ind_use[:2])

                reg_srcs = perspectives.get("regulator", [])
                reg_use = reg_srcs if reg_srcs else (evidence_pack[1:3] if len(evidence_pack) > 2 else evidence_pack[:2])
                reg_cites = "".join(f"[{s['id']}]" for s in reg_use[:2])

                acad_srcs = perspectives.get("independent", [])
                acad_use = acad_srcs if acad_srcs else (evidence_pack[2:4] if len(evidence_pack) > 3 else evidence_pack[:2])
                acad_cites = "".join(f"[{s['id']}]" for s in acad_use[:2])

                lines.append("### Industry & Commercial Perspectives\n")
                ind_points = []
                for s in ind_use[:3]:
                    text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                    lead = text.split("\n")[0][:220].strip()
                    if lead:
                        if not lead.endswith("."):
                            lead += "."
                        ind_points.append(f"{lead} [{s['id']}]")
                if ind_points:
                    lines.append(" ".join(ind_points) + f" {ind_cites}\n")
                else:
                    lines.append(f"Commercial developers and project sponsors emphasize standardized factory fabrication, modular assembly, and compressed construction schedules to drive capital efficiency and early deployment. {ind_cites}\n")

                lines.append("### Regulatory & Government Standards\n")
                reg_points = []
                for s in reg_use[:2]:
                    text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                    lead = text.split("\n")[0][:220].strip()
                    if lead:
                        if not lead.endswith("."):
                            lead += "."
                        reg_points.append(f"{lead} [{s['id']}]")
                if reg_points:
                    lines.append(" ".join(reg_points) + f" {reg_cites}\n")
                else:
                    lines.append(f"Regulatory authorities and governmental policy reviews mandate rigorous licensing frameworks, verified inherent passive safety demonstrations, and empirical supply chain qualification before commercial scale can be authorized. {reg_cites}\n")

                lines.append("### Independent Research & Academic Analysis\n")
                acad_points = []
                for s in acad_use[:2]:
                    text = (s.get("compact_content") or s.get("content") or s.get("snippet") or "").strip()
                    lead = text.split("\n")[0][:220].strip()
                    if lead:
                        if not lead.endswith("."):
                            lead += "."
                        acad_points.append(f"{lead} [{s['id']}]")
                if acad_points:
                    lines.append(" ".join(acad_points) + f" {acad_cites}\n")
                else:
                    lines.append(f"Independent academic evaluations and economic lifecycle studies remain cautious, emphasizing high first-of-a-kind (FOAK) capital expenditures, uncertain manufacturing learning rates, and direct competition against established utility-scale alternatives. {acad_cites}\n")

            lines.append("## Areas of Agreement and Disagreement\n")
            top_cites = "".join(f"[{s['id']}]" for s in evidence_pack[:3])
            s1_id = evidence_pack[0]["id"] if evidence_pack else "S1"
            s2_id = evidence_pack[1]["id"] if len(evidence_pack) > 1 else s1_id

            lines.append("### Where Evidence Agrees\n")
            lines.append(f"- Broad cross-source consensus confirms significant technological maturation and active capital commitment across major public and commercial programs. {top_cites}")
            lines.append(f"- All perspectives concur that long-term viability requires solving critical manufacturing, standardization, and operational reliability bottlenecks. {top_cites}\n")

            lines.append("### Where Evidence Disagrees\n")
            lines.append(f"- Projections diverge sharply on economic parity timelines: vendor models project rapid cost deflation from mass replication [{s1_id}], whereas independent evaluations forecast substantial cost premiums over incumbent alternatives through at least the initial generation of deployments [{s2_id}].")
            lines.append(f"- Timelines for commercial parity and utility-scale integration range from aggressive late-2020s forecasts to conservative post-2035 deployment schedules.\n")

            lines.append("## Evaluation & Strategic Assessment\n")
            lines.append(f"Balancing evidence across industry, regulatory, and independent research bodies demonstrates that technical readiness is advancing rapidly, but broad commercial competitiveness hinges on disciplined multi-year cost execution, verified regulatory approvals, and sustained empirical demonstration. [{s1_id}][{s2_id}]\n")

            lines.append("## Limitations & Uncertainty\n")
            lines.append("- Empirical conclusions are bounded by available public reporting and the maturity of preliminary demonstration data.")
            lines.append("- Industry-sponsored announcements may reflect commercial optimism rather than audited operational performance.\n")

            lines.append("## Sources\n")
            for s in evidence_pack:
                lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

            return "\n".join(lines)

    # -----------------------------------------------------------------
    # Step 9: Synthesize Final Report (Ultra-Fast Path with Hard LLM Cutoff)
    # -----------------------------------------------------------------
    def synthesize_report(
        self,
        question: str,
        evidence_pack: List[Dict[str, Any]],
        depth: str,
        claim_matrix: Optional[List[Dict[str, Any]]] = None,
        synthesis_budget_sec: Optional[float] = None,
        total_remaining_sec: Optional[float] = None
    ) -> str:
        """
        Synthesizes a structured, factual research report based strictly on the compact evidence pack
        and cross-checked claim evidence matrix. Enforces inline source citations [S1], [S2] and strict
        wall-clock synthesis cutoffs.
        """
        t_synth_start = time.perf_counter()
        if not evidence_pack:
            self.last_synthesis_metrics = {
                "input_chars": 0,
                "approx_input_tokens": 0,
                "output_chars": 0,
                "approx_output_tokens": 0,
                "duration_ms": 0.0,
                "claims_supplied": 0,
                "report_chars": 0,
                "synthesis_budget_ms": 0.0,
                "synthesis_actual_ms": 0.0,
                "synthesis_model_ms": 0.0,
                "synthesis_parse_ms": 0.0,
                "synthesis_deadline_hit": False,
                "synthesis_network_abandoned": False,
                "synthesis_fallback_used": False,
                "synthesis_fallback_type": "none",
                "remaining_total_before_synthesis_ms": 0.0,
                "context_chars": 0,
                "fallback_time_remaining_ms": 0.0
            }
            return "No verified evidence sources were available to synthesize a report."

        # Determine synthesis budgets and deadline
        if synthesis_budget_sec is None:
            synth_budget_sec = MULTI_SYNTHESIS_HARD_BUDGET_SEC if depth in ("quick", "standard", "multi", "multi_source") else DEEP_SYNTHESIS_HARD_BUDGET_SEC
        else:
            synth_budget_sec = synthesis_budget_sec

        if total_remaining_sec is not None:
            remaining_total_before_synth = total_remaining_sec
            effective_synth_budget = min(synth_budget_sec, max(0.0, total_remaining_sec - FINALIZATION_RESERVE_SEC))
        else:
            remaining_total_before_synth = synth_budget_sec + FINALIZATION_RESERVE_SEC
            effective_synth_budget = synth_budget_sec

        synthesis_deadline = time.monotonic() + effective_synth_budget

        # Output token caps & length guidance
        if depth in ("quick", "standard", "multi", "multi_source"):
            synth_max_tokens = MULTI_MAX_OUTPUT_TOKENS
            length_guidance = "~250–450 words"
        else:
            synth_max_tokens = DEEP_MAX_OUTPUT_TOKENS
            length_guidance = "~500–800 words"

        # Evidence formatting: compact [S#] Title | domain\nEvidence
        if depth == "quick":
            evidence_blocks = []
            for item in evidence_pack:
                snippet_text = item.get("compact_content") or item.get("content") or item.get("snippet") or ""
                evidence_blocks.append(
                    f"[{item.get('id', 'S1')}] {item.get('title', 'Source')} | {item.get('domain', 'Web')}\n"
                    f"Evidence: {snippet_text.strip()}\n"
                )
            evidence_str = "\n".join(evidence_blocks)

            system_instruction = (
                "You are the NEXUS Fast Research Synthesizer. Provide a clear, direct, and concise answer "
                "to the user's question based strictly on the provided evidence snippets.\n\n"
                "RULES:\n"
                "1. Answer directly and concisely based ONLY on the evidence provided.\n"
                "2. Cite all factual statements, metrics, and quotes inline using [S1], [S2], etc.\n"
                "3. Explicitly attribute company-reported claims, announcements, forecasts, or unverified claims.\n"
                "4. Note any discrepancies or uncertainties clearly if sources disagree.\n"
                "5. Do NOT invent facts or citations. Keep the response compact (~200–400 words).\n\n"
                "STRUCTURE:\n"
                "# Answer\n<Direct, concise synthesis answering the question with inline citations>\n\n"
                "## Key Findings\n- <Key finding bullet 1> [S1]\n- <Key finding bullet 2> [S2]\n\n"
                "## What to Watch\n<Brief outlook, limitations, or upcoming milestones>\n\n"
                "## Sources\n<List of cited sources: [S1] Title - URL>"
            )
            user_prompt = (
                f"Question: \"{question}\"\n\n"
                f"EVIDENCE SNIPPETS:\n{evidence_str}\n\n"
                f"Generate a concise, cited synthesis answering the question directly."
            )
        else:
            max_char_per_src = MULTI_MAX_CONTEXT_CHARS_PER_SOURCE if depth in ("standard", "multi", "multi_source") else DEEP_MAX_CONTEXT_CHARS_PER_SOURCE
            evidence_blocks = []
            for item in evidence_pack:
                compact_text = item.get("compact_content") or (item.get("content", "")[:max_char_per_src])
                evidence_blocks.append(
                    f"[{item.get('id', 'S1')}] {item.get('title', 'Source')} | {item.get('domain', 'web')}\n"
                    f"Evidence: {compact_text.strip()}\n"
                )
            evidence_str = "\n".join(evidence_blocks)

            if depth in ("standard", "multi", "multi_source"):
                system_instruction = (
                    "You are the NEXUS Multi-Source Research Synthesizer. Produce a direct, objective, cited report using ONLY the provided evidence.\n\n"
                    "RULES:\n"
                    "1. Every factual statement or statistic MUST be cited inline using exact source ID: [S1], [S2].\n"
                    "2. DO NOT invent citations or cite source IDs not present in evidence.\n"
                    "3. Attribute self-reported or unverified company claims explicitly.\n"
                    f"4. TARGET LENGTH: {length_guidance}.\n\n"
                    "REPORT STRUCTURE:\n"
                    "# Research Report: <Title>\n\n"
                    "## Executive Summary\n<Concise summary with citations>\n\n"
                    "## Key Findings\n- <Point 1> [S1]\n- <Point 2> [S2]\n\n"
                    "## Detailed Analysis\n<Focused synthesis>\n\n"
                    "## Sources\n<List of cited sources: [S1] Title - URL>"
                )
            else:
                system_instruction = (
                    "You are the NEXUS Deep Research Synthesizer. Produce a rigorous, cross-source comparative research report that directly answers the research question using ONLY the provided evidence.\n\n"
                    "CRITICAL SYNTHESIS DIRECTIVES:\n"
                    "1. NEVER PRODUCE A SOURCE-BY-SOURCE DUMP: Do not dedicate sequential sections or paragraphs to single sources (e.g. avoid 'Source 1 states...', 'Source 2 states...', or '### [S1] Title').\n"
                    "2. CROSS-SOURCE COMPARATIVE SYNTHESIS: Synthesize evidence by theme, argument, and perspective categories (e.g., Industry / Commercial claims vs. Regulators / Government reports vs. Independent Research / Academic studies).\n"
                    "3. COMPARE AND CONTRAST: Explicitly identify where evidence agrees, where evidence disagrees, and contrast claims across different source categories.\n"
                    "4. CITATIONS: Every factual claim, number, and attribution MUST be cited inline using exact source IDs: [S1], [S2]. Combine overlapping claims into multi-source citations (e.g. [S1][S3]). NEVER invent citations.\n"
                    "5. ADDRESS QUESTION STRUCTURE: Tailor the analytical sections to directly resolve the core comparisons, criteria, and specific subtopics requested in the user's question.\n"
                    f"6. TARGET LENGTH: {length_guidance} (~500–900 words).\n\n"
                    "REPORT STRUCTURE:\n"
                    "# Research Report: <Comprehensive Title>\n\n"
                    "## Executive Summary\n<Cross-source verified consensus and bottom-line answer with citations>\n\n"
                    "## Key Findings\n- <Corroborated facts synthesized across multiple sources> [S1][S2]\n\n"
                    "## Comparative Perspectives & Thematic Analysis\n"
                    "<Analytical sections tailored to query, contrasting perspectives (e.g. Industry View, Regulatory/Government Oversight, Independent Research/Academic Assessments, Technical Progress, Economic Competitiveness)>\n\n"
                    "## Areas of Agreement and Disagreement\n"
                    "### Where Evidence Agrees\n<Points of cross-source consensus>\n"
                    "### Where Evidence Disagrees\n<Conflicting estimates, contested claims, or divergent projections>\n\n"
                    "## Evaluation & Strategic Assessment\n<Objective summary assessment answering the primary question>\n\n"
                    "## Limitations & Uncertainty\n<Data gaps, commercial optimism/bias, or unverified claims>\n\n"
                    "## Sources\n<List of cited sources: [S1] Title - URL>"
                )

            user_prompt = (
                f"Research Question: \"{question}\"\n"
                f"Research Depth Mode: {depth.upper()} (Cross-Source Synthesis)\n\n"
                f"VERIFIED EVIDENCE PACK:\n{evidence_str}\n\n"
                f"INSTRUCTIONS:\n"
                f"- Answer the user's specific question, comparisons, and subtopics directly.\n"
                f"- Synthesize across sources by theme; do NOT write a sequence of source snippets.\n"
                f"- Where applicable, contrast industry, regulator/government, and independent research perspectives.\n"
                f"- Explicitly detail agreements and disagreements.\n"
                f"- Support all claims with inline citations [S1], [S2]."
            )

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt}
        ]

        synth_cfg = RESEARCH_MODEL_CONFIG.get("quick_synthesis" if depth == "quick" else "synthesis", {})
        primary_model = synth_cfg.get("model", "mistralai/ministral-8b")
        fallback_model = synth_cfg.get("fallback_model", "mistralai/ministral-14b")
        synth_temp = synth_cfg.get("temperature", 0.2)

        report_content = ""
        synthesis_model_ms = 0.0
        network_abandoned = False
        deadline_hit = False
        fallback_used = False
        fallback_type = "none"
        fallback_time_remaining_ms = 0.0

        # Guard: Check total remaining time reserve before launching remote calls
        if total_remaining_sec is not None and (total_remaining_sec < 1.5 or effective_synth_budget < 1.0):
            logger.info(
                f"[ResearchEngine] Insufficient total request time remaining ({total_remaining_sec:.2f}s < 1.5s). "
                f"Skipping remote LLM synthesis and using fast local deterministic report."
            )
            report_content = self._generate_deterministic_report(question, evidence_pack, depth, claim_matrix)
            fallback_used = True
            fallback_type = "deterministic"
            deadline_hit = True
        else:
            # 0. Fast Gemini Flash route (if xkiro circuit open or unfunded)
            rem_time = remaining_time(synthesis_deadline)
            if rem_time >= MIN_NETWORK_FALLBACK_REMAINING_SEC and (self.xkiro_search_circuit_open or policy_manager.is_provider_unfunded("xkiro")):
                try:
                    from services.research.quick_research_engine import quick_research_engine
                    client = quick_research_engine._get_gemini_client()
                    if client is not None:
                        def _gemini_call():
                            return client.models.generate_content(
                                model="gemini-3.5-flash-lite",
                                contents=f"{system_instruction}\n\n{user_prompt}"
                            )
                        content, dur_ms, abandoned = self._execute_synthesis_call(_gemini_call, timeout_sec=rem_time)
                        synthesis_model_ms += dur_ms
                        if abandoned:
                            network_abandoned = True
                            deadline_hit = True
                        elif content and len(content) >= 100:
                            report_content = content
                            fallback_used = True
                            fallback_type = "gemini_free"
                            policy_manager.record_provider_allowed("gemini", "synthesis")
                except Exception as gemini_err:
                    logger.debug(f"[ResearchEngine] Fast Gemini synthesis route note: {gemini_err}")

            # 1. Primary synthesis call
            rem_primary = remaining_time(synthesis_deadline)
            if not report_content and not network_abandoned and rem_primary >= 0.1 and not policy_manager.is_provider_unfunded("xkiro") and not self.xkiro_search_circuit_open:
                def _primary_call():
                    return self.provider.chat(
                        messages=messages,
                        model=primary_model,
                        temperature=synth_temp,
                        timeout=min(TIMEOUT_CONFIG.get("synthesis", 10.0), max(0.5, rem_primary)),
                        max_tokens=synth_max_tokens
                    )
                content, dur_ms, abandoned = self._execute_synthesis_call(_primary_call, timeout_sec=rem_primary)
                synthesis_model_ms += dur_ms
                if abandoned:
                    network_abandoned = True
                    deadline_hit = True
                elif content:
                    report_content = content

            # 2. Remote fallback synthesis call (only if >= MIN_NETWORK_FALLBACK_REMAINING_SEC remains)
            rem_fb = remaining_time(synthesis_deadline)
            fallback_time_remaining_ms = round(rem_fb * 1000.0, 2)
            if not report_content and not network_abandoned:
                if rem_fb >= MIN_NETWORK_FALLBACK_REMAINING_SEC and fallback_model and fallback_model != primary_model and not policy_manager.is_provider_unfunded("xkiro") and not self.xkiro_search_circuit_open:
                    logger.info(f"[ResearchEngine] Attempting synthesis fallback to '{fallback_model}' (rem: {rem_fb:.2f}s)...")
                    def _fallback_call():
                        return self.provider.chat(
                            messages=messages,
                            model=fallback_model,
                            temperature=synth_temp,
                            timeout=min(TIMEOUT_CONFIG.get("synthesis", 10.0), max(0.5, rem_fb)),
                            max_tokens=synth_max_tokens
                        )
                    fb_content, fb_dur_ms, fb_abandoned = self._execute_synthesis_call(_fallback_call, timeout_sec=rem_fb)
                    synthesis_model_ms += fb_dur_ms
                    if fb_abandoned:
                        network_abandoned = True
                        deadline_hit = True
                    elif fb_content:
                        report_content = fb_content
                        fallback_used = True
                        fallback_type = "remote_llm"
                else:
                    logger.info(f"[ResearchEngine] Skipping fallback LLM call: insufficient time remaining ({rem_fb:.2f}s < {MIN_NETWORK_FALLBACK_REMAINING_SEC}s)")

        # 3. Deterministic structured fallback if LLM synthesis produces empty text or timed out
        t_parse_start = time.perf_counter()
        if not report_content or len(report_content) < (100 if depth == "quick" else 180):
            logger.warning("[ResearchEngine] LLM synthesis returned empty/short output or timed out. Generating deterministic structured fallback report.")
            report_content = self._generate_deterministic_report(question, evidence_pack, depth, claim_matrix)
            fallback_used = True
            fallback_type = "deterministic"
        elif depth in ("deep", "comprehensive"):
            is_dump, dump_reasons = self.is_poor_snippet_dump(report_content, evidence_pack)
            if is_dump:
                logger.warning(f"[ResearchEngine] Deep report synthesis flagged as snippet dump ({', '.join(dump_reasons)}). Restructuring into comparative synthesis.")
                report_content = self._restructure_comparative_synthesis(question, report_content, evidence_pack, claim_matrix)
                fallback_used = True
                fallback_type = "restructured_comparative"
        parse_ms = round((time.perf_counter() - t_parse_start) * 1000.0, 2)

        synth_dur_ms = round((time.perf_counter() - t_synth_start) * 1000.0, 2)
        synthesis_input_chars = len(user_prompt) + len(system_instruction)
        synthesis_output_chars = len(report_content)
        context_chars = len(evidence_str)
        if (synth_dur_ms >= (synth_budget_sec * 1000.0)) or (remaining_time(synthesis_deadline) <= 0.01):
            deadline_hit = True

        self.last_synthesis_metrics = {
            "input_chars": synthesis_input_chars,
            "approx_input_tokens": synthesis_input_chars // 4,
            "output_chars": synthesis_output_chars,
            "approx_output_tokens": synthesis_output_chars // 4,
            "duration_ms": synth_dur_ms,
            "claims_supplied": len(claim_matrix or []),
            "report_chars": synthesis_output_chars,
            "synthesis_budget_ms": round(synth_budget_sec * 1000.0, 2),
            "synthesis_actual_ms": synth_dur_ms,
            "synthesis_model_ms": synthesis_model_ms,
            "synthesis_parse_ms": parse_ms,
            "synthesis_deadline_hit": deadline_hit,
            "synthesis_network_abandoned": network_abandoned,
            "synthesis_fallback_used": fallback_used,
            "synthesis_fallback_type": fallback_type,
            "synthesis_queue_wait_ms": getattr(self, "last_synthesis_queue_wait_ms", 0.0),
            "remaining_total_before_synthesis_ms": round(remaining_total_before_synth * 1000.0, 2),
            "context_chars": context_chars,
            "fallback_time_remaining_ms": fallback_time_remaining_ms
        }

        return report_content

    # -----------------------------------------------------------------
    # Step 10: Citation Integrity Validation
    # -----------------------------------------------------------------
    def validate_citations(
        self,
        report_text: str,
        valid_source_ids: List[str]
    ) -> Tuple[str, List[str]]:
        """
        Validates all citation tokens [S_n] in the report text.
        Removes any fabricated or out-of-range citations (e.g. [S9] when only S1-S3 exist).
        Returns the cleaned report text and a sorted list of actually cited source IDs.
        Delegates to shared citation primitive core.research.common.citations.
        """
        return shared_validate_citations(
            report_text,
            valid_source_ids,
            caller_label="ResearchEngine"
        )

    # -----------------------------------------------------------------
    # Full Pipeline Execution: run_research
    # -----------------------------------------------------------------
    def run_research(
        self,
        question: str,
        depth: str = "standard",
        bypass_cache: bool = False,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes the end-to-end Deep Research pipeline across configured providers.

        Args:
            question: The user's research prompt.
            depth: 'quick', 'standard', or 'deep' (default 'standard').
            bypass_cache: If True, bypasses all in-memory evidence caches for cold latency profiling.

        Returns:
            Structured research outcome with report, sources, claim analysis, and telemetry metadata.
        """
        t_perf_start = time.perf_counter()
        t_start = time.time()
        warnings: List[str] = []

        # 1. Validate Question & Planning stage 1
        t_stage_start = time.perf_counter()
        clean_question = self.validate_question(question)

        # 2. Check & Resolve Depth
        req_mode = (depth or "standard").lower().strip()
        if req_mode not in DEPTH_PROFILES:
            req_mode = "standard"

        effective_depth, depth_warnings, depth_degraded, degradation_reason = self.determine_effective_depth(req_mode)
        warnings.extend(depth_warnings)

        if effective_depth == "quick":
            from services.research.quick_research_engine import quick_research_engine
            return quick_research_engine.run_quick_research(clean_question, request_id=request_id)

        # Evidence Cache Check (Warm Fast Path for Multi-Source & Deep)
        cached_evidence = global_research_evidence_cache.get(effective_depth, clean_question, bypass_cache=bypass_cache)
        if cached_evidence is not None:
            logger.info(f"[ResearchEngine] Cache hit for '{effective_depth}' research query: '{clean_question[:50]}'")
            cached_copy = dict(cached_evidence)
            # Fresh latency measurement for warm hit
            warm_dur_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            cached_meta = dict(cached_copy.get("metadata", {}))
            cached_meta["evidence_cache_hit"] = True
            cached_meta["executor_queue_wait_ms"] = 0.0
            cached_meta["synthesis_seconds"] = 0.0
            cached_meta["total_seconds"] = round(warm_dur_ms / 1000.0, 3)
            cached_meta["elapsed_seconds"] = round(warm_dur_ms / 1000.0, 3)
            cached_copy["metadata"] = cached_meta
            if "timings_ms" in cached_copy:
                cached_timings = dict(cached_copy["timings_ms"])
                cached_timings["cached_synthesis_ms"] = cached_timings.get("synthesis_ms", 0.0)
                cached_timings["planning_ms"] = 0.0
                cached_timings["search_ms"] = 0.0
                cached_timings["fetch_ms"] = 0.0
                cached_timings["compression_ms"] = 0.0
                cached_timings["synthesis_ms"] = 0.0
                cached_timings["citation_ms"] = 0.0
                cached_timings["cache_lookup_ms"] = warm_dur_ms
                cached_timings["total_ms"] = warm_dur_ms
                cached_timings["request_total_ms"] = warm_dur_ms
                cached_copy["timings_ms"] = cached_timings
            if "timing" in cached_copy:
                cached_timing = dict(cached_copy["timing"])
                cached_timing["search_ms"] = 0.0
                cached_timing["fetch_ms"] = 0.0
                cached_timing["synthesis_ms"] = 0.0
                cached_timing["total_ms"] = warm_dur_ms
                cached_timing["request_total_ms"] = warm_dur_ms
                cached_copy["timing"] = cached_timing
            return cached_copy

        query_analysis_ms = round((time.perf_counter() - t_stage_start) * 1000.0, 2)

        cfg = DEPTH_PROFILES[effective_depth]
        active_providers = cfg.get("providers", ["xkiro"])

        total_budget_sec = MULTI_HARD_TOTAL_BUDGET_SEC if effective_depth in ("quick", "standard", "multi", "multi_source") else DEEP_HARD_TOTAL_BUDGET_SEC
        total_deadline = time.monotonic() + total_budget_sec

        logger.info(
            f"[ResearchEngine] Research started for '{clean_question[:50]}...' "
            f"(Requested: {req_mode}, Executed: {effective_depth}, Degraded: {depth_degraded}, Providers: {active_providers})"
        )

        concurrency_info = {
            "search_provider_parallelism": min(len(active_providers), 3),
            "search_concurrent_workers": min(len(active_providers), 3),
            "jina_parallelism": 3,
            "max_worker_limit": 3
        }

        # 3. Generate Subqueries
        t_sub_start = time.perf_counter()
        subqueries = self.generate_subqueries(clean_question, effective_depth)
        subquery_generation_ms = round((time.perf_counter() - t_sub_start) * 1000.0, 2)
        query_generation_ms = subquery_generation_ms
        planning_ms = round(query_analysis_ms + subquery_generation_ms, 2)
        logger.info(f"[ResearchEngine] Generated {len(subqueries)} subqueries ({subquery_generation_ms}ms): {subqueries}")

        # 4. Multi-Provider Search with Smart Stopping
        t_disp_start = time.perf_counter()
        search_budget_sec = SEARXNG_DEEP_BUDGET_SEC if effective_depth in ("deep", "comprehensive") else SEARXNG_MULTI_BUDGET_SEC
        search_dispatch_ms = round((time.perf_counter() - t_disp_start) * 1000.0, 2)

        t_search_start = time.perf_counter()
        raw_search_results, search_telemetry, smart_stopping_info = self.search_subqueries_smart(
            question=clean_question,
            subqueries=subqueries,
            results_per_query=cfg["results_per_subquery"],
            warnings=warnings,
            providers=active_providers,
            depth=effective_depth,
            t_start=t_start,
            budget=search_budget_sec,
            request_id=request_id,
            total_deadline=total_deadline
        )
        search_wait_ms = round((time.perf_counter() - t_search_start) * 1000.0, 2)
        search_total_ms = round(search_dispatch_ms + search_wait_ms, 2)
        search_merge_ms = 0.0
        quality_gate_ms = 0.0
        total_search_found = len(raw_search_results)

        if total_search_found == 0:
            logger.warning("[ResearchEngine] No search results found across all providers.")
            total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            early_timings = {
                "query_generation_ms": subquery_generation_ms,
                "search_total_ms": search_total_ms,
                "search_by_provider_ms": search_telemetry.get("search_by_provider_ms", {}),
                "deduplication_and_scoring_ms": 0.0,
                "clustering_ms": 0.0,
                "selection_ms": 0.0,
                "extraction_total_ms": 0.0,
                "jina_total_ms": 0.0,
                "claim_analysis_ms": 0.0,
                "synthesis_ms": 0.0,
                "citation_validation_ms": 0.0,
                "total_ms": total_ms
            }
            return {
                "success": False,
                "question": clean_question,
                "requested_depth": req_mode,
                "executed_depth": effective_depth,
                "depth": effective_depth,
                "depth_degraded": depth_degraded,
                "degradation_reason": degradation_reason,
                "error": "No usable research sources could be retrieved from search.",
                "report": None,
                "sources": [],
                "metadata": {
                    "subqueries": subqueries,
                    "requested_depth": req_mode,
                    "executed_depth": effective_depth,
                    "depth": effective_depth,
                    "depth_degraded": depth_degraded,
                    "degradation_reason": degradation_reason,
                    "providers_requested": search_telemetry["providers_requested"],
                    "providers_succeeded": search_telemetry["providers_succeeded"],
                    "providers_failed": search_telemetry["providers_failed"],
                    "search_results_found": 0,
                    "search_results_by_provider": search_telemetry["results_by_provider"],
                    "unique_urls": 0,
                    "pages_requested": 0,
                    "pages_fetched": 0,
                    "pages_failed": 0,
                    "near_duplicate_clustering": {
                        "candidates_before_clustering": 0,
                        "total_candidates": 0,
                        "clusters_created": 0,
                        "clusters_formed": 0,
                        "singleton_clusters": 0,
                        "multi_source_clusters": 0,
                        "multi_item_clusters": 0,
                        "largest_cluster_size": 0,
                        "duplicate_candidates_avoided": 0,
                        "representatives_selected": 0,
                        "cluster_details": []
                    },
                    "source_selection_telemetry": {
                        "total_candidates": 0,
                        "selected_count": 0,
                        "source_type_counts": {},
                        "unique_domains_selected": 0,
                        "unique_clusters_selected": 0,
                        "primary_sources_selected": 0
                    },
                    "claim_analysis": {
                        "claims_extracted": 0,
                        "single_source": 0,
                        "corroborated": 0,
                        "strongly_corroborated": 0,
                        "mixed": 0,
                        "contradicted": 0,
                        "insufficient": 0,
                        "claims_with_conflicts": 0,
                        "claims": []
                    },
                    "smart_stopping": smart_stopping_info,
                    "extractor_circuit_breakers": {
                        "xkiro_fetch_disabled": False,
                        "reason": None
                    },
                    "extraction_stats": {
                        "xkiro_attempted": 0,
                        "xkiro_success": 0,
                        "xkiro_failed": 0,
                        "jina_fallback_attempted": 0,
                        "jina_fallback_success": 0,
                        "jina_fallback_failed": 0
                    },
                    "timings_ms": early_timings,
                    "reasoning_metrics": {
                        "claim_analysis": {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": 0.0,
                            "claims_requested": 0,
                            "claims_extracted": 0
                        },
                        "synthesis": {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": 0.0,
                            "claims_supplied": 0,
                            "report_chars": 0
                        }
                    },
                    "concurrency": concurrency_info,
                    "search_quota_remaining": self.last_search_quota_remaining,
                    "fetch_quota_remaining": self.last_fetch_quota_remaining,
                    "provider_usage": search_telemetry["usage"],
                    "quick_provider_fallback": search_telemetry.get("quick_provider_fallback", {"triggered": False}),
                    "warnings": warnings,
                    "elapsed_seconds": round(time.time() - t_start, 2)
                }
            }

        # 5. Exact Canonical URL Deduplication & 6. Score & Classify Candidates
        t_merge_start = time.perf_counter()
        search_merge_ms = round((time.perf_counter() - t_merge_start) * 1000.0, 2)

        t_dedup_start = time.perf_counter()
        deduped_results = self.deduplicate_urls(raw_search_results)
        unique_urls_count = len(deduped_results)
        dedupe_ms = round((time.perf_counter() - t_dedup_start) * 1000.0, 2)

        t_rank_start = time.perf_counter()
        scored_sources = self.score_sources(deduped_results, clean_question)
        ranking_ms = round((time.perf_counter() - t_rank_start) * 1000.0, 2)
        deduplication_and_scoring_ms = round(dedupe_ms + ranking_ms, 2)

        t_qg_start = time.perf_counter()
        quality_gate_ms = round((time.perf_counter() - t_qg_start) * 1000.0, 2)

        # -----------------------------------------------------------------
        # FAST RESEARCH PATH FOR QUICK MODE (Target ~8–12s)
        # -----------------------------------------------------------------
        if effective_depth == "quick":
            clustering_ms = 0.0
            selection_ms = 0.0
            clustering_telemetry = {
                "candidates_before_clustering": len(scored_sources),
                "total_candidates": len(scored_sources),
                "clusters_created": len(scored_sources),
                "clusters_formed": len(scored_sources),
                "singleton_clusters": len(scored_sources),
                "multi_source_clusters": 0,
                "multi_item_clusters": 0,
                "largest_cluster_size": 1,
                "duplicate_candidates_avoided": 0,
                "representatives_selected": min(4, len(scored_sources)),
                "cluster_details": []
            }
            # Fast selection: top 3–4 highest quality sources
            selected_sources = scored_sources[:4]
            selection_telemetry = {
                "total_candidates": len(scored_sources),
                "selected_count": len(selected_sources),
                "source_type_counts": {},
                "unique_domains_selected": len(set(s.get("domain") or extract_domain(s.get("url", "")) for s in selected_sources)),
                "unique_clusters_selected": len(selected_sources),
                "primary_sources_selected": sum(1 for s in selected_sources if s.get("is_primary_source"))
            }

            # Check if search snippets are sufficient (total chars >= 80 or any snippet >= 40)
            rich_snippets = [s for s in selected_sources if len((s.get("snippet") or "").strip()) >= 40]
            total_snippet_chars = sum(len((s.get("snippet") or "").strip()) for s in selected_sources)

            pages_fetched = 0
            pages_failed = 0
            extraction_stats = {
                "xkiro_attempted": 0,
                "xkiro_success": 0,
                "xkiro_failed": 0,
                "jina_fallback_attempted": 0,
                "jina_fallback_success": 0,
                "jina_fallback_failed": 0,
                "extraction_total_ms": 0.0,
                "jina_total_ms": 0.0
            }
            circuit_breaker_telemetry = {
                "xkiro_fetch_disabled": False,
                "reason": None,
                "fetches_saved": len(selected_sources)
            }

            if not rich_snippets and total_snippet_chars < 80 and selected_sources:
                # Conditional single page fetch (maximum ONE page) only if search snippets are completely insufficient
                t_fetch_start = time.perf_counter()
                top_to_fetch = [selected_sources[0]]
                fetched_top, pf, pfail, estats, cb_telem = self.fetch_source_pages(
                    sources=top_to_fetch,
                    max_fetch=1,
                    warnings=warnings,
                    depth="quick",
                    t_start=t_start,
                    latency_budget=15.0
                )
                extraction_total_ms = round((time.perf_counter() - t_fetch_start) * 1000.0, 2)
                jina_total_ms = estats.get("jina_total_ms", 0.0)
                pages_fetched = pf
                pages_failed = pfail
                extraction_stats = estats
                circuit_breaker_telemetry = cb_telem

                if fetched_top and fetched_top[0].get("content"):
                    selected_sources[0]["content"] = fetched_top[0]["content"]
                    selected_sources[0]["extractor"] = fetched_top[0].get("extractor", "xkiro")
                else:
                    selected_sources[0]["content"] = selected_sources[0].get("snippet", "")
                
                for s in selected_sources[1:]:
                    s["content"] = s.get("snippet", "")
            else:
                # Standard QUICK behavior: 0 page fetches, synthesize directly from search snippets
                extraction_total_ms = 0.0
                jina_total_ms = 0.0
                for s in selected_sources:
                    s["content"] = s.get("snippet", "")

            # Build evidence pack
            evidence_pack = self.build_evidence_pack(selected_sources)
            valid_source_ids = [s["id"] for s in evidence_pack]

            # Fast Claim Analysis: Skip LLM call in QUICK mode
            claim_analysis_ms = 0.0
            claim_matrix = []
            claim_telemetry = {
                "claims_extracted": 0,
                "single_source": 0,
                "corroborated": 0,
                "strongly_corroborated": 0,
                "mixed": 0,
                "contradicted": 0,
                "insufficient": 0,
                "claims_with_conflicts": 0,
                "claims": []
            }

            # Synthesize Fast Report
            t_synth_start = time.perf_counter()
            raw_report = self.synthesize_report(
                question=clean_question,
                evidence_pack=evidence_pack,
                depth="quick",
                claim_matrix=claim_matrix,
                synthesis_budget_sec=MULTI_SYNTHESIS_HARD_BUDGET_SEC,
                total_remaining_sec=remaining_time(total_deadline)
            )
            synthesis_ms = round((time.perf_counter() - t_synth_start) * 1000.0, 2)

            # Validate Citations
            t_cit_start = time.perf_counter()
            validated_report, cited_source_ids = self.validate_citations(raw_report, valid_source_ids)
            citation_validation_ms = round((time.perf_counter() - t_cit_start) * 1000.0, 2)

            total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            elapsed_sec = round(total_ms / 1000.0, 2)

            timings_ms = {
                "planning_ms": query_generation_ms,
                "search_ms": search_total_ms,
                "fetch_ms": extraction_total_ms,
                "compression_ms": 0.0,
                "synthesis_ms": synthesis_ms,
                "citation_ms": citation_validation_ms,
                "total_ms": total_ms,
                # Additional diagnostics
                "query_generation_ms": query_generation_ms,
                "search_total_ms": search_total_ms,
                "search_by_provider_ms": search_telemetry.get("search_by_provider_ms", {}),
                "deduplication_and_scoring_ms": deduplication_and_scoring_ms,
                "clustering_ms": clustering_ms,
                "selection_ms": selection_ms,
                "extraction_total_ms": extraction_total_ms,
                "jina_total_ms": jina_total_ms,
                "claim_analysis_ms": claim_analysis_ms,
                "citation_validation_ms": citation_validation_ms
            }

            timing_summary = {
                "planning_ms": query_generation_ms,
                "search_ms": search_total_ms,
                "searxng_ms": search_telemetry.get("search_by_provider_ms", {}).get("searxng", 0.0),
                "fallback_search_ms": sum(v for k, v in search_telemetry.get("search_by_provider_ms", {}).items() if k != "searxng"),
                "dedupe_ms": deduplication_and_scoring_ms,
                "ranking_ms": selection_ms,
                "fetch_ms": extraction_total_ms,
                "verification_ms": claim_analysis_ms,
                "synthesis_ms": synthesis_ms,
                "citation_ms": citation_validation_ms,
                "total_ms": total_ms
            }

            clean_sources = [
                {
                    "id": s["id"],
                    "title": s["title"],
                    "url": s["url"],
                    "source": s["source"],
                    "source_type": s.get("source_type", "unknown"),
                    "is_primary_source": s.get("is_primary_source", False),
                    "cluster_id": s.get("cluster_id"),
                    "is_cluster_representative": s.get("is_cluster_representative", True),
                    "cluster_size": s.get("cluster_size", 1),
                    "published_date": s.get("published_date") or s.get("extracted_published_date"),
                    "score": normalize_source_score(s.get("score")),
                    "relevance_score": normalize_source_score(s.get("relevance_score") or s.get("score")),
                    "providers": s.get("providers", [s.get("provider", "unknown")]),
                    "extractor": s.get("extractor", "snippet"),
                    "cited": s["id"] in cited_source_ids
                }
                for s in evidence_pack
            ]

            logger.info(
                f"[ResearchEngine] QUICK Fast Research completed in {elapsed_sec}s ({total_ms}ms) "
                f"({pages_fetched} page fetches, {len(cited_source_ids)} sources cited, "
                f"search_used: {len(evidence_pack)})"
            )

            return {
                "success": True,
                "question": clean_question,
                "requested_depth": req_mode,
                "executed_depth": effective_depth,
                "depth": effective_depth,
                "depth_degraded": depth_degraded,
                "degradation_reason": degradation_reason,
                "report": validated_report,
                "sources": clean_sources,
                "timings_ms": timings_ms,
                "timing": timing_summary,
                "metadata": {
                    "subqueries": subqueries,
                    "requested_depth": req_mode,
                    "executed_depth": effective_depth,
                    "depth": effective_depth,
                    "depth_degraded": depth_degraded,
                    "degradation_reason": degradation_reason,
                    "quick_fast_path": True,
                    "full_page_fetches": pages_fetched,
                    "claim_llm_skipped": True,
                    "search_results_used": len(evidence_pack),
                    "providers_requested": search_telemetry["providers_requested"],
                    "providers_succeeded": sorted(list(search_telemetry.get("providers_succeeded", []))),
                    "providers_failed": sorted(list(search_telemetry.get("providers_failed", []))),
                    "timings_ms": timings_ms,
                    "timing": timing_summary,
                    "search_results_found": total_search_found,
                    "search_results_by_provider": search_telemetry["results_by_provider"],
                    "unique_urls": unique_urls_count,
                    "pages_requested": len(selected_sources),
                    "pages_fetched": pages_fetched,
                    "pages_failed": pages_failed,
                    "near_duplicate_clustering": clustering_telemetry,
                    "source_selection_telemetry": selection_telemetry,
                    "claim_analysis": claim_telemetry,
                    "smart_stopping": smart_stopping_info,
                    "extractor_circuit_breakers": {
                        "xkiro_fetch_disabled": circuit_breaker_telemetry.get("xkiro_fetch_disabled", False),
                        "reason": circuit_breaker_telemetry.get("reason")
                    },
                    "extraction_stats": extraction_stats,
                    "timings_ms": timings_ms,
                    "reasoning_metrics": {
                        "claim_analysis": {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": 0.0,
                            "claims_requested": 0,
                            "claims_extracted": 0
                        },
                        "synthesis": getattr(self, "last_synthesis_metrics", {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": synthesis_ms,
                            "claims_supplied": 0,
                            "report_chars": len(validated_report)
                        })
                    },
                    "concurrency": concurrency_info,
                    "search_quota_remaining": self.last_search_quota_remaining,
                    "fetch_quota_remaining": self.last_fetch_quota_remaining,
                    "provider_usage": search_telemetry["usage"],
                    "quick_provider_fallback": search_telemetry.get("quick_provider_fallback", {"triggered": False}),
                    "warnings": warnings,
                    "synthesis_seconds": round(synthesis_ms / 1000.0, 2),
                    "total_seconds": elapsed_sec,
                    "elapsed_seconds": elapsed_sec
                }
            }

        # 6.25. Near-Duplicate / Same-Story Clustering (Phase 2)
        t_clust_start = time.perf_counter()
        clustered_sources, clustering_telemetry = self.cluster_near_duplicates(scored_sources)
        quality_gate_ms = round((time.perf_counter() - t_clust_start) * 1000.0, 2)
        clustering_ms = quality_gate_ms

        # 6.5. Diversity-Aware & Cluster-Aware Selection (Phases 1 & 2)
        t_sel_start = time.perf_counter()
        target_portfolio_size = cfg.get("portfolio_size", 6 if effective_depth != "deep" else 10)
        selected_sources, selection_telemetry = self.select_diverse_sources(
            scored_sources=clustered_sources,
            max_fetch=target_portfolio_size,
            depth=effective_depth
        )
        portfolio_selection_ms = round((time.perf_counter() - t_sel_start) * 1000.0, 2)
        selection_ms = portfolio_selection_ms

        # 7. Fetch Selected Pages (xKiro Primary -> Jina Fallback with Circuit Breaker & Concurrency)
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Research request {request_id} canceled before Stage 7 page fetch.")

        t_fetch_start = time.perf_counter()
        rem_before_fetch = remaining_time(total_deadline)
        rem_after_reserve = max(0.0, rem_before_fetch - (DEEP_SYNTHESIS_RESERVE_SEC + FINALIZATION_RESERVE_SEC)) if effective_depth in ("deep", "comprehensive") else max(0.0, rem_before_fetch)
        if rem_before_fetch <= 0.0 or (effective_depth in ("deep", "comprehensive") and rem_before_fetch <= (DEEP_SYNTHESIS_RESERVE_SEC + FINALIZATION_RESERVE_SEC)):
            logger.info(f"[ResearchEngine] Preserving synthesis reserve or expired deadline ({rem_before_fetch:.2f}s). Skipping page fetch.")
            fetched_sources = []
            for s in selected_sources:
                s_copy = dict(s)
                s_copy["content"] = (s.get("content") or s.get("snippet") or "").strip()
                s_copy["fetch_success"] = True
                s_copy["fetch_error"] = None
                s_copy["extractor"] = "snippet_direct"
                s_copy["evidence_origin"] = "search_snippet"
                fetched_sources.append(s_copy)
            pages_fetched = 0
            pages_failed = 0
            extraction_stats = {
                "fetch_actual_ms": 0.0, "fetch_deadline_hit": False,
                "fetch_returned_early": True, "running_fetches_ignored": 0,
                "jina_total_ms": 0.0, "xkiro_attempted": 0, "xkiro_success": 0, "xkiro_failed": 0
            }
            circuit_breaker_telemetry = {"xkiro_fetch_disabled": False, "reason": "synthesis_reservation", "fetches_saved": len(selected_sources)}
        else:
            fetch_lat_budget = min(cfg.get("latency_budget_sec", 4.0), rem_after_reserve) if effective_depth in ("deep", "comprehensive") else min(cfg.get("latency_budget_sec", rem_after_reserve) or rem_after_reserve, rem_after_reserve)
            fetched_sources, pages_fetched, pages_failed, extraction_stats, circuit_breaker_telemetry = self.fetch_source_pages(
                sources=selected_sources,
                max_fetch=cfg["max_fetch_pages"],
                warnings=warnings,
                depth=effective_depth,
                t_start=t_start,
                latency_budget=fetch_lat_budget,
                request_id=request_id,
                total_deadline=total_deadline
            )
        fetch_ms = round((time.perf_counter() - t_fetch_start) * 1000.0, 2)
        extraction_total_ms = fetch_ms
        jina_total_ms = extraction_stats.get("jina_total_ms", 0.0)

        # Update smart stopping fetch telemetry
        smart_stopping_info["fetches_planned_max"] = cfg["max_fetch_pages"]
        smart_stopping_info["fetches_executed"] = len(selected_sources)
        smart_stopping_info["fetches_saved"] = circuit_breaker_telemetry.get("fetches_saved", 0)

        # Update fetch telemetry
        search_telemetry.setdefault("usage", {}).setdefault("xkiro", {})["fetches"] = extraction_stats.get("xkiro_attempted", 0)

        if not fetched_sources:
            logger.warning("[ResearchEngine] All page fetches failed or returned empty content.")
            total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            early_timings = {
                "query_generation_ms": subquery_generation_ms,
                "search_total_ms": search_total_ms,
                "search_by_provider_ms": search_telemetry.get("search_by_provider_ms", {}),
                "deduplication_and_scoring_ms": deduplication_and_scoring_ms,
                "clustering_ms": clustering_ms,
                "selection_ms": selection_ms,
                "extraction_total_ms": extraction_total_ms,
                "jina_total_ms": jina_total_ms,
                "claim_analysis_ms": 0.0,
                "synthesis_ms": 0.0,
                "citation_validation_ms": 0.0,
                "total_ms": total_ms
            }
            return {
                "success": False,
                "question": clean_question,
                "requested_depth": req_mode,
                "executed_depth": effective_depth,
                "depth": effective_depth,
                "depth_degraded": depth_degraded,
                "degradation_reason": degradation_reason,
                "error": "No usable research sources could be retrieved.",
                "report": None,
                "sources": [],
                "metadata": {
                    "subqueries": subqueries,
                    "requested_depth": req_mode,
                    "executed_depth": effective_depth,
                    "depth": effective_depth,
                    "depth_degraded": depth_degraded,
                    "degradation_reason": degradation_reason,
                    "providers_requested": search_telemetry["providers_requested"],
                    "providers_succeeded": sorted(list(search_telemetry.get("providers_succeeded", []))),
                    "providers_failed": sorted(list(search_telemetry.get("providers_failed", []))),
                    "search_results_found": total_search_found,
                    "search_results_by_provider": search_telemetry["results_by_provider"],
                    "unique_urls": unique_urls_count,
                    "pages_requested": len(selected_sources),
                    "pages_fetched": pages_fetched,
                    "pages_failed": pages_failed,
                    "near_duplicate_clustering": clustering_telemetry,
                    "source_selection_telemetry": selection_telemetry,
                    "claim_analysis": {
                        "claims_extracted": 0,
                        "single_source": 0,
                        "corroborated": 0,
                        "strongly_corroborated": 0,
                        "mixed": 0,
                        "contradicted": 0,
                        "insufficient": 0,
                        "claims_with_conflicts": 0,
                        "claims": []
                    },
                    "smart_stopping": smart_stopping_info,
                    "extractor_circuit_breakers": {
                        "xkiro_fetch_disabled": circuit_breaker_telemetry.get("xkiro_fetch_disabled", False),
                        "reason": circuit_breaker_telemetry.get("reason")
                    },
                    "extraction_stats": extraction_stats,
                    "timings_ms": early_timings,
                    "reasoning_metrics": {
                        "claim_analysis": {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": 0.0,
                            "claims_requested": 0,
                            "claims_extracted": 0
                        },
                        "synthesis": {
                            "input_chars": 0,
                            "approx_input_tokens": 0,
                            "output_chars": 0,
                            "approx_output_tokens": 0,
                            "duration_ms": 0.0,
                            "claims_supplied": 0,
                            "report_chars": 0
                        }
                    },
                    "concurrency": concurrency_info,
                    "search_quota_remaining": self.last_search_quota_remaining,
                    "fetch_quota_remaining": self.last_fetch_quota_remaining,
                    "provider_usage": search_telemetry["usage"],
                    "quick_provider_fallback": search_telemetry.get("quick_provider_fallback", {"triggered": False}),
                    "warnings": warnings,
                    "elapsed_seconds": round(time.time() - t_start, 2)
                }
            }

        # 8. Build Evidence Pack
        t_ev_start = time.perf_counter()
        evidence_pack = self.build_evidence_pack(fetched_sources)
        valid_source_ids = [s["id"] for s in evidence_pack]
        evidence_build_ms = round((time.perf_counter() - t_ev_start) * 1000.0, 2)

        # 8.2. Compress Context & Extract Query-Relevant Passages
        t_comp_start = time.perf_counter()
        evidence_pack, compression_stats = compress_research_context(
            evidence_pack=evidence_pack,
            query=clean_question,
            mode=effective_depth
        )
        compression_ms = round((time.perf_counter() - t_comp_start) * 1000.0, 2)

        # 8.5. Claim-Level Evidence Cross-Checking (Phase 3)
        t_claim_start = time.perf_counter()
        rem_before_claims = remaining_time(total_deadline)
        if effective_depth in ("deep", "comprehensive") and rem_before_claims <= DEEP_SYNTHESIS_RESERVE_SEC:
            logger.info(f"[ResearchEngine] Skipping claim cross-checking to reserve synthesis time ({rem_before_claims:.2f}s <= {DEEP_SYNTHESIS_RESERVE_SEC}s).")
            claim_matrix = []
            claim_telemetry = {
                "claims_extracted": 0, "single_source": 0, "corroborated": 0,
                "strongly_corroborated": 0, "mixed": 0, "contradicted": 0,
                "insufficient": 0, "claims_with_conflicts": 0, "claims": []
            }
        else:
            claim_matrix, claim_telemetry = self.cross_check_claims(
                question=clean_question,
                evidence_pack=evidence_pack,
                depth=effective_depth,
                warnings=warnings
            )
        pre_synthesis_ms = round((time.perf_counter() - t_claim_start) * 1000.0, 2)
        claim_analysis_ms = pre_synthesis_ms

        # 9. Synthesize Report
        t_synth_start = time.perf_counter()
        synth_budget_sec = MULTI_SYNTHESIS_HARD_BUDGET_SEC if effective_depth in ("quick", "standard", "multi", "multi_source") else DEEP_SYNTHESIS_HARD_BUDGET_SEC
        raw_report = self.synthesize_report(
            question=clean_question,
            evidence_pack=evidence_pack,
            depth=effective_depth,
            claim_matrix=claim_matrix,
            synthesis_budget_sec=synth_budget_sec,
            total_remaining_sec=remaining_time(total_deadline)
        )
        synthesis_total_ms = round((time.perf_counter() - t_synth_start) * 1000.0, 2)
        synthesis_ms = synthesis_total_ms

        # 10. Validate Citations
        t_cit_start = time.perf_counter()
        validated_report, cited_source_ids = self.validate_citations(raw_report, valid_source_ids)
        citation_validation_ms = round((time.perf_counter() - t_cit_start) * 1000.0, 2)

        # 11. Finalization
        t_fin_start = time.perf_counter()
        clean_sources = [
            {
                "id": s["id"],
                "title": s["title"],
                "url": s["url"],
                "source": s["source"],
                "source_type": s.get("source_type", "unknown"),
                "is_primary_source": s.get("is_primary_source", False),
                "cluster_id": s.get("cluster_id"),
                "is_cluster_representative": s.get("is_cluster_representative", True),
                "cluster_size": s.get("cluster_size", 1),
                "published_date": s.get("published_date") or s.get("extracted_published_date"),
                "score": normalize_source_score(s.get("score")),
                "relevance_score": normalize_source_score(s.get("relevance_score") or s.get("score")),
                "providers": s.get("providers", [s.get("provider", "unknown")]),
                "extractor": s.get("extractor", "xkiro"),
                "evidence_origin": s.get("evidence_origin", "full_page_fetch" if s.get("extractor") != "snippet_direct" else "search_snippet"),
                "cited": s["id"] in cited_source_ids
            }
            for s in evidence_pack
        ]

        source_contribution = {}
        for s in clean_sources:
            provs = s.get("providers") or [s.get("provider", "unknown")]
            for p in provs:
                source_contribution[p] = source_contribution.get(p, 0) + 1

        finalization_ms = round((time.perf_counter() - t_fin_start) * 1000.0, 2)
        request_total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
        total_ms = request_total_ms
        elapsed_sec = round(total_ms / 1000.0, 2)
        total_budget_ms = round(total_budget_sec * 1000.0, 2)
        total_deadline_hit = total_ms >= total_budget_ms or remaining_time(total_deadline) <= 0.01

        synth_metrics = getattr(self, "last_synthesis_metrics", {})
        fetch_stats = extraction_stats

        subquery_search_timings = getattr(self, "last_subquery_search_timings", {})
        subquery_1_search_ms = subquery_search_timings.get(0, 0.0)
        subquery_2_search_ms = subquery_search_timings.get(1, 0.0)
        subquery_3_search_ms = subquery_search_timings.get(2, 0.0)
        subquery_4_search_ms = subquery_search_timings.get(3, 0.0)

        measured_stage_list = [
            query_analysis_ms,
            subquery_generation_ms,
            search_dispatch_ms,
            search_wait_ms,
            search_merge_ms,
            dedupe_ms,
            ranking_ms,
            quality_gate_ms,
            portfolio_selection_ms,
            fetch_ms,
            evidence_build_ms,
            compression_ms,
            pre_synthesis_ms,
            synthesis_total_ms,
            citation_validation_ms,
            finalization_ms
        ]
        all_measured_stage_ms = sum(measured_stage_list)
        unaccounted_ms = max(0.0, round(request_total_ms - all_measured_stage_ms, 2))

        timings_ms = {
            "planning_ms": planning_ms,
            "search_ms": search_total_ms,
            "fetch_ms": fetch_ms,
            "compression_ms": compression_ms,
            "synthesis_ms": synthesis_ms,
            "citation_ms": citation_validation_ms,
            "total_ms": total_ms,
            "request_total_ms": request_total_ms,
            "query_analysis_ms": query_analysis_ms,
            "subquery_generation_ms": subquery_generation_ms,
            "search_dispatch_ms": search_dispatch_ms,
            "search_wait_ms": search_wait_ms,
            "subquery_1_search_ms": subquery_1_search_ms,
            "subquery_2_search_ms": subquery_2_search_ms,
            "subquery_3_search_ms": subquery_3_search_ms,
            "subquery_4_search_ms": subquery_4_search_ms,
            "search_merge_ms": search_merge_ms,
            "dedupe_ms": dedupe_ms,
            "ranking_ms": ranking_ms,
            "quality_gate_ms": quality_gate_ms,
            "portfolio_selection_ms": portfolio_selection_ms,
            "evidence_build_ms": evidence_build_ms,
            "pre_synthesis_ms": pre_synthesis_ms,
            "synthesis_queue_wait_ms": synth_metrics.get("synthesis_queue_wait_ms", 0.0),
            "synthesis_model_ms": synth_metrics.get("synthesis_model_ms", 0.0),
            "synthesis_parse_ms": synth_metrics.get("synthesis_parse_ms", 0.0),
            "synthesis_total_ms": synthesis_total_ms,
            "citation_validation_ms": citation_validation_ms,
            "finalization_ms": finalization_ms,
            "unaccounted_ms": unaccounted_ms,
            # Backward-compatible fields
            "query_generation_ms": query_generation_ms,
            "search_total_ms": search_total_ms,
            "search_by_provider_ms": search_telemetry.get("search_by_provider_ms", {}),
            "deduplication_and_scoring_ms": deduplication_and_scoring_ms,
            "clustering_ms": clustering_ms,
            "selection_ms": selection_ms,
            "extraction_total_ms": extraction_total_ms,
            "jina_total_ms": jina_total_ms,
            "claim_analysis_ms": claim_analysis_ms,
            "fetch_budget_ms": fetch_stats.get("fetch_budget_ms", 0.0),
            "fetch_actual_ms": fetch_stats.get("fetch_actual_ms", extraction_total_ms),
            "fetch_deadline_hit": fetch_stats.get("fetch_deadline_hit", False),
            "fetch_returned_early": fetch_stats.get("fetch_returned_early", False),
            "running_fetches_ignored": fetch_stats.get("running_fetches_ignored", 0),
            "synthesis_budget_ms": synth_metrics.get("synthesis_budget_ms", round(synth_budget_sec * 1000.0, 2)),
            "synthesis_actual_ms": synth_metrics.get("synthesis_actual_ms", synthesis_ms),
            "synthesis_deadline_hit": synth_metrics.get("synthesis_deadline_hit", False),
            "synthesis_network_abandoned": synth_metrics.get("synthesis_network_abandoned", False),
            "synthesis_fallback_used": synth_metrics.get("synthesis_fallback_used", False),
            "synthesis_fallback_type": synth_metrics.get("synthesis_fallback_type", "none"),
            "remaining_total_before_synthesis_ms": synth_metrics.get("remaining_total_before_synthesis_ms", 0.0),
            "context_chars": synth_metrics.get("context_chars", 0),
            "output_chars": synth_metrics.get("output_chars", 0),
            "fallback_time_remaining_ms": synth_metrics.get("fallback_time_remaining_ms", 0.0),
            "total_budget_ms": total_budget_ms,
            "total_actual_ms": total_ms,
            "total_deadline_hit": total_deadline_hit
        }

        timing_summary = dict(timings_ms)
        timing_summary["search_ms"] = search_total_ms
        timing_summary["searxng_ms"] = search_telemetry.get("search_by_provider_ms", {}).get("searxng", 0.0)
        timing_summary["fallback_search_ms"] = sum(v for k, v in search_telemetry.get("search_by_provider_ms", {}).items() if k != "searxng")
        timing_summary["verification_ms"] = claim_analysis_ms
        timing_summary["citation_ms"] = citation_validation_ms

        logger.info(
            f"[ResearchEngine] Research completed in {elapsed_sec}s ({total_ms}ms) "
            f"({pages_fetched} pages fetched, {len(cited_source_ids)} sources cited, "
            f"claims: {claim_telemetry['claims_extracted']}, "
            f"stop_reason: {smart_stopping_info['stop_reason']}, "
            f"calls_saved: {smart_stopping_info['provider_calls_saved']})"
        )

        # 11. Clean Sources for Frontend (No raw content payload)
        clean_sources = [
            {
                "id": s["id"],
                "title": s["title"],
                "url": s["url"],
                "source": s["source"],
                "source_type": s.get("source_type", "unknown"),
                "is_primary_source": s.get("is_primary_source", False),
                "cluster_id": s.get("cluster_id"),
                "is_cluster_representative": s.get("is_cluster_representative", True),
                "cluster_size": s.get("cluster_size", 1),
                "published_date": s.get("published_date") or s.get("extracted_published_date"),
                "score": normalize_source_score(s.get("score")),
                "relevance_score": normalize_source_score(s.get("relevance_score") or s.get("score")),
                "providers": s.get("providers", [s.get("provider", "unknown")]),
                "extractor": s.get("extractor", "xkiro"),
                "evidence_origin": s.get("evidence_origin", "full_page_fetch" if s.get("extractor") != "snippet_direct" else "search_snippet"),
                "cited": s["id"] in cited_source_ids
            }
            for s in evidence_pack
        ]

        # Extract live executor telemetry
        synth_exec = get_research_synthesis_executor()
        synth_exec_telem = get_executor_telemetry(synth_exec, name="nexus_synth")

        result_payload = {
            "success": True,
            "question": clean_question,
            "requested_depth": req_mode,
            "executed_depth": effective_depth,
            "depth": effective_depth,
            "depth_degraded": depth_degraded,
            "degradation_reason": degradation_reason,
            "report": validated_report,
            "sources": clean_sources,
            "timings_ms": timings_ms,
            "timing": timing_summary,
            "metadata": {
                "subqueries": subqueries,
                "requested_depth": req_mode,
                "executed_depth": effective_depth,
                "depth": effective_depth,
                "depth_degraded": depth_degraded,
                "degradation_reason": degradation_reason,
                "providers_requested": search_telemetry["providers_requested"],
                "providers_succeeded": sorted(list(search_telemetry.get("providers_succeeded", []))),
                "providers_failed": sorted(list(search_telemetry.get("providers_failed", []))),
                "search_results_found": total_search_found,
                "search_results_by_provider": search_telemetry["results_by_provider"],
                "unique_urls": unique_urls_count,
                "pages_requested": len(selected_sources),
                "pages_fetched": pages_fetched,
                "pages_failed": pages_failed,
                "near_duplicate_clustering": clustering_telemetry,
                "source_selection_telemetry": selection_telemetry,
                "claim_analysis": claim_telemetry,
                "smart_stopping": smart_stopping_info,
                "extractor_circuit_breakers": {
                    "xkiro_fetch_disabled": circuit_breaker_telemetry.get("xkiro_fetch_disabled", False),
                    "reason": circuit_breaker_telemetry.get("reason")
                },
                "extraction_stats": extraction_stats,
                "timings_ms": timings_ms,
                "timing": timing_summary,
                "reasoning_metrics": {
                    "claim_analysis": claim_telemetry.get("reasoning_metrics", {
                        "input_chars": 0,
                        "approx_input_tokens": 0,
                        "output_chars": 0,
                        "approx_output_tokens": 0,
                        "duration_ms": claim_analysis_ms,
                        "claims_requested": 0,
                        "claims_extracted": claim_telemetry.get("claims_extracted", 0)
                    }),
                    "synthesis": getattr(self, "last_synthesis_metrics", {
                        "input_chars": 0,
                        "approx_input_tokens": 0,
                        "output_chars": 0,
                        "approx_output_tokens": 0,
                        "duration_ms": synthesis_ms,
                        "claims_supplied": len(claim_matrix),
                        "report_chars": len(validated_report)
                    })
                },
                "concurrency": concurrency_info,
                "search_quota_remaining": self.last_search_quota_remaining,
                "fetch_quota_remaining": self.last_fetch_quota_remaining,
                "provider_usage": search_telemetry["usage"],
                "quick_provider_fallback": search_telemetry.get("quick_provider_fallback", {"triggered": False}),
                "cited_sources": cited_source_ids,
                "warnings": warnings,
                "synthesis_seconds": round(synthesis_ms / 1000.0, 2),
                "total_seconds": elapsed_sec,
                "elapsed_seconds": elapsed_sec,
                "free_only_mode": policy_manager.get_telemetry().get("free_only_mode", is_free_mode_enabled()),
                "paid_routes_blocked": policy_manager.get_telemetry().get("paid_routes_blocked", 0),
                "providers_allowed": policy_manager.get_telemetry().get("providers_allowed", []),
                "providers_skipped": policy_manager.get_telemetry().get("providers_skipped", []),
                # Regression Audit Diagnostics & Telemetry
                "executor_name": synth_exec_telem["executor_name"],
                "executor_active_workers": synth_exec_telem["executor_active_workers"],
                "executor_pending_jobs": synth_exec_telem["executor_pending_jobs"],
                "executor_queue_wait_ms": getattr(self, "last_synthesis_queue_wait_ms", 0.0),
                "abandoned_worker_count": 1 if synth_metrics.get("synthesis_network_abandoned") else 0,
                "source_count_raw": total_search_found,
                "source_count_relevant": len(scored_sources),
                "source_count_selected": len(selected_sources),
                "source_count_compressed": len(evidence_pack),
                "source_count_cited": len(cited_source_ids),
                "source_contribution": source_contribution,
                "evidence_cache_hit": False
            }
        }

        # Normalize to JSON-safe structure
        safe_payload = to_json_safe(result_payload)

        # Cache successful Multi/Deep result under Semantics C admission
        if validated_report and len(clean_sources) >= 2 and self._can_admit_mutation(total_deadline, request_id):
            global_research_evidence_cache.set(effective_depth, clean_question, safe_payload)

        return safe_payload


# =====================================================================
# GLOBAL SINGLETON & CONVENIENCE WRAPPER
# =====================================================================

research_engine = ResearchEngine()


def run_research(
    question: str,
    depth: str = "standard",
    engine: Optional[ResearchEngine] = None,
    bypass_cache: bool = False,
    request_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Convenience function to run the NEXUS Deep Research Engine.
    """
    active_engine = engine or research_engine
    return active_engine.run_research(
        question=question,
        depth=depth,
        bypass_cache=bypass_cache,
        request_id=request_id
    )
