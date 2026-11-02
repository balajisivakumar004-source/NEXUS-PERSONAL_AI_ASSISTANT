import os
import re
import time
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List, Callable


def mask_credential(key: Optional[str], visible_prefix: int = 6, visible_suffix: int = 0) -> str:
    """
    Safely masks secret API keys for logging, telemetry, and health inspection.
    Example: AIzaSyD4f8... -> AIzaSy********
    """
    if not key or not isinstance(key, str):
        return "Not configured"
    
    clean_key = key.strip()
    if not clean_key or clean_key.startswith("YOUR_"):
        return "Not configured"
        
    length = len(clean_key)
    if length <= visible_prefix:
        return "********"
        
    prefix = clean_key[:visible_prefix]
    suffix = clean_key[-visible_suffix:] if visible_suffix > 0 else ""
    return f"{prefix}********{suffix}"


def clean_ai_response_text(text: Optional[str]) -> str:
    """
    Cleans model-internal reasoning, prompt leakage, and meta-commentary from LLM output.
    Ensures the user only ever sees clean, professional assistant prose.
    """
    if not text or not isinstance(text, str):
        return ""
    
    cleaned = text
    
    # 1. Strip XML/HTML thought tags: <think>...</think>, <thought>...</thought>
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'<thought>[\s\S]*?</thought>', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'```thought[\s\S]*?```', '', cleaned, flags=re.IGNORECASE)
    
    # 2. Strip prompt echoes if the model repeated parts of the prompt
    cleaned = re.sub(r'^User Question:\s*.*?\n', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'VERIFIED EVIDENCE SOURCES:[\s\S]*?EXTRACTED FACTUAL CLAIMS:', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'Consensus / Conflict Notes:[\s\S]*?\n\n', '', cleaned, flags=re.IGNORECASE)
    
    # 3. Strip internal reasoning patterns
    reasoning_patterns = [
        r'^(?:we need to (?:synthesize|answer|provide|respond|explain)|the user is asking|to answer this|based on the sources|provide answer:?|final answer:?|assistant reasoning:?|chain of thought:?|thinking process:?|reasoning:?)\b[\s\S]*?(?:\n\n|\n- |\n\d+\. )',
        r'^(?:we need to synthesize[^\n]*\n*)',
        r'^(?:provide answer:?\s*)',
        r'^(?:provide a direct[^\n]*\n*)',
        r'^(?:assistant reasoning:?\s*)',
        r'^(?:chain of thought:?\s*)',
        r'^(?:thinking process:?\s*)',
        r'^(?:system:\s*)',
        r'^(?:assistant:\s*)',
        r'^(?:based on the verified evidence(?: above)?:?\s*)',
        r'^(?:here is the (?:direct )?(?:answer|response|summary):?\s*)'
    ]
    for pat in reasoning_patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE).strip()

    # 4. Handle "Final Answer:" or "Provide answer:" if preceded by internal monologue
    if "final answer:" in cleaned.lower():
        parts = re.split(r'final answer:\s*', cleaned, flags=re.IGNORECASE)
        if len(parts) > 1 and parts[-1].strip():
            cleaned = parts[-1].strip()
    elif "provide answer:" in cleaned.lower():
        parts = re.split(r'provide answer:\s*', cleaned, flags=re.IGNORECASE)
        if len(parts) > 1 and parts[-1].strip():
            cleaned = parts[-1].strip()

    return cleaned.strip()


def assert_network_egress_allowed(provider_name: str) -> None:
    """
    Guards against unauthorized network egress during automated testing.
    Fails closed when NEXUS_TEST_MODE is active unless explicitly overridden
    via NEXUS_ALLOW_LIVE_PROVIDERS=1.
    """
    if os.environ.get("NEXUS_TEST_MODE") == "1" and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") != "1":
        raise RuntimeError(
            f"Network egress blocked in NEXUS_TEST_MODE: Provider '{provider_name}' attempted outbound request "
            f"without NEXUS_ALLOW_LIVE_PROVIDERS=1"
        )


class BaseLLMProvider(ABC):
    """
    Common LLM provider interface for NEXUS.
    Unifies Gemini, Ollama, and future model providers.
    """

    @abstractmethod
    def generate(
        self,
        prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, str]]] = None,
        system_instruction: Optional[str] = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        on_chunk: Optional[Callable[[str], None]] = None
    ) -> str:
        """Generates text completion or chat response."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Returns True if provider is currently configured and operational."""
        pass

    @abstractmethod
    def get_model(self) -> str:
        """Returns the active configured model name."""
        pass

    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        """Returns current status metadata."""
        pass

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """Performs a safe active or passive health check."""
        pass


class BaseSearchProvider(ABC):
    """
    Common Search Provider interface for NEXUS.
    Unifies Tavily, Brave, Serper, SearxNG, and DuckDuckGo providers.
    """

    @abstractmethod
    def search(self, query: str, max_results: int = 4, **kwargs) -> Dict[str, Any]:
        """
        Executes web search and returns normalized result structure:
        {
            "provider": str,
            "success": bool,
            "status": str,
            "query": str,
            "results": [
                {
                    "title": str,
                    "url": str,
                    "domain": str,
                    "published_date": str,
                    "content": str,
                    "score": float
                }
            ],
            "latency_ms": float,
            "attempts": int
        }
        """
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Returns True if provider is currently configured and operational."""
        pass

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """Performs a safe health check without leaking secrets."""
        pass
