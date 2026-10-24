import os
import re
import time
from typing import Dict, Any, Optional, List, Callable

from core.providers import provider_manager
from core.routing.model_registry import ModelRegistry
from core.routing.health_manager import ProviderHealthManager
from core.routing.task_classifier import TaskClassifier


class ModelRouter:
    """
    Intelligent AI Model & Provider Router for NEXUS.
    Selects the optimal provider based on task classification, required capabilities,
    provider health, latency, free-tier preference, and automatic multi-provider fallback.
    """

    # Defined Provider Preference Order per Task Type
    PROVIDER_PREFERENCES = {
        "GENERAL_CHAT": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "SIMPLE_COMMAND": ["gemini", "groq", "nvidia", "openrouter", "ollama"],
        "CURRENT_INFORMATION": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "RESEARCH": ["gemini", "nvidia", "openrouter", "groq", "ollama"],
        "CODING": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "REASONING": ["gemini", "nvidia", "openrouter", "groq", "ollama"],
        "VISION": ["gemini", "openrouter", "ollama"],
        "SUMMARIZATION": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "TRANSLATION": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "CREATIVE": ["gemini", "nvidia", "groq", "openrouter", "ollama"],
        "PHONE_ACTION": ["groq", "gemini", "nvidia", "openrouter", "ollama"],
        "OFFLINE_TASK": ["ollama"]
    }

    def __init__(self):
        self.health_manager = ProviderHealthManager()
        self.provider_manager = provider_manager

    def select_best_provider_and_model(
        self,
        task_type: str,
        required_capabilities: List[str],
        speed_priority: str = "STANDARD",
        explicit_provider: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Returns a prioritized list of candidate (provider, model, reason) tuples.
        """
        # If user/caller explicitly requested a provider
        if explicit_provider and explicit_provider.lower() in ["nvidia", "gemini", "groq", "openrouter", "ollama"]:
            target_p = explicit_provider.lower()
            models = ModelRegistry.get_provider_models(target_p)
            candidates = []
            for m in models:
                candidates.append({
                    "provider": target_p,
                    "model": m["model_id"],
                    "reason": f"Explicitly requested {target_p}"
                })
            # Add other providers as fallback
            for fb in self.PROVIDER_PREFERENCES.get(task_type, ["nvidia", "gemini", "groq", "openrouter", "ollama"]):
                if fb != target_p:
                    m_id = ModelRegistry.get_default_model(fb)
                    if m_id:
                        candidates.append({
                            "provider": fb,
                            "model": m_id,
                            "reason": f"Fallback provider for {task_type}"
                        })
            return candidates

        preference_order = self.PROVIDER_PREFERENCES.get(task_type, ["gemini", "groq", "openrouter", "ollama"])
        
        # Fast Speed Priority adjustment: prioritize Groq if healthy and supports capabilities
        if speed_priority == "FAST" and "groq" in preference_order and "vision" not in required_capabilities:
            preference_order = ["groq"] + [p for p in preference_order if p != "groq"]

        # Filter candidate models by capabilities
        compatible_models = ModelRegistry.get_models_for_capabilities(required_capabilities)
        
        candidates = []
        for prov in preference_order:
            prov_obj = getattr(self.provider_manager, prov, None)
            is_configured = prov_obj.is_available() if prov_obj else False
            prov_models = [m for m in compatible_models if m["provider"] == prov]
            for m in prov_models:
                is_healthy = self.health_manager.is_healthy(prov) and is_configured
                latency = self.health_manager.get_latency(prov)
                reason = f"Ranked for {task_type} (configured={is_configured}, healthy={is_healthy}, latency={latency}ms)"
                candidates.append({
                    "provider": prov,
                    "model": m["model_id"],
                    "is_configured": is_configured,
                    "is_healthy": is_healthy,
                    "latency_ms": latency,
                    "is_free_tier": m.get("is_free_tier", True),
                    "reason": reason
                })

        # Put configured healthy providers first, followed by configured recovering, then unconfigured
        configured_healthy = [c for c in candidates if c.get("is_configured") and c.get("is_healthy")]
        configured_unhealthy = [c for c in candidates if c.get("is_configured") and not c.get("is_healthy")]
        unconfigured = [c for c in candidates if not c.get("is_configured")]

        return configured_healthy + configured_unhealthy + unconfigured

    def execute_with_fallback(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        on_chunk: Optional[Callable[[str], None]] = None,
        has_image: bool = False,
        is_offline: bool = False,
        explicit_provider: Optional[str] = None,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes request with deterministic multi-tier routing, circuit breaker protection,
        and automatic failure failover.
        """
        from core.logger.logger import logger
        from core.research.telemetry import generate_request_id

        req_id = request_id or generate_request_id()
        start_time = time.time()
        last_user_msg = prompt or ""
        if messages:
            last_user_msg = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), prompt or "")

        # 1. Classify Task & Capabilities
        task_type, required_caps, speed_priority = TaskClassifier.classify(
            last_user_msg,
            history=messages,
            has_image=has_image,
            is_offline=is_offline
        )

        # 2. Get prioritized candidates
        candidates = self.select_best_provider_and_model(
            task_type,
            required_caps,
            speed_priority=speed_priority,
            explicit_provider=explicit_provider
        )

        # 3. Fallback Execution Loop with Circuit Breaker Protection
        tried_providers = []
        last_error = None
        selected_info = None

        for candidate in candidates:
            prov_name = candidate["provider"]
            model_name = candidate["model"]
            
            if prov_name in tried_providers:
                continue

            prov_obj = getattr(self.provider_manager, prov_name, None)
            if not prov_obj or not prov_obj.is_available():
                continue

            # Circuit breaker check: skip if circuit is actively OPEN during cooldown
            if not self.health_manager.is_healthy(prov_name):
                logger.log_structured(
                    request_id=req_id,
                    stage="circuit_breaker_skip",
                    provider=prov_name,
                    latency_ms=0.0,
                    status="skipped_circuit_open",
                    attempt=len(tried_providers) + 1,
                    details={"reason": "Provider circuit is OPEN / in cooldown"}
                )
                continue

            tried_providers.append(prov_name)
            exec_start = time.time()
            try:
                reply = prov_obj.generate(
                    prompt=prompt,
                    messages=messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk,
                    model=model_name
                )
                exec_latency_ms = int((time.time() - exec_start) * 1000)

                # Check if provider returned an error message string
                if reply and any(err_sig in reply.lower() for err_sig in [
                    "api error", "engine error", "rate limit", "quota exceeded", "resource_exhausted",
                    "429", "500", "502", "503", "404", "401", "403", "timeout", "timed out", "unauthorized", "invalid key",
                    "connection refused"
                ]):
                    status_code = None
                    code_match = re.search(r'\b(4\d\d|5\d\d)\b', reply)
                    if code_match:
                        try:
                            status_code = int(code_match.group(1))
                        except Exception:
                            pass
                    fail_rec = self.health_manager.record_failure(
                        provider=prov_name,
                        error_msg=reply,
                        status_code=status_code,
                        model=model_name,
                        latency_ms=exec_latency_ms
                    )
                    last_error = reply
                    logger.log_structured(
                        request_id=req_id,
                        stage="llm_synthesis_failed",
                        provider=prov_name,
                        latency_ms=exec_latency_ms,
                        status="failover",
                        attempt=len(tried_providers),
                        details=fail_rec
                    )
                    continue

                if reply and len(reply.strip()) > 0:
                    self.health_manager.record_success(prov_name, exec_latency_ms, model_name)
                    selected_info = candidate
                    
                    logger.log_structured(
                        request_id=req_id,
                        stage="llm_synthesis",
                        provider=prov_name,
                        latency_ms=exec_latency_ms,
                        status="success",
                        attempt=len(tried_providers),
                        details={"model": model_name, "fallback_used": len(tried_providers) > 1}
                    )

                    return {
                        "reply": reply,
                        "task_type": task_type,
                        "provider": prov_name,
                        "model": model_name,
                        "selection_reason": candidate["reason"],
                        "fallback_used": len(tried_providers) > 1,
                        "tried_providers": tried_providers,
                        "latency_ms": exec_latency_ms,
                        "total_elapsed_sec": round(time.time() - start_time, 3),
                        "request_id": req_id,
                        "status": "success"
                    }

            except Exception as ex:
                exec_latency_ms = int((time.time() - exec_start) * 1000)
                fail_rec = self.health_manager.record_failure(
                    provider=prov_name,
                    error_msg=str(ex),
                    model=model_name,
                    latency_ms=exec_latency_ms
                )
                last_error = str(ex)
                logger.log_structured(
                    request_id=req_id,
                    stage="llm_synthesis_exception",
                    provider=prov_name,
                    latency_ms=exec_latency_ms,
                    status="failover",
                    attempt=len(tried_providers),
                    details=fail_rec
                )
                continue

        # All providers failed or unconfigured -> deterministic offline fallback
        logger.log_structured(
            request_id=req_id,
            stage="llm_synthesis_offline_fallback",
            provider="offline",
            latency_ms=0.0,
            status="offline_fallback",
            attempt=len(tried_providers),
            details={"last_error": last_error, "tried_providers": tried_providers}
        )
        return {
            "reply": "I apologize, but all cloud and local AI providers are currently unavailable or in cooldown. Please check your .env API configuration.",
            "task_type": task_type,
            "provider": "offline",
            "model": "deterministic",
            "selection_reason": f"All candidates failed: {last_error}",
            "fallback_used": True,
            "tried_providers": tried_providers,
            "latency_ms": 0,
            "total_elapsed_sec": round(time.time() - start_time, 3),
            "request_id": req_id,
            "status": "error"
        }

    def get_diagnostics(self) -> Dict[str, Any]:
        """
        Returns safe system health and routing diagnostics without exposing keys.
        """
        return {
            "timestamp": int(time.time() * 1000),
            "providers_health": self.health_manager.get_all_health(),
            "registry_models_count": len(ModelRegistry.MODELS),
            "configured_providers": [
                p for p in ["gemini", "groq", "openrouter", "ollama"]
                if getattr(self.provider_manager, p, None) and getattr(self.provider_manager, p).is_available()
            ]
        }


# Singleton instance
model_router = ModelRouter()
