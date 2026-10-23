import re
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
        Extracts publication year or date from item attributes, title, or content.
        """
        # 1. Direct published_at or date field
        pub = item.get('published_at') or item.get('date') or ''
        if pub:
            m = RE_YEAR_202X.search(str(pub))
            if m:
                return int(m.group(1))

        # 2. Extract from URL (e.g. /2026/03/ or /2025-10/)
        url = item.get('url', '')
        url_match = RE_URL_YEAR.search(url)
        if url_match:
            return int(url_match.group(1))

        # 3. Extract from title / snippet
        text = (item.get('title', '') + " " + (item.get('content', '') or item.get('snippet', '')))
        date_matches = RE_YEAR_202X.findall(text)
        if date_matches:
            # Return the latest year found
            return max(int(y) for y in date_matches)

        return None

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
            canonical_url = urllib.parse.urldefrag(url)[0].split('?')[0].rstrip('/').lower()
            if canonical_url in seen_urls:
                continue
            seen_urls.add(canonical_url)

            tier = cls.get_domain_tier(url)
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
            
            # Freshness & Year detection
            year_found = cls.extract_published_year(r)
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
                domain_name = "Web Source"
                try:
                    domain_name = urllib.parse.urlparse(url).netloc.replace('www.', '')
                except Exception:
                    pass

                # Clean Title
                clean_title = title.strip()
                if not clean_title:
                    clean_title = domain_name

                scored.append({
                    "title": clean_title,
                    "url": url,
                    "domain": domain_name,
                    "tier": tier,
                    "score": total_score,
                    "content": snippet[:350],
                    "published_year": year_found,
                    "published_at": r.get('published_at', f"{year_found}" if year_found else "Recent")
                })

        # Sort highest score first (Primary & highly relevant & fresh)
        scored.sort(key=lambda x: x['score'], reverse=True)
        return scored[:5]
