"""
NEXUS Serper Research Provider Module (Compatibility Re-export)
===============================================================
Re-exports consolidated Serper provider client, exceptions, and helpers
from core.providers.serper_provider for research engine consumers.
"""

from core.providers.serper_provider import (
    SerperProvider,
    serper_provider,
    get_provider,
    search_web,
    mask_credential,
    SerperError,
    SerperAuthError,
    SerperForbiddenError,
    SerperRateLimitError,
    SerperAPIError,
    SerperTimeoutError,
    SerperNetworkError,
    SerperResponseError,
)

__all__ = [
    "SerperProvider",
    "serper_provider",
    "get_provider",
    "search_web",
    "mask_credential",
    "SerperError",
    "SerperAuthError",
    "SerperForbiddenError",
    "SerperRateLimitError",
    "SerperAPIError",
    "SerperTimeoutError",
    "SerperNetworkError",
    "SerperResponseError",
]
