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
            "context_window": 1024,
            "is_free_tier": True,
            "typical_latency_ms": 900,
            "vision_capable": False
        },
        {
            "provider": "ollama",
            "model_id": "llava:latest",
            "capabilities": ["chat", "vision", "offline"],
            "context_window": 1024,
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

    @classmethod
    def get_model_context_window(cls, provider: str, model: Optional[str] = None) -> int:
        """
        Returns the registered runtime context window for a provider/model combination.
        """
        p = provider.lower()
        if model:
            clean_m = model.strip().lower()
            for m in cls.MODELS:
                if m.get("provider") == p and m.get("model_id", "").lower() == clean_m:
                    return int(m.get("context_window", 8192))
        prov_models = cls.get_provider_models(p)
        if prov_models:
            return int(prov_models[0].get("context_window", 8192))
        return 8192

    @classmethod
    def estimate_tokens(cls, text: Optional[str], has_image: bool = False) -> int:
        """
        Conservative token estimator.
        Uses a word/character hybrid heuristic with Unicode non-ASCII compensation
        and multimodal image reservation. Best-effort guard, not exact tokenizer.
        """
        tokens = 0
        if has_image:
            tokens += 1024

        if not text or not isinstance(text, str):
            return tokens

        raw = text.strip()
        if not raw:
            return tokens

        raw_len = len(raw)
        words = len(raw.split())

        # Heuristic base: ~2.5 chars/token or ~1.7 tokens/word
        base_tokens = max(int(raw_len / 2.5) + 1, int(words * 1.7) + 1)

        # Unicode / non-ASCII adjustment (CJK, Indic, accented, symbols)
        non_ascii_count = sum(1 for c in raw if ord(c) > 127)
        unicode_adjustment = int(non_ascii_count * 1.5)

        return tokens + base_tokens + unicode_adjustment + 16

    @classmethod
    def estimate_message_tokens(cls, message: Dict[str, Any], has_image: bool = False) -> int:
        """
        Estimates total token cost for a single chat message including role framing,
        content, tool calls, and tool responses.
        """
        if not message or not isinstance(message, dict):
            return 0

        # Message framing overhead (role tags, boundaries)
        tokens = 16

        content = message.get("content") or ""
        if isinstance(content, str):
            tokens += cls.estimate_tokens(content, has_image=has_image)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    t = part.get("text", "")
                    tokens += cls.estimate_tokens(t)
                    if part.get("type") == "image" or "image_url" in part:
                        tokens += 1024
                elif isinstance(part, str):
                    tokens += cls.estimate_tokens(part)

        # Assistant tool calls
        tool_calls = message.get("tool_calls")
        if tool_calls and isinstance(tool_calls, list):
            for tc in tool_calls:
                tokens += 32
                if isinstance(tc, dict):
                    fn = tc.get("function", {})
                    if isinstance(fn, dict):
                        tokens += cls.estimate_tokens(fn.get("name", ""))
                        tokens += cls.estimate_tokens(fn.get("arguments", ""))

        # Tool response name / tool_call_id
        if message.get("tool_call_id"):
            tokens += 16
        if message.get("name"):
            tokens += 8

        return tokens

    @classmethod
    def get_effective_input_headroom(
        cls,
        provider: str,
        model: Optional[str] = None,
        max_output_tokens: int = 512
    ) -> int:
        """
        Calculates maximum allowed input headroom using the unified formula:
        effective_input_headroom = floor(context_limit * 0.80) - output_reserve - template_overhead
        """
        context_limit = cls.get_model_context_window(provider, model)
        p = provider.lower()
        template_overhead = 32 if p == "ollama" else 64
        output_reserve = max(256, max_output_tokens)
        discounted_context = int(context_limit * 0.80)
        headroom = discounted_context - output_reserve - template_overhead
        return max(0, headroom)
