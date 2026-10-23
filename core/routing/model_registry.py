from typing import Dict, Any, List, Optional


class ModelRegistry:
    """
    Centralized Model Capability Registry for NEXUS.
    Defines capabilities, latency profiles, free-tier indicators, and limits.
    """

    MODELS: List[Dict[str, Any]] = [
        # --- NVIDIA NIM MODELS ---
        {
            "provider": "nvidia",
            "model_id": "nvidia/nemotron-3-super-120b-a12b",
            "capabilities": ["chat", "reasoning", "coding", "fast", "summarization", "translation", "creative"],
            "context_window": 131072,
            "is_free_tier": True,
            "typical_latency_ms": 1500,
            "vision_capable": False
        },

        # --- GEMINI MODELS ---
        {
            "provider": "gemini",
            "model_id": "gemini-flash-lite-latest",
            "capabilities": ["chat", "reasoning", "coding", "vision", "tools", "fast", "summarization", "translation", "creative"],
            "context_window": 1048576,
            "is_free_tier": True,
            "typical_latency_ms": 650,
            "vision_capable": True
        },
        {
            "provider": "gemini",
            "model_id": "gemini-flash-latest",
            "capabilities": ["chat", "reasoning", "coding", "vision", "tools", "fast", "summarization", "translation", "creative"],
            "context_window": 1048576,
            "is_free_tier": True,
            "typical_latency_ms": 1200,
            "vision_capable": True
        },
        {
            "provider": "gemini",
            "model_id": "gemini-2.5-flash",
            "capabilities": ["chat", "reasoning", "coding", "vision", "tools", "fast", "summarization", "translation", "creative"],
            "context_window": 1048576,
            "is_free_tier": True,
            "typical_latency_ms": 550,
            "vision_capable": True
        },

        # --- GROQ MODELS ---
        {
            "provider": "groq",
            "model_id": "llama-3.3-70b-versatile",
            "capabilities": ["chat", "reasoning", "coding", "tools", "fast", "summarization", "translation", "creative"],
            "context_window": 128000,
            "is_free_tier": True,
            "typical_latency_ms": 280,
            "vision_capable": False
        },
        {
            "provider": "groq",
            "model_id": "llama-3.1-8b-instant",
            "capabilities": ["chat", "coding", "tools", "fast", "summarization", "translation"],
            "context_window": 128000,
            "is_free_tier": True,
            "typical_latency_ms": 150,
            "vision_capable": False
        },
        {
            "provider": "groq",
            "model_id": "mixtral-8x7b-32768",
            "capabilities": ["chat", "reasoning", "coding", "summarization", "translation"],
            "context_window": 32768,
            "is_free_tier": True,
            "typical_latency_ms": 320,
            "vision_capable": False
        },

        # --- OPENROUTER MODELS ---
        {
            "provider": "openrouter",
            "model_id": "meta-llama/llama-3.3-70b-instruct",
            "capabilities": ["chat", "reasoning", "coding", "tools", "summarization", "translation", "creative"],
            "context_window": 131072,
            "is_free_tier": True,
            "typical_latency_ms": 800,
            "vision_capable": False
        },
        {
            "provider": "openrouter",
            "model_id": "google/gemini-2.0-flash-exp:free",
            "capabilities": ["chat", "reasoning", "coding", "vision", "fast", "summarization", "translation"],
            "context_window": 1048576,
            "is_free_tier": True,
            "typical_latency_ms": 700,
            "vision_capable": True
        },
        {
            "provider": "openrouter",
            "model_id": "mistralai/mistral-7b-instruct:free",
            "capabilities": ["chat", "coding", "fast", "summarization", "translation"],
            "context_window": 32768,
            "is_free_tier": True,
            "typical_latency_ms": 600,
            "vision_capable": False
        },

        # --- OLLAMA LOCAL MODELS (OFFLINE) ---
        {
            "provider": "ollama",
            "model_id": "llama3.2:latest",
            "capabilities": ["chat", "reasoning", "coding", "fast", "offline", "summarization", "translation", "creative"],
            "context_window": 8192,
            "is_free_tier": True,
            "typical_latency_ms": 900,
            "vision_capable": False
        },
        {
            "provider": "ollama",
            "model_id": "llava:latest",
            "capabilities": ["chat", "vision", "offline"],
            "context_window": 4096,
            "is_free_tier": True,
            "typical_latency_ms": 1800,
            "vision_capable": True
        }
    ]

    @classmethod
    def get_models_for_capability(cls, capability: str) -> List[Dict[str, Any]]:
        return [m for m in cls.MODELS if capability in m.get("capabilities", [])]

    @classmethod
    def get_models_for_capabilities(cls, capabilities: List[str]) -> List[Dict[str, Any]]:
        if not capabilities:
            return cls.MODELS
        req = set(capabilities)
        return [m for m in cls.MODELS if req.issubset(set(m.get("capabilities", [])))]

    @classmethod
    def get_provider_models(cls, provider: str) -> List[Dict[str, Any]]:
        return [m for m in cls.MODELS if m.get("provider") == provider.lower()]

    @classmethod
    def get_default_model(cls, provider: str) -> Optional[str]:
        models = cls.get_provider_models(provider)
        if models:
            return models[0]["model_id"]
        return None
