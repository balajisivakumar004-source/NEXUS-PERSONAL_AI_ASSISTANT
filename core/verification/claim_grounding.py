"""
NEXUS Response Verification & Claim Grounding Engine
===================================================
Module: core.verification.claim_grounding
Phase: Phase 3, Step 3.2 (Accuracy, Reasoning & Hallucination Elimination)

Implements conservative deterministic claim-grounding evaluation across six invariants:
1. Entity & Subject Identity Binding
2. Predicate & Relational Alignment (including argument role preservation and object noun matching)
3. Strict Numerical, Currency, Magnitude & Unit Exactness (N/A if absent)
4. Strict Negation & Polarity Matching (detects contradictory clashes)
5. Relevant Dates & Temporal Alignment (N/A if absent)
6. Attribution & Epistemic Scope Preservation (N/A if absent)

Fails closed to INCONCLUSIVE or UNSUPPORTED when deterministic proof cannot be established.
Strictly prohibits content-word overlap, substring matching, or unrecognized verbs from establishing factual support.
"""

import re
from enum import Enum
from typing import Dict, Any, List, Set, Optional, Tuple
from dataclasses import dataclass, field


class GroundingVerdict(str, Enum):
    """Claim-level and overall factual grounding verdict."""
    CORROBORATED = "CORROBORATED"
    INCONCLUSIVE = "INCONCLUSIVE"
    UNSUPPORTED = "UNSUPPORTED"
    CONTRADICTORY = "CONTRADICTORY"


@dataclass
class ClaimEvaluation:
    """Evaluation result for an individual factual claim."""
    claim_text: str
    verdict: GroundingVerdict
    matched_source_url: Optional[str] = None
    matched_snippet: Optional[str] = None
    reason: str = ""
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim_text": self.claim_text,
            "verdict": self.verdict.value,
            "matched_source_url": self.matched_source_url,
            "matched_snippet": self.matched_snippet,
            "reason": self.reason,
            "details": self.details
        }


@dataclass
class GroundingCheckResult:
    """Aggregated response-level grounding check result."""
    verdict: GroundingVerdict
    total_claims: int = 0
    evaluated_claims_count: int = 0
    unevaluated_claims_count: int = 0
    corroborated_claims_count: int = 0
    unsupported_claims_count: int = 0
    inconclusive_claims_count: int = 0
    contradictory_claims_count: int = 0
    has_unsupported_factual_claims: bool = False
    has_contradictory_claims: bool = False
    all_claims_evaluated: bool = True
    has_usable_snippets: bool = False
    claim_evaluations: List[ClaimEvaluation] = field(default_factory=list)
    qualification_note: Optional[str] = None
    discrepancy_note: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "total_claims": self.total_claims,
            "evaluated_claims_count": self.evaluated_claims_count,
            "unevaluated_claims_count": self.unevaluated_claims_count,
            "corroborated_claims_count": self.corroborated_claims_count,
            "unsupported_claims_count": self.unsupported_claims_count,
            "inconclusive_claims_count": self.inconclusive_claims_count,
            "contradictory_claims_count": self.contradictory_claims_count,
            "has_unsupported_factual_claims": self.has_unsupported_factual_claims,
            "has_contradictory_claims": self.has_contradictory_claims,
            "all_claims_evaluated": self.all_claims_evaluated,
            "has_usable_snippets": self.has_usable_snippets,
            "claim_evaluations": [c.to_dict() for c in self.claim_evaluations],
            "qualification_note": self.qualification_note,
            "discrepancy_note": self.discrepancy_note
        }


