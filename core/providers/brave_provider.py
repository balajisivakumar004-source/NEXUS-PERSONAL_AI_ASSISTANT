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


class BraveProvider(BaseSearchProvider):
    """
    Brave Search API Provider for NEXUS.
    Endpoint: https://api.search.brave.com/res/v1/web/search
    Environment variable: BRAVE_SEARCH_API_KEY (or BRAVE_API_KEY)
    """

    ENDPOINT = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = (api_key or os.environ.get("BRAVE_SEARCH_API_KEY", "") or os.environ.get("BRAVE_API_KEY", "")).strip()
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

    def reload_config(self, api_key: Optional[str] = None):
        with self._lock:
            if api_key is not None:
                self.api_key = api_key.strip()
            else:
                self.api_key = (os.environ.get("BRAVE_SEARCH_API_KEY", "") or os.environ.get("BRAVE_API_KEY", "")).strip()

            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 5)

    def health_check(self) -> Dict[str, Any]:
        if not self.is_available():
            return {"status": "unconfigured", "message": "BRAVE_SEARCH_API_KEY not configured"}
        return {"status": "configured", "provider": "brave"}

    @staticmethod
    def normalize_url(url: str) -> str:
        if not url:
            return ""
        url = url.split("#")[0]
        url = re.sub(r'([?&])(utm_[^&=]+|fbclid|gclid|ref|source)=[^&]*(&)?', r'\1', url)
        url = url.rstrip('?&')
        return url.rstrip('/')

    def search_web(self, query: str, max_results: int = 4) -> Dict[str, Any]:
        return self.search(query=query, max_results=max_results)

    def search(self, query: str, max_results: int = 4, timeout: Optional[float] = None, **kwargs) -> Dict[str, Any]:
        assert_network_egress_allowed("BraveProvider")
        t_start = time.perf_counter()
        clean_query = query.strip()

        if not self.is_available():
            return {
                "provider": "brave",
                "success": False,
                "status": "NOT_CONFIGURED",
                "query": clean_query,
                "results": [],
                "error": "BRAVE_SEARCH_API_KEY is not configured.",
                "latency_ms": 0.0,
                "attempts": 0
            }

        session = self._get_session()
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": self.api_key
        }
        params = {
            "q": clean_query,
            "count": max_results
        }

        req_timeout = timeout or float(os.environ.get("SEARCH_PROVIDER_TIMEOUT", "5.0"))
        connect_timeout = min(2.0, req_timeout)

        try:
            resp = session.get(
                self.ENDPOINT,
                headers=headers,
                params=params,
                timeout=(connect_timeout, req_timeout)
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)

            if resp.status_code == 200:
                data = resp.json()
                web_results = data.get("web", {}).get("results", [])
                formatted = []
                seen_urls = set()

                for item in web_results[:max_results]:
                    url = self.normalize_url(item.get("url", ""))
                    if not url or url.lower() in seen_urls:
                        continue
                    seen_urls.add(url.lower())

                    domain = "source"
                    try:
                        domain = url.split('/')[2].replace('www.', '')
                    except Exception:
                        pass

                    snippet = (item.get("description") or "").strip()[:400]
                    title = (item.get("title") or "Source").strip()

                    formatted.append({
                        "title": title,
                        "url": url,
                        "snippet": snippet,
                        "content": snippet,
                        "source": domain,
                        "domain": domain,
                        "published_date": item.get("age") or item.get("page_age"),
                        "published_at": item.get("age") or item.get("page_age"),
                        "score": 0.95
                    })

                self.last_latency_ms = elapsed_ms
                self.last_success_time = time.time()
                self.last_error = None
                print(f"[SEARCH] Brave: success {elapsed_sec}s")

                return {
                    "provider": "brave",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": clean_query,
                    "results": formatted,
                    "latency_ms": elapsed_ms,
                    "attempts": 1
                }
            elif resp.status_code == 429:
                self.last_error = "Brave rate limit exceeded"
                print(f"[SEARCH] Brave: rate limited ({elapsed_sec}s)")
                return {
                    "provider": "brave",
                    "success": False,
                    "status": "RATE_LIMITED",
                    "status_code": 429,
                    "query": clean_query,
                    "results": [],
                    "error": "Brave search rate limit exceeded.",
                    "latency_ms": elapsed_ms,
                    "attempts": 1
                }
            else:
                self.last_error = f"Brave HTTP {resp.status_code}"
                print(f"[SEARCH] Brave: failed HTTP {resp.status_code} ({elapsed_sec}s)")
                return {
                    "provider": "brave",
                    "success": False,
                    "status": "SEARCH_PROVIDER_ERROR",
                    "status_code": resp.status_code,
                    "query": clean_query,
                    "results": [],
                    "error": f"Brave returned status {resp.status_code}",
                    "latency_ms": elapsed_ms,
                    "attempts": 1
                }

        except requests.exceptions.Timeout:
            elapsed_sec = round((time.perf_counter() - t_start), 2)
            self.last_error = f"Brave timed out after {req_timeout}s"
            print(f"[SEARCH] Brave: timeout {elapsed_sec}s")
            return {
                "provider": "brave",
                "success": False,
                "status": "SEARCH_TIMEOUT",
                "query": clean_query,
                "results": [],
                "error": f"Brave timed out after {req_timeout}s",
                "latency_ms": round((time.perf_counter() - t_start) * 1000, 2),
                "attempts": 1
            }

        except Exception as ex:
            elapsed_sec = round((time.perf_counter() - t_start), 2)
            self.last_error = str(ex)
            print(f"[SEARCH] Brave: error {str(ex)[:60]} ({elapsed_sec}s)")
            return {
                "provider": "brave",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "error": f"Brave error: {str(ex)[:100]}",
                "latency_ms": round((time.perf_counter() - t_start) * 1000, 2),
                "attempts": 1
            }


brave_provider = BraveProvider()
