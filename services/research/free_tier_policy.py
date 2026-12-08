"""
NEXUS Research Free-Tier Policy Enforcement Layer
================================================
Central policy module for strict FREE_ONLY_MODE enforcement.

When FREE_ONLY_MODE=true:
- Deny-by-default architecture for all research provider and model routes.
- Refuses any provider, model, or grounding route not explicitly verified as free.
- Blocks Gemini Google Search grounding (paid feature).
- Blocks paid OpenRouter model IDs (allows only models ending with :free or in explicit allowlist).
- Skips providers reporting 402 / insufficient_balance / payment_required / billing_required.
- Never exposes keys or billing internals in telemetry or logs.
"""

import os
import re
import logging
from typing import Dict, Any, Optional, Set, List, Tuple

if os.environ.get("NEXUS_TEST_MODE") != "1":
    from dotenv import load_dotenv
    load_dotenv()

logger = logging.getLogger("nexus.research.free_tier_policy")


def is_free_mode_enabled() -> bool:
    """
    Checks if FREE_ONLY_MODE is enabled.
    Defaults to True for Research unless explicitly configured as false.
    """
    val = os.environ.get("FREE_ONLY_MODE", "true").strip().lower()
    return val in ("true", "1", "yes", "on")


# =====================================================================
# ALLOWLISTS (DENY-BY-DEFAULT)
# =====================================================================

# Verified Free Gemini Model IDs (plain generation only, NO search grounding)
FREE_GEMINI_MODELS: Set[str] = {
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.0-flash-exp",
    "gemini-2.0-pro-exp-02-05",
    "gemini-1.5-flash",
    "gemini-1.5-flash-8b",
    "gemini-1.5-pro",
}

# Explicit Verified Free OpenRouter Model IDs (must end with :free or be in allowlist)
FREE_OPENROUTER_MODELS: Set[str] = {
    "meta-llama/llama-3.3-70b-instruct:free",
    "google/gemini-2.0-flash-exp:free",
    "google/gemini-2.0-pro-exp-02-05:free",
    "google/gemini-flash-1.5-8b-exp:free",
    "mistralai/mistral-7b-instruct:free",
    "meta-llama/llama-3.1-8b-instruct:free",
    "meta-llama/llama-3.2-3b-instruct:free",
    "meta-llama/llama-3.2-1b-instruct:free",
    "qwen/qwen-2.5-72b-instruct:free",
    "qwen/qwen-2.5-coder-32b-instruct:free",
    "deepseek/deepseek-r1:free",
    "deepseek/deepseek-chat:free",
    "microsoft/phi-3-mini-128k-instruct:free",
    "microsoft/phi-3-medium-128k-instruct:free",
    "huggingfaceh4/zephyr-7b-beta:free",
    "openchat/openchat-7b:free",
    "gryphe/mythomist-7b:free",
    "undi95/toppy-m-7b:free",
    "liquid/lfm-40b:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
}

# Verified Free Search Providers (while free quota is healthy)
FREE_SEARCH_PROVIDERS: Set[str] = {
    "searxng",
    "serper",
    "xkiro",
    "duckduckgo",
}

# Verified Free Extraction / Reader Providers
FREE_READER_PROVIDERS: Set[str] = {
    "jina_reader",
    "xkiro",
}

# Known paid-only model routes that must be explicitly blocked
KNOWN_PAID_MODELS: Set[str] = {
    "mistralai/ministral-8b",
    "mistralai/ministral-14b",
    "mistralai/mistral-large",
    "mistralai/mistral-medium",
    "openai/gpt-4o",
    "openai/gpt-4o-mini",
    "anthropic/claude-3-5-sonnet",
    "anthropic/claude-3-opus",
    "anthropic/claude-3-haiku",
    "cohere/command-r-plus",
}


# =====================================================================
# RUNTIME CIRCUIT BREAKERS & TELEMETRY
# =====================================================================

