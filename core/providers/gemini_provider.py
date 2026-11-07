import os
import json
import time
import socket
from typing import Dict, Any, Optional, List, Callable
import requests
from requests.adapters import HTTPAdapter
import urllib3.util.connection as urllib3_conn
from urllib3.util import Retry

# Force IPv4 socket resolution on Windows to avoid 5-second AAAA IPv6 connection timeouts
urllib3_conn.allowed_gai_family = lambda: socket.AF_INET

from core.providers.base import BaseLLMProvider, mask_credential


class GeminiProvider(BaseLLMProvider):
    """
    Centralized Google Gemini Generative Language API Provider with persistent
    HTTP connection pooling and sub-stage latency profiling.
    Base URL: https://generativelanguage.googleapis.com/v1beta
    Endpoint: /models/{model}:generateContent
    """

    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    
    DEFAULT_MODELS_FALLBACK = [
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-1.5-pro"
    ]

    def __init__(self, api_key: Optional[str] = None, default_model: Optional[str] = None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self.configured_model = default_model or os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest").strip()
        self.last_latency_ms: Optional[float] = None
        self.last_profile: Dict[str, float] = {}
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self.last_used_model: Optional[str] = None
        self._session: Optional[requests.Session] = None

    def _get_session(self) -> requests.Session:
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
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = os.environ.get("GEMINI_API_KEY", "").strip()
            
        if default_model is not None:
            self.configured_model = default_model.strip()
        else:
            self.configured_model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest").strip()

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 10)

    def get_model(self) -> str:
        return self.configured_model or "gemini-flash-lite-latest"

    def get_status(self) -> Dict[str, Any]:
        return {
            "provider": "Gemini",
            "configured": self.is_available(),
            "model": self.get_model(),
            "last_used_model": self.last_used_model,
            "masked_key": mask_credential(self.api_key),
            "latency_ms": self.last_latency_ms,
            "profile": self.last_profile,
            "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
            "last_error": self.last_error
        }

    def _get_models_chain(self) -> List[str]:
        primary = self.get_model()
        chain = [primary]
        for m in self.DEFAULT_MODELS_FALLBACK:
            if m != primary and m not in chain:
                chain.append(m)
        return chain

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
        from core.providers.base import assert_network_egress_allowed
        assert_network_egress_allowed("GeminiProvider")

        if not self.is_available():
            err = "Google Gemini API key is not configured in .env"
            self.last_error = err
            return f"Google Gemini API error: {err}"

        t_start = time.perf_counter()
        t_prep_start = time.perf_counter()

        contents = []
        if messages:
            recent_history = messages[-10:] if len(messages) > 10 else messages
            last_role = None
            for msg in recent_history:
                if msg.get('role') == 'system':
                    continue
                raw_text = msg.get('content', '').strip()
                if not raw_text or 'error' in raw_text.lower():
                    continue
                role = "model" if msg.get('role') == 'assistant' else "user"
                if role == last_role:
                    if contents:
                        contents[-1]["parts"][0]["text"] += "\n" + raw_text
                    continue
                contents.append({
                    "role": role,
                    "parts": [{"text": raw_text}]
                })
                last_role = role

            if contents and contents[0]["role"] != "user":
                contents.pop(0)
            if not contents or contents[-1]["role"] != "user":
                last_user_msg = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), prompt or 'Hello')
                contents.append({"role": "user", "parts": [{"text": last_user_msg}]})
        elif prompt:
            contents = [{
                "role": "user",
                "parts": [{"text": prompt}]
            }]
        else:
            return "No prompt provided."

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens
            }
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        prep_ms = round((time.perf_counter() - t_prep_start) * 1000, 2)
        target_model = model or self.get_model()
        req_timeout = (
            float(os.environ.get("NEXUS_GEMINI_CONNECT_TIMEOUT", "10.0")),
            float(os.environ.get("NEXUS_GEMINI_READ_TIMEOUT", "20.0"))
        )
        max_retries = int(os.environ.get("NEXUS_GEMINI_RETRIES", "1"))
        session = self._get_session()
        url = f"{self.BASE_URL}/models/{target_model}:generateContent?key={self.api_key}"
        last_exception = None

        from core.logger.logger import logger
        from core.research.telemetry import get_current_trace

        prompt_str = prompt or (messages[-1].get("content", "") if messages else "")
        prompt_chars = len(prompt_str)
        sys_instruction_chars = len(system_instruction or "")

        for attempt in range(max_retries + 1):
            t_req_start = time.perf_counter()
            trace = get_current_trace()
            req_id = trace.request_id if trace is not None else f"gemini-{int(time.time()*1000)}"
            if trace is not None:
                trace.gemini_calls += 1
                trace.gemini_real = True

            logger.log_structured(
                request_id=req_id,
                stage="gemini.request.started",
                provider="gemini",
                latency_ms=0.0,
                status="started",
                attempt=attempt + 1,
                details={
                    "model": target_model,
                    "prompt_chars": prompt_chars,
                    "system_prompt_chars": sys_instruction_chars,
                    "max_tokens": max_tokens,
                    "gemini_attempt": attempt + 1
                }
            )

            try:
                logger.log_structured(
                    request_id=req_id,
                    stage="gemini.request.sent",
                    provider="gemini",
                    latency_ms=0.0,
                    status="sent",
                    attempt=attempt + 1,
                    details={"model": target_model}
                )

                res = session.post(
                    url,
                    json=payload,
                    headers={'Content-Type': 'application/json'},
                    timeout=req_timeout,
                    stream=False
                )
                ttfb_ms = round((time.perf_counter() - t_req_start) * 1000, 2)

                logger.log_structured(
                    request_id=req_id,
                    stage="gemini.first_byte",
                    provider="gemini",
                    latency_ms=ttfb_ms,
                    status="ttfb",
                    attempt=attempt + 1,
                    details={"ttfb_ms": ttfb_ms, "status_code": res.status_code}
                )

                body = res.json()
                req_elapsed_ms = round((time.perf_counter() - t_req_start) * 1000, 2)
                
                if res.status_code == 200:
                    t_parse_start = time.perf_counter()
                    candidates = body.get('candidates', [])
                    if candidates:
                        parts = candidates[0].get('content', {}).get('parts', [])
                        text = "".join([p.get('text', '') for p in parts if 'text' in p])
                        if on_chunk and text:
                            on_chunk(text)
                        if text.strip():
                            parse_ms = round((time.perf_counter() - t_parse_start) * 1000, 2)
                            total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                            self.last_latency_ms = total_ms
                            self.last_profile = {
                                "prep_ms": prep_ms,
                                "ttfb_ms": ttfb_ms,
                                "api_network_ms": req_elapsed_ms,
                                "parse_ms": parse_ms,
                                "total_ms": total_ms
                            }
                            self.last_success_time = time.time()
                            self.last_used_model = target_model
                            self.last_error = None

                            logger.log_structured(
                                request_id=req_id,
                                stage="gemini.response.completed",
                                provider="gemini",
                                latency_ms=total_ms,
                                status="success",
                                attempt=attempt + 1,
                                details={
                                    "ttfb_ms": ttfb_ms,
                                    "total_latency_ms": total_ms,
                                    "api_network_ms": req_elapsed_ms,
                                    "prompt_chars": prompt_chars,
                                    "system_prompt_chars": sys_instruction_chars,
                                    "response_chars": len(text.strip()),
                                    "model": target_model,
                                    "gemini_attempt": attempt + 1
                                }
                            )
                            from core.providers.base import clean_ai_response_text
                            return clean_ai_response_text(text)
                elif res.status_code in [400, 401, 403]:
                    self.last_error = f"Authentication / Request error (HTTP {res.status_code}): {res.text[:150]}"
                    break
                elif res.status_code in [429, 500, 502, 503, 504]:
                    self.last_error = f"Transient error (HTTP {res.status_code}): {res.text[:150]}"
                    if attempt < max_retries:
                        time.sleep(0.3)
                        continue
                    break
                else:
                    last_exception = f"HTTP {res.status_code}: {res.text[:150]}"
                    if attempt < max_retries:
                        time.sleep(0.3)
                        continue
                    break
            except requests.exceptions.Timeout:
                self.last_error = f"Request timed out after {req_timeout[1]}s."
                if attempt < max_retries:
                    time.sleep(0.3)
                    continue
                break
            except requests.exceptions.RequestException as e:
                last_exception = str(e)
                err_str = str(e)
                if "11001" in err_str or "getaddrinfo failed" in err_str or "Name or service not known" in err_str:
                    self.last_error = "DNS resolution failure / No internet connection."
                    return "I couldn't reach Google's servers. Please check your internet connection and try again. 😊"
                elif "timed out" in err_str.lower():
                    self.last_error = f"Request timed out after {req_timeout[1]}s."
                    if attempt < max_retries:
                        time.sleep(0.3)
                        continue
                    break
                if attempt < max_retries:
                    time.sleep(0.3)
                    continue
                break
            except Exception as e:
                last_exception = str(e)
                break

        self.last_error = self.last_error or str(last_exception) or "Unable to generate response from Gemini API."
        return f"Google Gemini API error: {self.last_error}"

    def generate_vision(
        self,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        prompt: Optional[str] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 2048,
        temperature: float = 0.2
    ) -> Optional[str]:
        from core.providers.base import assert_network_egress_allowed
        assert_network_egress_allowed("GeminiProvider")

        if not self.is_available():
            return None

        import base64
        b64_data = base64.b64encode(image_bytes).decode('utf-8')
        user_parts: List[Dict[str, Any]] = [
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": b64_data
                }
            }
        ]
        if prompt:
            user_parts.append({"text": prompt})
        else:
            user_parts.append({"text": "Extract and transcribe all text from this image precisely."})

        payload: Dict[str, Any] = {
            "contents": [{
                "role": "user",
                "parts": user_parts
            }],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens
            }
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        start_time = time.time()
        session = self._get_session()

        for model in self._get_models_chain():
            url = f"{self.BASE_URL}/models/{model}:generateContent?key={self.api_key}"
            try:
                res = session.post(
                    url,
                    json=payload,
                    headers={'Content-Type': 'application/json'},
                    timeout=25
                )
                if res.status_code == 200:
                    body = res.json()
                    candidates = body.get('candidates', [])
                    if candidates:
                        parts = candidates[0].get('content', {}).get('parts', [])
                        text = "".join([p.get('text', '') for p in parts if 'text' in p])
                        if text.strip():
                            self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                            self.last_success_time = time.time()
                            self.last_used_model = model
                            return text.strip()
            except Exception as e:
                self.last_error = str(e)
                continue

        return None

    def health_check(self) -> Dict[str, Any]:
        start = time.time()
        if not self.is_available():
            return {
                "provider": "Gemini",
                "status": "UNCONFIGURED",
                "model": self.get_model(),
                "latency_ms": None,
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": None,
                "last_error": "GEMINI_API_KEY is not set or empty in .env"
            }

        try:
            model = self.get_model()
            url = f"{self.BASE_URL}/models/{model}?key={self.api_key}"
            session = self._get_session()
            res = session.get(url, timeout=(3.0, 8.0))
            latency = round((time.time() - start) * 1000, 2)
            if res.status_code == 200:
                self.last_latency_ms = latency
                self.last_success_time = time.time()
                return {
                    "provider": "Gemini",
                    "status": "HEALTHY",
                    "model": model,
                    "latency_ms": latency,
                    "masked_key": mask_credential(self.api_key),
                    "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)),
                    "last_error": None
                }
            else:
                return {
                    "provider": "Gemini",
                    "status": "ERROR",
                    "model": model,
                    "latency_ms": latency,
                    "masked_key": mask_credential(self.api_key),
                    "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                    "last_error": f"HTTP {res.status_code}: {res.text[:100]}"
                }
        except Exception as e:
            self.last_error = str(e)
            return {
                "provider": "Gemini",
                "status": "ERROR",
                "model": self.get_model(),
                "latency_ms": round((time.time() - start) * 1000, 2),
                "masked_key": mask_credential(self.api_key),
                "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
                "last_error": str(e)
            }
