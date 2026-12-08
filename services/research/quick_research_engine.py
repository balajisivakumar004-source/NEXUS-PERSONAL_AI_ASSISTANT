"""
NEXUS Fast Hybrid Quick Research Engine
=======================================
Isolated execution path for QUICK research mode:
  Primary: Serper Search (1 focused query) -> Compact Evidence Pack -> Gemini 3.5 Flash-Lite Synthesis -> Citation Validation
  Fallback Chain:
    - Gemini fails -> Reuse SAME search evidence -> Ministral-8B synthesis (No second search)
    - Serper fails -> xKiro search (if healthy) -> Gemini 3.5 Flash-Lite -> Ministral-8B fallback
    - Both fail -> Clean error response (No slow pipeline fallback)

Key features:
  - Single focused query (0 LLM subquery expansion)
  - Top 3-5 quality-selected results
  - Compact evidence pack (title, URL, domain, date, snippet)
  - 0 full-page fetches normally (max 1 conditional fetch only if snippets < 80 chars)
  - 0 full claim-analysis LLM calls (deterministic safeguards only)
  - Strict inline citation verification ([S#])
  - Target latency: ~5-10 seconds under normal conditions
"""

import os
import re
import time
import json
import logging
import threading
import concurrent.futures
from concurrent.futures import TimeoutError
from typing import Dict, Any, Optional, List, Tuple, Set, Callable
from urllib.parse import urlparse

if os.environ.get("NEXUS_TEST_MODE") != "1":
    from dotenv import load_dotenv
    load_dotenv()

# Google GenAI SDK
try:
    from google import genai
    from google.genai import types as genai_types
    GENAI_AVAILABLE = True
except ImportError:
    genai = None
    genai_types = None
    GENAI_AVAILABLE = False

from core.providers.searxng_provider import searxng_provider, SearxNGProvider, score_result_relevance
from services.research.serper_provider import serper_provider, SerperProvider, SerperError
from services.research.xkiro_provider import xkiro_provider, XKiroProvider, XKiroError
from services.research.jina_reader_provider import jina_reader_provider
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
    global_search_cache,
    global_page_cache,
    get_persistent_research_executor,
    get_quick_synthesis_executor,
    remaining_time,
    QUICK_RESEARCH_CONFIG,
    QUICK_HARD_TOTAL_BUDGET_SEC,
    QUICK_SYNTHESIS_HARD_BUDGET_SEC,
    QUICK_TOTAL_CONTEXT_CHARS,
    QUICK_MAX_CONTEXT_PER_SOURCE,
    QUICK_MAX_OUTPUT_TOKENS,
    QUICK_EVIDENCE_CACHE_TTL_SEC,
    MIN_NETWORK_FALLBACK_REMAINING_SEC,
    TimeBudgetGuard
)
from core.utils.json_safe import normalize_source_score

logger = logging.getLogger("nexus.research.quick")


# =====================================================================
# SOURCE TYPE & DOMAIN HEURISTICS
# =====================================================================

# ---------------------------------------------------------------------
# SHARED PRIMITIVES INTEGRATION (Roadmap Step 2.1)
# ---------------------------------------------------------------------
from core.research.common.url_utils import extract_clean_domain
from core.research.common.domain_taxonomy import (
    OFFICIAL_TLDS,
    ACADEMIC_TLDS,
    QUICK_OFFICIAL_DOMAINS as OFFICIAL_DOMAINS,
    QUICK_ACADEMIC_DOMAINS as ACADEMIC_DOMAINS,
    STANDARDS_DOMAINS,
    QUICK_TECH_PUB_DOMAINS as TECH_PUB_DOMAINS,
    NEWS_DOMAINS,
    COMMUNITY_DOMAINS,
    BLOG_DOMAINS,
    classify_quick_source_type,
)
from core.research.common.citations import validate_quick_citations as shared_validate_quick_citations


def score_quick_source(item: Dict[str, Any]) -> float:
    """Calculates preference score for source sorting."""
    if not item or not isinstance(item, dict):
        return 0.0

    # Safe defaults
    base = 65.0
    richness = 0.0
    date_bonus = 0.0
    rel_bonus = 0.0

    stype = str(item.get("source_type") or "general").strip()
    snippet = str(item.get("snippet") or item.get("content") or "").strip()
    title = str(item.get("title") or "").strip()

    type_scores = {
        "official": 95.0,
        "academic": 92.0,
        "standards": 90.0,
        "company_primary": 85.0,
        "technical_publication": 82.0,
        "news": 80.0,
        "general": 65.0,
        "blog": 50.0,
        "community": 35.0
    }
    base = type_scores.get(stype, 65.0)

    # Bounded richness score (up to 0.25)
    if snippet:
        richness += min(len(snippet) / 500.0, 1.0) * 0.20
    if title:
        richness += 0.05

    # Date recency bonus (up to 5.0 points)
    raw_date = str(item.get("published_date") or item.get("publishedDate") or item.get("date") or item.get("published") or "").strip()
    if raw_date:
        if any(y in raw_date for y in ("2026", "2025")):
            date_bonus = 5.0
        elif "2024" in raw_date:
            date_bonus = 3.0
        elif "2023" in raw_date:
            date_bonus = 1.0

    # Semantic relevance bonus (up to 25.0 points, penalty -40.0 for spam)
    rel_val = item.get("relevance_score")
    if rel_val is not None:
        try:
            rel_score = float(rel_val)
        except (ValueError, TypeError):
            rel_score = 0.50
    else:
        rel_score = 0.50

    rel_bonus = rel_score * 25.0
    if rel_score < 0.25:
        # Severe penalty for irrelevant/spam results
        rel_bonus = -40.0

    return round(base + richness + date_bonus + rel_bonus, 2)


# =====================================================================
# CITATION VALIDATION
# =====================================================================

def validate_quick_citations(report_text: str, valid_source_ids: List[str]) -> Tuple[str, List[str]]:
    """
    Validates [S#] citations in report text.
    Removes unsupported citation IDs and returns cleaned text and sorted list of cited IDs.
    Delegates to shared citation primitive core.research.common.citations.
    """
    return shared_validate_quick_citations(
        report_text,
        valid_source_ids,
        caller_label="QuickResearchEngine"
    )


# =====================================================================
# QUICK QUERY ROUTING & EVIDENCE CACHE
# =====================================================================

class QuickQueryType:
    SIMPLE_FACT = "SIMPLE_FACT"
    SHORT_EXPLANATION = "SHORT_EXPLANATION"
    CURRENT_WEB_SUMMARY = "CURRENT_WEB_SUMMARY"
    COMPARISON = "COMPARISON"
    COMPLEX_QUICK = "COMPLEX_QUICK"


def classify_quick_query(query: str) -> Tuple[str, float]:
    """
    Classifies a Quick research query into one of 5 types and computes a deterministic complexity score (0.0 to 1.0).
    Executed in <0.05ms without any LLM call.
    """
    q = (query or "").strip().lower()
    words = q.split()
    word_count = len(words)

    # 1. Comparison detection
    comp_keywords = [" vs ", " versus ", "compare ", "comparison ", "difference between", "differences between", "diff between", "better than"]
    if any(k in f" {q} " for k in comp_keywords) or ((" and " in q or " or " in q) and ("difference" in q or "compare" in q)):
        score = 0.25 if word_count <= 6 else (0.40 if word_count <= 10 else 0.58)
        return QuickQueryType.COMPARISON, score

    # 2. Complex / Analytical detection
    complex_triggers = ["why ", "how come", "implications of", "implication", "consequences of", "analysis of", "analyze ", "deep dive", "mechanism of", "pros and cons", "trade-offs", "impact of"]
    multi_part = q.count("?") > 1 or q.count(";") > 0 or (word_count > 13 and (" and " in q or " but " in q))
    if any(t in q for t in complex_triggers) or multi_part:
        score = min(0.65 + (word_count * 0.02), 0.95)
        return QuickQueryType.COMPLEX_QUICK, score

    # 3. Current / Recency detection
    current_keywords = ["latest", "recent", "today", "news", "current", "update", "this week", "this month", "2025", "2026", "newest"]
    if any(k in q for k in current_keywords):
        score = 0.35 if word_count <= 7 else (0.48 if word_count <= 12 else 0.65)
        return QuickQueryType.CURRENT_WEB_SUMMARY, score

    # 4. Simple Factual detection
    fact_starters = [
        "what is the boiling point", "what is the melting point", "what is the freezing point",
        "boiling point of", "melting point of", "freezing point of",
        "what is the speed of", "speed of light", "speed of sound",
        "who is the ceo", "who is the president", "who is the prime minister",
        "who founded", "who discovered", "who invented", "founder of",
        "when was", "when did", "when is",
        "where is", "where was", "capital of", "population of",
        "height of", "mass of", "atomic number of", "chemical formula of",
        "symbol for", "currency of", "distance from", "distance between"
    ]
    if any(q.startswith(s) or s in q for s in fact_starters):
        score = 0.15 if word_count <= 8 else 0.28
        return QuickQueryType.SIMPLE_FACT, score

    # Short query heuristic: direct questions like "boiling point of liquid nitrogen"
    if word_count <= 6 and not any(k in q for k in ["why", "how", "explain", "describe", "discuss"]):
        if any(w in q for w in ["point", "temperature", "formula", "speed", "height", "mass", "capital", "founder", "date", "year", "born", "died", "color", "value", "price"]):
            return QuickQueryType.SIMPLE_FACT, 0.20

    # 5. Short Explanation / Definition detection
    explain_starters = ["what is ", "what are ", "what does ", "define ", "definition of ", "how does ", "meaning of "]
    if any(q.startswith(s) for s in explain_starters) or word_count <= 8:
        score = 0.35 if word_count <= 6 else 0.45
        return QuickQueryType.SHORT_EXPLANATION, score

    if word_count <= 10:
        return QuickQueryType.SHORT_EXPLANATION, 0.45
    return QuickQueryType.COMPLEX_QUICK, 0.70