class FreeTierPolicyManager:
    """
    Manages runtime state, circuit breakers, and telemetry for free-only mode.
    """
    def __init__(self):
        self._unfunded_providers: Set[str] = set()
        self._paid_routes_blocked_count: int = 0
        self._providers_allowed: List[str] = []
        self._providers_skipped: List[str] = []
        self._blocked_details: List[Dict[str, str]] = []

    def reset_telemetry(self) -> None:
        self._paid_routes_blocked_count = 0
        self._providers_allowed = []
        self._providers_skipped = []
        self._blocked_details = []

    def mark_provider_unfunded(self, provider: str, reason: str = "insufficient_balance") -> None:
        p = (provider or "").strip().lower()
        if p:
            self._unfunded_providers.add(p)
            logger.warning(f"[FreeTierPolicy] Provider '{p}' marked UNFUNDED / UNAVAILABLE for free-only mode (reason: {reason}).")

    def is_provider_unfunded(self, provider: str) -> bool:
        return (provider or "").strip().lower() in self._unfunded_providers

    def reset_unfunded_provider(self, provider: str) -> None:
        p = (provider or "").strip().lower()
        self._unfunded_providers.discard(p)

    def record_blocked_paid_route(self, provider: str, route_or_model: str, reason: str = "") -> None:
        self._paid_routes_blocked_count += 1
        detail = {
            "provider": provider,
            "route": route_or_model,
            "reason": reason or "blocked by free-only policy"
        }
        self._blocked_details.append(detail)
        logger.warning(
            f"[FreeTierPolicy] BLOCKED paid route: provider='{provider}', route='{route_or_model}'. "
            f"Reason: {detail['reason']}"
        )

    def record_provider_allowed(self, provider: str, detail: str = "") -> None:
        entry = f"{provider}:{detail}" if detail else provider
        if entry not in self._providers_allowed:
            self._providers_allowed.append(entry)

    def record_provider_skipped(self, provider: str, reason: str = "") -> None:
        entry = f"{provider} ({reason})" if reason else provider
        if entry not in self._providers_skipped:
            self._providers_skipped.append(entry)

    def get_telemetry(self) -> Dict[str, Any]:
        return {
            "free_only_mode": is_free_mode_enabled(),
            "paid_routes_blocked": self._paid_routes_blocked_count,
            "providers_allowed": list(self._providers_allowed),
            "providers_skipped": list(self._providers_skipped),
        }


# Global singleton manager
policy_manager = FreeTierPolicyManager()


# =====================================================================
# MODEL & PROVIDER VALIDATION (DENY-BY-DEFAULT)
# =====================================================================

def is_free_model(provider: str, model_id: str) -> bool:
    """
    Validates whether a specific model on a specific provider is verified free.
    Returns False (deny) by default if FREE_ONLY_MODE=true and model is not verified free.
    """
    if not is_free_mode_enabled():
        return True

    p = (provider or "").strip().lower()
    m = (model_id or "").strip()

    if not p or not m:
        return False

    # Check known paid models first
    if m in KNOWN_PAID_MODELS:
        return False

    if p == "gemini":
        # Gemini free models
        m_lower = m.lower()
        for free_m in FREE_GEMINI_MODELS:
            if m_lower == free_m.lower() or m_lower.startswith(free_m.lower()):
                return True
        return False

    elif p in ("openrouter", "xkiro"):
        # OpenRouter / xKiro LLM models
        # Allow only if ending in :free or in explicit allowlist
        if m.endswith(":free"):
            return True
        if m in FREE_OPENROUTER_MODELS:
            return True
        return False

    elif p in ("ollama", "local"):
        # Local models are free of per-call API cost
        return True

    # Unknown provider / model -> Deny by default
    return False


def is_free_provider_route(provider: str, operation: str = "search") -> bool:
    """
    Validates whether a provider operation is permitted under FREE_ONLY_MODE.
    Examples:
      - gemini + synthesis -> True (if free model used)
      - gemini + grounding -> False (Google Search Grounding requires paid quota)
      - serper + search -> True (while free quota exists)
      - xkiro + search -> True (if healthy and not 402/unfunded)
      - unknown provider -> False
    """
    if not is_free_mode_enabled():
        return True

    p = (provider or "").strip().lower()
    op = (operation or "search").strip().lower()

    if not p:
        return False

    # Check if provider is marked unfunded / out of balance
    if policy_manager.is_provider_unfunded(p):
        return False

    # 0. SearXNG Local Zero-Cost Search
    if p in ("searxng", "searx"):
        if op in ("search", "web_search"):
            return True
        return False

    # 1. Gemini
    if p == "gemini":
        if op in ("grounding", "google_search_grounding", "search_grounding"):
            # Paid grounding feature is strictly BLOCKED
            return False
        if op in ("synthesis", "chat", "generation", "plain_text"):
            return True
        return False

    # 2. Serper Search
    elif p == "serper":
        if op in ("search", "web_search"):
            return True
        return False

    # 3. xKiro Search / Fetch / LLM
    elif p == "xkiro":
        if op in ("search", "fetch", "chat", "synthesis"):
            return True
        return False

    # 4. DuckDuckGo / Local
    elif p in ("duckduckgo", "ddg", "local"):
        return True

    # 5. Jina Reader
    elif p in ("jina_reader", "jina"):
        if op in ("read", "fetch", "extract"):
            return True
        return False

    # 6. Exa
    elif p == "exa":
        # If exa is not verified free for current session, deny
        return False

    # Unknown provider -> Deny by default
    return False


