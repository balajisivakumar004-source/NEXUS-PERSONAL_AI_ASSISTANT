import time
import re
from typing import Dict, Any, Optional, Tuple


class FailureClassifier:
    """
    Standardized classification and recording for all external AI and search provider failures.
    Distinguishes TRANSIENT (retryable) from NON_RETRYABLE (client/auth/malformed) errors
    and CLIENT_ERROR (payload/validation issues that should not penalize provider health).
    """

    TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}
    NON_RETRYABLE_STATUS_CODES = {401, 403, 404, 422, 432}
    CLIENT_ERROR_STATUS_CODES = {400}

    TRANSIENT_KEYWORDS = [
        "timeout", "timed out", "connection reset", "connection aborted",
        "remote disconnected", "forcibly closed", "10054", "rate limit",
        "resource_exhausted", "high demand", "service unavailable",
        "bad gateway", "gateway timeout", "temporary failure", "try again"
    ]

    NON_RETRYABLE_KEYWORDS = [
        "invalid api key", "api_key_invalid", "unauthorized", "forbidden",
        "permission denied", "invalid model", "malformed request",
        "model not found", "usage limit", "exceeds your plan", "upgrade your plan", "payment required"
    ]

    CLIENT_ERROR_KEYWORDS = [
        "bad request", "invalid argument", "unknown field", "invalid json",
        "context_length_exceeded", "maximum context length"
    ]

    @classmethod
    def classify(
        cls,
        error: Any,
        status_code: Optional[int] = None
    ) -> Tuple[str, bool, str]:
        """
        Classifies an error into (error_type, is_retryable, sanitized_reason).
        error_type: 'TRANSIENT' | 'NON_RETRYABLE' | 'CLIENT_ERROR' | 'USER_CANCELLATION' | 'NON_RETRYABLE_QUOTA_ERROR' | 'UNKNOWN'
        """
        err_str = str(error) if error else ""
        err_lower = err_str.lower()

        # 0. User cancellation
        if "cancel" in err_lower and ("user" in err_lower or "operator" in err_lower or "requestcanceled" in err_lower):
            return "USER_CANCELLATION", False, "Request canceled by operator (0 retries)"

        err_type_name = type(error).__name__ if error else ""
        if "RequestCanceled" in err_type_name:
            return "USER_CANCELLATION", False, "Operation halted by operator"

        # 1. HTTP Status Code Classification
        if status_code:
            if status_code == 400:
                return "CLIENT_ERROR", False, "HTTP 400: Client request error (non-infrastructure)"
            if status_code == 432 or (status_code == 429 and ("usage limit" in err_lower or "exceeds your plan" in err_lower)):
                return "NON_RETRYABLE_QUOTA_ERROR", False, f"HTTP {status_code}: Tavily plan usage limit reached (0 retries)"
            if status_code in cls.NON_RETRYABLE_STATUS_CODES:
                return "NON_RETRYABLE", False, f"HTTP {status_code}: Non-retryable client error"
            if status_code in cls.TRANSIENT_STATUS_CODES:
                return "TRANSIENT", True, f"HTTP {status_code}: Transient server/rate error"

        # 2. String Keyword Analysis
        if any(kw in err_lower for kw in cls.CLIENT_ERROR_KEYWORDS):
            return "CLIENT_ERROR", False, f"Client payload error ({err_str[:60]})"

        if "exceeds your plan" in err_lower or "usage limit" in err_lower or "upgrade your plan" in err_lower:
            return "NON_RETRYABLE_QUOTA_ERROR", False, "Tavily plan usage limit reached (0 retries)"

        for kw in cls.NON_RETRYABLE_KEYWORDS:
            if kw in err_lower:
                return "NON_RETRYABLE", False, f"Non-retryable error ({kw})"

        for kw in cls.TRANSIENT_KEYWORDS:
            if kw in err_lower:
                return "TRANSIENT", True, f"Transient transport/server error ({kw})"

        # 3. Exception Type Analysis
        if any(t in err_type_name for t in ["Timeout", "ConnectionResetError", "ConnectionAbortedError", "ConnectionError", "RemoteDisconnected"]):
            return "TRANSIENT", True, f"Transient connection error ({err_type_name})"

        # Default fallback
        return "UNKNOWN", False, f"Unclassified error: {err_str[:80]}"

    @classmethod
    def classify_state(
        cls,
        subsystem: str,
        error: Any,
        status_code: Optional[int] = None
    ) -> str:
        """
        Returns one of the canonical states:
        SEARCH_TRANSIENT, SEARCH_AUTH, SEARCH_QUOTA, SEARCH_QUOTA_EXCEEDED, SEARCH_UNAVAILABLE
        LLM_TRANSIENT, LLM_AUTH, LLM_QUOTA, LLM_UNAVAILABLE
        GROUNDING_FAILED, CITATION_FAILED
        """
        err_str = str(error).lower() if error else ""
        sub = subsystem.upper()

        if sub == "GROUNDING":
            return "GROUNDING_FAILED"
        if sub == "CITATION":
            return "CITATION_FAILED"

        prefix = "SEARCH" if "SEARCH" in sub or "TAVILY" in sub else "LLM"

        if status_code == 432 or "exceeds your plan" in err_str or "usage limit" in err_str:
            return f"{prefix}_QUOTA_EXCEEDED"
        if status_code in [401, 403] or "unauthorized" in err_str or "invalid api key" in err_str or "forbidden" in err_str:
            return f"{prefix}_AUTH"
        if status_code == 429 or "quota" in err_str:
            return f"{prefix}_QUOTA"
        if status_code in [500, 502, 503, 504, 408] or any(k in err_str for k in cls.TRANSIENT_KEYWORDS):
            return f"{prefix}_TRANSIENT"

        return f"{prefix}_UNAVAILABLE"

    @classmethod
    def get_sanitized_user_message(
        cls,
        subsystem: str,
        error: Any = None,
        status_code: Optional[int] = None
    ) -> str:
        """
        Returns a clean, production-sanitized, user-facing error message.
        Guarantees that raw provider JSON, HTTP 432, Tavily, stack traces,
        API keys, and exception details are NEVER exposed to the user.
        """
        err_str = str(error).lower() if error else ""
        sub = subsystem.upper()

        if "SEARCH" in sub or "TAVILY" in sub:
            if status_code == 432 or "exceeds your plan" in err_str or "usage limit" in err_str or "quota" in err_str:
                return "Live web search is temporarily unavailable because the search provider usage limit has been reached."
            if status_code == 429 or "rate limit" in err_str:
                return "Live web search is temporarily unavailable. Please try again in a moment."
            if status_code in [500, 502, 503, 504, 408] or any(k in err_str for k in cls.TRANSIENT_KEYWORDS):
                return "Live web search is temporarily unavailable. Please try again in a moment."
            return "Live web search is temporarily unavailable."

        # Default LLM subsystem message
        return "I apologize, but all cloud and local AI providers are currently unavailable or in cooldown. Please check your .env API configuration."

    @classmethod
    def build_failure_record(
        cls,
        provider: str,
        model: Optional[str],
        error: Any,
        status_code: Optional[int] = None,
        attempt: int = 1,
        latency_ms: float = 0.0
    ) -> Dict[str, Any]:
        """
        Builds a structured failure telemetry record.
        """
        err_type, retryable, reason = cls.classify(error, status_code)
        canonical_state = cls.classify_state(provider, error, status_code)

        # Sanitize error message to ensure no secrets/keys are leaked
        raw_msg = str(error) if error else reason
        sanitized_msg = re.sub(r'(AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{32}|gsk_[0-9A-Za-z]{48}|Bearer\s+[^\s]+)', '[REDACTED_SECRET]', raw_msg)

        return {
            "provider": provider.lower(),
            "model": model or "unknown",
            "error_type": err_type,
            "canonical_state": canonical_state,
            "http_status": status_code,
            "attempt": attempt,
            "retryable": retryable,
            "error_message": sanitized_msg[:150],
            "reason": reason,
            "timestamp": time.time(),
            "latency_ms": latency_ms
        }
