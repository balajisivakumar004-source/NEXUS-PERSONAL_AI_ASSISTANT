import os
import json
import time
from typing import Dict, Any, Optional, List, Callable
from core.providers.base import BaseLLMProvider, assert_network_egress_allowed


class OllamaProvider(BaseLLMProvider):
    """
    Local / Offline AI Engine Provider using Ollama.
    Base URL: http://{OLLAMA_HOST}:{OLLAMA_PORT} (default: http://127.0.0.1:11434)
    Endpoint: /api/chat
    """

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        model: Optional[str] = None
    ):
        self.host = host or os.environ.get("OLLAMA_HOST", "127.0.0.1").strip()
        self.port = port or int(os.environ.get("OLLAMA_PORT", "11434"))
        self.model = model or os.environ.get("OLLAMA_MODEL", "llama3.2:latest").strip()
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self.is_online_cached: bool = False
        self._session = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _get_session(self):
        if self._session is None:
            import requests
            from requests.adapters import HTTPAdapter
            session = requests.Session()
            adapter = HTTPAdapter(pool_connections=5, pool_maxsize=5)
            session.mount("http://", adapter)
            session.mount("https://", adapter)
            self._session = session
        return self._session

    def _reset_session(self):
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    def reload_config(self, host: Optional[str] = None, port: Optional[int] = None, model: Optional[str] = None):
        self._reset_session()
        if host is not None:
            self.host = host.strip()
        else:
            self.host = os.environ.get("OLLAMA_HOST", "127.0.0.1").strip()
            
        if port is not None:
            self.port = int(port)
        else:
            self.port = int(os.environ.get("OLLAMA_PORT", "11434"))
            
        if model is not None:
            self.model = model.strip()
        else:
            self.model = os.environ.get("OLLAMA_MODEL", "llama3.2:latest").strip()

    def is_available(self) -> bool:
        assert_network_egress_allowed("OllamaProvider")
        try:
            session = self._get_session()
            res = session.get(f"{self.base_url}/", timeout=1.5)
            self.is_online_cached = (res.status_code == 200)
            return self.is_online_cached
        except Exception:
            self.is_online_cached = False
            return False

    def get_model(self) -> str:
        return self.model or "llama3.2:latest"

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": "Ollama",
            "host": self.host,
            "port": self.port,
            "model": self.get_model(),
            "online": self.is_online_cached,
            "latency_ms": self.last_latency_ms,
            "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
            "last_error": self.last_error
        }

    def generate(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 120,
        temperature: float = 0.3,
        on_chunk: Optional[Callable[[str], None]] = None,
        model: Optional[str] = None
    ) -> str:
        ollama_messages = []
        if system_instruction:
            ollama_messages.append({"role": "system", "content": system_instruction})

        if messages:
            for m in messages[-8:]:
                role = m.get('role', 'user')
                content = m.get('content', '')
                if content and not content.startswith("Ollama engine error"):
                    ollama_messages.append({"role": role, "content": content})
        elif prompt:
            ollama_messages.append({"role": "user", "content": prompt})

        if not any(m.get("role") == "user" for m in ollama_messages):
            last_msg = prompt or "Hello"
            ollama_messages.append({"role": "user", "content": last_msg})

        payload = {
            "model": model or self.get_model(),
            "messages": ollama_messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": 1024
            }
        }

        assert_network_egress_allowed("OllamaProvider")
        url = f"{self.base_url}/api/chat"
        start_time = time.time()

        try:
            req_timeout = float(os.environ.get("NEXUS_OLLAMA_TIMEOUT", "6.0"))
            session = self._get_session()
            res = session.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=req_timeout)
            if res.status_code == 200:
                body = res.json()
                from core.providers.base import clean_ai_response_text
                raw_text = body.get("message", {}).get("content", "") or body.get("response", "")
                text = clean_ai_response_text(raw_text)
                if on_chunk and text:
                    on_chunk(text)
                elapsed_ms = round((time.time() - start_time) * 1000, 2)
                self.last_latency_ms = elapsed_ms
                self.last_success_time = time.time()
                self.last_error = None
                self.is_online_cached = True
                return text.strip()
            else:
                self.last_error = f"Ollama HTTP {res.status_code}: {res.text}"
                return f"Ollama engine error: {self.last_error}"
        except Exception as e:
            self.last_error = str(e)
            self.is_online_cached = False
            return f"Ollama engine error: {self.last_error}"

    def health_check(self) -> Dict[str, Any]:
        assert_network_egress_allowed("OllamaProvider")
        start = time.time()
        try:
            session = self._get_session()
            res = session.get(f"{self.base_url}/", timeout=2)
            latency = round((time.time() - start) * 1000, 2)
            if res.status_code == 200:
                self.last_latency_ms = latency
                self.last_success_time = time.time()
                self.is_online_cached = True
                return {
                    "provider": "Ollama",
                    "status": "HEALTHY",
                    "endpoint": self.base_url,
                    "model": self.get_model(),
                    "latency_ms": latency,
                    "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)),
                    "last_error": None
                }
            else:
                self.is_online_cached = False
                self.last_error = f"HTTP {res.status_code}"
                return {
                    "provider": "Ollama",
                    "status": "OFFLINE",
                    "endpoint": self.base_url,
                    "model": self.get_model(),
                    "latency_ms": latency,
                    "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                    "last_error": self.last_error
                }
        except Exception as e:
            self.is_online_cached = False
            self.last_error = str(e)
            return {
                "provider": "Ollama",
                "status": "OFFLINE",
                "endpoint": self.base_url,
                "model": self.get_model(),
                "latency_ms": round((time.time() - start) * 1000, 2),
                "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                "last_error": str(e)
            }
