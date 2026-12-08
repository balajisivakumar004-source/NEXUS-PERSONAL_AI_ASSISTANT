import os
import json
import time
from typing import Dict, Any, Optional, List, Callable

from core.providers.nvidia_provider import NvidiaProvider, nvidia_provider
from core.providers.gemini_provider import GeminiProvider
from core.providers.groq_provider import GroqProvider
from core.providers.openrouter_provider import OpenRouterProvider
from core.providers.ollama_provider import OllamaProvider
from core.providers.tavily_provider import TavilyProvider
from core.providers.serper_provider import SerperProvider
from core.providers.brave_provider import BraveProvider
from core.providers.duckduckgo_provider import DuckDuckGoProvider
from core.providers.searxng_provider import SearxNGProvider, searxng_provider
from core.providers.alternate_search_provider import AlternateSearchProvider
from core.providers.maps_provider import GoogleMapsProvider
from core.providers.search_router import SearchProviderRouter, search_provider_router


class APIProviderManager:
    """
    Centralized Provider Registry & Routing Manager for NEXUS.
    Coordinates NVIDIA NIM, Gemini, Groq, OpenRouter, Ollama, SearXNG, Tavily, Serper, Brave, DuckDuckGo, and Google Maps providers.
    """

    def __init__(self):
        from core.config.test_isolation import assert_no_live_provider_bypass

        assert_no_live_provider_bypass()
        self._load_env_file()
        self.nvidia = NvidiaProvider()
        self.gemini = GeminiProvider()
        self.groq = GroqProvider()
        self.openrouter = OpenRouterProvider()
        self.ollama = OllamaProvider()
        # Local zero-cost SearXNG provider
        self.searxng = SearxNGProvider()
        self.tavily = TavilyProvider()
        self.serper = SerperProvider()
        self.brave = BraveProvider()
        self.duckduckgo = DuckDuckGoProvider()
        self._alternate_search = AlternateSearchProvider()
        self.search_router = SearchProviderRouter(
            tavily=self.tavily,
            serper=self.serper,
            brave=self.brave,
            duckduckgo=self.duckduckgo,
            searxng=self.searxng
        )
        self.maps = GoogleMapsProvider()

    @property
    def alternate_search(self):
        return self._alternate_search

    @alternate_search.setter
    def alternate_search(self, value):
        self._alternate_search = value

    def search_web(self, query: str, max_results: int = 6, bypass_cache: bool = False, request_id: Optional[str] = None, on_progress: Optional[Any] = None) -> Dict[str, Any]:
        """
        Executes parallel multi-search across available search engines (Tavily, Serper, Brave, DuckDuckGo)
        with bounded timeouts, deduplication, and ranking.
        """
        return self.search_router.search(query=query, max_results=max_results, bypass_cache=bypass_cache, request_id=request_id, on_progress=on_progress)

    def _load_env_file(self):
        from core.config.test_isolation import assert_no_live_provider_bypass, is_test_mode

        assert_no_live_provider_bypass()
        if is_test_mode():
            return
        env_file = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../.env'))
        if os.path.exists(env_file):
            try:
                with open(env_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#') and '=' in line:
                            k, v = line.split('=', 1)
                            key = k.strip()
                            val = v.strip()
                            if key not in os.environ or not os.environ[key]:
                                os.environ[key] = val
            except Exception as e:
                print(f"[APIProviderManager] Notice loading .env: {e}")

    def reload_all(self):
        from core.config.test_isolation import assert_no_live_provider_bypass

        assert_no_live_provider_bypass()
        self._load_env_file()
        self.nvidia.reload_config()
        self.gemini.reload_config()
        self.groq.reload_config()
        self.openrouter.reload_config()
        self.ollama.reload_config()
        self.searxng.reload_config()
        self.tavily.reload_config()
        self.serper.reload_config()
        self.brave.reload_config()
        self.duckduckgo.reload_config()
        self.alternate_search.reload_config()
        self.search_router.reload_config()
        self.maps.reload_config()

    def generate_with_fallback(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        on_chunk: Optional[Callable[[str], None]] = None,
        enable_tavily: bool = True
    ) -> Dict[str, Any]:
        """
        Standardized Fallback Flow (Option 4A: Gemini Primary, NVIDIA NIM Secondary):
        1. Try Gemini Provider if available.
        2. Try NVIDIA NIM Provider if available.
        3. Try Groq Provider if available.
        4. Try OpenRouter Provider if available.
        5. Try Ollama Provider.
        6. If none available -> Return fallback notification.
        """
        last_user_msg = prompt or ""
        if messages:
            last_user_msg = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), prompt or '')

        # 1. Try Gemini (Primary under Option 4A)
        if self.gemini.is_available():
            try:
                res = self.gemini.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk
                )
                if res and not res.startswith("Google Gemini API error:"):
                    return {"provider": "gemini", "reply": res, "fallback_used": False}
            except Exception:
                pass

        # 2. Try NVIDIA NIM (Secondary Fallback under Option 4A)
        if self.nvidia.is_available():
            try:
                res = self.nvidia.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk
                )
                if res and not res.startswith("NVIDIA API error:"):
                    return {"provider": "nvidia", "reply": res, "fallback_used": True}
            except Exception:
                pass

        # 3. Try Groq
        if self.groq.is_available():
            try:
                res = self.groq.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk
                )
                if res and not res.startswith("Groq API error:"):
                    return {"provider": "groq", "reply": res, "fallback_used": True}
            except Exception:
                pass

        # 4. Try OpenRouter
        if self.openrouter.is_available():
            try:
                res = self.openrouter.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk
                )
                if res and not res.startswith("OpenRouter API error:"):
                    return {"provider": "openrouter", "reply": res, "fallback_used": True}
            except Exception:
                pass

        # 5. Try Ollama Local Engine
        if self.ollama.is_available():
            try:
                res = self.ollama.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk
                )
                if res and not res.startswith("Ollama engine error:"):
                    return {"provider": "ollama", "reply": res, "fallback_used": True}
            except Exception:
                pass

        return {
            "provider": "offline",
            "reply": "Live web search and AI generation are temporarily unavailable.",
            "fallback_used": True
        }

    def close(self):
        """Close any open provider connections/sessions."""
        if hasattr(self.nvidia, "close"):
            self.nvidia.close()
        if hasattr(self.searxng, "close"):
            self.searxng.close()
        if hasattr(self.alternate_search, "close"):
            self.alternate_search.close()
        if hasattr(self.search_router, "close"):
            self.search_router.close()


provider_manager = APIProviderManager()
