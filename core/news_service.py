import os
import re
import time
import json
import hashlib
import urllib.parse
import threading
from typing import Dict, Any, List, Optional

from core.logger.logger import logger
from core.providers.search_router import search_provider_router
from core.location_service import location_service
from core.providers.base import clean_ai_response_text
from core.research.source_scorer import SourceQualityScorer


class NewsService:
    """
    Centralized Real-Time News Service for NEXUS.
    Integrates with live web search providers (Tavily, Serper, Brave, DDG),
    applies multi-factor deduplication, authoritative domain ranking,
    unified location-awareness, and high-performance caching.
    """

    CACHE_TTL_SECONDS = 600  # 10 minutes cache for general news categories

    CATEGORY_QUERIES = {
        "general": "latest breaking news headlines today",
        "technology": "latest technology breaking news today",
        "tech": "latest technology breaking news today",
        "ai": "latest artificial intelligence AI developments news today",
        "business": "latest business economy market news today",
        "science": "latest science discoveries research news today",
        "india": "latest India national breaking news headlines today",
        "world": "latest world global international breaking news today",
        "tamil nadu": "latest Tamil Nadu state news headlines today",
        "tamilnadu": "latest Tamil Nadu state news headlines today",
        "entertainment": "latest entertainment cinema movies news today",
        "sports": "latest sports cricket football news scores today"
    }

    PUBLISHER_NAMES = {
        "reuters.com": "Reuters",
        "apnews.com": "Associated Press",
        "bbc.com": "BBC News",
        "thehindu.com": "The Hindu",
        "timesofindia.indiatimes.com": "Times of India",
        "indianexpress.com": "Indian Express",
        "ndtv.com": "NDTV",
        "bloomberg.com": "Bloomberg",
        "techcrunch.com": "TechCrunch",
        "theverge.com": "The Verge",
        "wired.com": "Wired",
        "wsj.com": "Wall Street Journal",
        "ft.com": "Financial Times",
        "nytimes.com": "New York Times",
        "theguardian.com": "The Guardian",
        "economictimes.indiatimes.com": "Economic Times",
        "moneycontrol.com": "Moneycontrol",
        "livemint.com": "Mint",
        "hindustantimes.com": "Hindustan Times",
        "cnbc.com": "CNBC",
        "nature.com": "Nature",
        "arstechnica.com": "Ars Technica",
        "engadget.com": "Engadget",
        "tomshardware.com": "Tom's Hardware",
        "gsmarena.com": "GSMArena"
    }

    def __init__(self):
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _normalize_cache_key(self, category: str, location: Optional[str] = None) -> str:
        cat_key = (category or "general").strip().lower()
        loc_key = (location or "").strip().lower()
        return f"{cat_key}::{loc_key}"

    def _get_cached(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._cache.get(key)
            if entry and (time.time() - entry["timestamp"] < entry["ttl"]):
                return entry["data"]
            elif entry:
                del self._cache[key]
        return None

    def _set_cached(self, key: str, data: Dict[str, Any], ttl: int = CACHE_TTL_SECONDS):
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "ttl": ttl,
                "data": data
            }

    def clear_cache(self):
        with self._lock:
            self._cache.clear()

    @staticmethod
    def _extract_publisher(url: str, default_domain: str) -> str:
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.netloc.lower().replace("www.", "")
            for domain_pattern, name in NewsService.PUBLISHER_NAMES.items():
                if host == domain_pattern or host.endswith("." + domain_pattern):
                    return name
            # Capitalize clean domain name
            parts = host.split(".")
            if len(parts) >= 2:
                return parts[0].capitalize()
            return host.capitalize()
        except Exception:
            return default_domain.capitalize() if default_domain else "News Source"

    @staticmethod
    def _clean_headline(raw_title: str) -> str:
        if not raw_title:
            return "Latest News Update"
        title = raw_title.strip()
        # Remove trailing publisher markers like " - Reuters", " | BBC News", " - The Hindu"
        title = re.sub(r'\s*[-|–—:]\s*(Reuters|BBC News|BBC|The Hindu|Times of India|NDTV|TechCrunch|The Verge|Bloomberg|AP News|Mint|Hindustan Times|Indian Express|CNN|CNBC|The Guardian|Wired|Ars Technica|Nature).*$', '', title, flags=re.IGNORECASE).strip()
        # Remove HTML encoded entities if any
        title = title.replace('&amp;', '&').replace('&quot;', '"').replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>')
        return title or raw_title.strip()

    @staticmethod
    def _format_relative_time(published_date: Optional[str]) -> str:
        if not published_date:
            return "Today"
        pub_str = str(published_date).strip()
        # If timestamp or standard ISO
        try:
            # Check if looks like a date
            if re.match(r'^\d{4}-\d{2}-\d{2}', pub_str):
                return pub_str[:10]
        except Exception:
            pass
        return pub_str or "Today"

    def get_latest_news(
        self,
        category: str = "general",
        topic: Optional[str] = None,
        location_name: Optional[str] = None,
        use_location: bool = False,
        bypass_cache: bool = False,
        max_results: int = 6
    ) -> Dict[str, Any]:
        """
        Retrieves real-time live news headlines and articles across specified category or location.
        """
        t_start = time.perf_counter()
        normalized_cat = (category or topic or "general").strip().lower()

        # 1. Location-Aware Resolution
        resolved_location_name = None
        is_local_request = use_location or normalized_cat in ["local", "near me", "near_me", "my location", "nearby"]

        if is_local_request or location_name:
            if location_name:
                resolved_location_name = location_name.strip()
            else:
                curr_loc = location_service.get_current_location()
                if curr_loc and curr_loc.get("is_verified") and curr_loc.get("name"):
                    resolved_location_name = curr_loc["name"]
                elif curr_loc and curr_loc.get("latitude") is not None and curr_loc.get("longitude") is not None:
                    # Reverse geocode or use city
                    city = curr_loc.get("city") or curr_loc.get("region") or curr_loc.get("name")
                    if city:
                        resolved_location_name = city
                    else:
                        resolved_location_name = f"{curr_loc['latitude']:.4f}, {curr_loc['longitude']:.4f}"

            if not resolved_location_name and is_local_request:
                # No verified location available for strict local query
                print("[NEXUS NEWS] Local news requested but verified location is unavailable.")
                return {
                    "success": False,
                    "status": "LOCATION_UNAVAILABLE",
                    "error": "Location access is unavailable. Please enable location or choose a location to view local news.",
                    "category": normalized_cat,
                    "location_required": True,
                    "articles": [],
                    "count": 0,
                    "elapsed_sec": round(time.perf_counter() - t_start, 3)
                }

        # 2. Check in-memory cache
        cache_key = self._normalize_cache_key(normalized_cat, resolved_location_name)
        if not bypass_cache:
            cached_data = self._get_cached(cache_key)
            if cached_data:
                cached_copy = dict(cached_data)
                cached_copy["from_cache"] = True
                cached_copy["elapsed_sec"] = round(time.perf_counter() - t_start, 3)
                print(f"[NEXUS NEWS] Cache hit for category: '{normalized_cat}' (Location: {resolved_location_name})")
                return cached_copy

        # 3. Formulate Search Query
        if resolved_location_name:
            search_query = f"latest local breaking news headlines {resolved_location_name} today"
        elif normalized_cat in self.CATEGORY_QUERIES:
            search_query = self.CATEGORY_QUERIES[normalized_cat]
        elif topic:
            search_query = f"latest {topic} news developments headlines today"
        else:
            search_query = f"latest {normalized_cat} breaking news today"

        print(f"[NEXUS NEWS] Executing live search for query: '{search_query}' (Category: {normalized_cat}, BypassCache: {bypass_cache})")

        # 4. Execute Search via Multi-Search Router
        search_res = search_provider_router.search(
            query=search_query,
            max_results=max(8, max_results + 4),
            bypass_cache=bypass_cache
        )

        raw_results = search_res.get("results", [])
        if not raw_results or not search_res.get("success"):
            err_msg = search_res.get("error") or "Live news is temporarily unavailable. Unable to reach news search providers."
            return {
                "success": False,
                "status": search_res.get("status", "SEARCH_FAILED"),
                "error": err_msg,
                "category": normalized_cat,
                "location": resolved_location_name,
                "articles": [],
                "count": 0,
                "elapsed_sec": round(time.perf_counter() - t_start, 3)
            }

        # 5. Normalize, Deduplicate & Rank Articles
        articles: List[Dict[str, Any]] = []
        seen_urls = set()
        seen_titles = []

        for r in raw_results:
            raw_url = (r.get("url") or "").strip()
            if not raw_url:
                continue

            # Standardized clean URL
            clean_url = search_provider_router.normalize_url(raw_url)
            if not clean_url or clean_url in seen_urls:
                continue
            if SourceQualityScorer.is_search_engine_url(clean_url):
                continue

            raw_title = r.get("title") or "News Article"
            clean_title = self._clean_headline(raw_title)

            # Title similarity deduplication
            title_norm = re.sub(r'[^a-zA-Z0-9]', '', clean_title.lower())
            is_dup_title = False
            for prev_t in seen_titles:
                if title_norm in prev_t or prev_t in title_norm or (len(title_norm) > 10 and title_norm[:30] == prev_t[:30]):
                    is_dup_title = True
                    break
            if is_dup_title:
                continue

            seen_urls.add(clean_url)
            seen_titles.append(title_norm)

            domain = r.get("domain") or r.get("source") or "Web Source"
            publisher = self._extract_publisher(clean_url, domain)
            snippet = (r.get("snippet") or r.get("content") or "").strip()
            # Clean snippet length
            if len(snippet) > 280:
                snippet = snippet[:277] + "..."

            pub_date = r.get("published_date") or r.get("published_at")
            rel_time = self._format_relative_time(pub_date)

            article_id = f"news-{hashlib.md5(clean_url.encode('utf-8')).hexdigest()[:10]}"

            article_obj = {
                "id": article_id,
                "title": clean_title,
                "source": publisher,
                "publisher": publisher,
                "domain": domain,
                "url": clean_url,
                "snippet": snippet,
                "summary": snippet,
                "published_at": pub_date,
                "relative_time": rel_time,
                "category": normalized_cat,
                "score": r.get("score", 0.85)
            }
            articles.append(article_obj)
            if len(articles) >= max_results:
                break

        if not articles:
            return {
                "success": False,
                "status": "NO_ARTICLES_FOUND",
                "error": "No verified current news articles were found for this query.",
                "category": normalized_cat,
                "location": resolved_location_name,
                "articles": [],
                "count": 0,
                "elapsed_sec": round(time.perf_counter() - t_start, 3)
            }

        elapsed_sec = round(time.perf_counter() - t_start, 3)
        response_payload = {
            "success": True,
            "status": "SUCCESS",
            "category": normalized_cat,
            "location": resolved_location_name,
            "query": search_query,
            "articles": articles,
            "count": len(articles),
            "top_headline": articles[0]["title"],
            "top_source": articles[0]["source"],
            "top_url": articles[0]["url"],
            "top_time": articles[0]["relative_time"],
            "top_snippet": articles[0]["snippet"],
            "retrieved_at": time.strftime('%Y-%m-%d %H:%M:%S'),
            "from_cache": False,
            "elapsed_sec": elapsed_sec
        }

        # Cache valid response
        self._set_cached(cache_key, response_payload, ttl=self.CACHE_TTL_SECONDS)

        return response_payload

    def summarize_news_for_chat(
        self,
        articles: List[Dict[str, Any]],
        topic: str = "general news",
        location: Optional[str] = None
    ) -> str:
        """
        Creates a clean, user-facing markdown summary of live news articles with clickable citations.
        """
        if not articles:
            return "No verified real-time news articles were found."

        loc_label = f" for **{location}**" if location else ""
        lines = [f"📰 **Latest {topic.capitalize()} Headlines{loc_label}**:\n"]

        for idx, art in enumerate(articles[:4], 1):
            title = art.get("title", "News Article")
            source = art.get("source") or art.get("publisher") or "Source"
            url = art.get("url", "#")
            snippet = art.get("snippet", "").strip()
            time_label = art.get("relative_time", "Today")

            lines.append(f"**{idx}. [{title}]({url})**")
            lines.append(f"_{source} • {time_label}_")
            if snippet:
                lines.append(f"> {snippet}\n")
            else:
                lines.append("")

        lines.append("Sources:")
        seen_urls = set()
        for art in articles[:4]:
            url = art.get("url")
            if url and url not in seen_urls and url != "#":
                seen_urls.add(url)
                lines.append(f"• [{art.get('source', 'Source')} — {art.get('title')[:45]}...]({url})")

        return "\n".join(lines)


news_service = NewsService()
