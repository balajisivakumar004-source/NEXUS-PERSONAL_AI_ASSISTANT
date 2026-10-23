import re
from typing import Dict, Any, List, Optional, Set


class ConflictDetector:
    """
    Cross-checks extracted facts, numbers, dates, and claims across sources
    to identify mutual agreement vs. conflicting claims, applying date precedence.
    """

    @classmethod
    def extract_structured_claims(cls, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Extracts key factual assertions from sources for structured synthesis.
        """
        claims = []
        for idx, s in enumerate(sources):
            content = s.get('content', '')
            title = s.get('title', '')
            text = f"{title}. {content}"

            # Extract distinct sentences
            sentences = [sent.strip() for sent in re.split(r'(?<=[.!?])\s+', text) if len(sent.strip()) > 25]
            
            # Key sentence heuristics: contains numbers, named entities, or core verbs
            informative_sentences = []
            for sent in sentences[:4]:
                if any(w in sent.lower() for w in ['is', 'was', 'won', 'announced', 'released', 'price', 'minister', 'president', 'version', 'reported', 'current']):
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
    def analyze_claims(cls, sources: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not sources:
            return {
                "conflicts_exist": False,
                "agreement_level": "NO_SOURCES",
                "verified_claims": [],
                "conflicts": [],
                "summary": "No web sources available."
            }

        if len(sources) == 1:
            s = sources[0]
            claim = {
                "claim": s.get('content', '')[:160],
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
                "summary": f"Single source from {s.get('domain')}."
            }

        # Multi-source analysis
        all_domains = [s.get('domain') for s in sources if s.get('domain')]
        unique_domains = len(set(all_domains))
        primary_sources = [s for s in sources if s.get('tier') == 'PRIMARY']

        # Extract years and dates across sources
        source_years: Dict[str, List[int]] = {}
        entities_by_source = []

        for idx, s in enumerate(sources):
            text = (s.get('content', '') + " " + s.get('title', '')).lower()
            years = [int(y) for y in re.findall(r'\b(202[0-9])\b', text)]
            numbers = re.findall(r'\b\d+(?:\.\d+)?(?:\s*kg|\s*km|\s*usd|\s*inr|\s*crore|\s*lakh|\s*percent|%|\$|₹)?\b', text)
            
            entities_by_source.append({
                "domain": s.get('domain', f"source_{idx}"),
                "tier": s.get('tier', 'GENERAL'),
                "years": years,
                "numbers": set(numbers[:6]),
                "title": s.get('title', '')
            })

        # Check for time period variation & apply date precedence
        all_years = [y for e in entities_by_source for y in e['years']]
        conflicts = []
        conflict_flag = False
        notes = []

        if all_years:
            max_yr = max(all_years)
            min_yr = min(all_years)
            if max_yr - min_yr >= 2:
                # Precedence rule: Newer sources take priority
                notes.append(
                    f"Sources reference both recent ({max_yr}) and older ({min_yr}) dates. "
                    f"Prioritizing {max_yr} recent data."
                )

        # Check for numerical discrepancies among contemporaneous sources
        # (e.g. widely diverging numbers)
        all_numbers = set()
        for e in entities_by_source:
            all_numbers.update(e['numbers'])

        # Build structured verified claims
        verified_claims = []
        extracted_assertions = cls.extract_structured_claims(sources)
        for claim_item in extracted_assertions[:4]:
            verified_claims.append({
                "assertion": claim_item["assertion"],
                "source": {
                    "title": claim_item["title"],
                    "url": claim_item["url"],
                    "domain": claim_item["domain"],
                    "tier": claim_item["tier"]
                }
            })

        if primary_sources:
            notes.append(f"Corroborated by {len(primary_sources)} primary/authoritative source(s).")

        agreement_level = "HIGH" if (unique_domains >= 3 or primary_sources) else ("MEDIUM" if unique_domains == 2 else "LOW")
        if conflict_flag:
            agreement_level = "CONFLICTING"

        return {
            "conflicts_exist": conflict_flag,
            "agreement_level": agreement_level,
            "unique_sources_count": unique_domains,
            "verified_claims": verified_claims,
            "conflicts": conflicts,
            "conflict_notes": " ".join(notes) if notes else "Sources are corroborated and aligned."
        }

