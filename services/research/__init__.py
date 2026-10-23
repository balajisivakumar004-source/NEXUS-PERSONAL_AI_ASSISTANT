"""
NEXUS Research Services Package
"""

from services.research.xkiro_provider import (
    XKiroProvider,
    xkiro_provider,
    get_models,
    search_web,
    fetch_pages,
    chat,
    mask_credential,
    XKiroError,
    XKiroAuthError,
    XKiroForbiddenError,
    XKiroRateLimitError,
    XKiroAPIError,
    XKiroTimeoutError,
    XKiroNetworkError,
    XKiroResponseError
)

from services.research.research_engine import (
    ResearchEngine,
    research_engine,
    run_research,
    clean_page_content,
    canonicalize_url,
    DEPTH_PROFILES
)

from services.research.exa_provider import (
    ExaProvider,
    exa_provider,
    search_web as exa_search_web,
    ExaError,
    ExaAuthError,
    ExaForbiddenError,
    ExaRateLimitError,
    ExaAPIError,
    ExaTimeoutError,
    ExaNetworkError,
    ExaResponseError
)

from services.research.serper_provider import (
    SerperProvider,
    serper_provider,
    search_web as serper_search_web,
    SerperError,
    SerperAuthError,
    SerperForbiddenError,
    SerperRateLimitError,
    SerperAPIError,
    SerperTimeoutError,
    SerperNetworkError,
    SerperResponseError
)

from services.research.jina_reader_provider import (
    JinaReaderProvider,
    jina_reader_provider,
    read_url as jina_read_url,
    parse_jina_text_response,
    JinaError,
    JinaAuthError,
    JinaForbiddenError,
    JinaRateLimitError,
    JinaAPIError,
    JinaTimeoutError,
    JinaNetworkError,
    JinaResponseError
)

from services.research.quick_research_engine import (
    QuickResearchEngine,
    quick_research_engine,
    run_quick_research
)

from services.research.free_tier_policy import (
    is_free_mode_enabled,
    is_free_model,
    is_free_provider_route,
    check_provider_error_for_billing_failure,
    make_free_quota_exhausted_error,
    make_paid_route_blocked_error,
    print_free_policy_startup_summary,
    policy_manager,
    FreeTierPolicyManager,
    FREE_GEMINI_MODELS,
    FREE_OPENROUTER_MODELS,
    FREE_SEARCH_PROVIDERS,
    FREE_READER_PROVIDERS
)

__all__ = [
    "is_free_mode_enabled",
    "is_free_model",
    "is_free_provider_route",
    "check_provider_error_for_billing_failure",
    "make_free_quota_exhausted_error",
    "make_paid_route_blocked_error",
    "print_free_policy_startup_summary",
    "policy_manager",
    "FreeTierPolicyManager",
    "FREE_GEMINI_MODELS",
    "FREE_OPENROUTER_MODELS",
    "FREE_SEARCH_PROVIDERS",
    "FREE_READER_PROVIDERS",
    "QuickResearchEngine",
    "quick_research_engine",
    "run_quick_research",
    "XKiroProvider",
    "xkiro_provider",
    "get_models",
    "search_web",
    "fetch_pages",
    "chat",
    "mask_credential",
    "XKiroError",
    "XKiroAuthError",
    "XKiroForbiddenError",
    "XKiroRateLimitError",
    "XKiroAPIError",
    "XKiroTimeoutError",
    "XKiroNetworkError",
    "XKiroResponseError",
    "ResearchEngine",
    "research_engine",
    "run_research",
    "clean_page_content",
    "canonicalize_url",
    "DEPTH_PROFILES",
    "ExaProvider",
    "exa_provider",
    "exa_search_web",
    "ExaError",
    "ExaAuthError",
    "ExaForbiddenError",
    "ExaRateLimitError",
    "ExaAPIError",
    "ExaTimeoutError",
    "ExaNetworkError",
    "ExaResponseError",
    "SerperProvider",
    "serper_provider",
    "serper_search_web",
    "SerperError",
    "SerperAuthError",
    "SerperForbiddenError",
    "SerperRateLimitError",
    "SerperAPIError",
    "SerperTimeoutError",
    "SerperNetworkError",
    "SerperResponseError",
    "JinaReaderProvider",
    "jina_reader_provider",
    "jina_read_url",
    "parse_jina_text_response",
    "JinaError",
    "JinaAuthError",
    "JinaForbiddenError",
    "JinaRateLimitError",
    "JinaAPIError",
    "JinaTimeoutError",
    "JinaNetworkError",
    "JinaResponseError"
]