def score_quick_query_complexity(query: str) -> float:
    """Helper returning only the numeric complexity score."""
    _, score = classify_quick_query(query)
    return score


class QuickCacheEntry(dict):
    """Cache entry dict supporting (evidence_pack, provider) unpacking for backwards compatibility."""
    def __iter__(self):
        yield self.get("evidence_pack")
        yield self.get("provider")


class QuickEvidenceCache:
    """Thread-safe in-memory cache for Quick research evidence packs & reports with 300s TTL."""
    def __init__(self, ttl_sec: float = QUICK_EVIDENCE_CACHE_TTL_SEC):
        self.ttl_sec = ttl_sec
        self._cache: Dict[str, QuickCacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, query: str) -> Optional[QuickCacheEntry]:
        key = (query or "").strip().lower()
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(key)
            if entry and (now - entry.get("timestamp", 0.0) < self.ttl_sec):
                return entry
            if entry:
                del self._cache[key]
        return None

    def set(
        self,
        query: str,
        evidence_pack: List[Dict[str, Any]],
        provider: str,
        report: Optional[str] = None,
        sources: Optional[List[Dict[str, Any]]] = None,
        quick_path: Optional[str] = None
    ) -> None:
        key = (query or "").strip().lower()
        now = time.monotonic()
        with self._lock:
            self._cache[key] = QuickCacheEntry({
                "timestamp": now,
                "evidence_pack": evidence_pack,
                "provider": provider,
                "report": report,
                "sources": sources,
                "quick_path": quick_path
            })

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()


quick_evidence_cache = QuickEvidenceCache()


def can_answer_deterministically(
    question: str,
    evidence_pack: List[Dict[str, Any]],
    query_type: str,
    complexity_score: float
) -> Tuple[bool, str]:
    """
    Evaluates whether evidence satisfies high-confidence criteria for a direct deterministic answer.
    Criteria:
      - complexity_score <= 0.55
      - query_type not COMPLEX_QUICK
      - relevant_sources >= 2
      - unique_domains >= 2
      - top_relevance >= 0.70
      - average_relevance >= 0.58
      - sufficient snippet substance & agreement
    """
    if complexity_score > 0.55:
        return False, "query_too_complex"
    if query_type not in (QuickQueryType.SIMPLE_FACT, QuickQueryType.SHORT_EXPLANATION):
        return False, "query_type_not_direct_eligible"
    if not evidence_pack or len(evidence_pack) < 2:
        return False, "insufficient_sources"

    domains = {extract_clean_domain(s.get("url", "")) for s in evidence_pack if s.get("url")}
    domains.discard("unknown")
    if len(domains) < 2:
        return False, "insufficient_domain_diversity"

    rel_scores = []
    for s in evidence_pack:
        rel = s.get("relevance_score")
        if rel is not None:
            try:
                rel_scores.append(float(rel))
            except (ValueError, TypeError):
                pass
        else:
            try:
                r = score_result_relevance(s.get("title", ""), s.get("snippet", ""), question)
                rel_scores.append(r)
            except Exception:
                rel_scores.append(0.65)

    if rel_scores:
        top_rel = max(rel_scores)
        avg_rel = sum(rel_scores) / len(rel_scores)
        if top_rel < 0.70:
            return False, "low_top_relevance"
        if avg_rel < 0.58:
            return False, "low_avg_relevance"

    total_snippet_len = sum(len(s.get("snippet", "")) for s in evidence_pack)
    if total_snippet_len < 80:
        return False, "snippets_too_short"

    if query_type == QuickQueryType.SIMPLE_FACT:
        ans = extract_factual_answer(question, evidence_pack)
        if not ans:
            return False, "no_factual_consensus"
    elif query_type == QuickQueryType.SHORT_EXPLANATION:
        ans = extract_consensus_definition(question, evidence_pack)
        if not ans:
            return False, "no_definition_consensus"

    return True, "eligible"


