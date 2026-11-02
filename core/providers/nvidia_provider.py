import os
import re
import json
import time
import threading
from typing import Dict, Any, Optional, List, Callable
import requests
from requests.adapters import HTTPAdapter

from core.providers.base import BaseLLMProvider, mask_credential
from core.logger.logger import logger


class NvidiaProvider(BaseLLMProvider):
    """
    Centralized NVIDIA NIM API Provider for NEXUS.
    Base URL: https://integrate.api.nvidia.com/v1
    Endpoint: /chat/completions
    Default Model: nvidia/nemotron-3-super-120b-a12b
    Environment Variable: NVIDIA_API_KEY
    """

    BASE_URL = "https://integrate.api.nvidia.com/v1"
    DEFAULT_MODEL = "nvidia/nemotron-3-super-120b-a12b"

    def __init__(self, api_key: Optional[str] = None, default_model: Optional[str] = None):
        self.api_key = (api_key or os.environ.get("NVIDIA_API_KEY", "")).strip()
        self.configured_model = (default_model or os.environ.get("NVIDIA_MODEL", self.DEFAULT_MODEL)).strip()
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self.last_used_model: Optional[str] = None
        self._session: Optional[requests.Session] = None
        self._lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        if self._session is None:
            with self._lock:
                if self._session is None:
                    session = requests.Session()
                    adapter = HTTPAdapter(
                        pool_connections=10,
                        pool_maxsize=10,
                        pool_block=False
                    )
                    session.mount("https://", adapter)
                    session.mount("http://", adapter)
                    self._session = session
        return self._session

    def reload_config(self, api_key: Optional[str] = None, default_model: Optional[str] = None):
        with self._lock:
            if api_key is not None:
                self.api_key = api_key.strip()
            else:
                self.api_key = os.environ.get("NVIDIA_API_KEY", "").strip()

            if default_model is not None:
                self.configured_model = default_model.strip()
            else:
                self.configured_model = os.environ.get("NVIDIA_MODEL", self.DEFAULT_MODEL).strip()

            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 10)

    def get_model(self) -> str:
        return self.configured_model or self.DEFAULT_MODEL

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": "NVIDIA",
            "configured": self.is_available(),
            "model": self.get_model(),
            "last_used_model": self.last_used_model,
            "masked_key": mask_credential(self.api_key),
            "latency_ms": self.last_latency_ms,
            "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
            "last_error": self.last_error
        }

    def health_check(self) -> Dict[str, Any]:
        if not self.is_available():
            return {"status": "unhealthy", "message": "NVIDIA_API_KEY not configured"}
        return {"status": "healthy", "model": self.get_model()}

    @staticmethod
    def _clean_response_text(text: str) -> str:
        """Strips internal thought tags or raw model reasoning markers if present."""
        from core.providers.base import clean_ai_response_text
        return clean_ai_response_text(text)

    def generate(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 512,
        temperature: float = 0.2,
        on_chunk: Optional[Callable[[str], None]] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None
    ) -> str:
        """
        Executes text generation via NVIDIA NIM with strict timeout and connection pooling.
        """
        from core.providers.base import assert_network_egress_allowed
        assert_network_egress_allowed("NvidiaProvider")

        t_start = time.perf_counter()

        if not self.is_available():
            err = "NVIDIA API key is not configured in .env"
            self.last_error = err
            return f"NVIDIA API error: {err}"

        target_model = model or self.get_model()
        formatted_messages: List[Dict[str, str]] = []

        if system_instruction:
            formatted_messages.append({"role": "system", "content": system_instruction.strip()})

        if messages:
            for msg in messages[-10:]:
                role = msg.get("role", "user")
                content = (msg.get("content") or "").strip()
                if not content or "error" in content.lower():
                    continue
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                formatted_messages.append({"role": role, "content": content})
        elif prompt:
            formatted_messages.append({"role": "user", "content": prompt.strip()})
        else:
            return "No prompt provided."

        payload = {
            "model": target_model,
            "messages": formatted_messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }

        req_timeout = timeout or float(os.environ.get("NEXUS_NVIDIA_TIMEOUT", "6.5"))
        connect_timeout = min(2.5, req_timeout)
        session = self._get_session()
        url = f"{self.BASE_URL}/chat/completions"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        try:
            res = session.post(
                url,
                json=payload,
                headers=headers,
                timeout=(connect_timeout, req_timeout)
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            elapsed_sec = round(elapsed_ms / 1000, 2)

            if res.status_code == 200:
                body = res.json()
                choices = body.get("choices", [])
                if choices:
                    raw_text = choices[0].get("message", {}).get("content", "")
                    clean_text = self._clean_response_text(raw_text)
                    if on_chunk and clean_text:
                        on_chunk(clean_text)

                    self.last_latency_ms = elapsed_ms
                    self.last_success_time = time.time()
                    self.last_used_model = target_model
                    self.last_error = None
                    print(f"[AI] NVIDIA NIM: success {elapsed_sec}s")
                    return clean_text
                else:
                    self.last_error = "NVIDIA NIM returned empty choices list."
                    print(f"[AI] NVIDIA NIM: empty response ({elapsed_sec}s)")
                    return "NVIDIA API error: empty choices list"
            else:
                self.last_error = f"NVIDIA NIM HTTP {res.status_code}: {res.text[:120]}"
                print(f"[AI] NVIDIA NIM: failed HTTP {res.status_code} ({elapsed_sec}s)")
                return f"NVIDIA API error: HTTP {res.status_code}"

        except requests.exceptions.Timeout:
            elapsed_sec = round((time.perf_counter() - t_start), 2)
            self.last_error = f"NVIDIA NIM timed out after {req_timeout}s"
            print(f"[AI] NVIDIA NIM: timeout {elapsed_sec}s")
            return f"NVIDIA API error: request timed out after {req_timeout}s"

        except Exception as ex:
            elapsed_sec = round((time.perf_counter() - t_start), 2)
            self.last_error = f"NVIDIA NIM error: {str(ex)[:120]}"
            print(f"[AI] NVIDIA NIM: failed {str(ex)[:60]} ({elapsed_sec}s)")
            return f"NVIDIA API error: {str(ex)[:120]}"


nvidia_provider = NvidiaProvider()
