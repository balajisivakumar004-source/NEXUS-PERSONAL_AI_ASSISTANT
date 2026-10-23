import os
import re
import json
import time
import urllib.parse
import threading
from typing import Dict, Any, Optional, List
from html import unescape
import requests
from requests.adapters import HTTPAdapter

from core.providers.base import BaseSearchProvider


class DuckDuckGoProvider(BaseSearchProvider):
    """
    DuckDuckGo Search Provider (Zero-Key Fallback) for NEXUS.
    Uses public HTML search and Instant Answer API with high-precision URL extraction.
    """

    HTML_ENDPOINT = "https://html.duckduckgo.com/html/"
    API_ENDPOINT = "https://api.duckduckgo.com/"

    def __init__(self):
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self._session: Optional[requests.Session] = None
        self._lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        if self._session is None:
            with self._lock:
                if self._session is None:
                    session = requests.Session()
                    adapter = HTTPAdapter(
                        pool_connections=5,
                        pool_maxsize=5,
                        pool_block=False
                    )
                    session.mount("https://", adapter)
                    session.mount("http://", adapter)
                    self._session = session
        return self._session

    def reload_config(self):
        with self._lock:
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def is_available(self) -> bool:
        return True

    def health_check(self) -> Dict[str, Any]:
        return {"status": "available", "provider": "duckduckgo"}

    @staticmethod
    def normalize_url(url: str) -> str:
        if not url:
            return ""
        url = url.split("#")[0]
        url = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', url)
        url = url.rstrip('?&')
        return url.rstrip('/')

    @staticmethod
    def is_search_engine_or_invalid_url(url: str) -> bool:
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            return True
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.netloc.lower().replace("www.", "")
            se_hosts = {
                "duckduckgo.com", "google.com", "bing.com", "yahoo.com",
                "search.brave.com", "yandex.com", "baidu.com", "ask.com", "aol.com"
            }
            for se in se_hosts:
                if host == se or host.endswith("." + se):
                    return True
            if any(host.startswith(pfx) for pfx in ['search.', 'find.', 'query.']):
                return True
            path = parsed.path.lower()
            if any(term in path for term in ['/search', '/results', '/l/']) and any(se in host for se in ['google', 'bing', 'yahoo', 'duckduckgo', 'ask', 'yandex']):
                return True
            return False
        except Exception:
            return True

    def search_web(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        return self.search(query=query, max_results=max_results)

    def search(self, query: str, max_results: int = 4, timeout: Optional[float] = None, **kwargs) -> Dict[str, Any]:
        t_start = time.perf_counter()
        clean_query = query.strip()
        session = self._get_session()
        formatted: List[Dict[str, Any]] = []
        seen_urls = set()

        req_timeout = timeout or float(os.environ.get("SEARCH_PROVIDER_TIMEOUT", "5.0"))
        connect_timeout = min(2.0, req_timeout)

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5"
        }

        try:
            resp_html = session.post(
                self.HTML_ENDPOINT,
                data={"q": clean_query, "b": ""},
                headers=headers,
                timeout=(connect_timeout, req_timeout)
            )
            if resp_html.status_code in [200, 202]:
                items = re.findall(
                    r'<a[^>]+class=[\'"][^\'"]*result__a[^\'"]*[\'"][^>]+href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>.*?(?:<a[^>]+class=[\'"][^\'"]*result__snippet[^\'"]*[\'"][^>]*>(.*?)</a>|<div[^>]+class=[\'"][^\'"]*result__snippet[^\'"]*[\'"][^>]*>(.*?)</div>)',
                    resp_html.text,
                    re.DOTALL
                )
                for raw_href, raw_title, snip1, snip2 in items:
                    clean_url = raw_href
                    if "uddg=" in raw_href:
                        parsed_qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw_href).query)
                        clean_url = parsed_qs.get("uddg", [raw_href])[0]
                    elif raw_href.startswith("//"):
                        clean_url = "https:" + raw_href

                    clean_url = self.normalize_url(clean_url)
                    if self.is_search_engine_or_invalid_url(clean_url):
                        continue

                    canonical = clean_url.lower().rstrip("/")
                    if canonical in seen_urls:
                        continue
                    seen_urls.add(canonical)

                    title = unescape(re.sub(r'<[^>]+>', '', raw_title)).strip()
                    raw_snip = snip1 if snip1 else (snip2 if snip2 else "")
                    snippet = unescape(re.sub(r'<[^>]+>', '', raw_snip)).strip()
                    if not title or len(snippet) < 15:
                        continue

                    domain = "source"
                    try:
                        domain = clean_url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass

                    score = 0.90
                    if any(domain.endswith(sfx) for sfx in ['.gov', '.gov.in', '.nic.in', '.edu', '.org']):
                        score = 0.98

                    formatted.append({
                        "title": title,
                        "url": clean_url,
                        "snippet": snippet[:400],
                        "content": snippet[:400],
                        "source": domain,
                        "domain": domain,
                        "published_date": None,
                        "published_at": None,
                        "score": score
                    })

                    if len(formatted) >= max_results:
                        break
        except Exception:
            pass

        # Fallback to Instant Answer API if HTML returned few results
        if len(formatted) < max_results:
            try:
                api_params = {
                    "q": clean_query,
                    "format": "json",
                    "no_html": 1,
                    "skip_disambig": 1
                }
                resp_api = session.get(
                    self.API_ENDPOINT,
                    params=api_params,
                    headers={"User-Agent": "NEXUS-AI/2.0"},
                    timeout=(min(2.0, req_timeout), min(3.0, req_timeout))
                )
                if resp_api.status_code in [200, 202]:
                    data = resp_api.json()
                    abs_url = self.normalize_url(data.get("AbstractURL", ""))
                    if abs_url and not self.is_search_engine_or_invalid_url(abs_url):
                        canonical = abs_url.lower().rstrip("/")
                        if canonical not in seen_urls:
                            seen_urls.add(canonical)
                            domain = "source"
                            try:
                                domain = abs_url.split('/')[2].replace('www.', '')
                            except Exception:
                                pass
                            snippet = data.get("AbstractText", "")[:400]
                            if snippet:
                                formatted.append({
                                    "title": data.get("Heading") or "Reference Source",
                                    "url": abs_url,
                                    "snippet": snippet,
                                    "content": snippet,
                                    "source": domain,
                                    "domain": domain,
                                    "published_date": None,
                                    "published_at": None,
                                    "score": 0.92
                                })
            except Exception:
                pass

        elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
        elapsed_sec = round(elapsed_ms / 1000, 2)

        if formatted:
            self.last_latency_ms = elapsed_ms
            self.last_success_time = time.time()
            self.last_error = None
            print(f"[SEARCH] DuckDuckGo: success {elapsed_sec}s")
            return {
                "provider": "duckduckgo",
                "success": True,
                "status": "SEARCH_SUCCESS",
                "query": clean_query,
                "results": formatted,
                "latency_ms": elapsed_ms,
                "attempts": 1
            }
        else:
            self.last_error = "DuckDuckGo returned no results"
            print(f"[SEARCH] DuckDuckGo: empty/failed ({elapsed_sec}s)")
            return {
                "provider": "duckduckgo",
                "success": False,
                "status": "SEARCH_EMPTY",
                "query": clean_query,
                "results": [],
                "error": "No web results returned from DuckDuckGo.",
                "latency_ms": elapsed_ms,
                "attempts": 1
            }


duckduckgo_provider = DuckDuckGoProvider()
