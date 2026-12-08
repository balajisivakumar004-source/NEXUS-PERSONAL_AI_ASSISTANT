import os
import json
import time
import urllib.request
import urllib.error
from typing import Dict, Any, Optional, List, Callable

from core.providers.base import BaseLLMProvider, mask_credential, assert_network_egress_allowed


class OpenRouterProvider(BaseLLMProvider):
    """
    Standardized OpenRouter API Provider for NEXUS.
    Offers access to open-source models, free-tier endpoints, and commercial LLMs.
    """

    DEFAULT_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
    DEFAULT_MODELS = [
        "meta-llama/llama-3.3-70b-instruct",
        "google/gemini-2.0-flash-exp:free",
        "mistralai/mistral-7b-instruct:free",
        "deepseek/deepseek-chat"
    ]

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.model = model or os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct").strip()
        self.last_latency_ms = 0
        self.last_used_model = self.model

    def reload_config(self):
        self.api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.model = os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct").strip()

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 8)

    def get_model(self) -> str:
        return self.model or "meta-llama/llama-3.3-70b-instruct"

    def get_status(self) -> Dict[str, Any]:
        available = self.is_available()
        return {
            "provider": "openrouter",
            "available": available,
            "status": "configured" if available else "unconfigured",
            "model": self.get_model(),
            "last_latency_ms": self.last_latency_ms,
            "api_key_masked": mask_credential(self.api_key)
        }

    def generate(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        on_chunk: Optional[Callable[[str], None]] = None,
        model: Optional[str] = None
    ) -> str:
        assert_network_egress_allowed("OpenRouterProvider")
        if not self.is_available():
            return "OpenRouter API error: OPENROUTER_API_KEY is not configured in .env"

        target_model = model or self.get_model()
        self.last_used_model = target_model

        formatted_messages = []
        if system_instruction:
            formatted_messages.append({"role": "system", "content": system_instruction})

        if messages:
            for m in messages[-10:]:
                role = m.get("role", "user")
                content = m.get("content", "")
                if content:
                    formatted_messages.append({"role": role, "content": content})
        elif prompt:
            formatted_messages.append({"role": "user", "content": prompt})

        payload = {
            "model": target_model,
            "messages": formatted_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": bool(on_chunk)
        }

        req_data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.DEFAULT_BASE_URL,
            data=req_data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "HTTP-Referer": "https://nexus-assistant.local",
                "X-Title": "NEXUS AI Assistant"
            }
        )

        assert_network_egress_allowed("OpenRouterProvider")
        start_t = time.time()
        try:
            if on_chunk:
                accumulated = []
                with urllib.request.urlopen(req, timeout=15) as response:
                    for line in response:
                        line_str = line.decode("utf-8").strip()
                        if line_str.startswith("data: "):
                            data_part = line_str[6:].strip()
                            if data_part == "[DONE]":
                                break
                            try:
                                chunk_json = json.loads(data_part)
                                delta = chunk_json.get("choices", [{}])[0].get("delta", {}).get("content", "")
                                if delta:
                                    accumulated.append(delta)
                                    on_chunk(delta)
                            except Exception:
                                pass
                from core.providers.base import clean_ai_response_text
                self.last_latency_ms = int((time.time() - start_t) * 1000)
                return clean_ai_response_text("".join(accumulated))
            else:
                with urllib.request.urlopen(req, timeout=15) as response:
                    res_body = response.read().decode("utf-8")
                    self.last_latency_ms = int((time.time() - start_t) * 1000)
                    parsed = json.loads(res_body)
                    choices = parsed.get("choices", [])
                    if choices and "message" in choices[0]:
                        from core.providers.base import clean_ai_response_text
                        raw_c = choices[0]["message"].get("content", "")
                        return clean_ai_response_text(raw_c)
                    return ""
        except urllib.error.HTTPError as he:
            self.last_latency_ms = int((time.time() - start_t) * 1000)
            status_code = he.code
            err_text = ""
            try:
                err_text = he.read().decode("utf-8")
            except Exception:
                pass
            return f"OpenRouter API error (HTTP {status_code}): {err_text[:120]}"
        except Exception as e:
            self.last_latency_ms = int((time.time() - start_t) * 1000)
            return f"OpenRouter API error: {str(e)}"

    def health_check(self) -> Dict[str, Any]:
        if not self.is_available():
            return {
                "provider": "openrouter",
                "status": "unconfigured",
                "message": "OPENROUTER_API_KEY not configured in .env",
                "available": False
            }
        return {
            "provider": "openrouter",
            "status": "online",
            "model": self.get_model(),
            "available": True,
            "latency_ms": self.last_latency_ms,
            "key_masked": mask_credential(self.api_key)
        }
