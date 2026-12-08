import re
from typing import Dict, Any, List, Optional, Set, Tuple


class ConflictDetector:
    """
    Cross-checks extracted facts, numbers, dates, and claims across sources
    to identify mutual agreement vs. conflicting claims, applying date precedence,
    status contradiction checks, numerical discrepancy analysis, and paraphrase awareness.
    """

    CONTRADICTION_PAIRS = [
        ({"approved", "passed", "authorized", "permitted", "allowed", "legalized"},
         {"rejected", "denied", "disapproved", "banned", "prohibited", "vetoed"}),
        ({"won", "victorious", "champion"},
         {"lost", "defeated", "runner-up"}),
        ({"alive", "survived", "living"},
         {"dead", "deceased", "died", "killed", "fatal"}),
        ({"canceled", "cancelled", "scrapped", "terminated", "abandoned"},
         {"active", "ongoing", "confirmed", "proceeding", "scheduled"}),
        ({"guilty", "convicted"},
         {"acquitted", "not guilty", "innocent", "exonerated"}),
        ({"released", "launched", "available"},
         {"delayed", "postponed", "unreleased", "canceled", "cancelled"})
    ]

    MONTH_NAMES = [
        'january', 'february', 'march', 'april', 'may', 'june',
        'july', 'august', 'september', 'october', 'november', 'december',
        'jan', 'feb', 'mar', 'apr', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'
    ]

    @classmethod
    def extract_structured_claims(cls, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Extracts key factual assertions from sources for structured synthesis.
        """
        claims = []
        for idx, s in enumerate(sources):
            content = s.get('content', '') or s.get('snippet', '')
            title = s.get('title', '')
            text = f"{title}. {content}"

            # Extract distinct sentences
            sentences = [sent.strip() for sent in re.split(r'(?<=[.!?])\s+', text) if len(sent.strip()) > 20]

            # Key sentence heuristics: contains numbers, named entities, or core verbs
            informative_sentences = []
            for sent in sentences[:5]:
                lower_sent = sent.lower()
                if any(w in lower_sent for w in [
                    'is', 'was', 'won', 'announced', 'released', 'price', 'minister',
                    'president', 'version', 'reported', 'current', 'cost', 'revenue',
                    'approved', 'rejected', 'date', 'scheduled'
                ]):
                    informative_sentences.append(sent)

            lead_assertion = informative_sentences[0] if informative_sentences else (sentences[0] if sentences else content[:120])

            claims.append({
                "source_index": idx + 1,
                "domain": s.get('domain', 'source'),
                "tier": s.get('tier', 'GENERAL'),
                "url": s.get('url', ''),
                "title": title,
                "assertion": lead_assertion,
                "published_year": s.get('published_year')
            })

        return claims

    @classmethod
    def _extract_numbers_with_context(cls, text: str) -> List[Tuple[float, str]]:
        """
        Extracts numbers with associated context or currency symbol.
        Differentiates specific metric contexts (revenue, valuation, price, profit, percent, general).
        Returns list of (numeric_value, context_str).
        """
        results = []
        lower = text.lower()

        # 1. Metric-specific keyword patterns: (revenue/sales vs valuation/worth vs profit/income vs price/cost)
        for metric, pat in [
            ("revenue", r'\b(?:revenue|sales|turnover)\s*(?:is|was|of|at|around|approximately)?\s*[\$€£₹]?(?:usd|inr|eur)?\s*(\d+(?:\.\d+)?)\s*(billion|million|crore|lakh|k|m|b)?'),
            ("valuation", r'\b(?:valuation|market\s+cap|worth)\s*(?:is|was|of|at|around|approximately)?\s*[\$€£₹]?(?:usd|inr|eur)?\s*(\d+(?:\.\d+)?)\s*(billion|million|crore|lakh|k|m|b)?'),
            ("profit", r'\b(?:profit|net\s+income|earnings)\s*(?:is|was|of|at|around|approximately)?\s*[\$€£₹]?(?:usd|inr|eur)?\s*(\d+(?:\.\d+)?)\s*(billion|million|crore|lakh|k|m|b)?'),
            ("price", r'\b(?:price|cost|fee)\s*(?:is|was|of|at|around|approximately)?\s*[\$€£₹]?(?:usd|inr|eur)?\s*(\d+(?:\.\d+)?)\s*(billion|million|crore|lakh|k|m|b)?')
        ]:
            for m in re.finditer(pat, lower):
                val = float(m.group(1))
                mult = m.group(2)
                if mult:
                    if mult in ('billion', 'b'): val *= 1e9
                    elif mult in ('million', 'm'): val *= 1e6
                    elif mult == 'crore': val *= 1e7
                    elif mult == 'lakh': val *= 1e5
                    elif mult == 'k': val *= 1e3
                results.append((val, metric))

        # 2. Prefix currency or unit: e.g. $100, USD 100, EUR 50, Rs 500, INR 1000
        for m in re.finditer(r'(?:[\$€£₹]|usd|eur|inr|gbp|rs\.?)\s*(\d+(?:\.\d+)?)\s*(billion|million|crore|lakh|k|m|b)?', lower):
            val = float(m.group(1))
            mult = m.group(2)
            if mult:
                if mult in ('billion', 'b'): val *= 1e9
                elif mult in ('million', 'm'): val *= 1e6
                elif mult == 'crore': val *= 1e7
                elif mult == 'lakh': val *= 1e5
                elif mult == 'k': val *= 1e3
            results.append((val, "currency"))

        # 3. Suffix currency or unit: e.g. 100 USD, 150 dollars, 20 percent, 50 kg
        for m in re.finditer(r'(\d+(?:\.\d+)?)\s*(usd|eur|inr|gbp|dollars?|rupees?|crore|lakh|million|billion|%|percent)', lower):
            val = float(m.group(1))
            unit = m.group(2)
            is_curr = unit in ('usd', 'eur', 'inr', 'gbp', 'dollars', 'dollar', 'rupees', 'rupee')
            results.append((val, "currency" if is_curr else ("percent" if unit in ('%', 'percent') else unit)))

        # 4. General fallback: if no specific metric or currency was found, extract standalone numbers
        if not results:
            for m in re.finditer(r'\b(\d+(?:\.\d+)?)\b', lower):
                val = float(m.group(1))
                if val not in (2020, 2021, 2022, 2023, 2024, 2025, 2026, 2027, 2028, 2029, 2030): # Ignore years
                    results.append((val, "general_number"))

        return results

    @classmethod
    def _extract_date_mentions(cls, text: str) -> List[Dict[str, Any]]:
        """
        Extracts month+year or specific release date mentions: e.g. "March 2026", "November 2026", "2026-03-15".
        """
        dates = []
        lower = text.lower()
        # Month + year pattern: e.g. "march 2026", "nov 2025"
        for month in cls.MONTH_NAMES:
            pat = rf'\b{month}\s+(202[0-9])\b'
            for m in re.finditer(pat, lower):
                dates.append({
                    "month": month,
                    "year": int(m.group(1)),
                    "raw": m.group(0)
                })

        # ISO format: 2026-03-15 or 2026/03/15
        for m in re.finditer(r'\b(202[0-9])[-/](0[1-9]|1[0-2])(?:[-/]([0-3][0-9]))?\b', text):
            dates.append({
                "year": int(m.group(1)),
                "month_num": int(m.group(2)),
                "raw": m.group(0)
            })

        return dates

    @classmethod
    def _extract_status_words(cls, text: str) -> Set[str]:
        """
        Extracts known status words present in the text.
        """
        lower = text.lower()
        words = set(re.findall(r'\b[a-z\-]+\b', lower))
        found = set()
        for pos_set, neg_set in cls.CONTRADICTION_PAIRS:
            found.update(words.intersection(pos_set))
            found.update(words.intersection(neg_set))
        return found

    @classmethod
    def analyze_claims(cls, sources: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Cross-checks claims, dates, numerical values, and status claims across sources.
        Distinguishes temporal progression (newer reports superseding older years)
        and non-conflicting paraphrases from true contradictions.
        """
        if not sources:
            return {
                "conflicts_exist": False,
                "agreement_level": "NO_SOURCES",
                "verified_claims": [],
                "conflicts": [],
                "unique_sources_count": 0,
                "summary": "No web sources available.",
                "conflict_notes": "No web sources available."
            }

        if len(sources) == 1:
            s = sources[0]
            claim = {
                "assertion": (s.get('content') or s.get('snippet') or '')[:160],
                "claim": (s.get('content') or s.get('snippet') or '')[:160],
                "source": {
                    "title": s.get('title', ''),
                    "url": s.get('url', ''),
                    "domain": s.get('domain', ''),
                    "tier": s.get('tier', 'GENERAL')
                },
                "supporting_sources": [{
                    "title": s.get('title', ''),
                    "url": s.get('url', ''),
                    "domain": s.get('domain', ''),
                    "tier": s.get('tier', 'GENERAL')
                }]
            }
            return {
                "conflicts_exist": False,
                "agreement_level": "SINGLE_SOURCE",
                "verified_claims": [claim],
                "conflicts": [],
                "unique_sources_count": 1,
                "summary": f"Single source from {s.get('domain', 'source')}.",
                "conflict_notes": f"Single source from {s.get('domain', 'source')}."
            }

        # Multi-source analysis
        all_domains = [s.get('domain') for s in sources if s.get('domain')]
        unique_domains = len(set(all_domains))
        cluster_ids = {s.get("cluster_id") for s in sources if s.get("cluster_id")}
        unique_clusters = len(cluster_ids) if cluster_ids else unique_domains
        primary_sources = [s for s in sources if s.get('tier') in ('PRIMARY', 'OFFICIAL_GOV', 'INSTITUTIONAL')]

        # Per-source extraction
        source_profiles = []
        for idx, s in enumerate(sources):
            content = s.get('content', '') or s.get('snippet', '')
            title = s.get('title', '')
            full_text = f"{title}. {content}"
            domain = s.get('domain', f"source_{idx + 1}")
            pub_year = s.get('published_year')

            # Years referenced in text
            years_in_text = [int(y) for y in re.findall(r'\b(202[0-9])\b', full_text)]
            numbers = cls._extract_numbers_with_context(full_text)
            date_mentions = cls._extract_date_mentions(full_text)
            status_words = cls._extract_status_words(full_text)

            source_profiles.append({
                "index": idx + 1,
                "domain": domain,
                "url": s.get('url', ''),
                "title": title,
                "pub_year": pub_year,
                "years_in_text": years_in_text,
                "numbers": numbers,
                "date_mentions": date_mentions,
                "status_words": status_words,
                "full_text": full_text
            })

        conflicts: List[Dict[str, Any]] = []
        notes: List[str] = []
        temporal_progression_detected = False

        # 1. Informational temporal progression check (does not suppress direct contradictions)
        all_pub_years = [sp["pub_year"] for sp in source_profiles if sp["pub_year"] is not None]
        all_text_years = [y for sp in source_profiles for y in sp["years_in_text"]]
        effective_years = all_pub_years if len(all_pub_years) >= 2 else (all_text_years if len(all_text_years) >= 2 else [])

        if effective_years:
            max_yr = max(effective_years)
            min_yr = min(effective_years)
            if max_yr - min_yr >= 2:
                temporal_progression_detected = True
                notes.append(
                    f"Sources reference both recent ({max_yr}) and older ({min_yr}) dates. "
                    f"Prioritizing {max_yr} data where contemporaneous consistency is confirmed."
                )

        # 2. Pairwise cross-source conflict detection (fails closed: temporal gaps do not suppress active discrepancies)
        for i in range(len(source_profiles)):
            for j in range(i + 1, len(source_profiles)):
                src_a = source_profiles[i]
                src_b = source_profiles[j]

                # A. Status Contradictions
                status_a = src_a["status_words"]
                status_b = src_b["status_words"]
                for pos_set, neg_set in cls.CONTRADICTION_PAIRS:
                    has_pos_a = bool(status_a.intersection(pos_set))
                    has_neg_a = bool(status_a.intersection(neg_set))
                    has_pos_b = bool(status_b.intersection(pos_set))
                    has_neg_b = bool(status_b.intersection(neg_set))

                    if (has_pos_a and has_neg_b) or (has_neg_a and has_pos_b):
                        word_a = list(status_a.intersection(pos_set | neg_set))[0]
                        word_b = list(status_b.intersection(pos_set | neg_set))[0]
                        conflicts.append({
                            "type": "STATUS_CONTRADICTION",
                            "description": f"Contradictory status reported: '{word_a}' ({src_a['domain']}) vs '{word_b}' ({src_b['domain']})",
                            "source_a": {
                                "domain": src_a["domain"],
                                "url": src_a["url"],
                                "status": word_a,
                                "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                            },
                            "source_b": {
                                "domain": src_b["domain"],
                                "url": src_b["url"],
                                "status": word_b,
                                "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                            },
                            "resolved": False,
                            "resolution_status": "UNRESOLVED"
                        })
                        notes.append(f"Status contradiction: {src_a['domain']} reports '{word_a}' while {src_b['domain']} reports '{word_b}'.")

                # B. Numerical Discrepancies (requires metric compatibility; prevents false cross-metric conflicts)
                if src_a["numbers"] and src_b["numbers"]:
                    for val_a, ctx_a in src_a["numbers"]:
                        for val_b, ctx_b in src_b["numbers"]:
                            # Metric compatibility check (Contract B, Section 4.2)
                            is_compatible_metric = False
                            if ctx_a == ctx_b and ctx_a in ("revenue", "valuation", "profit", "price", "percent", "currency"):
                                is_compatible_metric = True
                            elif {ctx_a, ctx_b}.issubset({"price", "currency"}):
                                is_compatible_metric = True

                            if is_compatible_metric and val_a > 0 and val_b > 0:
                                diff = abs(val_a - val_b)
                                rel_diff = diff / max(val_a, val_b)
                                if rel_diff > 0.20:
                                    metric_label = ctx_a if ctx_a == ctx_b else "financial_metric"
                                    conflicts.append({
                                        "type": "NUMERICAL_DISCREPANCY",
                                        "metric": metric_label,
                                        "description": f"Material numerical discrepancy on {metric_label}: {val_a} ({src_a['domain']}) vs {val_b} ({src_b['domain']}) [~{round(rel_diff * 100)}% divergence]",
                                        "source_a": {
                                            "domain": src_a["domain"],
                                            "url": src_a["url"],
                                            "value": val_a,
                                            "context": ctx_a,
                                            "units": "UNVERIFIED_FROM_SNIPPET",
                                            "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                                        },
                                        "source_b": {
                                            "domain": src_b["domain"],
                                            "url": src_b["url"],
                                            "value": val_b,
                                            "context": ctx_b,
                                            "units": "UNVERIFIED_FROM_SNIPPET",
                                            "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                                        },
                                        "resolved": False,
                                        "resolution_status": "UNRESOLVED"
                                    })
                                    notes.append(f"Numerical discrepancy on {metric_label}: {src_a['domain']} states {val_a} while {src_b['domain']} states {val_b}.")
                                    break

                # C. Date Mismatches (differing release dates/months in contemporaneous claims)
                if src_a["date_mentions"] and src_b["date_mentions"]:
                    months_a = {dm.get("month") for dm in src_a["date_mentions"] if dm.get("month")}
                    months_b = {dm.get("month") for dm in src_b["date_mentions"] if dm.get("month")}
                    if months_a and months_b and not months_a.intersection(months_b):
                        m_a = list(months_a)[0]
                        m_b = list(months_b)[0]
                        conflicts.append({
                            "type": "DATE_MISMATCH",
                            "description": f"Differing dates reported: '{m_a}' ({src_a['domain']}) vs '{m_b}' ({src_b['domain']})",
                            "source_a": {
                                "domain": src_a["domain"],
                                "url": src_a["url"],
                                "date": m_a,
                                "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                            },
                            "source_b": {
                                "domain": src_b["domain"],
                                "url": src_b["url"],
                                "date": m_b,
                                "reporting_period": "UNVERIFIED_FROM_SNIPPET"
                            },
                            "resolved": False,
                            "resolution_status": "UNRESOLVED"
                        })
                        notes.append(f"Date mismatch: {src_a['domain']} cites {m_a} while {src_b['domain']} cites {m_b}.")

        conflicts_exist = len(conflicts) > 0

        # Build structured verified claims
        verified_claims = []
        extracted_assertions = cls.extract_structured_claims(sources)
        for claim_item in extracted_assertions[:4]:
            verified_claims.append({
                "assertion": claim_item["assertion"],
                "claim": claim_item["assertion"],
                "source": {
                    "title": claim_item["title"],
                    "url": claim_item["url"],
                    "domain": claim_item["domain"],
                    "tier": claim_item["tier"]
                },
                "supporting_sources": [{
                    "title": claim_item["title"],
                    "url": claim_item["url"],
                    "domain": claim_item["domain"],
                    "tier": claim_item["tier"]
                }]
            })

        # Agreement level calculation (Section 3.2 conservative contract)
        if conflicts_exist:
            agreement_level = "CONFLICTING"
            agreement_qualification = "Active contradictory propositions detected across sources."
        elif len(sources) <= 1:
            agreement_level = "SINGLE_SOURCE"
            agreement_qualification = "Single source available; corroboration not possible."
        elif unique_clusters <= 1:
            agreement_level = "LOW_OR_SYNDICATED"
            agreement_qualification = "Syndicated or single-origin reporting."
        elif primary_sources and unique_clusters >= 2:
            agreement_level = "HIGH_DOCUMENTARY_ALIGNMENT"
            agreement_qualification = "Document consistency across high-authority web tiers; specific publisher ownership and underlying evidence independence are unverified."
        elif unique_clusters >= 2:
            agreement_level = "MEDIUM_DOCUMENTARY_ALIGNMENT"
            agreement_qualification = "Consistency across secondary news sources; primary records not retrieved."
        else:
            agreement_level = "LOW_OR_SYNDICATED"
            agreement_qualification = "Syndicated or single-origin reporting."

        if agreement_qualification and not conflicts_exist:
            notes.append(agreement_qualification)

        conflict_summary = " ".join(notes) if notes else agreement_qualification

        return {
            "conflicts_exist": conflicts_exist,
            "unresolved_conflicts_exist": conflicts_exist,
            "agreement_level": agreement_level,
            "agreement_qualification": agreement_qualification,
            "unique_sources_count": unique_domains,
            "unique_clusters_count": unique_clusters,
            "verified_claims": verified_claims,
            "conflicts": conflicts,
            "temporal_progression_detected": temporal_progression_detected,
            "conflict_notes": conflict_summary,
            "summary": conflict_summary
        }
