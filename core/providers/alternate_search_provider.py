import os
import re
import json
import time
import urllib.parse
import threading
from typing import Dict, Any, Optional, List
import requests
from requests.adapters import HTTPAdapter

from core.providers.base import BaseSearchProvider, mask_credential, assert_network_egress_allowed


class AlternateSearchProvider(BaseSearchProvider):
    """
    Configurable Alternate Live Web Search Provider for NEXUS.
    Supports Brave Search, Serper (Google), SearxNG, DuckDuckGo, and Custom REST endpoints.
    Controlled via environment variables:
      - ALTERNATE_SEARCH_PROVIDER ("brave", "serper", "searxng", "duckduckgo", "custom")
      - ALTERNATE_SEARCH_API_KEY (or BRAVE_API_KEY, SERPER_API_KEY)
      - ALTERNATE_SEARCH_URL (for custom / searxng)
    """

    def __init__(
        self,
        provider_type: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None
    ):
        self._lock = threading.Lock()
        self._session: Optional[requests.Session] = None
        self.provider_type = (provider_type or os.environ.get("ALTERNATE_SEARCH_PROVIDER", "")).strip().lower()
        self.api_key = (api_key or os.environ.get("ALTERNATE_SEARCH_API_KEY", "") or os.environ.get("BRAVE_API_KEY", "") or os.environ.get("SERPER_API_KEY", "")).strip()
        self.base_url = (base_url or os.environ.get("ALTERNATE_SEARCH_URL", "")).strip()
        
        # If no explicit provider type is given but an API key exists, auto-detect
        if not self.provider_type:
            if os.environ.get("BRAVE_API_KEY") or self.api_key.startswith("BS"):
                self.provider_type = "brave"
            elif os.environ.get("SERPER_API_KEY"):
                self.provider_type = "serper"
            elif self.base_url:
                self.provider_type = "searxng"
            elif self.api_key:
                self.provider_type = "serper"

        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None

    def _get_session(self) -> requests.Session:
        assert_network_egress_allowed("AlternateSearchProvider")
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
            self.provider_type = os.environ.get("ALTERNATE_SEARCH_PROVIDER", "").strip().lower()
            self.api_key = (os.environ.get("ALTERNATE_SEARCH_API_KEY", "") or os.environ.get("BRAVE_API_KEY", "") or os.environ.get("SERPER_API_KEY", "")).strip()
            self.base_url = os.environ.get("ALTERNATE_SEARCH_URL", "").strip()
            if not self.provider_type:
                if os.environ.get("BRAVE_API_KEY") or self.api_key.startswith("BS"):
                    self.provider_type = "brave"
                elif os.environ.get("SERPER_API_KEY"):
                    self.provider_type = "serper"
                elif self.base_url:
                    self.provider_type = "searxng"
                elif self.api_key:
                    self.provider_type = "serper"
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def is_available(self) -> bool:
        if not self.provider_type:
            return False
        if self.provider_type in ["brave", "serper", "custom"]:
            return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 5)
        if self.provider_type in ["searxng"]:
            return bool(self.base_url and len(self.base_url) > 5)
        if self.provider_type in ["duckduckgo", "ddg"]:
            return True
        return bool(self.api_key or self.base_url)

    @staticmethod
    def normalize_url(url: str) -> str:
        if not url:
            return ""
        url = url.split("#")[0]
        url = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', url)
        url = url.rstrip('?&')
        return url.rstrip('/')

    def search_web(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        """Alias for search() method."""
        return self.search(query=query, max_results=max_results)

    def search(self, query: str, max_results: int = 4, **kwargs) -> Dict[str, Any]:
        """
        Executes web search using configured alternate provider backend.
        Returns normalized SearchResult dict matching NEXUS standard.
        """
        assert_network_egress_allowed("AlternateSearchProvider")
        t_start = time.perf_counter()
        clean_query = query.strip()
        
        if not self.is_available():
            return {
                "provider": self.provider_type or "alternate_search",
                "success": False,
                "status": "NOT_CONFIGURED",
                "query": clean_query,
                "results": [],
                "error": "Alternate search provider is not configured.",
                "attempts": 0,
                "latency_ms": 0.0
            }

        ptype = self.provider_type
        if ptype == "brave":
            res = self._search_brave(clean_query, max_results=max_results)
        elif ptype == "serper":
            res = self._search_serper(clean_query, max_results=max_results)
        elif ptype == "searxng":
            res = self._search_searxng(clean_query, max_results=max_results)
        elif ptype in ["duckduckgo", "ddg"]:
            res = self._search_duckduckgo(clean_query, max_results=max_results)
        else:
            res = self._search_generic_rest(clean_query, max_results=max_results)

        total_ms = round((time.perf_counter() - t_start) * 1000, 2)
        res["latency_ms"] = total_ms
        if res.get("success"):
            self.last_latency_ms = total_ms
            self.last_success_time = time.time()
            self.last_error = None
        else:
            self.last_error = res.get("error")

        return res

    def _search_brave(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        session = self._get_session()
        endpoint = "https://api.search.brave.com/res/v1/web/search"
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": self.api_key
        }
        params = {
            "q": query,
            "count": max_results
        }
        try:
            resp = session.get(endpoint, headers=headers, params=params, timeout=(3.0, 6.0))
            if resp.status_code == 200:
                data = resp.json()
                web_results = data.get("web", {}).get("results", [])
                formatted = []
                for item in web_results[:max_results]:
                    url = self.normalize_url(item.get("url", ""))
                    if not url:
                        continue
                    domain = "source"
                    try:
                        domain = url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass
                    formatted.append({
                        "title": (item.get("title") or "Source").strip(),
                        "url": url,
                        "domain": domain,
                        "source": domain,
                        "published_date": item.get("age") or item.get("page_age"),
                        "published_at": item.get("age") or item.get("page_age"),
                        "content": (item.get("description") or "").strip()[:400],
                        "score": 0.95
                    })
                return {
                    "provider": "brave",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": query,
                    "results": formatted,
                    "attempts": 1
                }
            elif resp.status_code == 429:
                return {
                    "provider": "brave",
                    "success": False,
                    "status": "RATE_LIMITED",
                    "status_code": 429,
                    "query": query,
                    "results": [],
                    "error": "Brave search rate limit exceeded.",
                    "attempts": 1
                }
            else:
                return {
                    "provider": "brave",
                    "success": False,
                    "status": "SEARCH_PROVIDER_ERROR",
                    "status_code": resp.status_code,
                    "query": query,
                    "results": [],
                    "error": f"Brave search returned status {resp.status_code}",
                    "attempts": 1
                }
        except Exception as ex:
            return {
                "provider": "brave",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": query,
                "results": [],
                "error": f"Brave search transport error: {str(ex)[:100]}",
                "attempts": 1
            }

    def _search_serper(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        session = self._get_session()
        endpoint = "https://google.serper.dev/search"
        headers = {
            "X-API-KEY": self.api_key,
            "Content-Type": "application/json"
        }
        payload = {
            "q": query,
            "num": max_results
        }
        try:
            resp = session.post(endpoint, headers=headers, json=payload, timeout=(3.0, 6.0))
            if resp.status_code == 200:
                data = resp.json()
                organic = data.get("organic", [])
                formatted = []
                for item in organic[:max_results]:
                    url = self.normalize_url(item.get("link", ""))
                    if not url:
                        continue
                    domain = "source"
                    try:
                        domain = url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass
                    formatted.append({
                        "title": (item.get("title") or "Source").strip(),
                        "url": url,
                        "domain": domain,
                        "source": domain,
                        "published_date": item.get("date"),
                        "published_at": item.get("date"),
                        "content": (item.get("snippet") or "").strip()[:400],
                        "score": 0.95
                    })
                return {
                    "provider": "serper",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": query,
                    "results": formatted,
                    "attempts": 1
                }
            else:
                return {
                    "provider": "serper",
                    "success": False,
                    "status": "SEARCH_PROVIDER_ERROR",
                    "status_code": resp.status_code,
                    "query": query,
                    "results": [],
                    "error": f"Serper search returned status {resp.status_code}",
                    "attempts": 1
                }
        except Exception as ex:
            return {
                "provider": "serper",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": query,
                "results": [],
                "error": f"Serper search transport error: {str(ex)[:100]}",
                "attempts": 1
            }

    def _search_searxng(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        session = self._get_session()
        endpoint = self.base_url or "http://127.0.0.1:8080/search"
        params = {
            "q": query,
            "format": "json"
        }
        headers = {"User-Agent": "NEXUS-AI-Assistant/2.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            resp = session.get(endpoint, params=params, headers=headers, timeout=(3.0, 6.0))
            if resp.status_code == 200:
                data = resp.json()
                results = data.get("results", [])
                formatted = []
                for item in results[:max_results]:
                    url = self.normalize_url(item.get("url", ""))
                    if not url:
                        continue
                    domain = "source"
                    try:
                        domain = url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass
                    formatted.append({
                        "title": (item.get("title") or "Source").strip(),
                        "url": url,
                        "domain": domain,
                        "source": domain,
                        "published_date": item.get("publishedDate"),
                        "published_at": item.get("publishedDate"),
                        "content": (item.get("content") or "").strip()[:400],
                        "score": 0.90
                    })
                return {
                    "provider": "searxng",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": query,
                    "results": formatted,
                    "attempts": 1
                }
            else:
                return {
                    "provider": "searxng",
                    "success": False,
                    "status": "SEARCH_PROVIDER_ERROR",
                    "status_code": resp.status_code,
                    "query": query,
                    "results": [],
                    "error": f"SearxNG returned status {resp.status_code}",
                    "attempts": 1
                }
        except Exception as ex:
            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": query,
                "results": [],
                "error": f"SearxNG transport error: {str(ex)[:100]}",
                "attempts": 1
            }

    @staticmethod
    def is_search_engine_or_invalid_url(url: str) -> bool:
        """Validates that a URL is a valid external destination and not a search engine result/category page."""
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

    def _search_duckduckgo(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        """
        High-precision DuckDuckGo search backend.
        Extracts real destination URLs from DuckDuckGo Web/HTML results and entity abstracts,
        strictly filtering out search-engine result pages and generic navigation links.
        """
        from html import unescape
        session = self._get_session()
        formatted: List[Dict[str, Any]] = []
        seen_urls = set()

        # 1. Primary: DuckDuckGo HTML Web Search (provides rich snippets & real destination URLs)
        html_endpoint = "https://html.duckduckgo.com/html/"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5"
        }
        try:
            resp_html = session.post(
                html_endpoint,
                data={"q": query, "b": ""},
                headers=headers,
                timeout=(2.0, 3.5)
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

                    # Domain authority score
                    score = 0.90
                    if any(domain.endswith(sfx) for sfx in ['.gov', '.gov.in', '.nic.in', '.edu', '.org']):
                        score = 0.98

                    formatted.append({
                        "title": title,
                        "url": clean_url,
                        "domain": domain,
                        "source": domain,
                        "published_date": None,
                        "published_at": None,
                        "content": snippet[:400],
                        "score": score
                    })

                    if len(formatted) >= max_results:
                        break
        except Exception as ex:
            pass

        # 2. Secondary: Instant Answer API (for entity abstracts if needed)
        if len(formatted) < max_results:
            try:
                api_endpoint = "https://api.duckduckgo.com/"
                api_params = {
                    "q": query,
                    "format": "json",
                    "no_html": 1,
                    "skip_disambig": 1
                }
                resp_api = session.get(api_endpoint, params=api_params, headers={"User-Agent": "NEXUS-AI/2.0"}, timeout=(2.5, 4.0))
                if resp_api.status_code in [200, 202]:
                    data = resp_api.json()
                    # Only accept AbstractURL if it points to a valid external destination (e.g. Wikipedia)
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
                            formatted.append({
                                "title": data.get("Heading") or "Reference Source",
                                "url": abs_url,
                                "domain": domain,
                                "source": domain,
                                "published_date": None,
                                "published_at": None,
                                "content": data.get("AbstractText", "")[:400],
                                "score": 0.92
                            })
            except Exception:
                pass

        if formatted:
            return {
                "provider": "duckduckgo",
                "success": True,
                "status": "SEARCH_SUCCESS",
                "query": query,
                "results": formatted[:max_results],
                "attempts": 1
            }
        else:
            return {
                "provider": "duckduckgo",
                "success": False,
                "status": "SEARCH_EMPTY",
                "query": query,
                "results": [],
                "error": "DuckDuckGo returned no usable destination results.",
                "attempts": 1
            }

    def _search_generic_rest(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        if not self.base_url:
            return {
                "provider": "custom_search",
                "success": False,
                "status": "NOT_CONFIGURED",
                "query": query,
                "results": [],
                "error": "No custom search endpoint URL provided.",
                "attempts": 0
            }
        session = self._get_session()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            resp = session.post(self.base_url, json={"query": query, "limit": max_results}, headers=headers, timeout=(3.0, 6.0))
            if resp.status_code == 200:
                data = resp.json()
                raw_list = data.get("results") or data.get("items") or []
                formatted = []
                for item in raw_list[:max_results]:
                    url = self.normalize_url(item.get("url") or item.get("link") or "")
                    if not url:
                        continue
                    domain = "source"
                    try:
                        domain = url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass
                    formatted.append({
                        "title": item.get("title", "Source"),
                        "url": url,
                        "domain": domain,
                        "source": domain,
                        "published_date": item.get("published_date") or item.get("published_at"),
                        "published_at": item.get("published_date") or item.get("published_at"),
                        "content": (item.get("content") or item.get("snippet") or "")[:400],
                        "score": float(item.get("score", 0.9))
                    })
                return {
                    "provider": "custom_search",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": query,
                    "results": formatted,
                    "attempts": 1
                }
            else:
                return {
                    "provider": "custom_search",
                    "success": False,
                    "status": "SEARCH_PROVIDER_ERROR",
                    "status_code": resp.status_code,
                    "query": query,
                    "results": [],
                    "error": f"Custom search endpoint returned {resp.status_code}",
                    "attempts": 1
                }
        except Exception as ex:
            return {
                "provider": "custom_search",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": query,
                "results": [],
                "error": f"Custom search transport error: {str(ex)[:100]}",
                "attempts": 1
            }

    def health_check(self) -> Dict[str, Any]:
        start = time.time()
        if not self.is_available():
            return {
                "provider": self.provider_type or "Alternate Search",
                "configured": False,
                "available": False,
                "status": "UNCONFIGURED",
                "latency_ms": None,
                "masked_key": mask_credential(self.api_key),
                "last_error": "ALTERNATE_SEARCH_PROVIDER or API key not configured in .env"
            }
        
        # Lightweight check
        res = self.search("test", max_results=1)
        latency = round((time.time() - start) * 1000, 2)
        if res.get("success"):
            return {
                "provider": self.provider_type or "Alternate Search",
                "configured": True,
                "available": True,
                "status": "HEALTHY",
                "latency_ms": latency,
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                "last_error": None
            }
        else:
            return {
                "provider": self.provider_type or "Alternate Search",
                "configured": True,
                "available": False,
                "status": "ERROR",
                "latency_ms": latency,
                "masked_key": mask_credential(self.api_key),
                "last_error": res.get("error")
            }