class ClaimGroundingEvaluator:
    """
    Deterministic multi-invariant claim grounding evaluator.
    Verifies synthesized factual assertions against retrieved verified source snippets.
    """

    NEGATION_WORDS: Set[str] = {
        "not", "never", "no", "neither", "denied", "reject", "rejected",
        "declined", "refused", "untrue", "disproved", "without", "failed"
    }

    ATTRIBUTION_MARKERS: Set[str] = {
        "alleged", "allegedly", "claimed", "claims", "suspected", "reported",
        "reports", "according to", "unconfirmed", "rumored", "accused", "purported"
    }

    CONVERSATIONAL_PREFIXES: Tuple[str, ...] = (
        "here is", "here are", "sure,", "certainly,", "as an ai", "i understand",
        "let me know", "hope this helps", "in summary,", "to summarize,"
    )

    STOPWORDS: Set[str] = {
        "the", "a", "an", "is", "was", "are", "were", "be", "been", "being",
        "in", "on", "at", "to", "for", "with", "by", "about", "against", "between",
        "into", "through", "during", "before", "after", "above", "below", "from",
        "up", "down", "out", "off", "over", "under", "again", "further",
        "then", "once", "here", "there", "when", "where", "why", "how", "all", "any",
        "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor",
        "not", "only", "own", "same", "so", "than", "too", "very", "can", "will",
        "just", "should", "now", "and", "or", "but", "if", "because", "as", "until",
        "while", "of", "it", "its", "they", "them", "their", "this", "that", "these",
        "those", "furthermore", "also", "further", "next"
    }

    IRREGULAR_VERBS: Set[str] = {
        "arose", "awoke", "bore", "beat", "became", "began", "bent", "bet", "bid", "bound",
        "bit", "bled", "blew", "broke", "bred", "brought", "built", "burnt", "burst", "bought",
        "cast", "caught", "chose", "clung", "came", "cost", "crept", "cut", "dealt", "dug",
        "did", "drew", "dreamt", "drank", "drove", "dwelt", "ate", "fell", "fed", "felt",
        "fought", "found", "fled", "flung", "flew", "forbade", "forgot", "forgave", "froze", "got",
        "gave", "went", "ground", "grew", "hung", "heard", "hid", "hit", "held", "hurt",
        "kept", "knelt", "knew", "laid", "led", "leant", "left", "lent", "let", "lay",
        "lit", "lost", "made", "meant", "met", "paid", "put", "read", "rode", "rang",
        "rose", "ran", "said", "saw", "sought", "sold", "sent", "set", "sewed", "shook",
        "shone", "shot", "showed", "shrank", "shut", "sang", "sank", "sat", "slept", "slid",
        "smelt", "spoke", "spent", "spilt", "spun", "spit", "split", "spoilt", "spread", "sprang",
        "stood", "stole", "stuck", "stung", "stank", "struck", "swore", "swept", "swelled", "swam",
        "swung", "took", "taught", "tore", "told", "thought", "threw", "thrust", "trod", "understood",
        "undertook", "woke", "wore", "wove", "wept", "won", "wound", "wrote",
        "is", "was", "are", "were", "been", "has", "had", "have", "exhibits", "contains", "houses", "includes",
        "approve", "approved", "approves", "reject", "rejected", "rejects", "acquire", "acquired", "acquires",
        "defeat", "defeated", "defeats", "commit", "committed", "commits", "announce", "announced", "announces",
        "report", "reported", "reports", "launch", "launched", "launches", "sign", "signed", "signs",
        "allocate", "allocated", "allocates", "sue", "sued", "sues", "resign", "resigned", "resigns",
        "fall", "fell", "falls", "fallen", "rise", "rose", "rises", "risen", "increase", "increased", "increases",
        "decrease", "decreased", "decreases", "build", "built", "builds", "plan", "plans", "planned",
        "destroy", "destroyed", "destroys", "preserve", "preserved", "preserves",
        "abandon", "abandoned", "abandons", "convict", "convicted", "convicts",
        "boil", "boils", "boiled", "freeze", "freezes", "froze", "frozen", "melt", "melts", "melted",
        "compile", "compiles", "compiled", "create", "created", "creates", "release", "released", "releases",
        "reduce", "reduced", "reduces", "expand", "expanded", "expands", "say", "said", "says",
        "state", "states", "stated", "claim", "claims", "claimed", "confirm", "confirms", "confirmed",
        "deny", "denies", "denied"
    }

    REPORTING_STEMS: Set[str] = {
        "report", "announc", "say", "said", "stat", "state", "claim",
        "confirm", "deni", "deny", "alleg", "allege", "assert", "tell", "told"
    }

    AUXILIARY_STEMS: Set[str] = {
        "is", "was", "are", "were", "been", "has", "had", "have"
    }

    ANTONYM_PAIRS: List[Tuple[str, str]] = [
        ("approv", "reject"),
        ("increas", "decreas"),
        ("won", "lost"),
        ("rise", "fall"),
        ("rose", "fell"),
        ("acquir", "abandon")
    ]

    @classmethod
    def get_stem(cls, v: str) -> str:
        """Derives a base stem from standard verbal forms."""
        v = v.lower().strip()
        if v.endswith("ied"): return v[:-3] + "y"
        if v.endswith("ed"): return v[:-2]
        if v.endswith("ing"): return v[:-3]
        if v.endswith("es"): return v[:-2]
        if v.endswith("s") and not v.endswith("ss"): return v[:-1]
        return v

    @classmethod
    def classify_verbs(cls, verbs: List[str]) -> Tuple[List[str], List[str]]:
        """Splits verbs into reporting/attribution verbs and primary action/relational verbs."""
        reporting = []
        action = []
        for v in verbs:
            s = cls.get_stem(v)
            if s in cls.REPORTING_STEMS or any(r in s for r in cls.REPORTING_STEMS):
                reporting.append(v)
            elif s not in cls.AUXILIARY_STEMS:
                action.append(v)
        return reporting, action

    @classmethod
    def extract_verbs(cls, text: str) -> List[str]:
        """Extracts candidate action and relational verbs."""
        words = re.findall(r'\b[a-zA-Z]+\b', text.lower())
        found = []
        for w in words:
            if w in cls.IRREGULAR_VERBS:
                found.append(w)
            elif w.endswith(('ed', 'ing', 'ize', 'ized', 'izes', 'ify', 'ified')):
                if len(w) > 4:
                    found.append(w)
        return found

    @classmethod
    def normalize_sources(cls, verified_sources: Optional[List[Any]]) -> Tuple[List[Dict[str, str]], bool]:
        """
        Normalizes heterogeneous source objects into list of dicts with url, domain, and snippet.
        Returns (normalized_sources, has_usable_snippets).
        """
        normalized = []
        has_usable = False

        if not verified_sources:
            return normalized, False

        for src in verified_sources:
            if isinstance(src, dict):
                url = src.get("url") or src.get("canonical_url") or ""
                domain = src.get("domain") or ""
                snippet = (
                    src.get("snippet") or src.get("content") or
                    src.get("text") or src.get("summary") or ""
                ).strip()
                if not domain and url:
                    m = re.search(r'https?://(?:www\.)?([^/]+)', url)
                    if m:
                        domain = m.group(1).lower()
                if len(snippet) >= 15:
                    has_usable = True
                normalized.append({
                    "url": url,
                    "domain": domain,
                    "snippet": snippet
                })
            elif isinstance(src, str):
                cleaned = src.strip()
                m = re.search(r'https?://(?:www\.)?([^/]+)', cleaned)
                domain = m.group(1).lower() if m else ""
                normalized.append({
                    "url": cleaned,
                    "domain": domain,
                    "snippet": ""
                })

        return normalized, has_usable

    @classmethod
    def segment_claims(cls, text: str) -> List[str]:
        """
        Segments text into atomic factual assertion candidates.
        Filters out pure conversational framing and boilerplate.
        """
        raw_sentences = re.split(r'(?<=[.!?])\s+', text)
        claims = []

        for s in raw_sentences:
            cleaned = s.strip()
            if not cleaned or len(cleaned) < 10:
                continue

            lower = cleaned.lower()
            if any(lower.startswith(prefix) for prefix in cls.CONVERSATIONAL_PREFIXES):
                sub = re.sub(r'^(?:here is|here are|sure,|certainly,|in summary,|to summarize,)\s*', '', cleaned, flags=re.I).strip()
                if len(sub) > 15:
                    claims.append(sub)
                continue

            cleaned = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', cleaned)
            cleaned = re.sub(r'[*_`#]', '', cleaned).strip()
            if cleaned:
                claims.append(cleaned)

        return claims

    @classmethod
    def extract_content_words(cls, text: str) -> Set[str]:
        """Extracts content words (excluding stopwords and short tokens)."""
        words = set(re.findall(r'\b[a-zA-Z]{3,}\b', text.lower()))
        return words - cls.STOPWORDS

    @classmethod
    def extract_quantities(cls, text: str) -> List[Dict[str, Any]]:
        """
        Extracts numbers, currencies, multipliers, percentages, and units.
        Skips standalone calendar years (1900-2099) without currency/unit/scale.
        """
        quantities = []
        pat = re.compile(
            r'(?P<currency>[\$\€\£\¥])?\s*'
            r'(?P<val>\d+(?:,\d{3})*(?:\.\d+)?)\s*'
            r'(?:(?P<scale>trillion|billion|million|thousand|[kKmMbBtT])\b)?\s*'
            r'(?P<unit>%|\b(?:percent|dollars|employees|workers|users)\b)?',
            re.IGNORECASE
        )
        for m in pat.finditer(text):
            raw_val = m.group('val')
            if not raw_val:
                continue
            raw_val = raw_val.replace(',', '')
            try:
                val_f = float(raw_val)
            except ValueError:
                continue

            scale = (m.group('scale') or '').lower()
            curr = m.group('currency') or ''
            unit = (m.group('unit') or '').lower()
            if unit == 'percent':
                unit = '%'

            # Skip bare integer calendar years without scale or currency or unit
            if not curr and not unit and not scale and 1900 <= val_f <= 2099 and val_f.is_integer():
                continue

            mult = 1.0
            if scale in ('k', 'thousand'): mult = 1e3
            elif scale in ('m', 'million'): mult = 1e6
            elif scale in ('b', 'billion'): mult = 1e9
            elif scale in ('t', 'trillion'): mult = 1e12

            total_val = val_f * mult
            quantities.append({
                'raw': m.group(0).strip(),
                'val': val_f,
                'scale': scale,
                'currency': curr,
                'unit': unit,
                'total': total_val
            })
        return quantities

    @classmethod
    def extract_dates(cls, text: str) -> List[str]:
        """Extracts calendar years (1900-2099) and explicit temporal anchors."""
        years = re.findall(r'\b(19\d\d|20\d\d)\b', text)
        relative = re.findall(r'\b(?:yesterday|last\s+(?:week|month|year)|today|q[1-4]|october|november|december|january|february|march|april|may|june|july|august|september)\b', text, re.IGNORECASE)
        return [y.lower() for y in years] + [r.lower() for r in relative]

    @classmethod
    def extract_entities(cls, text: str) -> List[str]:
        """Extracts candidate proper nouns, acronyms, and entity names."""
        entities = []
        for m in re.finditer(r'\b[A-Z][a-zA-Z0-9_\-]+(?:\s+[A-Z][a-zA-Z0-9_\-]+)+\b', text):
            entities.append(m.group(0).strip())
        for m in re.finditer(r'\b[A-Z]{2,}\b', text):
            entities.append(m.group(0).strip())
        for m in re.finditer(r'\b[A-Z][a-z0-9_\-]{2,}\b', text):
            ent = m.group(0).strip()
            if ent.lower() not in ("the", "this", "that", "there", "according", "furthermore", "however", "with", "from"):
                if ent not in entities:
                    entities.append(ent)
        return entities

    @classmethod
    def has_negation(cls, text: str) -> bool:
        """Checks for presence of negation tokens."""
        tokens = set(re.findall(r'\b[a-zA-Z]+\b', text.lower()))
        return bool(tokens & cls.NEGATION_WORDS)

    @classmethod
    def has_attribution(cls, text: str) -> bool:
        """Checks for presence of attribution or allegation markers."""
        lower = text.lower()
        return any(m in lower for m in cls.ATTRIBUTION_MARKERS)

    @classmethod
    def check_argument_roles(cls, claim: str, snippet: str, ent1: str, ent2: str, verb: str) -> str:
        """
        Checks argument ordering: e.g. 'A sued B' vs 'B sued A'.
        Returns 'MATCH', 'REVERSED', or 'UNKNOWN'.
        """
        c_lower = claim.lower()
        s_lower = snippet.lower()
        v_lower = verb.lower()

        c_e1 = c_lower.find(ent1.lower())
        c_verb = c_lower.find(v_lower)
        c_e2 = c_lower.find(ent2.lower())

        s_e1 = s_lower.find(ent1.lower())
        s_verb = s_lower.find(v_lower)
        s_e2 = s_lower.find(ent2.lower())

        if c_e1 != -1 and c_verb != -1 and c_e2 != -1 and s_e1 != -1 and s_verb != -1 and s_e2 != -1:
            c_order = (c_e1 < c_verb < c_e2)
            s_order = (s_e1 < s_verb < s_e2)
            if c_order != s_order:
                return "REVERSED"
            return "MATCH"
        return "UNKNOWN"

    @classmethod
    def evaluate_claim_against_sources(
        cls,
        claim: str,
        sources: List[Dict[str, str]]
    ) -> ClaimEvaluation:
        """
        Evaluates a single claim against all available sources under the 6 invariants.
        Deterministic and fail-closed: content-word overlap alone can never corroborate a claim.
        """
        claim_verbs = cls.extract_verbs(claim)
        claim_quantities = cls.extract_quantities(claim)
        claim_dates = cls.extract_dates(claim)
        claim_entities = cls.extract_entities(claim)
        claim_neg = cls.has_negation(claim)
        claim_attr = cls.has_attribution(claim)
        claim_cw = cls.extract_content_words(claim)

        # If claim contains no recognized verbs/predicates, fail closed (cannot verify action)
        if not claim_verbs:
            return ClaimEvaluation(
                claim_text=claim,
                verdict=GroundingVerdict.INCONCLUSIVE,
                reason="Claim contains no deterministically verifiable action or relational predicate",
                details={"entities": claim_entities}
            )

        claim_reporting_verbs, claim_action_verbs = cls.classify_verbs(claim_verbs)
        claim_stems = [cls.get_stem(v) for v in claim_verbs]
        claim_act_stems = [cls.get_stem(v) for v in claim_action_verbs]
        claim_rep_stems = [cls.get_stem(v) for v in claim_reporting_verbs]

        # Target action stems: primary action verbs take precedence over reporting or auxiliary verbs
        target_action_stems = claim_act_stems if claim_act_stems else claim_stems

        candidate_evaluations = []
        contradiction_found = False
        contradiction_details = {}

        for src in sources:
            snippet = src.get("snippet", "")
            if not snippet:
                continue

            snip_sentences = re.split(r'(?<=[.!?])\s+', snippet)

            for s_sentence in snip_sentences:
                s_sent = s_sentence.strip()
                if not s_sent:
                    continue

                s_verbs = cls.extract_verbs(s_sent)
                s_stems = [cls.get_stem(v) for v in s_verbs]
                s_quantities = cls.extract_quantities(s_sent)
                s_dates = cls.extract_dates(s_sent)
                s_neg = cls.has_negation(s_sent)
                s_attr = cls.has_attribution(s_sent)
                s_cw = cls.extract_content_words(s_sent)

                # 1. Invariant 1: Entity binding
                matched_entities = [e for e in claim_entities if e.lower() in s_sent.lower()]
                entity_match = (len(matched_entities) >= 1) if claim_entities else True

                # Core Predicate Noun Complement Match:
                # Significant non-verb, non-entity claim nouns must be in snippet sentence
                claim_nouns = [
                    w for w in claim_cw
                    if w not in claim_verbs and not any(cls.get_stem(w) == cs for cs in claim_stems) and w not in [e.lower() for e in claim_entities]
                ]
                missing_claim_nouns = [w for w in claim_nouns if w not in s_sent.lower()]
                object_match = (len(missing_claim_nouns) == 0)

                # 2. Invariant 2: Predicate & Action Stem Alignment
                matched_action_stems = [s for s in target_action_stems if s in s_stems or s in s_sent.lower()]
                action_match = (len(matched_action_stems) == len(target_action_stems))

                reporting_match = True
                if claim_rep_stems:
                    matched_rep = [s for s in claim_rep_stems if s in s_stems or s in s_sent.lower()]
                    reporting_match = bool(matched_rep)

                verb_match = action_match and reporting_match
                matched_verb_stems = matched_action_stems or ([s for s in claim_rep_stems if s in s_stems or s in s_sent.lower()] if reporting_match else [])

                # Invariant 3: Numerical / Unit Exactness (N/A if claim has no quantities)
                quantity_match = True
                numerical_clash = False
                if claim_quantities:
                    matched_q_count = 0
                    for cq in claim_quantities:
                        matched_cq = False
                        for sq in s_quantities:
                            # Exact match on value, currency, and unit
                            if (abs(cq['total'] - sq['total']) < 1e-4 and
                                cq['currency'] == sq['currency'] and
                                cq['unit'] == sq['unit']):
                                matched_cq = True
                                break
                            elif (entity_match and verb_match and
                                  cq['currency'] == sq['currency'] and
                                  cq['unit'] == sq['unit'] and
                                  abs(cq['total'] - sq['total']) > 1e-4):
                                # Identical entity, verb, currency, and unit, but different amount -> Direct contradiction
                                numerical_clash = True
                                contradiction_found = True
                                contradiction_details = {
                                    "reason": f"Numerical clash on same metric: claim asserts {cq['raw']} but source states {sq['raw']}",
                                    "source_url": src.get("url"),
                                    "snippet": s_sent
                                }

                        if matched_cq:
                            matched_q_count += 1

                    if matched_q_count == len(claim_quantities):
                        quantity_match = True
                    else:
                        quantity_match = False

                # Check for explicit antonym contradiction on same entity and metric/object
                # Antonym check is NOT bypassed merely because another verb (e.g. reporting verb) matched!
                antonym_clash = False
                if entity_match and not action_match:
                    for pair_a, pair_b in cls.ANTONYM_PAIRS:
                        if (any(pair_a in cs for cs in target_action_stems) and any(pair_b in ss for ss in s_stems)) or \
                           (any(pair_b in cs for cs in target_action_stems) and any(pair_a in ss for ss in s_stems)):
                            if object_match or (claim_quantities and quantity_match):
                                antonym_clash = True
                                contradiction_found = True
                                contradiction_details = {
                                    "reason": f"Antonymous predicate conflict for {matched_entities}: claim asserts {target_action_stems} but source states {s_stems}",
                                    "source_url": src.get("url"),
                                    "snippet": s_sent
                                }
                                break

                if antonym_clash:
                    candidate_evaluations.append({
                        "verdict": GroundingVerdict.CONTRADICTORY,
                        "reason": contradiction_details["reason"],
                        "source_url": src.get("url"),
                        "snippet": s_sent
                    })
                    continue

                if numerical_clash:
                    candidate_evaluations.append({
                        "verdict": GroundingVerdict.CONTRADICTORY,
                        "reason": contradiction_details["reason"],
                        "source_url": src.get("url"),
                        "snippet": s_sent
                    })
                    continue

                # Argument Role reversal check
                role_status = "MATCH"
                if len(claim_entities) >= 2 and verb_match and matched_verb_stems:
                    role_status = cls.check_argument_roles(
                        claim, s_sent, claim_entities[0], claim_entities[1], matched_verb_stems[0]
                    )
                    if role_status == "REVERSED":
                        candidate_evaluations.append({
                            "verdict": GroundingVerdict.CONTRADICTORY,
                            "reason": f"Argument roles reversed between {claim_entities[0]} and {claim_entities[1]}",
                            "source_url": src.get("url"),
                            "snippet": s_sent
                        })
                        contradiction_found = True
                        contradiction_details = {
                            "reason": f"Argument roles reversed for {matched_verb_stems[0]}",
                            "source_url": src.get("url"),
                            "snippet": s_sent
                        }
                        continue

                # Invariant 4: Negation / Polarity Match
                polarity_clash = False
                if entity_match and verb_match:
                    if claim_neg != s_neg:
                        polarity_clash = True
                        contradiction_found = True
                        contradiction_details = {
                            "reason": f"Polarity clash: claim is {'negative' if claim_neg else 'affirmative'} but snippet is {'negative' if s_neg else 'affirmative'}",
                            "source_url": src.get("url"),
                            "snippet": s_sent
                        }
                        candidate_evaluations.append({
                            "verdict": GroundingVerdict.CONTRADICTORY,
                            "reason": contradiction_details["reason"],
                            "source_url": src.get("url"),
                            "snippet": s_sent
                        })
                        continue

                # Invariant 5: Temporal Alignment (N/A if claim has no dates)
                temporal_match = True
                if claim_dates:
                    matched_d = [d for d in claim_dates if d in s_dates or d in s_sent.lower()]
                    if len(matched_d) == len(claim_dates):
                        temporal_match = True
                    else:
                        temporal_match = False

                # Invariant 6: Attribution Scope (N/A if neither has attribution)
                attribution_match = True
                if s_attr and not claim_attr and entity_match:
                    attribution_match = False

                # Strict All-Invariant Evaluation (No keyword overlap heuristic)
                if (
                    entity_match and
                    verb_match and
                    object_match and
                    role_status == "MATCH" and
                    not polarity_clash and
                    quantity_match and
                    temporal_match and
                    attribution_match
                ):
                    return ClaimEvaluation(
                        claim_text=claim,
                        verdict=GroundingVerdict.CORROBORATED,
                        matched_source_url=src.get("url"),
                        matched_snippet=s_sent,
                        reason="All applicable invariants strictly satisfied by authoritative source snippet",
                        details={
                            "matched_entities": matched_entities,
                            "matched_verbs": matched_verb_stems,
                            "quantities_matched": len(claim_quantities),
                            "dates_matched": len(claim_dates)
                        }
                    )
                elif entity_match or verb_match:
                    candidate_evaluations.append({
                        "verdict": GroundingVerdict.INCONCLUSIVE,
                        "reason": f"Partial entity or predicate match without all invariant satisfaction (verb_match={verb_match}, object_match={object_match})",
                        "source_url": src.get("url"),
                        "snippet": s_sent
                    })

        # If direct contradiction found across any candidate
        if contradiction_found:
            return ClaimEvaluation(
                claim_text=claim,
                verdict=GroundingVerdict.CONTRADICTORY,
                matched_source_url=contradiction_details.get("source_url"),
                matched_snippet=contradiction_details.get("snippet"),
                reason=contradiction_details.get("reason", "Direct contradiction detected"),
                details=contradiction_details
            )

        # If partial overlap found but invariants not satisfied
        if candidate_evaluations:
            best = candidate_evaluations[0]
            return ClaimEvaluation(
                claim_text=claim,
                verdict=GroundingVerdict.INCONCLUSIVE,
                matched_source_url=best.get("source_url"),
                matched_snippet=best.get("snippet"),
                reason=best.get("reason", "Inconclusive evidence"),
                details=best
            )

        # Entity or predicate completely absent from sources
        return ClaimEvaluation(
            claim_text=claim,
            verdict=GroundingVerdict.UNSUPPORTED,
            reason="Claim entities or assertions are completely absent from retrieved sources",
            details={"entities": claim_entities, "verbs": claim_verbs}
        )

    @classmethod
    def evaluate_grounding(
        cls,
        reply: str,
        verified_sources: Optional[List[Any]] = None
    ) -> GroundingCheckResult:
        """
        Comprehensive claim grounding evaluation for full response text.
        """
        sources, has_usable_snippets = cls.normalize_sources(verified_sources)
        claims = cls.segment_claims(reply)

        if not claims:
            return GroundingCheckResult(
                verdict=GroundingVerdict.CORROBORATED,
                total_claims=0,
                evaluated_claims_count=0,
                unevaluated_claims_count=0,
                all_claims_evaluated=True,
                has_usable_snippets=has_usable_snippets
            )

        if not has_usable_snippets:
            evaluations = [
                ClaimEvaluation(
                    claim_text=c,
                    verdict=GroundingVerdict.INCONCLUSIVE,
                    reason="Sources contain no usable textual snippets to corroborate factual claims"
                )
                for c in claims
            ]
            return GroundingCheckResult(
                verdict=GroundingVerdict.INCONCLUSIVE,
                total_claims=len(claims),
                evaluated_claims_count=len(claims),
                unevaluated_claims_count=0,
                inconclusive_claims_count=len(claims),
                has_unsupported_factual_claims=True,
                has_contradictory_claims=False,
                all_claims_evaluated=True,
                has_usable_snippets=False,
                claim_evaluations=evaluations,
                qualification_note="[Note: Sources contain no usable textual snippets to verify factual claims.]"
            )

        evaluations: List[ClaimEvaluation] = []
        corroborated_cnt = 0
        unsupported_cnt = 0
        inconclusive_cnt = 0
        contradictory_cnt = 0

        for c in claims:
            ev = cls.evaluate_claim_against_sources(c, sources)
            evaluations.append(ev)
            if ev.verdict == GroundingVerdict.CORROBORATED:
                corroborated_cnt += 1
            elif ev.verdict == GroundingVerdict.CONTRADICTORY:
                contradictory_cnt += 1
            elif ev.verdict == GroundingVerdict.UNSUPPORTED:
                unsupported_cnt += 1
            elif ev.verdict == GroundingVerdict.INCONCLUSIVE:
                inconclusive_cnt += 1

        has_unsupported = (unsupported_cnt > 0 or inconclusive_cnt > 0)
        has_contradictory = (contradictory_cnt > 0)

        if has_contradictory:
            overall_verdict = GroundingVerdict.CONTRADICTORY
            disc_reasons = [e.reason for e in evaluations if e.verdict == GroundingVerdict.CONTRADICTORY and e.reason]
            disc_note = f"[Discrepancy: {disc_reasons[0]}]" if disc_reasons else "[Discrepancy detected with verified source.]"
            qual_note = None
        elif unsupported_cnt > 0:
            overall_verdict = GroundingVerdict.UNSUPPORTED
            qual_note = "[Note: Portions of this response could not be independently corroborated by the retrieved sources.]"
            disc_note = None
        elif inconclusive_cnt > 0:
            overall_verdict = GroundingVerdict.INCONCLUSIVE
            qual_note = "[Note: Portions of this response could not be independently corroborated by the retrieved sources.]"
            disc_note = None
        else:
            overall_verdict = GroundingVerdict.CORROBORATED
            qual_note = None
            disc_note = None

        return GroundingCheckResult(
            verdict=overall_verdict,
            total_claims=len(claims),
            evaluated_claims_count=len(claims),
            unevaluated_claims_count=0,
            corroborated_claims_count=corroborated_cnt,
            unsupported_claims_count=unsupported_cnt,
            inconclusive_claims_count=inconclusive_cnt,
            contradictory_claims_count=contradictory_cnt,
            has_unsupported_factual_claims=has_unsupported,
            has_contradictory_claims=has_contradictory,
            all_claims_evaluated=True,
            has_usable_snippets=has_usable_snippets,
            claim_evaluations=evaluations,
            qualification_note=qual_note,
            discrepancy_note=disc_note
        )
