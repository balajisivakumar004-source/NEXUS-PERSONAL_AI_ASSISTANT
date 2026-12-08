import re
import hashlib
import urllib.parse
import functools
from typing import Dict, Any, List, Optional

RE_YEAR_202X = re.compile(r'\b(202[0-9])\b')
RE_URL_YEAR = re.compile(r'/(202[0-9])(?:/|-|_|\.)')
RE_STOP_TERMS = {'the', 'and', 'for', 'who', 'what', 'where', 'when', 'how', 'which', 'with', 'about', 'from'}
RE_WORD_TOKENS = re.compile(r'\w+')


class SourceQualityScorer:
    """
    Ranks, filters, and scores search results according to domain authority,
    recency, content relevance, and source category.
    Extracts structured provenance and distinguishes publication dates from event dates.
    """

    OFFICIAL_GOV_DOMAINS = {
        'gov', 'gov.in', 'nic.in', 'tn.gov.in', 'india.gov.in', 'rbi.org.in',
        'sebi.gov.in', 'eci.gov.in', 'weather.gov', 'imd.gov.in', 'isro.gov.in',
        'pib.gov.in', 'assembly.tn.gov.in', 'sansad.in', 'whitehouse.gov', 'gov.uk'
    }

    INSTITUTIONAL_DOMAINS = {
        'edu', 'mil', 'int', 'edu.in', 'ac.uk', 'ac.in', 'who.int', 'nasa.gov',
        'un.org', 'w3.org', 'iana.org', 'ieee.org', 'nih.gov', 'cdc.gov'
    }

    REPUTABLE_NEWS_DOMAINS = {
        'thehindu.com', 'reuters.com', 'apnews.com', 'bbc.com', 'bloomberg.com',
        'ndtv.com', 'timesofindia.indiatimes.com', 'indianexpress.com', 'theverge.com',
        'techcrunch.com', 'nature.com', 'sciencedirect.com', 'wired.com', 'wsj.com',
        'ft.com', 'nytimes.com', 'theguardian.com', 'arxiv.org',
        'economictimes.indiatimes.com', 'moneycontrol.com', 'espncricinfo.com',
        'livemint.com', 'hindustantimes.com', 'business-standard.com', 'firstpost.com',
        'cnbc.com', 'forbes.com', 'cnet.com', 'gsmarena.com', 'engadget.com',
        '9to5google.com', '9to5mac.com', 'macrumors.com', 'tomshardware.com', 'anandtech.com'
    }

    PRIMARY_DOMAINS = {
        'github.com', 'developer.apple.com', 'developer.android.com', 'docs.python.org',
        'microsoft.com', 'apple.com', 'google.com', 'openai.com', 'anthropic.com',
        'meta.com', 'flutter.dev', 'dart.dev', 'kernel.org', 'mozilla.org',
        'developer.mozilla.org', 'rust-lang.org', 'golang.org', 'oracle.com',
        'formula1.com', 'fifa.com', 'icc-cricket.com', 'bcci.tv', 'olympics.com',
        'nba.com', 'uefa.com', 'atptour.com', 'wtatennis.com',
        'goldprice.org', 'bullionvault.com', 'nseindia.com', 'bseindia.com'
    }

    SEARCH_ENGINE_DOMAINS = {
        'duckduckgo.com', 'google.com', 'bing.com', 'search.brave.com',
        'search.yahoo.com', 'yandex.com', 'baidu.com', 'ask.com', 'aol.com'
    }

    LOW_QUALITY_INDICATORS = (
        'buzzfeed', 'clickbait', 'pinterest', 'quora.com', 'yahoo.answers',
        'brainly', 'answers.com', 'geocities', 'coupon', 'deals', 'freebies',
        'keygen', 'crack', 'pirate', 'survey-smiles'
    )

    @classmethod
    def is_search_engine_url(cls, url: str) -> bool:
        """Determines if a URL is a search engine result page, category page, or navigation redirect."""
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            return True
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.netloc.lower().replace('www.', '')
            for se in cls.SEARCH_ENGINE_DOMAINS:
                if host == se or host.endswith('.' + se):
                    return True
            if any(host.startswith(pfx) for pfx in ['search.', 'find.', 'query.']):
                return True
            path = parsed.path.lower()
            if any(term in path for term in ['/search', '/results', '/l/']) and any(se in host for se in ['google', 'bing', 'yahoo', 'duckduckgo', 'ask', 'yandex']):
                return True
            return False
        except Exception:
            return True

    @classmethod
    @functools.lru_cache(maxsize=1024)
    def get_domain_tier(cls, url: str) -> str:
        if not url or cls.is_search_engine_url(url):
            return "LOW_QUALITY"
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.netloc.lower().replace('www.', '')
            
            # 1. Official Government
            if any(host == gov or host.endswith('.' + gov) for gov in cls.OFFICIAL_GOV_DOMAINS):
                return "OFFICIAL_GOV"
            parts = host.split('.')
            if len(parts) >= 2:
                tld = parts[-1]
                two_part_tld = '.'.join(parts[-2:])
                if tld == 'gov' or two_part_tld in ('gov.in', 'nic.in'):
                    return "OFFICIAL_GOV"

            # 2. Institutional
            if any(host == inst or host.endswith('.' + inst) for inst in cls.INSTITUTIONAL_DOMAINS):
                return "INSTITUTIONAL"
            if len(parts) >= 2:
                if tld in ('edu', 'mil', 'int') or two_part_tld in ('edu.in', 'ac.uk', 'ac.in'):
                    return "INSTITUTIONAL"

            # 3. Official Platform / Primary
            for prim in cls.PRIMARY_DOMAINS:
                if host == prim or host.endswith('.' + prim):
                    return "PRIMARY"

            # 4. Reputable News
            for rep in cls.REPUTABLE_NEWS_DOMAINS:
                if host == rep or host.endswith('.' + rep):
                    return "REPUTABLE_NEWS"

            # 5. Wikipedia
            if host == "wikipedia.org" or host.endswith(".wikipedia.org"):
                return "WIKIPEDIA"

            # 6. Low quality check
            for lq in cls.LOW_QUALITY_INDICATORS:
                if lq in host:
                    return "LOW_QUALITY"

            return "GENERAL"
        except Exception:
            return "GENERAL"

    @classmethod
    def extract_published_year(cls, item: Dict[str, Any]) -> Optional[int]:
        """
        Extracts verified publication year from item metadata or URL slug.
        Deliberately does NOT extract body-text event years to prevent conflating
        event dates with publication dates.
        """
        # 1. Direct published_at or date field in item metadata
        pub = item.get('published_at') or item.get('date') or item.get('published_date') or ''
        if pub:
            m = RE_YEAR_202X.search(str(pub))
            if m:
                return int(m.group(1))

        # 2. Extract from URL date slug (e.g. /2026/03/ or /2025-10/)
        url = item.get('url', '')
        url_match = RE_URL_YEAR.search(url)
        if url_match:
            return int(url_match.group(1))

        return None

    @classmethod
    def extract_event_dates(cls, item: Dict[str, Any]) -> List[int]:
        """
        Extracts event years mentioned within the article title and body content.
        """
        text = (item.get('title', '') + " " + (item.get('content', '') or item.get('snippet', '')))
        matches = re.findall(r'\b(20[1-3][0-9])\b', text)
        return sorted(list({int(y) for y in matches}))

    @classmethod
    def extract_provenance(cls, item: Dict[str, Any], query: str = "") -> Dict[str, Any]:
        """
        Extracts stable source provenance including canonical URL, domain tier,
        publication date vs. event dates, and dedup key. Undated sources are explicitly marked 'UNKNOWN'.
        """
        raw_url = item.get('url', '').strip()
        parsed = urllib.parse.urlparse(raw_url)
        netloc = parsed.netloc.lower().replace('www.', '')
        clean_path = parsed.path.rstrip('/') or '/'
        canonical_url = f"{parsed.scheme.lower()}://{netloc}{clean_path}" if raw_url else ""

        source_id = f"src_{hashlib.sha256((canonical_url or raw_url or 'unknown').encode('utf-8')).hexdigest()[:8]}"
        tier = cls.get_domain_tier(raw_url)

        # Publication date vs Event dates
        pub_year = cls.extract_published_year(item)
        pub_date_raw = item.get('published_at') or item.get('date') or item.get('published_date')
        if pub_date_raw:
            publication_date = str(pub_date_raw)
        elif pub_year:
            publication_date = str(pub_year)
        else:
            publication_date = "UNKNOWN"

        event_dates = cls.extract_event_dates(item)

        return {
            "source_id": source_id,
            "canonical_url": canonical_url,
            "raw_url": raw_url,
            "domain": netloc or "source",
            "tier": tier,
            "publication_date": publication_date,
            "published_year": pub_year,
            "event_dates": event_dates,
            "is_undated": (publication_date == "UNKNOWN"),
            "dedup_key": f"{netloc}{clean_path}"
        }

    @classmethod
    def score_and_filter(cls, results: List[Dict[str, Any]], query: str, min_score: float = 0.3) -> List[Dict[str, Any]]:
        if not results:
            return []

        query_terms = set(RE_WORD_TOKENS.findall(query.lower()))
        query_terms = {t for t in query_terms if len(t) > 2 and t not in RE_STOP_TERMS}
        
        scored = []
        seen_urls = set()

        for r in results:
            url = r.get('url', '').strip()
            if not url:
                continue

            provenance = cls.extract_provenance(r, query=query)
            canonical_url = provenance["canonical_url"].lower()
            if canonical_url in seen_urls:
                continue
            seen_urls.add(canonical_url)

            tier = provenance["tier"]
            if tier == "LOW_QUALITY":
                continue

            # Base tier weight
            base_weight = 0.55
            if tier == "OFFICIAL_GOV":
                base_weight = 1.00
            elif tier == "INSTITUTIONAL":
                base_weight = 0.95
            elif tier == "PRIMARY":
                base_weight = 0.90
            elif tier == "REPUTABLE_NEWS":
                base_weight = 0.85
            elif tier == "WIKIPEDIA":
                base_weight = 0.72
            elif tier == "GENERAL":
                base_weight = 0.55

            # Relevance match
            title = r.get('title', '')
            snippet = r.get('content', '') or r.get('snippet', '')
            text_terms = set(RE_WORD_TOKENS.findall((title + " " + snippet).lower()))

            overlap = len(query_terms.intersection(text_terms)) / max(1, len(query_terms)) if query_terms else 0.5
            
            # Freshness & Year detection (from verified provenance)
            year_found = provenance["published_year"]
            freshness_bonus = 0.0
            if year_found:
                if year_found >= 2026:
                    freshness_bonus = 0.15
                elif year_found == 2025:
                    freshness_bonus = 0.10
                elif year_found <= 2023:
                    freshness_bonus = -0.05
            
            lower_text = (title + " " + snippet).lower()
            if 'today' in lower_text or 'live' in lower_text or 'latest update' in lower_text or 'just in' in lower_text:
                freshness_bonus += 0.05

            total_score = round(min(1.0, max(0.0, (base_weight * 0.45) + (overlap * 0.4) + freshness_bonus)), 3)
            
            if total_score >= min_score and len(snippet) > 20:
                domain_name = provenance["domain"]
                clean_title = title.strip()
                if not clean_title:
                    clean_title = domain_name

                scored.append({
                    "title": clean_title,
                    "url": url,
                    "canonical_url": provenance["canonical_url"],
                    "source_id": provenance["source_id"],
                    "domain": domain_name,
                    "tier": tier,
                    "score": total_score,
                    "content": snippet[:350],
                    "published_year": year_found,
                    "publication_date": provenance["publication_date"],
                    "published_at": provenance["publication_date"],
                    "event_dates": provenance["event_dates"],
                    "is_undated": provenance["is_undated"]
                })

        # Sort highest score first (Primary & highly relevant & fresh)
        scored.sort(key=lambda x: x['score'], reverse=True)
        top_scored = scored[:5]
        return cls.cluster_sources(top_scored)

    WIRE_PATTERNS = [
        (re.compile(r'\b(?:reuters)\b', re.IGNORECASE), "reuters"),
        (re.compile(r'\b(?:associated\s+press|ap\s+news|\bap\b)\b', re.IGNORECASE), "ap"),
        (re.compile(r'\b(?:bloomberg)\b', re.IGNORECASE), "bloomberg"),
        (re.compile(r'\b(?:press\s+trust\s+of\s+india|\bpti\b)\b', re.IGNORECASE), "pti"),
        (re.compile(r'\b(?:afp|agence\s+france[- ]presse)\b', re.IGNORECASE), "afp")
    ]

    @classmethod
    def detect_wire_attribution(cls, item: Dict[str, Any]) -> Optional[str]:
        """Detects recognized wire-service attribution in title, content, domain, or URL."""
        combined = f"{item.get('title', '')} {item.get('content', '')} {item.get('domain', '')} {item.get('url', '')}"
        for pat, name in cls.WIRE_PATTERNS:
            if pat.search(combined):
                return name
        return None

    @classmethod
    def cluster_sources(cls, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Groups sources sharing wire attribution, canonical overlap, or high title/text similarity.
        Assigns cluster_id, is_wire, and wire_service.
        Critical restriction: Different domains or URLs alone never establish independent clusters.
        """
        if not sources:
            return []

        for s in sources:
            wire = cls.detect_wire_attribution(s)
            s["wire_service"] = wire
            s["is_wire"] = bool(wire)

        assigned_clusters = [None] * len(sources)

        # 1. Wire-service clustering: all items with the same wire service share a cluster
        for idx, s in enumerate(sources):
            wire = s.get("wire_service")
            if wire:
                assigned_clusters[idx] = f"wire_{wire}"

        # 2. Text/title similarity clustering (Jaccard overlap on significant tokens >= 0.60)
        for i in range(len(sources)):
            if assigned_clusters[i] is not None:
                continue
            src_i = sources[i]
            tokens_i = set(RE_WORD_TOKENS.findall((src_i.get("title", "") + " " + src_i.get("content", "")[:120]).lower())) - RE_STOP_TERMS
            cid = f"cluster_{src_i.get('source_id') or (i + 1)}"
            assigned_clusters[i] = cid

            for j in range(i + 1, len(sources)):
                if assigned_clusters[j] is not None:
                    continue
                src_j = sources[j]
                tokens_j = set(RE_WORD_TOKENS.findall((src_j.get("title", "") + " " + src_j.get("content", "")[:120]).lower())) - RE_STOP_TERMS
                if tokens_i and tokens_j:
                    inter = len(tokens_i.intersection(tokens_j))
                    union = len(tokens_i.union(tokens_j))
                    if union > 0 and (inter / union) >= 0.60:
                        assigned_clusters[j] = cid

        for idx, s in enumerate(sources):
            s["cluster_id"] = assigned_clusters[idx] or f"cluster_{idx + 1}"

        return sources

