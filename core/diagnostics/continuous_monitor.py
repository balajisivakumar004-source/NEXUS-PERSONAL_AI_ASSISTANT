import time
import os
from typing import Dict, Any, Optional

from core.providers import provider_manager
from core.diagnostics.api_checker import APIChecker


class ContinuousMonitor:
    """
    Lightweight, production-safe runtime health monitoring.
    Uses zero-token/passive checks for rate-limited/paid APIs to avoid consuming quotas.
    """

    @classmethod
    def run_lightweight_monitoring(cls) -> Dict[str, Any]:
        """
        Executes fast, passive health check across critical services.
        """
        t0 = time.perf_counter()

        # 1. Gemini Config & State
        gemini_avail = provider_manager.gemini.is_available()
        gemini_model = getattr(provider_manager.gemini, "last_used_model", None) or provider_manager.gemini.get_model()

        # 2. Tavily Config & State
        tavily_avail = provider_manager.tavily.is_available()

        # 3. Ollama Local Passive Check
        ollama_res = APIChecker.check_ollama()
        ollama_status = ollama_res.get("status", "OFFLINE")

        # 4. Local Database Storage Check
        db_res = APIChecker.check_database()
        db_status = db_res.get("status", "UNKNOWN")

        # 5. Backend Server Local Port Check
        srv_res = APIChecker.check_backend_server()
        srv_status = srv_res.get("status", "UNKNOWN")

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

        is_healthy = gemini_avail and tavily_avail and (db_status == "WORKING")

        services_dict = {
            "gemini": {
                "status": "ONLINE" if gemini_avail else "NOT_CONFIGURED",
                "model": gemini_model
            },
            "tavily": {
                "status": "ONLINE" if tavily_avail else "NOT_CONFIGURED"
            },
            "ollama": {
                "status": ollama_status,
                "model": provider_manager.ollama.get_model()
            },
            "database": {
                "status": db_status
            },
            "backend_server": {
                "status": srv_status
            }
        }

        return {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "HEALTHY" if is_healthy else "DEGRADED",
            "overall_status": "HEALTHY" if is_healthy else "DEGRADED",
            "elapsed_ms": elapsed_ms,
            "services": services_dict,
            "checks": {
                "gemini_configured": gemini_avail,
                "tavily_configured": tavily_avail,
                "ollama": ollama_status,
                "database": db_status,
                "backend_server": srv_status
            }
        }


continuous_monitor = ContinuousMonitor()