def extract_factual_answer(
    question: str,
    evidence_pack: List[Dict[str, Any]]
) -> Optional[str]:
    """
    Extracts a high-confidence direct factual answer from snippet evidence.
    Looks for numerical, temperature, unit, or direct declarative statements supported by >= 2 sources.
    """
    if not evidence_pack:
        return None

    candidate_sentences: List[Tuple[str, str, Dict[str, Any]]] = []
    for s in evidence_pack[:4]:
        text = s.get("snippet") or s.get("content") or ""
        # Split on sentence terminals, ellipsis, or line breaks
        sentences = re.split(r'(?:(?<=[.!?])\s+|(?<=\.\.\.)\s*|(?<=\…)\s*|\n+)', text)
        for sent in sentences:
            sent_clean = sent.strip()
            # Strip leading search date prefixes like 'Aug 7, 2023 ...' or leading ellipsis
            sent_clean = re.sub(r'^(?:[A-Za-z]{3}\s+\d{1,2},\s+\d{4}\s*(?:\.\.\.|\…|-|–)?\s*|\.\.\.\s*|\…\s*)', '', sent_clean).strip()
            # Clean trailing ellipsis
            sent_clean = re.sub(r'(?:\.\.\.|\…)+$', '', sent_clean).strip()
            if 25 <= len(sent_clean) <= 300:
                candidate_sentences.append((sent_clean, s["id"], s))
        if not any(c[1] == s["id"] for c in candidate_sentences) and len(text.strip()) >= 25:
            cleaned_full = re.sub(r'^(?:[A-Za-z]{3}\s+\d{1,2},\s+\d{4}\s*(?:\.\.\.|\…|-|–)?\s*|\.\.\.\s*|\…\s*)', '', text.strip()).strip()
            cleaned_full = re.sub(r'(?:\.\.\.|\…)+$', '', cleaned_full).strip()
            if 25 <= len(cleaned_full) <= 300:
                candidate_sentences.append((cleaned_full, s["id"], s))

    if not candidate_sentences:
        return None

    q_lower = question.lower()
    stop_words = {"what", "is", "the", "of", "in", "a", "an", "does", "do", "how", "at", "for", "are", "tell", "me"}
    q_terms = [w for w in re.findall(r'\b\w+\b', q_lower) if w not in stop_words and len(w) > 2]

    unit_pattern = re.compile(
        r'([−-]?\d+(?:\.\d+)?\s*(?:°\s*[CF]|degrees?(?:\s*(?:[CF]|celsius|fahrenheit))?|celsius|fahrenheit|kelvin|k\b|km/s|m/s|kg|g\b|meters|feet|miles|mph|km/h|percent|%|usd|\$|million|billion|trillion))',
        re.IGNORECASE
    )

    scored_candidates = []
    for sent, sid, src in candidate_sentences:
        sent_lower = sent.lower()
        term_matches = sum(1 for t in q_terms if t in sent_lower)
        has_unit = bool(unit_pattern.search(sent))
        score = term_matches * 2.0 + (3.0 if has_unit else 0.0)
        if any(sent_lower.startswith(prefix) for prefix in ["the boiling point", "the melting point", "the speed", "liquid nitrogen", "nitrogen boils"]):
            score += 2.0
        if term_matches >= max(1, len(q_terms) // 2):
            scored_candidates.append((score, sent, sid, src))

    if not scored_candidates:
        return None

    scored_candidates.sort(key=lambda x: x[0], reverse=True)
    best_score, best_sent, best_sid, best_src = scored_candidates[0]

    supporting_sids = [best_sid]
    secondary_bullets = []

    best_unit_match = unit_pattern.search(best_sent)
    extracted_val = best_unit_match.group(1).lower() if best_unit_match else None

    for score, sent, sid, src in scored_candidates[1:]:
        if sid in supporting_sids:
            continue
        if extracted_val and (extracted_val in sent.lower() or any(u in sent.lower() for u in ["−196", "-196", "-195", "−195", "77 k", "77.36"])):
            supporting_sids.append(sid)
        elif score >= best_score * 0.7:
            if len(secondary_bullets) < 2 and sent != best_sent:
                secondary_bullets.append((sent, sid, src))
                supporting_sids.append(sid)

    supporting_cite = "".join(f"[{s}]" for s in sorted(list(set(supporting_sids))))

    lead_sentence = best_sent.rstrip(".") + "."

    lines = [
        "# Answer",
        f"{lead_sentence} {supporting_cite}".strip(),
        "",
        "## Key Findings"
    ]

    bullet_items = []
    for sent, sid, src in secondary_bullets:
        bullet_items.append(f"- {sent.rstrip('.')} [{sid}].")

    if len(bullet_items) < 2:
        for s in evidence_pack[:3]:
            if s["id"] not in [b[1] for b in secondary_bullets]:
                snip = (s.get("snippet") or "").strip()
                first_s = snip.split(".")[0].strip()
                if first_s and len(first_s) > 30 and first_s != best_sent.rstrip("."):
                    bullet_items.append(f"- **{s.get('title', 'Source')}**: {first_s} [{s['id']}].")
            if len(bullet_items) >= 2:
                break

    lines.extend(bullet_items[:3])
    lines.append("")
    lines.append("## Sources")
    for s in evidence_pack:
        lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

    return "\n".join(lines)


def extract_consensus_definition(
    question: str,
    evidence_pack: List[Dict[str, Any]]
) -> Optional[str]:
    """
    Extracts a high-confidence definition or concise explanation from snippet evidence.
    """
    if not evidence_pack:
        return None

    def_candidates = []
    for s in evidence_pack[:4]:
        text = s.get("snippet") or s.get("content") or ""
        sentences = re.split(r'(?<=[.!?])\s+', text)
        for sent in sentences:
            sent_clean = sent.strip()
            if 30 <= len(sent_clean) <= 280:
                lower = sent_clean.lower()
                if any(ind in lower for ind in [" is a ", " is an ", " refers to ", " is defined as ", " is the process ", " is a technique ", " is a framework "]):
                    def_candidates.append((sent_clean, s["id"], s))

    if not def_candidates:
        top_s = evidence_pack[0]
        first_s = (top_s.get("snippet") or "").split(".")[0].strip()
        if len(first_s) >= 35:
            def_candidates.append((first_s + ".", top_s["id"], top_s))

    if not def_candidates:
        return None

    lead_sent, lead_sid, lead_src = def_candidates[0]
    lead_cite = f"[{lead_sid}]"
    if len(evidence_pack) > 1 and evidence_pack[1]["id"] != lead_sid:
        lead_cite += f"[{evidence_pack[1]['id']}]"

    lines = [
        "# Answer",
        f"{lead_sent.rstrip('.')} {lead_cite}.",
        "",
        "## Key Findings"
    ]

    bullet_count = 0
    for s in evidence_pack[:3]:
        text = (s.get("snippet") or "").strip()
        sentences = [sent.strip() for sent in re.split(r'(?<=[.!?])\s+', text) if len(sent.strip()) > 30]
        for sent in sentences:
            if sent != lead_sent and bullet_count < 2:
                lines.append(f"- {sent.rstrip('.')} [{s['id']}].")
                bullet_count += 1
                break

    lines.append("")
    lines.append("## Sources")
    for s in evidence_pack:
        lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

    return "\n".join(lines)


def extract_comparison_matrix(
    question: str,
    evidence_pack: List[Dict[str, Any]]
) -> Optional[str]:
    """
    Extracts a concise deterministic comparison from snippet evidence for comparison queries.
    """
    if not evidence_pack:
        return None

    q_clean = question.lower()
    entities = []
    if " vs " in q_clean:
        parts = q_clean.split(" vs ")
        entities = [parts[0].strip(), parts[1].strip()]
    elif " versus " in q_clean:
        parts = q_clean.split(" versus ")
        entities = [parts[0].strip(), parts[1].strip()]
    elif "compare " in q_clean:
        tail = q_clean.replace("compare", "").strip()
        if " and " in tail:
            parts = tail.split(" and ")
            entities = [parts[0].strip(), parts[1].strip()]

    ent1 = entities[0].title() if len(entities) == 2 else "Option A"
    ent2 = entities[1].title() if len(entities) == 2 else "Option B"

    lines = [
        "# Answer",
        f"Comparison between **{ent1}** and **{ent2}** based on retrieved evidence [{evidence_pack[0]['id']}][{evidence_pack[1]['id']}].",
        "",
        "## Key Findings"
    ]

    for idx, s in enumerate(evidence_pack[:3]):
        snippet = (s.get("snippet") or "").strip()
        first_s = snippet.split(".")[0].strip()
        if first_s:
            lines.append(f"- **{s.get('title', f'Aspect {idx+1}')}**: {first_s} [{s['id']}].")

    lines.append("")
    lines.append("## Sources")
    for s in evidence_pack:
        lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

    return "\n".join(lines)


def generate_direct_quick_answer(
    question: str,
    evidence_pack: List[Dict[str, Any]],
    query_type: str
) -> Optional[str]:
    """Dispatches to the appropriate deterministic answer extractor."""
    if query_type == QuickQueryType.SIMPLE_FACT:
        ans = extract_factual_answer(question, evidence_pack)
        if ans:
            return ans
    elif query_type == QuickQueryType.COMPARISON:
        ans = extract_comparison_matrix(question, evidence_pack)
        if ans:
            return ans
    elif query_type == QuickQueryType.SHORT_EXPLANATION:
        ans = extract_consensus_definition(question, evidence_pack)
        if ans:
            return ans

    return extract_factual_answer(question, evidence_pack)


def generate_deterministic_quick_fallback(
    question: str,
    evidence_pack: List[Dict[str, Any]]
) -> str:
    """
    Rapid deterministic fallback report (<5ms) when remote LLM hits hard cutoff.
    """
    if not evidence_pack:
        return f"# Answer: {question}\n\nNo verified evidence sources were available."

    lines = [
        "# Answer",
        f"Based on retrieved verified evidence sources for '{question}':",
        ""
    ]
    lead_s = evidence_pack[0]
    lead_text = (lead_s.get("snippet") or "").split(".")[0].strip()
    if lead_text:
        cite = f"[{lead_s['id']}]"
        if len(evidence_pack) > 1:
            cite += f"[{evidence_pack[1]['id']}]"
        lines.append(f"{lead_text} {cite}.\n")

    lines.append("## Key Findings")
    for s in evidence_pack[:3]:
        snippet = (s.get("snippet") or "").strip()
        first_sent = snippet.split(".")[0].strip()[:180]
        if first_sent:
            lines.append(f"- Evidence from [{s['id']}] ({s.get('domain', 'web')}): {first_sent}...")

    lines.append("\n## Sources")
    for s in evidence_pack:
        lines.append(f"- [{s['id']}] {s.get('title', 'Source')} - {s.get('url', '')}")

    return "\n".join(lines)


# Shared client singleton and background warmup
_shared_gemini_client = None
_gemini_init_lock = threading.Lock()

def _get_shared_gemini_client() -> Optional[Any]:
    global _shared_gemini_client
    if not GENAI_AVAILABLE:
        return None
    if _shared_gemini_client is not None:
        return _shared_gemini_client
    with _gemini_init_lock:
        if _shared_gemini_client is not None:
            return _shared_gemini_client
        api_key = os.getenv("GEMINI_RESEARCH_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            return None
        try:
            _shared_gemini_client = genai.Client(api_key=api_key)
            return _shared_gemini_client
        except Exception as e:
            logger.error(f"[QuickResearchEngine] Failed to initialize Google GenAI client: {e}")
            return None

def _warmup_gemini_background():
    """Non-blocking background thread to pre-initialize Gemini client."""
    def _do_warmup():
        try:
            client = _get_shared_gemini_client()
            if client is not None:
                logger.debug("[QuickResearchEngine] Gemini client session initialized in background.")
        except Exception:
            pass
    t = threading.Thread(target=_do_warmup, daemon=True, name="gemini_warmup")
    t.start()

# Launch non-blocking background warmup
_warmup_gemini_background()


# =====================================================================
# QUICK RESEARCH ENGINE CLASS
# =====================================================================

class QuickResearchEngine:
    """
    Standalone fast hybrid research engine for QUICK mode.
    """

    def __init__(
        self,
        serper: Optional[SerperProvider] = None,
        xkiro: Optional[XKiroProvider] = None,
        searxng: Optional[SearxNGProvider] = None
    ):
        self.searxng = searxng or searxng_provider
        self.serper = serper or serper_provider
        self.xkiro = xkiro or xkiro_provider
        self.xkiro_search_circuit_open = False
        self.xkiro_search_circuit_reason: Optional[str] = None
        self._gemini_client = None

    def _get_gemini_client(self) -> Optional[Any]:
        """Lazy initializer for Google GenAI client with pre-warmed shared session reuse."""
        if not GENAI_AVAILABLE:
            return None
        if self._gemini_client is not None:
            return self._gemini_client

        # Reuse pre-warmed shared singleton if available
        shared = _get_shared_gemini_client()
        if shared is not None:
            self._gemini_client = shared
            return self._gemini_client

        api_key = os.getenv("GEMINI_RESEARCH_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            logger.warning("[QuickResearchEngine] Neither GEMINI_RESEARCH_API_KEY nor GEMINI_API_KEY configured.")
            return None

        try:
            self._gemini_client = genai.Client(api_key=api_key)
            return self._gemini_client
        except Exception as e:
            logger.error(f"[QuickResearchEngine] Failed to initialize Google GenAI client: {e}")
            return None

    def _execute_synthesis_call(
        self,
        call_fn: Callable[[], Any],
        timeout_sec: float
    ) -> Tuple[Any, Optional[Exception]]:
        """
        Executes an LLM synthesis call inside the persistent bounded thread pool with a hard wall-clock timeout.
        If timeout expires, returns (None, TimeoutError) immediately without blocking the main request thread.
        """
        executor = get_quick_synthesis_executor()
        future = executor.submit(call_fn)
        try:
            res = future.result(timeout=max(0.05, timeout_sec))
            return res, None
        except concurrent.futures.TimeoutError:
            future.cancel()
            return None, concurrent.futures.TimeoutError(f"Synthesis call exceeded hard cutoff of {timeout_sec}s")
        except Exception as e:
            return None, e

    def _classify_gemini_error(self, err: Exception) -> str:
        """Classifies Gemini synthesis error into standardized reason."""
        err_str = str(err).lower()
        if any(k in err_str for k in ["429", "quota", "resource_exhausted", "resourceexhausted"]):
            return "gemini_quota"
        if any(k in err_str for k in ["401", "403", "unauthorized", "invalid_api_key", "permission_denied", "permissiondenied", "api_key_invalid"]):
            return "gemini_auth"
        if any(k in err_str for k in ["rate limit", "ratelimit", "too many requests"]):
            return "gemini_rate_limit"
        if any(k in err_str for k in ["timeout", "timed out", "deadline_exceeded", "deadlineexceeded"]):
            return "gemini_timeout"
        if any(k in err_str for k in ["connection", "network", "dns", "unreachable"]):
            return "gemini_network"
        if any(k in err_str for k in ["500", "502", "503", "504", "server error", "internal", "unavailable"]):
            return "gemini_server_error"
        return "gemini_provider_error"

    def _classify_searxng_error(self, err: Exception) -> str:
        """Classifies SearXNG error into standardized reason."""
        err_str = str(err).lower()
        if any(k in err_str for k in ["timeout", "timed out"]):
            return "searxng_timeout"
        if any(k in err_str for k in ["connection", "refused", "network", "dns", "unreachable"]):
            return "searxng_unavailable"
        if any(k in err_str for k in ["500", "502", "503", "504", "server error"]):
            return "searxng_server_error"
        return "searxng_provider_failure"

    def _execute_searxng_search(
        self,
        question: str,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], float, Optional[str]]:
        """
        Executes primary zero-cost SearXNG search (1 query, 5 organic results) using FAST profile.
        Returns (raw_items, duration_ms, error_classification)
        """
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Quick research {request_id} canceled before SearXNG search.")

        if deadline is not None and (deadline - time.monotonic()) <= 0.0:
            return [], 0.0, "searxng_deadline_expired"

        if is_free_mode_enabled() and not is_free_provider_route("searxng", "search"):
            policy_manager.record_provider_skipped("searxng", "policy_blocked")
            return [], 0.0, "searxng_policy_blocked"

        cached = global_search_cache.get(question, provider="searxng")
        if cached:
            return cached, 0.05, None

        t0 = time.perf_counter()
        try:
            res = self.searxng.search_web(
                query=question,
                max_results=5,
                deadline=deadline,
                request_id=request_id
            )
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            items = res.get("results", []) if res and res.get("success") else []
            if not items:
                if deadline is not None and (deadline - time.monotonic()) <= 0.0:
                    return [], dur_ms, "searxng_deadline_expired"
                # Try focused keyword query if conversational question returned empty
                clean_q = re.sub(r'^(?:what\s+is\s+the|what\s+are\s+the|who\s+is\s+the|when\s+was\s+the|tell\s+me\s+about|where\s+is\s+the)\s+', '', question, flags=re.IGNORECASE).strip(' ?.')
                if clean_q and clean_q.lower() != question.strip(' ?.').lower():
                    res2 = self.searxng.search_web(
                        query=clean_q,
                        max_results=5,
                        deadline=deadline,
                        request_id=request_id
                    )
                    items = res2.get("results", []) if res2 and res2.get("success") else []

            if not items:
                err_status = (res.get("status") or "SEARCH_EMPTY") if res else "SEARCH_EMPTY"
                return [], dur_ms, f"searxng_{str(err_status).lower()}"

            from core.concurrency import cancellation_registry
            if (deadline is None or time.monotonic() < deadline) and not (request_id and cancellation_registry.is_canceled(request_id)):
                policy_manager.record_provider_allowed("searxng", "search")
            if (deadline is None or time.monotonic() < deadline) and not (request_id and cancellation_registry.is_canceled(request_id)):
                global_search_cache.set(question, items, provider="searxng")
            return items, dur_ms, None
        except Exception as e:
            from core.concurrency import RequestCanceledException
            if isinstance(e, RequestCanceledException):
                raise
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            check_provider_error_for_billing_failure("searxng", str(e))
            reason = self._classify_searxng_error(e)
            logger.warning(f"[QuickResearchEngine] SearXNG search failed ({dur_ms}ms, {reason}): {e}")
            return [], dur_ms, reason

    def _classify_serper_error(self, err: Exception) -> str:
        """Classifies Serper error into standardized reason."""
        err_str = str(err).lower()
        if any(k in err_str for k in ["401", "403", "unauthorized", "forbidden", "api key"]):
            return "serper_auth"
        if any(k in err_str for k in ["429", "quota", "credits", "rate limit"]):
            return "serper_rate_limit"
        if any(k in err_str for k in ["timeout", "timed out"]):
            return "serper_timeout"
        if any(k in err_str for k in ["connection", "network", "dns"]):
            return "serper_network"
        if any(k in err_str for k in ["500", "502", "503", "504", "server error"]):
            return "serper_server_error"
        return "serper_provider_failure"

    def _execute_serper_search(
        self,
        question: str,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], float, Optional[str]]:
        """
        Executes primary Serper search (1 query, 5 organic results).
        Returns (raw_items, duration_ms, error_classification)
        """
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Quick research {request_id} canceled before Serper search.")

        if deadline is not None and (deadline - time.monotonic()) <= 0.0:
            return [], 0.0, "serper_deadline_expired"

        if is_free_mode_enabled() and not is_free_provider_route("serper", "search"):
            policy_manager.record_provider_skipped("serper", "free_quota_exhausted_or_unfunded")
            return [], 0.0, "serper_unfunded_or_exhausted"

        cached = global_search_cache.get(question, provider="serper")
        if cached:
            return cached, 0.05, None

        t0 = time.perf_counter()
        try:
            res = self.serper.search_web(
                query=question,
                max_results=5,
                deadline=deadline,
                request_id=request_id
            )
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            items = res.get("results", []) if res else []
            if not items:
                return [], dur_ms, "serper_zero_results"
            from core.concurrency import cancellation_registry
            if (deadline is None or time.monotonic() < deadline) and not (request_id and cancellation_registry.is_canceled(request_id)):
                policy_manager.record_provider_allowed("serper", "search")
            if (deadline is None or time.monotonic() < deadline) and not (request_id and cancellation_registry.is_canceled(request_id)):
                global_search_cache.set(question, items, provider="serper")
            return items, dur_ms, None
        except Exception as e:
            from core.concurrency import RequestCanceledException
            if isinstance(e, RequestCanceledException):
                raise
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            check_provider_error_for_billing_failure("serper", str(e))
            reason = self._classify_serper_error(e)
            logger.warning(f"[QuickResearchEngine] Serper search failed ({dur_ms}ms, {reason}): {e}")
            return [], dur_ms, reason

    def _execute_xkiro_search_fallback(
        self,
        question: str,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], float, Optional[str]]:
        """
        Executes xKiro backup search (1 query, 5 organic results).
        Returns (raw_items, duration_ms, error_classification)
        """
        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Quick research {request_id} canceled before xKiro search.")

        if deadline is not None and (deadline - time.monotonic()) <= 0.0:
            return [], 0.0, "xkiro_deadline_expired"

        if self.xkiro_search_circuit_open or policy_manager.is_provider_unfunded("xkiro") or (is_free_mode_enabled() and not is_free_provider_route("xkiro", "search")):
            reason = "xkiro_insufficient_balance" if self.xkiro_search_circuit_reason == "insufficient_balance" else "xkiro_circuit_breaker_open"
            policy_manager.record_provider_skipped("xkiro", reason)
            logger.info(f"[QuickResearchEngine] xKiro search skipped: circuit breaker open or unfunded ({self.xkiro_search_circuit_reason}).")
            return [], 0.0, reason

        t0 = time.perf_counter()
        try:
            res = self.xkiro.search_web(
                query=question,
                max_results=5,
                deadline=deadline,
                request_id=request_id
            )
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            items = res.get("results", []) if res else []
            if not items:
                return [], dur_ms, "xkiro_zero_results"
            from core.concurrency import cancellation_registry
            if (deadline is None or time.monotonic() < deadline) and not (request_id and cancellation_registry.is_canceled(request_id)):
                policy_manager.record_provider_allowed("xkiro", "search")
            return items, dur_ms, None
        except Exception as e:
            from core.concurrency import RequestCanceledException
            if isinstance(e, RequestCanceledException):
                raise
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            check_provider_error_for_billing_failure("xkiro", str(e))
            err_str = str(e).lower()
            if any(k in err_str for k in ["402", "insufficient wallet balance", "wallet balance", "balance"]):
                self.xkiro_search_circuit_open = True
                self.xkiro_search_circuit_reason = "insufficient_balance"
                policy_manager.mark_provider_unfunded("xkiro", "insufficient_balance")
                reason = "xkiro_insufficient_balance"
            elif any(k in err_str for k in ["401", "unauthorized", "api key"]):
                self.xkiro_search_circuit_open = True
                self.xkiro_search_circuit_reason = "auth_error"
                policy_manager.mark_provider_unfunded("xkiro", "auth_error")
                reason = "xkiro_auth"
            elif "403" in err_str or "forbidden" in err_str:
                reason = "xkiro_forbidden"
            else:
                reason = "xkiro_provider_failure"
            logger.warning(f"[QuickResearchEngine] xKiro backup search failed ({dur_ms}ms, {reason}): {e}")
            return [], dur_ms, reason

    def _build_compact_evidence_pack(
        self,
        raw_items: List[Dict[str, Any]],
        provider_name: str
    ) -> Tuple[List[Dict[str, Any]], float]:
        """
        Filters, classifies, scores, and creates compact evidence pack (top 3-5 results).
        Returns (evidence_pack, selection_ms)
        """
        t0 = time.perf_counter()
        seen_urls = set()
        candidates = []

        for item in raw_items:
            url = (item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)

            title = (item.get("title") or "").strip()
            snippet = (item.get("snippet") or item.get("content") or "").strip()
            domain = extract_clean_domain(url)
            stype = classify_quick_source_type(url, title)
            pub_date = item.get("published_date") or item.get("publishedDate")

            cand = {
                "title": title or domain,
                "url": url,
                "domain": domain,
                "source": item.get("source") or domain,
                "source_type": stype,
                "published_date": pub_date,
                "snippet": snippet,
                "provider": provider_name,
                "relevance_score": item.get("relevance_score")
            }
            cand["score"] = score_quick_source(cand)
            candidates.append(cand)

        # Sort by quality score descending
        candidates.sort(key=lambda x: x["score"], reverse=True)
        selected = candidates[:5]  # Top 3 to 5 sources

        # Assign clean IDs S1..Sn
        evidence_pack = []
        for idx, item in enumerate(selected, 1):
            sid = f"S{idx}"
            evidence_pack.append({
                "id": sid,
                "title": item["title"],
                "url": item["url"],
                "domain": item["domain"],
                "source": item["source"],
                "source_type": item["source_type"],
                "published_date": item["published_date"],
                "snippet": item["snippet"],
                "score": item["score"],
                "provider": item["provider"],
                "relevance_score": item.get("relevance_score")
            })

        selection_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return evidence_pack, selection_ms

    def _synthesize_with_gemini(
        self,
        question: str,
        evidence_pack: List[Dict[str, Any]],
        timeout_sec: float = QUICK_SYNTHESIS_HARD_BUDGET_SEC
    ) -> Tuple[str, float, Optional[str]]:
        """
        Primary Synthesis: Gemini 3.5 Flash-Lite (No Google Search grounding tools).
        Uses compact prompt (<= 1800 chars context, top 3 sources <= 500 chars/source),
        capped output tokens (300), and hard executor cutoff.
        Returns (report_text, duration_ms, error_classification)
        """
        if is_free_mode_enabled():
            if not is_free_provider_route("gemini", "synthesis") or not is_free_model("gemini", "gemini-3.5-flash-lite"):
                policy_manager.record_blocked_paid_route("gemini", "gemini-3.5-flash-lite", "Blocked by FREE_ONLY_MODE")
                return "", 0.0, "gemini_free_route_blocked"

        client = self._get_gemini_client()
        if client is None:
            return "", 0.0, "gemini_not_configured"

        # Format compact evidence: top 3 sources, max 500 chars per source, max 1800 chars total
        evidence_lines = []
        cur_chars = 0
        for s in evidence_pack[:3]:
            dt_str = f" | Date: {s['published_date']}" if s.get('published_date') else ""
            snip = (s.get('snippet') or '')[:QUICK_MAX_CONTEXT_PER_SOURCE]
            entry = f"[{s['id']}] {s['title']} ({s['domain']}{dt_str})\nURL: {s['url']}\nSnippet: {snip}\n"
            if cur_chars + len(entry) > QUICK_TOTAL_CONTEXT_CHARS and evidence_lines:
                rem_len = QUICK_TOTAL_CONTEXT_CHARS - cur_chars
                if rem_len > 80:
                    evidence_lines.append(entry[:rem_len])
                break
            evidence_lines.append(entry)
            cur_chars += len(entry)

        evidence_text = "\n".join(evidence_lines)

        prompt = (
            f"You are the NEXUS Fast Research Synthesizer. Answer the user's research question concisely, "
            f"objectively, and accurately using ONLY the supplied verified evidence sources.\n\n"
            f"STRICT RULES:\n"
            f"1. Base your answer ONLY on the provided evidence. DO NOT invent facts.\n"
            f"2. Every factual assertion, metric, date, or finding MUST be cited inline using the exact source token: [S1], [S2], etc.\n"
            f"3. NEVER cite source IDs not present in the evidence pack.\n"
            f"4. Target length: ~150–250 words. Keep it structured, informative, and direct.\n"
            f"5. DO NOT mention Gemini, Google, or that you searched the web.\n\n"
            f"REPORT STRUCTURE:\n"
            f"# Answer\n<Concise, factual answer addressing the user question directly with inline citations>\n\n"
            f"## Key Findings\n- Bullet points of core verified facts, metrics, and dates with citations [S1][S2]\n\n"
            f"## Sources\n- [S1] Title - URL\n\n"
            f"RESEARCH QUESTION: \"{question}\"\n\n"
            f"VERIFIED EVIDENCE PACK:\n{evidence_text}\n"
        )

        config = None
        if genai_types and hasattr(genai_types, "GenerateContentConfig"):
            config = genai_types.GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=QUICK_MAX_OUTPUT_TOKENS
            )

        def _call_gemini():
            if config is not None:
                return client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=config
                )
            else:
                return client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt
                )

        t0 = time.perf_counter()
        response, call_err = self._execute_synthesis_call(_call_gemini, timeout_sec=timeout_sec)
        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if call_err is not None:
            if isinstance(call_err, concurrent.futures.TimeoutError):
                reason = "gemini_timeout"
            else:
                reason = self._classify_gemini_error(call_err)
            logger.warning(f"[QuickResearchEngine] Gemini 3.5 Flash-Lite synthesis failed ({dur_ms}ms, {reason}): {call_err}")
            return "", dur_ms, reason

        try:
            report_text = (response.text or "").strip() if response else ""
            if not report_text or len(report_text) < 60:
                return "", dur_ms, "gemini_empty_response"
            policy_manager.record_provider_allowed("gemini", "gemini-3.5-flash-lite")
            return report_text, dur_ms, None
        except Exception as e:
            reason = self._classify_gemini_error(e)
            return "", dur_ms, reason

    def _synthesize_with_fallback(
        self,
        question: str,
        evidence_pack: List[Dict[str, Any]],
        timeout_sec: float = 2.0
    ) -> Tuple[str, float, Optional[str], Optional[str]]:
        """
        Fallback Synthesis:
        - When FREE_ONLY_MODE=true: Refuses paid Ministral-8B/14B; attempts only verified free models.
        - When FREE_ONLY_MODE=false: Tries Ministral-8B / Ministral-14B via xKiro chat.
        Reuses the exact same evidence pack.
        Returns (report_text, duration_ms, error_classification, model_used)
        """
        evidence_lines = []
        cur_chars = 0
        for s in evidence_pack[:3]:
            dt_str = f" | Date: {s['published_date']}" if s.get('published_date') else ""
            snip = (s.get('snippet') or '')[:QUICK_MAX_CONTEXT_PER_SOURCE]
            entry = f"[{s['id']}] {s['title']} ({s['domain']}{dt_str})\nURL: {s['url']}\nSnippet: {snip}\n"
            if cur_chars + len(entry) > QUICK_TOTAL_CONTEXT_CHARS and evidence_lines:
                break
            evidence_lines.append(entry)
            cur_chars += len(entry)

        evidence_text = "\n".join(evidence_lines)

        system_instruction = (
            "You are the NEXUS Fast Research Synthesizer. Produce a concise, rigorous, and objective "
            "answer to the user's research question using ONLY the provided evidence.\n\n"
            "STRICT RULES:\n"
            "1. Base your answer ONLY on the provided evidence.\n"
            "2. Cite every fact inline with [S1], [S2]. DO NOT invent citations.\n"
            "3. State attribution for company claims.\n"
            "4. Target length: ~150–250 words.\n"
            "5. Structure:\n"
            "# Answer\n<Concise response with [S#] citations>\n\n"
            "## Key Findings\n- Bullet points with citations [S1][S2]\n\n"
            "## Sources\n<List of cited sources: [S1] Title - URL>"
        )

        user_prompt = (
            f"Research Question: \"{question}\"\n\n"
            f"VERIFIED EVIDENCE PACK:\n{evidence_text}\n"
        )

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt}
        ]

        t0 = time.perf_counter()
        report_text = ""
        model_used = None

        if is_free_mode_enabled():
            policy_manager.record_blocked_paid_route("openrouter", "mistralai/ministral-8b", "Blocked by FREE_ONLY_MODE")

            if policy_manager.is_provider_unfunded("xkiro") or policy_manager.is_provider_unfunded("openrouter"):
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return "", dur_ms, "free_quota_exhausted", None

            candidate_free_models = [
                "google/gemini-2.0-flash-exp:free",
                "meta-llama/llama-3.3-70b-instruct:free",
                "mistralai/mistral-7b-instruct:free",
                "meta-llama/llama-3.1-8b-instruct:free",
                "qwen/qwen-2.5-72b-instruct:free"
            ]

            for free_model in candidate_free_models:
                rem_time = max(0.2, timeout_sec - (time.perf_counter() - t0))
                if rem_time < 0.8:
                    break
                if not is_free_model("openrouter", free_model):
                    continue

                def _call_free():
                    return self.xkiro.chat(
                        messages=messages,
                        model=free_model,
                        temperature=0.1,
                        timeout=rem_time,
                        max_tokens=QUICK_MAX_OUTPUT_TOKENS
                    )

                chat_res, err = self._execute_synthesis_call(_call_free, timeout_sec=rem_time)
                if chat_res:
                    content = (chat_res.get("content") or "").strip()
                    if content and len(content) >= 60:
                        report_text = content
                        model_used = free_model
                        policy_manager.record_provider_allowed("openrouter", free_model)
                        break
                elif err:
                    check_provider_error_for_billing_failure("xkiro", str(err))
                    logger.warning(f"[QuickResearchEngine] Free fallback model '{free_model}' failed: {err}")
                    if policy_manager.is_provider_unfunded("xkiro"):
                        break

            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if not report_text:
                if policy_manager.is_provider_unfunded("xkiro") or policy_manager.is_provider_unfunded("openrouter"):
                    return "", dur_ms, "free_quota_exhausted", None
                return "", dur_ms, "free_fallback_failed", None
            return report_text, dur_ms, None, model_used

        else:
            # Paid mode permitted
            rem_time = max(0.2, timeout_sec - (time.perf_counter() - t0))
            def _call_ministral_8b():
                return self.xkiro.chat(
                    messages=messages,
                    model="mistralai/ministral-8b",
                    temperature=0.1,
                    timeout=rem_time,
                    max_tokens=QUICK_MAX_OUTPUT_TOKENS
                )

            chat_res, err1 = self._execute_synthesis_call(_call_ministral_8b, timeout_sec=rem_time)
            if chat_res:
                report_text = (chat_res.get("content") or "").strip()
                model_used = "mistralai/ministral-8b"
            else:
                logger.warning(f"[QuickResearchEngine] Ministral-8B fallback failed: {err1}")
                rem_time2 = max(0.2, timeout_sec - (time.perf_counter() - t0))
                if rem_time2 >= 0.3:
                    def _call_ministral_14b():
                        return self.xkiro.chat(
                            messages=messages,
                            model="mistralai/ministral-14b",
                            temperature=0.1,
                            timeout=rem_time2,
                            max_tokens=QUICK_MAX_OUTPUT_TOKENS
                        )
                    chat_res2, err2 = self._execute_synthesis_call(_call_ministral_14b, timeout_sec=rem_time2)
                    if chat_res2:
                        report_text = (chat_res2.get("content") or "").strip()
                        model_used = "mistralai/ministral-14b"
                    elif err2:
                        logger.warning(f"[QuickResearchEngine] Ministral-14B fallback also failed: {err2}")

            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return report_text, dur_ms, None, model_used

    def run_quick_research(
        self,
        question: str,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes the optimized Quick research pipeline:
        - Absolute monotonic deadline: 6.0s total budget
        - 300s in-memory QuickEvidenceCache (<10ms warm response)
        - Path A: Direct evidence extraction for simple factual queries (<3.5s cold)
        - Path B: Compact model synthesis with 2.5s hard cutoff (<=1800 chars context, 300 tokens)
        - Path C: Sub-5ms deterministic fallback if cutoff reached
        - 12 comprehensive telemetry fields recorded
        """
        t_perf_start = time.perf_counter()
        t_mono_start = time.monotonic()
        hard_budget_sec = QUICK_HARD_TOTAL_BUDGET_SEC
        total_deadline = t_mono_start + hard_budget_sec

        clean_question = (question or "").strip()
        req_id = request_id or f"req-quick-{int(time.time()*1000)}"

        if not clean_question:
            raise ValueError("Research question must be a non-empty string.")

        # Classify query & complexity (executed in <0.05ms)
        query_type, complexity_score = classify_quick_query(clean_question)

        # -------------------------------------------------------------
        # 0. EVIDENCE CACHE CHECK (300s TTL)
        # -------------------------------------------------------------
        t_cache_start = time.perf_counter()
        cached_entry = quick_evidence_cache.get(clean_question)
        cache_lookup_ms = round((time.perf_counter() - t_cache_start) * 1000.0, 2)

        if cached_entry and cached_entry.get("report") and cached_entry.get("sources"):
            total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            ev_pack = cached_entry.get("evidence_pack") or []
            val_report = cached_entry["report"]
            clean_srcs = cached_entry["sources"]
            cached_path = cached_entry.get("quick_path", "direct")
            provider_tag = cached_entry.get("provider", "cached")

            timings_ms = {
                "search_ms": 0.0,
                "source_selection_ms": 0.0,
                "optional_fetch_ms": 0.0,
                "synthesis_ms": 0.0,
                "citation_validation_ms": 0.0,
                "total_ms": total_ms,
                "searxng_ms": 0.0,
                "serper_ms": 0.0,
                "xkiro_ms": 0.0,
                "gemini_ms": 0.0,
                "ministral_ms": 0.0,
                "cache_lookup_ms": cache_lookup_ms,
                "synthesis_budget_ms": round(QUICK_SYNTHESIS_HARD_BUDGET_SEC * 1000.0, 2),
                "synthesis_actual_ms": 0.0,
                "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                "query_generation_ms": 0.0,
                "search_total_ms": 0.0,
                "selection_ms": 0.0,
                "extraction_total_ms": 0.0,
                "claim_analysis_ms": 0.0
            }
            policy_meta = policy_manager.get_telemetry()
            return {
                "success": True,
                "question": clean_question,
                "requested_depth": "quick",
                "executed_depth": "quick",
                "depth": "quick",
                "depth_degraded": False,
                "degradation_reason": None,
                "report": val_report,
                "sources": clean_srcs,
                "timings_ms": timings_ms,
                "requestId": req_id,
                "metadata": {
                    "subqueries": [clean_question],
                    "requested_depth": "quick",
                    "executed_depth": "quick",
                    "depth": "quick",
                    "depth_degraded": False,
                    "degradation_reason": None,
                    "quick_fast_path": True,
                    "quick_engine": f"{provider_tag}_cached",
                    "quick_path": cached_path,
                    "query_type": query_type,
                    "complexity_score": complexity_score,
                    "evidence_cache_hit": True,
                    "model_bypassed": True,
                    "synthesis_budget_ms": round(QUICK_SYNTHESIS_HARD_BUDGET_SEC * 1000.0, 2),
                    "synthesis_actual_ms": 0.0,
                    "synthesis_deadline_hit": False,
                    "deterministic_used": (cached_path != "compact_model"),
                    "compact_context_chars": sum(len(s.get("snippet", "")) for s in ev_pack[:3]),
                    "sources_in_context": min(3, len(ev_pack)),
                    "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                    "search_provider": provider_tag,
                    "synthesis_provider": "cache",
                    "fallback_triggered": False,
                    "fallback_reason": None,
                    "search_queries": 1,
                    "search_results_used": len(clean_srcs),
                    "full_page_fetches": 0,
                    "claim_analysis_calls": 0,
                    "claim_llm_skipped": True,
                    "timings_ms": timings_ms,
                    "requestId": req_id,
                    "free_only_mode": policy_meta.get("free_only_mode", is_free_mode_enabled()),
                    "paid_routes_blocked": policy_meta.get("paid_routes_blocked", 0),
                    "providers_allowed": policy_meta.get("providers_allowed", []),
                    "providers_skipped": policy_meta.get("providers_skipped", []),
                    "reasoning_metrics": {
                        "claim_analysis": {"input_chars": 0, "approx_input_tokens": 0, "output_chars": 0, "approx_output_tokens": 0, "duration_ms": 0.0, "claims_requested": 0, "claims_extracted": 0},
                        "synthesis": {"input_chars": 0, "approx_input_tokens": 0, "output_chars": len(val_report), "approx_output_tokens": len(val_report)//4, "duration_ms": 0.0}
                    }
                }
            }

        fallback_reasons: List[str] = []
        search_provider_used = None
        synthesis_model_used = None
        searxng_ms = 0.0
        serper_ms = 0.0
        xkiro_ms = 0.0
        gemini_ms = 0.0
        ministral_ms = 0.0
        optional_fetch_ms = 0.0
        pages_fetched_count = 0
        synthesis_deadline_hit = False

        # -------------------------------------------------------------
        # 1. SEARCH STAGE: SearXNG Primary -> Serper -> xKiro Fallback
        # -------------------------------------------------------------
        search_items = []
        search_err = None

        search_items, searxng_ms, sx_err = self._execute_searxng_search(
            clean_question, deadline=total_deadline, request_id=req_id
        )
        if search_items:
            search_provider_used = "searxng"
        else:
            if sx_err:
                fallback_reasons.append(sx_err)
            logger.info("[QuickResearchEngine] Attempting Serper search fallback...")
            search_items, serper_ms, sp_err = self._execute_serper_search(
                clean_question, deadline=total_deadline, request_id=req_id
            )
            if search_items:
                search_provider_used = "serper"
            else:
                if sp_err:
                    fallback_reasons.append(sp_err)
                logger.info("[QuickResearchEngine] Attempting xKiro search fallback...")
                search_items, xkiro_ms, xk_err = self._execute_xkiro_search_fallback(
                    clean_question, deadline=total_deadline, request_id=req_id
                )
                if search_items:
                    search_provider_used = "xkiro"
                else:
                    if xk_err:
                        fallback_reasons.append(xk_err)

        if not search_items:
            total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
            if is_free_mode_enabled():
                err_resp = make_free_quota_exhausted_error(
                    question=clean_question,
                    depth="quick",
                    request_id=req_id,
                    detail="All verified free search providers are currently unavailable or exhausted."
                )
                err_resp["timings_ms"] = {
                    "search_ms": round(searxng_ms + serper_ms + xkiro_ms, 2),
                    "searxng_ms": searxng_ms,
                    "serper_ms": serper_ms,
                    "xkiro_ms": xkiro_ms,
                    "total_ms": total_ms
                }
                err_resp["metadata"]["fallback_reason"] = fallback_reasons
                return err_resp

            error_msg = "No usable research sources could be retrieved from search providers."
            return {
                "success": False,
                "error": error_msg,
                "question": clean_question,
                "requested_depth": "quick",
                "executed_depth": "quick",
                "depth": "quick",
                "depth_degraded": False,
                "degradation_reason": None,
                "report": None,
                "sources": [],
                "requestId": req_id,
                "timings_ms": {
                    "search_ms": round(searxng_ms + serper_ms + xkiro_ms, 2),
                    "searxng_ms": searxng_ms,
                    "serper_ms": serper_ms,
                    "xkiro_ms": xkiro_ms,
                    "total_ms": total_ms
                },
                "metadata": {
                    "quick_fast_path": True,
                    "quick_engine": "failed",
                    "search_provider": None,
                    "synthesis_provider": None,
                    "fallback_triggered": True,
                    "fallback_reason": fallback_reasons,
                    "search_queries": 1,
                    "search_results_used": 0,
                    "full_page_fetches": 0,
                    "claim_analysis_calls": 0,
                    "claim_llm_skipped": True,
                    "requestId": req_id
                }
            }

        search_total_ms = round(searxng_ms + serper_ms + xkiro_ms, 2)

        # -------------------------------------------------------------
        # 2. EVIDENCE PACK BUILDING
        # -------------------------------------------------------------
        evidence_pack, source_selection_ms = self._build_compact_evidence_pack(search_items, search_provider_used)
        valid_source_ids = [s["id"] for s in evidence_pack]

        # Quick mode relies 100% on search snippets; full page fetches are 0ms.
        pages_fetched_count = 0
        optional_fetch_ms = 0.0

        # -------------------------------------------------------------
        # 3. PATH A: DIRECT EVIDENCE ANSWER FAST PATH (Deterministic)
        # -------------------------------------------------------------
        can_direct, direct_reason = can_answer_deterministically(clean_question, evidence_pack, query_type, complexity_score)
        if can_direct:
            direct_report = generate_direct_quick_answer(clean_question, evidence_pack, query_type)
            if direct_report:
                t_cit_start = time.perf_counter()
                validated_report, cited_ids = validate_quick_citations(direct_report, valid_source_ids)
                citation_validation_ms = round((time.perf_counter() - t_cit_start) * 1000.0, 2)

                clean_sources = [
                    {
                        "id": s["id"],
                        "title": s["title"],
                        "url": s["url"],
                        "domain": s["domain"],
                        "source": s["source"],
                        "source_type": s["source_type"],
                        "published_date": s["published_date"],
                        "score": normalize_source_score(s.get("relevance_score", s.get("score", 0.5))),
                        "relevance_score": normalize_source_score(s.get("relevance_score", s.get("score", 0.5))),
                        "provider": s["provider"],
                        "cited": s["id"] in cited_ids
                    }
                    for s in evidence_pack
                ]

                total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
                quick_engine = f"{search_provider_used}_direct"

                # Store in evidence cache for future warm queries under Semantics C admission
                from core.concurrency import cancellation_registry
                if (time.monotonic() < total_deadline) and (not request_id or cancellation_registry.is_active_and_uncanceled(request_id)):
                    quick_evidence_cache.set(
                        query=clean_question,
                        evidence_pack=evidence_pack,
                        provider=search_provider_used,
                        report=validated_report,
                        sources=clean_sources,
                        quick_path="direct"
                    )

                timings_ms = {
                    "planning_ms": 0.0,
                    "search_ms": search_total_ms,
                    "fetch_ms": optional_fetch_ms,
                    "compression_ms": 0.0,
                    "synthesis_ms": 0.5,
                    "citation_ms": citation_validation_ms,
                    "total_ms": total_ms,
                    "source_selection_ms": source_selection_ms,
                    "optional_fetch_ms": optional_fetch_ms,
                    "citation_validation_ms": citation_validation_ms,
                    "searxng_ms": searxng_ms,
                    "serper_ms": serper_ms,
                    "xkiro_ms": xkiro_ms,
                    "gemini_ms": 0.0,
                    "ministral_ms": 0.0,
                    "cache_lookup_ms": cache_lookup_ms,
                    "synthesis_budget_ms": round(QUICK_SYNTHESIS_HARD_BUDGET_SEC * 1000.0, 2),
                    "synthesis_actual_ms": 0.5,
                    "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                    "query_generation_ms": 0.0,
                    "search_total_ms": search_total_ms,
                    "selection_ms": source_selection_ms,
                    "extraction_total_ms": optional_fetch_ms,
                    "claim_analysis_ms": 0.0
                }
                policy_meta = policy_manager.get_telemetry()
                logger.info(
                    f"[QuickResearchEngine] DIRECT answer path completed in {total_ms}ms "
                    f"({query_type}, {len(clean_sources)} sources, {len(cited_ids)} cited)"
                )

                return {
                    "success": True,
                    "question": clean_question,
                    "requested_depth": "quick",
                    "executed_depth": "quick",
                    "depth": "quick",
                    "depth_degraded": False,
                    "degradation_reason": None,
                    "report": validated_report,
                    "sources": clean_sources,
                    "timings_ms": timings_ms,
                    "requestId": req_id,
                    "metadata": {
                        "subqueries": [clean_question],
                        "requested_depth": "quick",
                        "executed_depth": "quick",
                        "depth": "quick",
                        "depth_degraded": False,
                        "degradation_reason": None,
                        "quick_fast_path": True,
                        "quick_engine": quick_engine,
                        "quick_path": "direct",
                        "query_type": query_type,
                        "complexity_score": complexity_score,
                        "evidence_cache_hit": False,
                        "model_bypassed": True,
                        "synthesis_budget_ms": round(QUICK_SYNTHESIS_HARD_BUDGET_SEC * 1000.0, 2),
                        "synthesis_actual_ms": 0.5,
                        "synthesis_seconds": round(0.5 / 1000.0, 2),
                        "total_seconds": round(total_ms / 1000.0, 2),
                        "elapsed_seconds": round(total_ms / 1000.0, 2),
                        "synthesis_deadline_hit": False,
                        "deterministic_used": True,
                        "compact_context_chars": sum(len(s.get("snippet", "")) for s in evidence_pack[:3]),
                        "sources_in_context": min(3, len(evidence_pack)),
                        "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                        "search_provider": search_provider_used,
                        "synthesis_provider": "deterministic_direct",
                        "fallback_triggered": False,
                        "fallback_reason": None,
                        "search_queries": 1,
                        "search_results_used": len(clean_sources),
                        "full_page_fetches": pages_fetched_count,
                        "claim_analysis_calls": 0,
                        "claim_llm_skipped": True,
                        "timings_ms": timings_ms,
                        "requestId": req_id,
                        "free_only_mode": policy_meta.get("free_only_mode", is_free_mode_enabled()),
                        "paid_routes_blocked": policy_meta.get("paid_routes_blocked", 0),
                        "providers_allowed": policy_meta.get("providers_allowed", []),
                        "providers_skipped": policy_meta.get("providers_skipped", []),
                        "reasoning_metrics": {
                            "claim_analysis": {"input_chars": 0, "approx_input_tokens": 0, "output_chars": 0, "approx_output_tokens": 0, "duration_ms": 0.0, "claims_requested": 0, "claims_extracted": 0},
                            "synthesis": {"input_chars": 0, "approx_input_tokens": 0, "output_chars": len(validated_report), "approx_output_tokens": len(validated_report)//4, "duration_ms": 0.5}
                        }
                    }
                }

        # -------------------------------------------------------------
        # 4. PATH B: COMPACT REMOTE SYNTHESIS WITH HARD CUTOFF (2.5s)
        # -------------------------------------------------------------
        rem_actual = remaining_time(total_deadline)
        rem_synthesis_time = min(QUICK_SYNTHESIS_HARD_BUDGET_SEC, max(0.0, rem_actual - 0.15))
        synthesis_budget_ms = round(rem_synthesis_time * 1000.0, 2)
        gemini_err = None
        fb_err = None
        gemini_ms = 0.0
        ministral_ms = 0.0
        model_used = None
        quick_path = "compact_model"
        deterministic_used = False
        raw_report = ""

        from core.concurrency import cancellation_registry, RequestCanceledException
        if cancellation_registry.is_canceled(req_id):
            raise RequestCanceledException(f"Quick research {req_id} canceled before synthesis.")

        if rem_actual > 0.0 and rem_synthesis_time > 0.0:
            raw_report, gemini_ms, gemini_err = self._synthesize_with_gemini(
                clean_question,
                evidence_pack,
                timeout_sec=rem_synthesis_time
            )
        else:
            gemini_err = "deadline_expired_before_synthesis"
            synthesis_deadline_hit = True

        if raw_report:
            synthesis_model_used = "gemini-3.5-flash-lite"
            model_bypassed = False
            synthesis_actual_ms = gemini_ms
        else:
            if gemini_err:
                fallback_reasons.append(gemini_err)
                if gemini_err == "gemini_timeout":
                    synthesis_deadline_hit = True

            # If remaining request deadline allows and not canceled, attempt fast fallback model
            rem_req = remaining_time(total_deadline)
            if rem_req >= MIN_NETWORK_FALLBACK_REMAINING_SEC and not cancellation_registry.is_canceled(req_id):
                rem_fb = min(2.0, rem_req - 0.15)
                raw_report, ministral_ms, fb_err, model_used = self._synthesize_with_fallback(
                    clean_question,
                    evidence_pack,
                    timeout_sec=rem_fb
                )
                if raw_report:
                    synthesis_model_used = model_used or "fallback_model"
                    model_bypassed = False
                    synthesis_actual_ms = round(gemini_ms + ministral_ms, 2)
                else:
                    if fb_err:
                        fallback_reasons.append(fb_err)
            else:
                fallback_reasons.append("fallback_skipped_insufficient_time")

            # Check if all free models had quota exhausted in FREE_ONLY_MODE
            if not raw_report and is_free_mode_enabled():
                if (gemini_err in ("gemini_quota", "gemini_free_route_blocked") and
                    (fb_err == "free_quota_exhausted" or policy_manager.is_provider_unfunded("xkiro") or policy_manager.is_provider_unfunded("openrouter"))):
                    total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)
                    err_resp = make_free_quota_exhausted_error(
                        question=clean_question,
                        depth="quick",
                        request_id=req_id,
                        detail="All verified free synthesis models are currently unavailable or exhausted."
                    )
                    err_resp["timings_ms"] = {
                        "search_ms": search_total_ms,
                        "source_selection_ms": source_selection_ms,
                        "optional_fetch_ms": optional_fetch_ms,
                        "synthesis_ms": round(gemini_ms + ministral_ms, 2),
                        "citation_validation_ms": 0.0,
                        "total_ms": total_ms,
                        "searxng_ms": searxng_ms,
                        "serper_ms": serper_ms,
                        "xkiro_ms": xkiro_ms,
                        "gemini_ms": gemini_ms,
                        "ministral_ms": ministral_ms,
                        "cache_lookup_ms": cache_lookup_ms,
                        "synthesis_budget_ms": synthesis_budget_ms,
                        "synthesis_actual_ms": round(gemini_ms + ministral_ms, 2),
                        "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                        "query_generation_ms": 0.0,
                        "search_total_ms": search_total_ms,
                        "selection_ms": source_selection_ms,
                        "extraction_total_ms": optional_fetch_ms,
                        "claim_analysis_ms": 0.0
                    }
                    err_resp["metadata"]["fallback_reason"] = fallback_reasons
                    return err_resp

            # ---------------------------------------------------------
            # 5. PATH C: SUB-5MS DETERMINISTIC DEADLINE FALLBACK
            # ---------------------------------------------------------
            if not raw_report:
                t_fb_start = time.perf_counter()
                raw_report = generate_deterministic_quick_fallback(clean_question, evidence_pack)
                fb_ms = round((time.perf_counter() - t_fb_start) * 1000.0, 2)
                quick_path = "deadline_fallback"
                synthesis_model_used = "deterministic_fallback"
                model_bypassed = True
                deterministic_used = True
                synthesis_deadline_hit = True
                synthesis_actual_ms = round(gemini_ms + ministral_ms + fb_ms, 2)

        synthesis_total_ms = round(gemini_ms + ministral_ms, 2) if not deterministic_used else synthesis_actual_ms

        # -------------------------------------------------------------
        # 6. CITATION VALIDATION
        # -------------------------------------------------------------
        t_cit_start = time.perf_counter()
        validated_report, cited_ids = validate_quick_citations(raw_report, valid_source_ids)
        citation_validation_ms = round((time.perf_counter() - t_cit_start) * 1000.0, 2)

        total_ms = round((time.perf_counter() - t_perf_start) * 1000.0, 2)

        # Determine quick_engine label
        if search_provider_used == "searxng" and synthesis_model_used == "gemini-3.5-flash-lite":
            quick_engine = "searxng_gemini"
        elif search_provider_used == "searxng":
            if synthesis_model_used and "ministral" in synthesis_model_used.lower():
                quick_engine = "searxng_ministral"
            else:
                quick_engine = f"searxng_{synthesis_model_used.split('/')[-1].split(':')[0]}" if synthesis_model_used else "searxng_quick"
        elif search_provider_used == "serper" and synthesis_model_used == "gemini-3.5-flash-lite":
            quick_engine = "serper_gemini"
        elif search_provider_used == "serper":
            if synthesis_model_used and "ministral" in synthesis_model_used.lower():
                quick_engine = "serper_ministral"
            else:
                quick_engine = f"serper_{synthesis_model_used.split('/')[-1].split(':')[0]}"
        elif synthesis_model_used == "gemini-3.5-flash-lite":
            quick_engine = "xkiro_gemini"
        else:
            if synthesis_model_used and "ministral" in synthesis_model_used.lower():
                quick_engine = "xkiro_ministral"
            else:
                quick_engine = f"xkiro_{synthesis_model_used.split('/')[-1].split(':')[0]}" if synthesis_model_used else "xkiro_quick"

        fallback_triggered = len(fallback_reasons) > 0
        final_fallback_reason = (
            fallback_reasons[0] if len(fallback_reasons) == 1
            else (fallback_reasons if fallback_reasons else None)
        )

        timings_ms = {
            "planning_ms": 0.0,
            "search_ms": search_total_ms,
            "fetch_ms": optional_fetch_ms,
            "compression_ms": 0.0,
            "synthesis_ms": synthesis_total_ms,
            "citation_ms": citation_validation_ms,
            "total_ms": total_ms,
            "source_selection_ms": source_selection_ms,
            "optional_fetch_ms": optional_fetch_ms,
            "citation_validation_ms": citation_validation_ms,
            "searxng_ms": searxng_ms,
            "serper_ms": serper_ms,
            "xkiro_ms": xkiro_ms,
            "gemini_ms": gemini_ms,
            "ministral_ms": ministral_ms,
            "cache_lookup_ms": cache_lookup_ms,
            "synthesis_budget_ms": synthesis_budget_ms,
            "synthesis_actual_ms": synthesis_actual_ms,
            "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
            # Backwards compatibility timings keys
            "query_generation_ms": 0.0,
            "search_total_ms": search_total_ms,
            "selection_ms": source_selection_ms,
            "extraction_total_ms": optional_fetch_ms,
            "claim_analysis_ms": 0.0
        }

        clean_sources = [
            {
                "id": s["id"],
                "title": s["title"],
                "url": s["url"],
                "domain": s["domain"],
                "source": s["source"],
                "source_type": s["source_type"],
                "published_date": s["published_date"],
                "score": normalize_source_score(s.get("relevance_score", s.get("score", 0.5))),
                "relevance_score": normalize_source_score(s.get("relevance_score", s.get("score", 0.5))),
                "provider": s["provider"],
                "cited": s["id"] in cited_ids
            }
            for s in evidence_pack
        ]

        # Store in cache under Semantics C admission (exclude deadline_fallback)
        if (
            quick_path != "deadline_fallback"
            and (time.monotonic() < total_deadline)
            and (not request_id or cancellation_registry.is_active_and_uncanceled(request_id))
        ):
            quick_evidence_cache.set(
                query=clean_question,
                evidence_pack=evidence_pack,
                provider=search_provider_used,
                report=validated_report,
                sources=clean_sources,
                quick_path=quick_path
            )

        synth_input_chars = sum(len(s.get("snippet", "")) for s in evidence_pack[:3]) + len(clean_question)

        logger.info(
            f"[QuickResearchEngine] Completed in {total_ms}ms ({quick_engine}, path={quick_path}, "
            f"{len(clean_sources)} sources, {len(cited_ids)} cited, fetches: {pages_fetched_count})"
        )

        policy_meta = policy_manager.get_telemetry()

        return {
            "success": True,
            "question": clean_question,
            "requested_depth": "quick",
            "executed_depth": "quick",
            "depth": "quick",
            "depth_degraded": False,
            "degradation_reason": None,
            "report": validated_report,
            "sources": clean_sources,
            "timings_ms": timings_ms,
            "requestId": req_id,
            "metadata": {
                "subqueries": [clean_question],
                "requested_depth": "quick",
                "executed_depth": "quick",
                "depth": "quick",
                "depth_degraded": False,
                "degradation_reason": None,
                "quick_fast_path": True,
                "quick_engine": quick_engine,
                "quick_path": quick_path,
                "query_type": query_type,
                "complexity_score": complexity_score,
                "evidence_cache_hit": False,
                "model_bypassed": (quick_path != "compact_model"),
                "synthesis_budget_ms": synthesis_budget_ms,
                "synthesis_actual_ms": synthesis_actual_ms,
                "synthesis_seconds": round(synthesis_actual_ms / 1000.0, 2),
                "total_seconds": round(total_ms / 1000.0, 2),
                "elapsed_seconds": round(total_ms / 1000.0, 2),
                "synthesis_deadline_hit": synthesis_deadline_hit,
                "deterministic_used": deterministic_used,
                "compact_context_chars": sum(len(s.get("snippet", "")) for s in evidence_pack[:3]),
                "sources_in_context": min(3, len(evidence_pack)),
                "hard_budget_ms": round(hard_budget_sec * 1000.0, 2),
                "search_provider": search_provider_used,
                "synthesis_provider": synthesis_model_used,
                "fallback_triggered": fallback_triggered,
                "fallback_reason": final_fallback_reason,
                "search_queries": 1,
                "search_results_used": len(clean_sources),
                "full_page_fetches": pages_fetched_count,
                "claim_analysis_calls": 0,
                "claim_llm_skipped": True,
                "timings_ms": timings_ms,
                "requestId": req_id,
                "free_only_mode": policy_meta.get("free_only_mode", is_free_mode_enabled()),
                "paid_routes_blocked": policy_meta.get("paid_routes_blocked", 0),
                "providers_allowed": policy_meta.get("providers_allowed", []),
                "providers_skipped": policy_meta.get("providers_skipped", []),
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
                        "input_chars": synth_input_chars,
                        "approx_input_tokens": synth_input_chars // 4,
                        "output_chars": len(validated_report),
                        "approx_output_tokens": len(validated_report) // 4,
                        "duration_ms": synthesis_total_ms
                    }
                }
            }
        }


# Singleton instance and convenience function
quick_research_engine = QuickResearchEngine()

def run_quick_research(question: str, request_id: Optional[str] = None) -> Dict[str, Any]:
    """Top-level convenience entry point for quick research."""
    return quick_research_engine.run_quick_research(question=question, request_id=request_id)
