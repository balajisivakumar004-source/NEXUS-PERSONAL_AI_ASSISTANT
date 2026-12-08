"""
NEXUS Exa Research Provider Module (Compatibility Re-export)
============================================================
Re-exports consolidated Exa provider client, exceptions, and helpers
from core.providers.exa_provider for research engine consumers.
"""

from core.providers.exa_provider import (
    ExaProvider,
    exa_provider,
    get_provider,
    search_web,
    mask_credential,
    ExaError,
    ExaAuthError,
    ExaForbiddenError,
    ExaRateLimitError,
    ExaAPIError,
    ExaTimeoutError,
    ExaNetworkError,
    ExaResponseError,
)

__all__ = [
    "ExaProvider",
    "exa_provider",
    "get_provider",
    "search_web",
    "mask_credential",
    "ExaError",
    "ExaAuthError",
    "ExaForbiddenError",
    "ExaRateLimitError",
    "ExaAPIError",
    "ExaTimeoutError",
    "ExaNetworkError",
    "ExaResponseError",
]
