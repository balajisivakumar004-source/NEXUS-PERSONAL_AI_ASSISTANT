from typing import Dict, Any
from core.routing.health_manager import ProviderHealthManager
from core.routing.model_router import ModelRouter


class FailureSimulator:
    """
    Safely simulates provider failures, rate limits, and network errors
    in a sandboxed test environment without modifying production states.
    """

    @classmethod
    def test_router_failover(cls) -> Dict[str, Any]:
        """
        Simulates primary provider (Gemini) experiencing HTTP 429 quota exhaustion.
        Verifies that model router automatically falls back to Groq / OpenRouter / Ollama.
        """
        # Create isolated router & health manager
        sandbox_router = ModelRouter()
        
        # 1. Simulate 429 on Gemini
        sandbox_router.health_manager.record_failure("gemini", "Simulated Quota Limit: 429", status_code=429)
        
        # 2. Check candidates
        candidates = sandbox_router.select_best_provider_and_model("GENERAL_CHAT", ["chat"])
        if not candidates:
            return {"success": False, "details": "No candidate models available in simulation"}

        # 3. First candidate must be a healthy alternate
        first = candidates[0]
        if first["provider"] == "gemini":
            return {"success": False, "details": "Router selected Gemini despite 429 cooldown"}

        return {
            "success": True,
            "fallback_provider": first["provider"],
            "fallback_model": first["model"],
            "details": f"Simulated 429 on Gemini -> Routed to {first['provider']} ({first['model']})"
        }