def check_provider_error_for_billing_failure(provider: str, error_text: str, status_code: Optional[int] = None) -> bool:
    """
    Inspects provider errors for 402 / payment / billing / insufficient_balance indicators.
    If found, marks provider unfunded immediately.
    """
    p = (provider or "").strip().lower()
    err = (error_text or "").lower()

    is_billing_failure = False

    if status_code == 402:
        is_billing_failure = True
    elif any(k in err for k in ("402", "insufficient_balance", "payment_required", "billing_required", "insufficient balance", "payment required")):
        is_billing_failure = True

    if is_billing_failure and p:
        policy_manager.mark_provider_unfunded(p, reason=error_text or f"HTTP {status_code}")
        return True

    return False


# =====================================================================
# ERROR ENVELOPE BUILDERS
# =====================================================================

def make_free_quota_exhausted_error(
    question: str = "",
    depth: str = "quick",
    request_id: Optional[str] = None,
    detail: Optional[str] = None
) -> Dict[str, Any]:
    """Builds a standard FREE_QUOTA_EXHAUSTED structured error response."""
    policy_meta = policy_manager.get_telemetry()
    return {
        "success": False,
        "error": "Free-tier research quota is currently unavailable.",
        "error_code": "FREE_QUOTA_EXHAUSTED",
        "free_only_mode": True,
        "detail": detail or "All verified free-tier search or synthesis providers are currently exhausted or unavailable.",
        "question": question,
        "requested_depth": depth,
        "executed_depth": depth,
        "depth": depth,
        "depth_degraded": False,
        "degradation_reason": None,
        "report": None,
        "sources": [],
        "requestId": request_id,
        "metadata": {
            "free_only_mode": True,
            "paid_routes_blocked": policy_meta.get("paid_routes_blocked", 0),
            "providers_allowed": policy_meta.get("providers_allowed", []),
            "providers_skipped": policy_meta.get("providers_skipped", []),
            "error_code": "FREE_QUOTA_EXHAUSTED",
            "requestId": request_id,
            "quick_fast_path": (depth == "quick"),
            "quick_engine": "failed",
            "search_provider": None,
            "synthesis_provider": None,
            "search_queries": 1,
            "search_results_used": 0,
            "full_page_fetches": 0,
            "claim_analysis_calls": 0,
            "claim_llm_skipped": True,
            "fallback_triggered": True
        }
    }


def make_paid_route_blocked_error(
    provider: str,
    model_or_route: str,
    question: str = "",
    depth: str = "quick",
    request_id: Optional[str] = None
) -> Dict[str, Any]:
    """Builds a standard PAID_ROUTE_BLOCKED structured error response."""
    policy_manager.record_blocked_paid_route(provider, model_or_route, "Blocked by FREE_ONLY_MODE")
    policy_meta = policy_manager.get_telemetry()
    return {
        "success": False,
        "error": "A paid provider route was blocked by FREE_ONLY_MODE.",
        "error_code": "PAID_ROUTE_BLOCKED",
        "free_only_mode": True,
        "detail": f"Route '{provider}:{model_or_route}' is not eligible under free-only policy.",
        "question": question,
        "requested_depth": depth,
        "executed_depth": depth,
        "depth": depth,
        "depth_degraded": False,
        "degradation_reason": None,
        "report": None,
        "sources": [],
        "requestId": request_id,
        "metadata": {
            "free_only_mode": True,
            "paid_routes_blocked": policy_meta.get("paid_routes_blocked", 0),
            "providers_allowed": policy_meta.get("providers_allowed", []),
            "providers_skipped": policy_meta.get("providers_skipped", []),
            "error_code": "PAID_ROUTE_BLOCKED",
            "requestId": request_id,
            "quick_fast_path": (depth == "quick"),
            "quick_engine": "failed",
            "search_provider": None,
            "synthesis_provider": None,
            "search_queries": 1,
            "search_results_used": 0,
            "full_page_fetches": 0,
            "claim_analysis_calls": 0,
            "claim_llm_skipped": True,
            "fallback_triggered": True
        }
    }


# =====================================================================
# STARTUP SAFETY SUMMARY
# =====================================================================

def print_free_policy_startup_summary():
    """Prints a safe research policy summary without exposing any API keys."""
    enabled = is_free_mode_enabled()
    status_str = "ENABLED" if enabled else "DISABLED"
    print("=" * 60)
    print("NEXUS RESEARCH FREE-ONLY POLICY")
    print("=" * 60)
    print(f"FREE_ONLY_MODE: {status_str}")
    if enabled:
        print("Gemini paid grounding: BLOCKED")
        print("Paid OpenRouter routes: BLOCKED")
        print("Paid provider fallback: BLOCKED")
        print("Deny-by-default policy: ACTIVE")
    else:
        print("Paid routes: PERMITTED (Paid mode explicitly configured)")
    print("=" * 60)
