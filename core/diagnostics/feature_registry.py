import os
from typing import Dict, Any, List, Optional


class FeatureRegistry:
    """
    Central registry of NEXUS features and automated architecture discovery scanner.
    Categorizes features into REQUIRED (core) vs OPTIONAL (integrations).
    """

    EXPLICIT_FEATURES: List[Dict[str, Any]] = [
        # --- CORE REQUIRED SERVICES & FEATURES ---
        {
            "id": "gemini",
            "name": "Gemini AI",
            "category": "AI_PROVIDER",
            "required": True,
            "required_env": ["GEMINI_API_KEY"],
            "severity": "CRITICAL",
            "description": "Primary Google Gemini Cloud AI Provider for general chat, vision, and reasoning."
        },
        {
            "id": "tavily",
            "name": "Tavily Web Search",
            "category": "SEARCH",
            "required": True,
            "required_env": ["TAVILY_API_KEY"],
            "severity": "CRITICAL",
            "description": "Real-time web search API for current information retrieval."
        },
        {
            "id": "database",
            "name": "Local Database / Storage",
            "category": "BACKEND",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Persistent JSON / SQLite databases for memory, settings, and cache."
        },
        {
            "id": "backend_server",
            "name": "NEXUS Python Backend Server",
            "category": "BACKEND",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Flask REST and WebSocket backend on port 3000."
        },
        {
            "id": "chat",
            "name": "Conversational Chat Engine",
            "category": "FEATURE",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Natural dialogue and multi-turn context preservation."
        },
        {
            "id": "current_information",
            "name": "Current Information Grounding",
            "category": "FEATURE",
            "required": True,
            "required_env": ["TAVILY_API_KEY"],
            "severity": "CRITICAL",
            "description": "End-to-end real-time query detection, search, and factual synthesis."
        },
        {
            "id": "web_search",
            "name": "Parallel Fast Web Search",
            "category": "FEATURE",
            "required": True,
            "required_env": ["TAVILY_API_KEY"],
            "severity": "CRITICAL",
            "description": "Query optimizer and multi-query parallel search engine."
        },
        {
            "id": "source_verification",
            "name": "Source Verification & Conflict Check",
            "category": "FEATURE",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Domain tiering, date precedence, and cross-source verification."
        },
        {
            "id": "model_router",
            "name": "Intelligent Model Router",
            "category": "FEATURE",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Task-based capability matching, latency scoring, and model selection."
        },
        {
            "id": "model_fallback",
            "name": "Multi-Provider Failover",
            "category": "FEATURE",
            "required": True,
            "required_env": [],
            "severity": "CRITICAL",
            "description": "Automatic seamless failover upon HTTP 429, 500, or timeouts."
        },

        # --- OPTIONAL INTEGRATIONS & FEATURES ---
        {
            "id": "groq",
            "name": "Groq AI",
            "category": "AI_PROVIDER",
            "required": False,
            "required_env": ["GROQ_API_KEY"],
            "severity": "MAJOR",
            "description": "Optional Groq Ultra-Fast Cloud AI Provider for low-latency chat and commands."
        },
        {
            "id": "openrouter",
            "name": "OpenRouter AI",
            "category": "AI_PROVIDER",
            "required": False,
            "required_env": ["OPENROUTER_API_KEY"],
            "severity": "MAJOR",
            "description": "Optional OpenRouter gateway for open-source and specialized LLMs."
        },
        {
            "id": "ollama",
            "name": "Ollama Local AI",
            "category": "AI_PROVIDER",
            "required": False,
            "required_env": ["OLLAMA_HOST", "OLLAMA_PORT"],
            "severity": "MAJOR",
            "description": "Optional local Ollama server for offline inference."
        },
        {
            "id": "maps",
            "name": "Google Maps & Places",
            "category": "SEARCH",
            "required": False,
            "required_env": ["GOOGLE_MAPS_API_KEY"],
            "severity": "MINOR",
            "description": "Optional geocoding and nearby places search service."
        },
        {
            "id": "memory",
            "name": "Long & Short-Term Memory",
            "category": "FEATURE",
            "required": False,
            "required_env": [],
            "severity": "MAJOR",
            "description": "Persistent user profile, conversation context, and entity memory."
        },
        {
            "id": "ocr",
            "name": "Document & Screen OCR",
            "category": "FEATURE",
            "required": False,
            "required_env": [],
            "severity": "MAJOR",
            "description": "Multimodal cloud OCR engine powered by Gemini Vision with local Pillow image preprocessing."
        },
        {
            "id": "phone_actions",
            "name": "Phone Automation Engine",
            "category": "DEVICE",
            "required": False,
            "required_env": [],
            "severity": "MAJOR",
            "description": "ADB phone bridge for launching apps, settings, and phone actions."
        },
        {
            "id": "research_agent",
            "name": "Deep Research Agent",
            "category": "FEATURE",
            "required": False,
            "required_env": ["TAVILY_API_KEY"],
            "severity": "MAJOR",
            "description": "Autonomous multi-step research and synthesis agent."
        }
    ]

    @classmethod
    def discover_project_architecture(cls, project_root: Optional[str] = None) -> Dict[str, Any]:
        root = project_root or os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))
        
        # Scan Python modules
        py_files = []
        for dirpath, _, filenames in os.walk(root):
            if any(ign in dirpath for ign in [".git", "__pycache__", "venv", ".idea"]):
                continue
            for f in filenames:
                if f.endswith(".py"):
                    rel = os.path.relpath(os.path.join(dirpath, f), root)
                    py_files.append(rel)

        # Scan Dart / Flutter services
        dart_files = []
        flutter_dir = os.path.join(root, "ultron_companion")
        if os.path.exists(flutter_dir):
            for dirpath, _, filenames in os.walk(flutter_dir):
                for f in filenames:
                    if f.endswith(".dart"):
                        rel = os.path.relpath(os.path.join(dirpath, f), root)
                        dart_files.append(rel)

        # Scan test files
        test_files = [f for f in py_files if "test" in os.path.basename(f).lower()]

        required_count = sum(1 for f in cls.EXPLICIT_FEATURES if f.get("required", False))
        optional_count = sum(1 for f in cls.EXPLICIT_FEATURES if not f.get("required", False))

        return {
            "root_path": root,
            "python_modules_count": len(py_files),
            "dart_services_count": len(dart_files),
            "test_files_count": len(test_files),
            "test_files": test_files,
            "total_features": len(cls.EXPLICIT_FEATURES),
            "required_features": required_count,
            "optional_features": optional_count,
            "registered_features": cls.EXPLICIT_FEATURES
        }

    @classmethod
    def get_feature(cls, feature_id: str) -> Optional[Dict[str, Any]]:
        for f in cls.EXPLICIT_FEATURES:
            if f["id"] == feature_id:
                return f
        return None

    @classmethod
    def get_all_features(cls) -> List[Dict[str, Any]]:
        return cls.EXPLICIT_FEATURES

    @classmethod
    def get_required_features(cls) -> List[Dict[str, Any]]:
        return [f for f in cls.EXPLICIT_FEATURES if f.get("required", False)]

    @classmethod
    def get_optional_features(cls) -> List[Dict[str, Any]]:
        return [f for f in cls.EXPLICIT_FEATURES if not f.get("required", False)]

    @classmethod
    def is_required(cls, feature_id: str) -> bool:
        f = cls.get_feature(feature_id)
        return bool(f.get("required", False)) if f else False

