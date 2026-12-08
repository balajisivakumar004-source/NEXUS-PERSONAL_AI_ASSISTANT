import os
import re
import time
from typing import Dict, Any, Optional, List, Callable

from core.providers import provider_manager
from core.routing.model_registry import ModelRegistry
from core.routing.health_manager import ProviderHealthManager
from core.routing.task_classifier import TaskClassifier
from core.concurrency import cancellation_registry, RequestCanceledException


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
        explicit_provider: Optional[str] = None,
        estimated_fixed_tokens: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Returns a prioritized list of candidate (provider, model, reason) tuples,
        filtered by capabilities and minimum fixed-prompt context headroom.
        """
        # If user/caller explicitly requested a provider
        if explicit_provider and explicit_provider.lower() in ["nvidia", "gemini", "groq", "openrouter", "ollama"]:
            target_p = explicit_provider.lower()
            # Strict capability safety: never route vision-dependent requests to text-only providers (e.g. nvidia)
            if "vision" in required_capabilities and target_p == "nvidia":
                target_p = None
            else:
                models = ModelRegistry.get_provider_models(target_p)
                if required_capabilities:
                    models = [m for m in models if set(required_capabilities).issubset(set(m.get("capabilities", [])))]
                candidates = []
                for m in models:
                    headroom = ModelRegistry.get_effective_input_headroom(target_p, m["model_id"])
                    if estimated_fixed_tokens > 0 and headroom < estimated_fixed_tokens:
                        continue
                    candidates.append({
                        "provider": target_p,
                        "model": m["model_id"],
                        "headroom": headroom,
                        "reason": f"Explicitly requested {target_p}"
                    })
                # Add other providers as fallback (filtered by capabilities)
                fallback_prefs = self.PROVIDER_PREFERENCES.get(task_type, ["gemini", "nvidia", "groq", "openrouter", "ollama"])
                compatible_models = ModelRegistry.get_models_for_capabilities(required_capabilities)
                for fb in fallback_prefs:
                    if fb != target_p:
                        fb_models = [m for m in compatible_models if m["provider"] == fb]
                        if fb_models:
                            headroom = ModelRegistry.get_effective_input_headroom(fb, fb_models[0]["model_id"])
                            if estimated_fixed_tokens > 0 and headroom < estimated_fixed_tokens:
                                continue
                            candidates.append({
                                "provider": fb,
                                "model": fb_models[0]["model_id"],
                                "headroom": headroom,
                                "reason": f"Fallback provider for {task_type}"
                            })
                if candidates:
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
                headroom = ModelRegistry.get_effective_input_headroom(prov, m["model_id"])
                
                # Context capacity eligibility check: skip if fixed prompt alone exceeds model headroom
                if estimated_fixed_tokens > 0 and headroom < estimated_fixed_tokens:
                    continue

                reason = f"Ranked for {task_type} (configured={is_configured}, healthy={is_healthy}, latency={latency}ms, headroom={headroom})"
                candidates.append({
                    "provider": prov,
                    "model": m["model_id"],
                    "is_configured": is_configured,
                    "is_healthy": is_healthy,
                    "latency_ms": latency,
                    "headroom": headroom,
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
        request_id: Optional[str] = None,
        is_canceled_fn: Optional[Callable[[], bool]] = None
    ) -> Dict[str, Any]:
        """
        Executes request with deterministic multi-tier routing, circuit breaker protection,
        time budget bounds, and automatic failure failover.
        Honors explicit operator cancellation without leaking into fallback attempts.
        """
        from core.logger.logger import logger
        from core.research.telemetry import generate_request_id

        req_id = request_id or generate_request_id()
        start_time = time.time()
        timeout_budget = float(os.environ.get("NEXUS_CHAT_TIMEOUT", "20.0"))
        deadline = start_time + timeout_budget

        def _check_canceled() -> bool:
            if is_canceled_fn and is_canceled_fn():
                return True
            if req_id and cancellation_registry.is_canceled(req_id):
                return True
            return False

        # Pre-execution cancellation check
        if _check_canceled():
            logger.info("ROUTER", f"[CHAT CANCEL] Request {req_id} was pre-canceled. Halting execution.")
            return {
                "reply": "Operation halted by operator. Standing by.",
                "task_type": "GENERAL_CHAT",
                "provider": "canceled",
                "model": "canceled",
                "selection_reason": "Request was canceled prior to provider selection",
                "fallback_used": False,
                "tried_providers": [],
                "latency_ms": 0,
                "total_elapsed_sec": round(time.time() - start_time, 3),
                "request_id": req_id,
                "status": "canceled"
            }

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

        # Estimate fixed driving tokens (system instructions + current user query + image reserve)
        sys_inst_text = system_instruction or ""
        sys_inst_tokens = ModelRegistry.estimate_tokens(sys_inst_text)
        user_msg_tokens = ModelRegistry.estimate_tokens(last_user_msg, has_image=has_image)
        fixed_required_tokens = sys_inst_tokens + user_msg_tokens

        # 2. Get prioritized candidates filtered by capabilities and fixed-prompt headroom
        candidates = self.select_best_provider_and_model(
            task_type,
            required_caps,
            speed_priority=speed_priority,
            explicit_provider=explicit_provider,
            estimated_fixed_tokens=fixed_required_tokens
        )

        # 3. Fallback Execution Loop with Circuit Breaker Protection & Candidate-Specific Pruning
        tried_providers = []
        last_error = None
        selected_info = None
        context_overflow_detected_count = 0
        skipped_context_count = 0

        for candidate in candidates:
            # Cancellation check before each provider attempt
            if _check_canceled():
                logger.info("ROUTER", f"[CHAT CANCEL] Request {req_id} canceled before invoking {candidate.get('provider')}. Aborting fallback.")
                return {
                    "reply": "Operation halted by operator. Standing by.",
                    "task_type": task_type,
                    "provider": "canceled",
                    "model": "canceled",
                    "selection_reason": "Request canceled during fallback iteration",
                    "fallback_used": len(tried_providers) > 1,
                    "tried_providers": tried_providers,
                    "latency_ms": 0,
                    "total_elapsed_sec": round(time.time() - start_time, 3),
                    "request_id": req_id,
                    "status": "canceled"
                }

            # Enforce overall time budget
            remaining_time = deadline - time.time()
            if remaining_time <= 0.2:
                logger.warn("ROUTER", f"[ROUTER] Request {req_id} total time budget ({timeout_budget}s) expired. Halting provider loop.")
                break

            prov_name = candidate["provider"]
            model_name = candidate["model"]

            if prov_name in tried_providers:
                continue

            prov_obj = getattr(self.provider_manager, prov_name, None)
            if not prov_obj or not prov_obj.is_available():
                continue

            # Candidate-specific context headroom verification
            cand_headroom = ModelRegistry.get_effective_input_headroom(prov_name, model_name, max_tokens)
            if fixed_required_tokens > cand_headroom:
                logger.info("ROUTER", f"[ROUTER] Skipping {prov_name}:{model_name}: fixed prompt ({fixed_required_tokens} tokens) exceeds safe headroom ({cand_headroom} tokens).")
                skipped_context_count += 1
                continue

            # Dynamic candidate-specific history pruning (tail-preserving FIFO with atomic tool groups)
            available_history_budget = max(0, cand_headroom - fixed_required_tokens)
            budgeted_messages = None
            if messages:
                budgeted_messages = self._prune_history_for_candidate(
                    messages=messages,
                    max_history_budget=available_history_budget,
                    last_user_msg=last_user_msg
                )

            # Atomic circuit breaker check and canary probe lease acquisition
            avail, probe_token, current_gen = self.health_manager.check_and_claim_dispatch(prov_name)
            if not avail:
                logger.log_structured(
                    request_id=req_id,
                    stage="circuit_breaker_skip",
                    provider=prov_name,
                    latency_ms=0.0,
                    status="skipped_circuit_open",
                    attempt=len(tried_providers) + 1,
                    details={"reason": "Provider circuit is OPEN, in cooldown, or another probe is in flight"}
                )
                continue

            tried_providers.append(prov_name)
            exec_start = time.time()
            try:
                reply = prov_obj.generate(
                    prompt=prompt,
                    messages=budgeted_messages if budgeted_messages is not None else messages,
                    system_instruction=system_instruction,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_chunk=on_chunk,
                    model=model_name
                )
                exec_latency_ms = int((time.time() - exec_start) * 1000)

                # Check if request was canceled while provider was executing
                if _check_canceled():
                    if probe_token:
                        self.health_manager.release_probe_lease(prov_name, probe_token)
                    logger.info("ROUTER", f"[CHAT CANCEL] Request {req_id} canceled during {prov_name} execution. Discarding output.")
                    return {
                        "reply": "Operation halted by operator. Standing by.",
                        "task_type": task_type,
                        "provider": "canceled",
                        "model": "canceled",
                        "selection_reason": "Request canceled during execution",
                        "fallback_used": len(tried_providers) > 1,
                        "tried_providers": tried_providers,
                        "latency_ms": exec_latency_ms,
                        "total_elapsed_sec": round(time.time() - start_time, 3),
                        "request_id": req_id,
                        "status": "canceled"
                    }

                # Check if provider returned a known structured error prefix or error state
                is_provider_error = False
                if reply and isinstance(reply, str):
                    clean_reply_lower = reply.strip().lower()
                    known_error_indicators = [
                        "api error",
                        "engine error",
                        "rate limit",
                        "quota exceeded",
                        "resource_exhausted",
                        "connection refused",
                        "connection reset",
                        "unauthorized",
                        "invalid api key",
                        "500 internal",
                        "502 bad gateway",
                        "503 service unavailable",
                        "408 request timeout"
                    ]
                    if any(err_sig in clean_reply_lower for err_sig in known_error_indicators):
                        is_provider_error = True

                if is_provider_error:
                    status_code = None
                    code_match = re.search(r'\b(4\d\d|5\d\d)\b', reply)
                    if code_match:
                        try:
                            status_code = int(code_match.group(1))
                        except Exception:
                            pass

                    # Detect context length overflow from provider error message
                    context_overflow_indicators = [
                        "context_length_exceeded", "maximum context length",
                        "exceeds model context", "contents exceed token limit",
                        "prompt is too long", "exceeds maximum context",
                        "input is too long", "context window"
                    ]
                    if any(sig in clean_reply_lower for sig in context_overflow_indicators):
                        context_overflow_detected_count += 1

                    fail_rec = self.health_manager.record_failure(
                        provider=prov_name,
                        error_msg=reply,
                        status_code=status_code,
                        model=model_name,
                        latency_ms=exec_latency_ms,
                        probe_token=probe_token,
                        generation=current_gen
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
                    self.health_manager.record_success(
                        prov_name, exec_latency_ms, model_name,
                        probe_token=probe_token, generation=current_gen
                    )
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

                # Check if exception was an intentional cancellation
                if _check_canceled() or isinstance(ex, RequestCanceledException) or "cancel" in str(ex).lower():
                    if probe_token:
                        self.health_manager.release_probe_lease(prov_name, probe_token)
                    logger.info("ROUTER", f"[CHAT CANCEL] Request {req_id} aborted via cancellation exception in {prov_name}. Stopping fallback.")
                    return {
                        "reply": "Operation halted by operator. Standing by.",
                        "task_type": task_type,
                        "provider": "canceled",
                        "model": "canceled",
                        "selection_reason": "Cancellation exception caught",
                        "fallback_used": len(tried_providers) > 1,
                        "tried_providers": tried_providers,
                        "latency_ms": exec_latency_ms,
                        "total_elapsed_sec": round(time.time() - start_time, 3),
                        "request_id": req_id,
                        "status": "canceled"
                    }

                fail_rec = self.health_manager.record_failure(
                    provider=prov_name,
                    error_msg=str(ex),
                    model=model_name,
                    latency_ms=exec_latency_ms,
                    probe_token=probe_token,
                    generation=current_gen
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

        # Post-loop cancellation check
        if _check_canceled():
            return {
                "reply": "Operation halted by operator. Standing by.",
                "task_type": task_type,
                "provider": "canceled",
                "model": "canceled",
                "selection_reason": "Request canceled",
                "fallback_used": len(tried_providers) > 1,
                "tried_providers": tried_providers,
                "latency_ms": 0,
                "total_elapsed_sec": round(time.time() - start_time, 3),
                "request_id": req_id,
                "status": "canceled"
            }

        # Truthful diagnostic: check if failure was caused by context overflow across all providers
        if context_overflow_detected_count > 0 or (len(candidates) > 0 and skipped_context_count == len(candidates)):
            logger.log_structured(
                request_id=req_id,
                stage="llm_synthesis_context_overflow",
                provider="offline",
                latency_ms=0.0,
                status="context_overflow",
                attempt=len(tried_providers),
                details={"skipped_context_count": skipped_context_count, "last_error": last_error}
            )
            return {
                "reply": "The conversation context exceeds the maximum capacity of available AI models. Please start a new session or shorten your request.",
                "task_type": task_type,
                "provider": "offline",
                "model": "deterministic",
                "selection_reason": "Context window capacity exceeded across all eligible providers",
                "fallback_used": len(tried_providers) > 1,
                "tried_providers": tried_providers,
                "latency_ms": 0,
                "total_elapsed_sec": round(time.time() - start_time, 3),
                "request_id": req_id,
                "status": "error"
            }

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

    def _prune_history_for_candidate(
        self,
        messages: List[Dict[str, Any]],
        max_history_budget: int,
        last_user_msg: str
    ) -> List[Dict[str, Any]]:
        """
        Dynamically prunes historical dialogue to fit candidate history budget using
        tail-preserving FIFO while keeping tool-call / tool-result groups atomic.
        """
        if not messages:
            return []

        # Find driving user turn
        last_user_idx = None
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "user":
                last_user_idx = i
                break

        if last_user_idx is None:
            history = messages[:-1]
            driving_user_turn = messages[-1] if messages else {"role": "user", "content": last_user_msg}
        else:
            history = [m for idx, m in enumerate(messages) if idx != last_user_idx]
            driving_user_turn = messages[last_user_idx]

        # Group history into atomic message units (binding tool_calls with their tool responses)
        atomic_groups = []
        i = 0
        while i < len(history):
            msg = history[i]
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                group = [msg]
                j = i + 1
                while j < len(history) and history[j].get("role") == "tool":
                    group.append(history[j])
                    j += 1
                atomic_groups.append(group)
                i = j
            elif msg.get("role") == "tool":
                atomic_groups.append([msg])
                i += 1
            else:
                atomic_groups.append([msg])
                i += 1

        # Traverse backward (newest historical groups first)
        included_groups = []
        accumulated_tokens = 0
        for grp in reversed(atomic_groups):
            grp_tokens = sum(ModelRegistry.estimate_message_tokens(m) for m in grp)
            if accumulated_tokens + grp_tokens <= max_history_budget:
                included_groups.insert(0, grp)
                accumulated_tokens += grp_tokens
            else:
                # Tail-preserving FIFO: once budget is exceeded, discard older turns
                break

        # Flatten included groups and append the driving user turn
        pruned_history = [m for grp in included_groups for m in grp]

        # Cap history to at most 10 turns to stay aligned with downstream provider driver windows
        if len(pruned_history) > 10:
            pruned_history = pruned_history[-10:]

        return pruned_history + [driving_user_turn]

    def get_diagnostics(self) -> Dict[str, Any]:
        """
        Returns safe system health and routing diagnostics without exposing keys.
        """
        return {
            "timestamp": int(time.time() * 1000),
            "providers_health": self.health_manager.get_all_health(),
            "registry_models_count": len(ModelRegistry.MODELS),
            "configured_providers": [
                p for p in ["gemini", "nvidia", "groq", "openrouter", "ollama"]
                if getattr(self.provider_manager, p, None) and getattr(self.provider_manager, p).is_available()
            ]
        }


# Singleton instance
model_router = ModelRouter()
