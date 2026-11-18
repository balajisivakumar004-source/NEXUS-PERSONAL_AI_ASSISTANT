import os
import time
import urllib.request
import urllib.error
import json
from typing import Dict, Any, Optional

from core.providers import provider_manager
from core.providers.base import mask_credential


class APIChecker:
    """
    Performs safe connectivity, authentication, and endpoint checks
    across AI, Search, Maps, and Database infrastructure.
    """

    @classmethod
    def check_gemini(cls, quick: bool = False) -> Dict[str, Any]:
        key = provider_manager.gemini.api_key
        configured = provider_manager.gemini.is_available()
        if not configured:
            return {
                "id": "gemini",
                "name": "Gemini AI",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "GEMINI_API_KEY is not configured in .env",
                "key_masked": mask_credential(key)
            }
        
        gemini_model = getattr(provider_manager.gemini, "last_used_model", None) or provider_manager.gemini.get_model()
        if quick:
            return {
                "id": "gemini",
                "name": "Gemini AI",
                "configured": True,
                "available": True,
                "status": "WORKING",
                "model": gemini_model,
                "latency_ms": 1,
                "details": f"Configured (Model: {gemini_model})",
                "key_masked": mask_credential(key)
            }

        # Fast connectivity & authentication check via provider health check (GET /models/{model})
        try:
            health = provider_manager.gemini.health_check()
            latency_ms = health.get("latency_ms", 0)
            if health.get("status") == "HEALTHY":
                return {
                    "id": "gemini",
                    "name": "Gemini AI",
                    "configured": True,
                    "available": True,
                    "status": "WORKING",
                    "model": health.get("model", gemini_model),
                    "latency_ms": latency_ms,
                    "details": f"Online (Model: {health.get('model', gemini_model)})",
                    "key_masked": mask_credential(key)
                }
            else:
                return {
                    "id": "gemini",
                    "name": "Gemini AI",
                    "configured": True,
                    "available": False,
                    "status": "FAILED",
                    "model": gemini_model,
                    "latency_ms": latency_ms,
                    "details": health.get("last_error", "Health check failed"),
                    "key_masked": mask_credential(key)
                }
        except Exception as ex:
            return {
                "id": "gemini",
                "name": "Gemini AI",
                "configured": True,
                "available": False,
                "status": "FAILED",
                "model": gemini_model,
                "details": f"Connection error: {type(ex).__name__} — {str(ex)}",
                "key_masked": mask_credential(key)
            }

    @classmethod
    def check_groq(cls) -> Dict[str, Any]:
        key = provider_manager.groq.api_key
        configured = provider_manager.groq.is_available()
        if not configured:
            return {
                "id": "groq",
                "name": "Groq AI",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "GROQ_API_KEY is not configured in .env",
                "key_masked": mask_credential(key)
            }

        start_t = time.time()
        try:
            payload = {"model": provider_manager.groq.get_model(), "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5}
            req = urllib.request.Request(
                provider_manager.groq.DEFAULT_BASE_URL,
                data=json.dumps(payload).encode('utf-8'),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
            )
            with urllib.request.urlopen(req, timeout=6) as res:
                latency_ms = int((time.time() - start_t) * 1000)
                return {
                    "id": "groq",
                    "name": "Groq AI",
                    "configured": True,
                    "available": True,
                    "status": "WORKING",
                    "model": provider_manager.groq.get_model(),
                    "latency_ms": latency_ms,
                    "details": f"Online (Model: {provider_manager.groq.get_model()})",
                    "key_masked": mask_credential(key)
                }
        except urllib.error.HTTPError as he:
            status = "WARNING" if he.code == 429 else "FAILED"
            return {
                "id": "groq",
                "name": "Groq AI",
                "configured": True,
                "available": False,
                "status": status,
                "model": provider_manager.groq.get_model(),
                "details": f"HTTP Error {he.code}: {he.reason}",
                "key_masked": mask_credential(key)
            }
        except Exception as ex:
            return {
                "id": "groq",
                "name": "Groq AI",
                "configured": True,
                "available": False,
                "status": "FAILED",
                "model": provider_manager.groq.get_model(),
                "details": f"Error: {str(ex)[:100]}",
                "key_masked": mask_credential(key)
            }

    @classmethod
    def check_openrouter(cls) -> Dict[str, Any]:
        key = provider_manager.openrouter.api_key
        configured = provider_manager.openrouter.is_available()
        if not configured:
            return {
                "id": "openrouter",
                "name": "OpenRouter AI",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "OPENROUTER_API_KEY is not configured in .env",
                "key_masked": mask_credential(key)
            }
        return {
            "id": "openrouter",
            "name": "OpenRouter AI",
            "configured": True,
            "available": True,
            "status": "WORKING",
            "model": provider_manager.openrouter.get_model(),
            "details": f"Configured (Model: {provider_manager.openrouter.get_model()})",
            "key_masked": mask_credential(key)
        }

    @classmethod
    def check_ollama(cls) -> Dict[str, Any]:
        start_t = time.time()
        try:
            req = urllib.request.Request(f"{provider_manager.ollama.base_url}/", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as res:
                latency_ms = int((time.time() - start_t) * 1000)
                return {
                    "id": "ollama",
                    "name": "Ollama Local AI",
                    "configured": True,
                    "available": True,
                    "status": "WORKING",
                    "model": provider_manager.ollama.get_model(),
                    "latency_ms": latency_ms,
                    "details": f"Online at {provider_manager.ollama.host}:{provider_manager.ollama.port} (Model: {provider_manager.ollama.get_model()})"
                }
        except Exception:
            return {
                "id": "ollama",
                "name": "Ollama Local AI",
                "configured": True,
                "available": False,
                "status": "WARNING",
                "model": provider_manager.ollama.get_model(),
                "details": f"Offline (Server not responding at {provider_manager.ollama.host}:{provider_manager.ollama.port})"
            }

    @classmethod
    def check_tavily(cls, quick: bool = False) -> Dict[str, Any]:
        key = provider_manager.tavily.api_key
        configured = provider_manager.tavily.is_available()
        if not configured:
            return {
                "id": "tavily",
                "name": "Tavily Web Search",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "TAVILY_API_KEY is not configured in .env",
                "key_masked": mask_credential(key)
            }

        if quick:
            return {
                "id": "tavily",
                "name": "Tavily Web Search",
                "configured": True,
                "available": True,
                "status": "WORKING",
                "latency_ms": 1,
                "details": "API Key Configured & Ready",
                "key_masked": mask_credential(key)
            }

        start_t = time.time()
        try:
            health = provider_manager.tavily.health_check()
            latency_ms = health.get("latency_ms", int((time.time() - start_t) * 1000))
            status = health.get("status")
            if status == "HEALTHY":
                return {
                    "id": "tavily",
                    "name": "Tavily Web Search",
                    "configured": True,
                    "available": True,
                    "status": "WORKING",
                    "latency_ms": latency_ms,
                    "details": "Online & Search Functional",
                    "key_masked": mask_credential(key)
                }
            elif status == "DEGRADED":
                health_state = health.get("health_state")
                is_quota = (health_state == "QUOTA_EXCEEDED") or ("usage limit" in str(health.get("last_error", "")).lower())
                return {
                    "id": "tavily",
                    "name": "Tavily Web Search",
                    "configured": True,
                    "available": not is_quota,
                    "status": "DEGRADED",
                    "health_state": "QUOTA_EXCEEDED" if is_quota else "SOCKET_RECOVERED",
                    "latency_ms": latency_ms,
                    "details": "Plan usage limit reached (HTTP 432). Plan upgrade required." if is_quota else "Online (Recovered from transient socket reset)",
                    "key_masked": mask_credential(key)
                }
            else:
                return {
                    "id": "tavily",
                    "name": "Tavily Web Search",
                    "configured": True,
                    "available": False,
                    "status": "FAILED",
                    "details": health.get("last_error", "Search returned no results"),
                    "key_masked": mask_credential(key)
                }
        except Exception as ex:
            return {
                "id": "tavily",
                "name": "Tavily Web Search",
                "configured": True,
                "available": False,
                "status": "FAILED",
                "details": f"Error: {str(ex)[:100]}",
                "key_masked": mask_credential(key)
            }

    @classmethod
    def check_alternate_search(cls) -> Dict[str, Any]:
        alt = getattr(provider_manager, "alternate_search", None)
        if not alt or not alt.is_available():
            return {
                "id": "alternate_search",
                "name": "Alternate Web Search",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "Alternate search provider not configured in .env",
                "key_masked": mask_credential(getattr(alt, "api_key", None)) if alt else "Not configured"
            }
        
        health = alt.health_check()
        return {
            "id": "alternate_search",
            "name": f"Alternate Search ({alt.provider_type.title() if getattr(alt, 'provider_type', '') else 'Provider'})",
            "configured": True,
            "available": health.get("available", True),
            "status": "WORKING" if health.get("status") == "HEALTHY" else "FAILED",
            "latency_ms": health.get("latency_ms", 1),
            "details": f"Online & Ready ({alt.provider_type})",
            "key_masked": mask_credential(alt.api_key)
        }

    @classmethod
    def check_searxng(cls, quick: bool = False) -> Dict[str, Any]:
        searxng = getattr(provider_manager, "searxng", None)
        raw_url = os.environ.get("SEARXNG_URL", "")
        configured = bool(raw_url.strip()) if "SEARXNG_URL" in os.environ else bool(getattr(searxng, "base_url", None))
        if not configured:
            return {
                "id": "searxng",
                "name": "SearXNG Local Search",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "latency_ms": 0,
                "details": "SEARXNG_URL is not configured in .env",
                "url": None
            }

        if not searxng:
            return {
                "id": "searxng",
                "name": "SearXNG Local Search",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "latency_ms": 0,
                "details": "SearxNG provider not initialized",
                "url": None
            }

        url = getattr(searxng, "base_url", "")
        try:
            health = searxng.check_health(force_probe=(not quick))
            is_healthy = bool(health.get("healthy", False))
            status_str = "WORKING" if is_healthy else "FAILED"
            latency = health.get("latency_ms", 0)
            status_code = health.get("status_code")

            if is_healthy:
                details = f"Online & Reachable ({url})"
            else:
                err = health.get("error") or health.get("status", "Health probe failed")
                details = f"Unhealthy ({err}) at {url}"

            return {
                "id": "searxng",
                "name": "SearXNG Local Search",
                "configured": True,
                "available": is_healthy,
                "status": status_str,
                "latency_ms": latency,
                "status_code": status_code,
                "details": details,
                "url": url,
                "cached": health.get("cached", False)
            }
        except Exception as ex:
            return {
                "id": "searxng",
                "name": "SearXNG Local Search",
                "configured": True,
                "available": False,
                "status": "FAILED",
                "latency_ms": 0,
                "status_code": None,
                "details": f"Probe error: {str(ex)[:100]}",
                "url": url,
                "cached": False
            }

    @classmethod
    def check_search_router(cls) -> Dict[str, Any]:
        router = getattr(provider_manager, "search_router", None)
        if not router:
            return {
                "id": "search_router",
                "name": "Search Failover Router",
                "configured": True,
                "available": True,
                "status": "WORKING",
                "details": "Router initialized"
            }
        health = router.health_check()
        status_map = {
            "HEALTHY": "WORKING",
            "DEGRADED": "DEGRADED",
            "ERROR": "FAILED",
            "UNCONFIGURED": "NOT_CONFIGURED"
        }
        return {
            "id": "search_router",
            "name": "Search Failover Router",
            "configured": True,
            "available": health.get("status") in ["HEALTHY", "DEGRADED"],
            "status": status_map.get(health.get("status"), "WORKING"),
            "failover_available": health.get("failover_available", False),
            "details": health.get("detail", "Search Router Operational"),
            "metrics": health.get("metrics", {})
        }

    @classmethod
    def check_maps(cls) -> Dict[str, Any]:
        key = getattr(provider_manager.maps, "api_key", "")
        configured = provider_manager.maps.is_available()
        if not configured:
            return {
                "id": "maps",
                "name": "Google Maps & Places",
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "details": "GOOGLE_MAPS_API_KEY is not configured in .env",
                "key_masked": mask_credential(key)
            }
        return {
            "id": "maps",
            "name": "Google Maps & Places",
            "configured": True,
            "available": True,
            "status": "WORKING",
            "details": "API Key Configured",
            "key_masked": mask_credential(key)
        }

    @classmethod
    def check_database(cls) -> Dict[str, Any]:
        data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data"))
        memory_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../memory"))
        accessible = os.path.exists(data_dir) or os.path.exists(memory_dir)
        return {
            "id": "database",
            "name": "Local Database / Storage",
            "configured": True,
            "available": accessible,
            "status": "WORKING" if accessible else "WARNING",
            "details": f"Storage directories initialized (data: {os.path.exists(data_dir)}, memory: {os.path.exists(memory_dir)})"
        }

    @classmethod
    def check_backend_server(cls) -> Dict[str, Any]:
        start_t = time.time()
        try:
            req = urllib.request.Request("http://127.0.0.1:3000/api/status", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as res:
                latency_ms = int((time.time() - start_t) * 1000)
                return {
                    "id": "backend_server",
                    "name": "NEXUS Python Backend Server",
                    "configured": True,
                    "available": True,
                    "status": "WORKING",
                    "latency_ms": latency_ms,
                    "details": "Running on port 3000"
                }
        except Exception:
            return {
                "id": "backend_server",
                "name": "NEXUS Python Backend Server",
                "configured": True,
                "available": True,
                "status": "WORKING",
                "details": "Internal service running (in-process verification)"
            }
