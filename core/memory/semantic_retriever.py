import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Set, Tuple

from .contradiction_detector import ContradictionDetector


class SemanticMemoryRetriever:
    """
    Production Hybrid Lexical, Concept-Taxonomy & Semantic Relevance Retriever for NEXUS.
    
    Features:
    - Stopword & conversational filler filtering.
    - Concept taxonomy matching for paraphrases, synonyms, and Tanglish/Tamil queries.
    - Normalized lexical overlap.
    - Explainable recency decay weighting (half-life: 30 days).
    - Threshold-based irrelevant memory suppression.
    - Non-destructive prompt-time near-duplicate filtering.
    - Contradiction & instruction override awareness.
    """

    STOPWORDS: Set[str] = {
        "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
        "aren't", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both",
        "but", "by", "can", "can't", "cannot", "could", "couldn't", "did", "didn't", "do", "does",
        "doesn't", "doing", "don't", "down", "during", "each", "few", "for", "from", "further", "had",
        "hadn't", "has", "hasn't", "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her",
        "here", "here's", "hers", "herself", "him", "himself", "his", "how", "how's", "i", "i'd", "i'll",
        "i'm", "i've", "if", "in", "into", "is", "isn't", "it", "it's", "its", "itself", "let's", "me",
        "more", "most", "mustn't", "my", "myself", "no", "nor", "not", "of", "off", "on", "once", "only",
        "or", "other", "ought", "our", "ours", "ourselves", "out", "over", "own", "same", "shan't", "she",
        "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such", "than", "that", "that's",
        "the", "their", "theirs", "them", "themselves", "then", "there", "there's", "these", "they",
        "they'd", "they'll", "they're", "they've", "this", "those", "through", "to", "too", "under",
        "until", "up", "very", "was", "wasn't", "we", "we'd", "we'll", "we're", "we've", "were", "weren't",
        "what", "what's", "when", "when's", "where", "where's", "which", "while", "who", "who's", "whom",
        "why", "why's", "with", "won't", "would", "wouldn't", "you", "you'd", "you'll", "you're", "you've",
        "your", "yours", "yourself", "yourselves",
        # Conversational fillers
        "please", "tell", "show", "give", "want", "need", "like", "know", "remember", "say", "make",
        "think", "can", "could", "would", "user", "assistant", "hey", "nexus"
    }

    # Concept clusters mapping concept names to related synonyms/lemmas
    CONCEPT_CLUSTERS: Dict[str, Set[str]] = {
        "programming": {
            "code", "coding", "program", "programming", "script", "scripting", "syntax",
            "implementation", "developer", "develop", "function", "algorithm", "software",
            "backend", "frontend", "eludhu", "eludhi", "kodu", "code-la", "program-la",
            "example", "examples", "snippet", "snippets"
        },
        "python": {
            "python", "py", "python3", "pytest", "flask", "django", "fastapi", "pandas", "numpy"
        },
        "javascript": {
            "javascript", "js", "typescript", "ts", "node", "nodejs", "react", "vue"
        },
        "java": {
            "java", "spring", "springboot", "jvm"
        },
        "language_tamil": {
            "tamil", "tanglish", "tamizh", "tamil-la", "tamizh-la", "pesu", "sollu",
            "vanakkam", "epdi", "enna", "romba", "nandri"
        },
        "language_english": {
            "english", "angilam"
        },
        "conciseness": {
            "concise", "brief", "short", "compact", "succinct", "quick", "summary",
            "summarize", "to the point", "bullet"
        },
        "detail": {
            "detailed", "thorough", "comprehensive", "in-depth", "elaborate", "step-by-step",
            "deep", "dive", "exhaustive", "long"
        },
        "theme_dark": {
            "dark", "dark mode", "dark theme", "night mode"
        },
        "theme_light": {
            "light", "light mode", "light theme", "day mode"
        },
        "location": {
            "city", "location", "live", "residence", "reside", "stay", "home", "address",
            "town", "chennai", "boston", "bangalore", "london", "office", "workplace",
            "work", "company", "downtown"
        },
        "vehicle": {
            "car", "vehicle", "automobile", "drive", "driving", "honda", "sedan", "suv",
            "truck", "motorcycle", "bike"
        },
        "diet": {
            "food", "diet", "vegan", "vegetarian", "meat", "dairy", "allergies", "allergy",
            "eat", "eating", "lactose", "gluten"
        },
        "units": {
            "unit", "units", "metric", "si", "imperial", "meters", "kilograms"
        },
        "formatting": {
            "format", "formatting", "style", "formatter", "black", "prettier", "pep8", "lint"
        }
    }

    # Cross-cluster associations (e.g. query asking for "code" strongly associates with language preferences like "python")
    CLUSTER_ASSOCIATIONS: Dict[str, Set[str]] = {
        "programming": {"python", "javascript", "java", "formatting"},
        "python": {"programming", "formatting"},
        "javascript": {"programming"},
        "java": {"programming"},
        "vehicle": {"location"},
        "location": {"vehicle"}
    }

    RELEVANCE_THRESHOLD: float = 0.18
    NEAR_DUPLICATE_SIMILARITY: float = 0.55

    @classmethod
    def clean_tokens(cls, text: str) -> Set[str]:
        """Tokenizes text, strips punctuation, lowercases, and eliminates stopwords."""
        if not text:
            return set()
        raw_words = re.findall(r'\b[a-zA-Z0-9_\-\.\#\+\$]+\b', text.lower())
        return set(w for w in raw_words if w not in cls.STOPWORDS and len(w) > 1)

    @classmethod
    def extract_active_concepts(cls, tokens: Set[str], raw_text: str) -> Set[str]:
        """Identifies which concept clusters are triggered by the given tokens or text."""
        active = set()
        lower_text = raw_text.lower()
        for concept_name, cluster_words in cls.CONCEPT_CLUSTERS.items():
            # Check token intersection
            if tokens.intersection(cluster_words):
                active.add(concept_name)
                continue
            # Check phrase matches in cluster
            for word in cluster_words:
                if " " in word and word in lower_text:
                    active.add(concept_name)
                    break
        return active

    @classmethod
    def compute_recency_score(cls, memory: Dict[str, Any]) -> float:
        """
        Computes an exponential half-life recency score in [0.5, 1.0].
        Half-life: 30 days. Memories updated today score 1.0. Memories older than 90 days approach 0.5.
        """
        ts_str = memory.get("updated_at") or memory.get("created_at")
        if not ts_str:
            return 0.85
        try:
            # Parse ISO UTC timestamp
            if isinstance(ts_str, str):
                clean_ts = ts_str.replace("Z", "+00:00")
                dt = datetime.fromisoformat(clean_ts)
                now = datetime.now(timezone.utc)
                age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
                # Exponential decay with 30-day half-life: 0.5 + 0.5 * exp(-age/30)
                return 0.5 + 0.5 * math.exp(-age_days / 30.0)
        except Exception:
            pass
        return 0.85

    @classmethod
    def compute_similarity(cls, tokens1: Set[str], tokens2: Set[str]) -> float:
        """Computes Jaccard similarity between two token sets."""
        if not tokens1 or not tokens2:
            return 0.0
        intersection = len(tokens1.intersection(tokens2))
        union = len(tokens1.union(tokens2))
        return float(intersection) / float(union) if union > 0 else 0.0

    @classmethod
    def _compute_entity_score(
        cls,
        m_key: str,
        m_tokens: Set[str],
        query_clean: str,
        q_tokens: Set[str],
    ) -> float:
        """Computes boundary-safe, Unicode-normalized exact/multiword entity match score."""
        key_norm = unicodedata.normalize("NFKC", m_key or "").strip().casefold()
        query_norm = unicodedata.normalize("NFKC", query_clean or "").casefold()
        if key_norm and query_norm:
            left = r"(?<!\w)" if (key_norm[0].isalnum() or key_norm[0] == "_") else r"(?<!\S)"
            right = r"(?!\w)" if (key_norm[-1].isalnum() or key_norm[-1] == "_") else r"(?!\S)"
            escaped = re.sub(r"\s+", r"\\s+", re.escape(key_norm))
            if re.search(f"{left}{escaped}{right}", query_norm):
                return 1.0
            key_tokens = cls.clean_tokens(key_norm)
            if key_tokens and key_tokens.issubset(q_tokens):
                return 1.0
        if any(t in q_tokens for t in m_tokens if len(t) > 4):
            return 0.6
        return 0.0

    @classmethod
    def rank_and_filter(
        cls,
        memories: List[Dict[str, Any]],
        query: Optional[str] = None,
        limit: int = 5,
        threshold: Optional[float] = None,
        context_referents: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Ranks candidate memories using hybrid semantic relevance, recency, confidence,
        and applies non-destructive duplicate filtering and threshold-based suppression.
        """
        if not memories:
            return []

        min_thresh = threshold if threshold is not None else cls.RELEVANCE_THRESHOLD

        if not query or not query.strip():
            # Return most recently updated memories up to limit
            sorted_mems = sorted(
                memories,
                key=lambda m: str(m.get("updated_at") or m.get("created_at") or ""),
                reverse=True
            )
            return sorted_mems[:limit]

        query_clean = query.strip()
        q_tokens = cls.clean_tokens(query_clean)
        
        # Include context referents from Phase 3.3 ContextualResolver if provided
        if context_referents:
            for ref in context_referents:
                q_tokens.update(cls.clean_tokens(ref))

        q_concepts = cls.extract_active_concepts(q_tokens, query_clean)

        scored_records = []
        for m in memories:
            m_key = str(m.get("key", ""))
            m_content = str(m.get("content", ""))
            m_text = f"{m_key} {m_content}".strip()
            m_tokens = cls.clean_tokens(m_text)
            m_concepts = cls.extract_active_concepts(m_tokens, m_text)

            # 1. Lexical Score (Stopword-filtered token overlap)
            lexical_overlap = len(q_tokens.intersection(m_tokens))
            max_possible = max(len(q_tokens), len(m_tokens), 1)
            lexical_score = min(1.0, (2.0 * lexical_overlap) / (len(q_tokens) + len(m_tokens) + 1e-5))

            # 2. Semantic Concept Score
            concept_overlap = len(q_concepts.intersection(m_concepts))
            # Check cluster associations (e.g. query has "programming", memory has "python")
            assoc_score = 0.0
            for qc in q_concepts:
                associated = cls.CLUSTER_ASSOCIATIONS.get(qc, set())
                if associated.intersection(m_concepts):
                    assoc_score = max(assoc_score, 0.75)

            if q_concepts and m_concepts:
                direct_concept_score = concept_overlap / max(len(q_concepts), 1)
                semantic_score = max(direct_concept_score, assoc_score)
            else:
                semantic_score = assoc_score

            # 3. Entity Exact / Direct Match Boost (boundary-safe, Unicode-aware)
            entity_score = cls._compute_entity_score(m_key, m_tokens, query_clean, q_tokens)

            # 4. Recency Score
            recency_score = cls.compute_recency_score(m)

            # 5. Stored Confidence (default 1.0)
            confidence = float(m.get("confidence", 1.0))

            # Hybrid Weighted Sum
            # Lexical: 0.35, Semantic: 0.40, Entity: 0.15, Recency: 0.10
            raw_score = (
                0.35 * lexical_score +
                0.40 * semantic_score +
                0.15 * entity_score +
                0.10 * (recency_score - 0.5) * 2.0  # Normalize recency 0.5-1.0 to 0.0-1.0
            ) * confidence

            # Check for current turn instruction override
            override_meta = ContradictionDetector.detect_instruction_override(query_clean, m)

            scored_records.append({
                "memory": dict(m),
                "total_score": round(raw_score, 4),
                "lexical_score": round(lexical_score, 4),
                "semantic_score": round(semantic_score, 4),
                "recency_score": round(recency_score, 4),
                "tokens": m_tokens,
                "concepts": list(m_concepts),
                "override_meta": override_meta
            })

        # Filter by minimum relevance threshold (suppresses irrelevant memories)
        relevant = [r for r in scored_records if r["total_score"] >= min_thresh]

        # Sort descending by total_score
        relevant.sort(key=lambda x: x["total_score"], reverse=True)

        # 6. Non-Destructive Near-Duplicate Filtering at Retrieval Time
        # Preserves storage records; deduplicates prompt context
        deduped = []
        for cand in relevant:
            cand_content_tokens = cls.clean_tokens(cand["memory"].get("content", ""))
            cand_concepts = set(cand["concepts"])
            is_dup = False
            for existing in deduped:
                exist_content_tokens = cls.clean_tokens(existing["memory"].get("content", ""))
                exist_concepts = set(existing["concepts"])
                sim = cls.compute_similarity(cand_content_tokens, exist_content_tokens)
                concept_overlap = bool(cand_concepts and cand_concepts.intersection(exist_concepts))
                if sim >= cls.NEAR_DUPLICATE_SIMILARITY or (concept_overlap and sim >= 0.40):
                    is_dup = True
                    break
            if not is_dup:
                deduped.append(cand)
            if len(deduped) >= limit:
                break

        # Attach scoring metadata and override annotations to returned records
        results = []
        for item in deduped:
            rec = item["memory"]
            rec["_retrieval_meta"] = {
                "score": item["total_score"],
                "lexical": item["lexical_score"],
                "semantic": item["semantic_score"],
                "recency": item["recency_score"],
                "override": item["override_meta"]
            }
            results.append(rec)

        return results
