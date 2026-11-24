"""
Shared URL parsing, canonicalization, and domain normalization utilities.
Centralizes URL processing across NEXUS research and search modules.
"""

from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
from typing import Set

# Tracking parameters to strip during URL deduplication & canonicalization
TRACKING_PARAMS: Set[str] = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'utm_id', 'ref', 'source', 'fbclid', 'gclid', '_ga', '_gl', 'ncid',
    'mbid', 'cmpid', 'rss', 'curator', 'spm', 'from', 'feature'
}


def extract_domain(raw_url: str) -> str:
    """
    Extracts a clean lowercase domain name without 'www.' prefix.
    Returns 'unknown' on empty, non-string, or invalid URLs.
    """
    if not raw_url or not isinstance(raw_url, str):
        return "unknown"
    try:
        netloc = urlparse(raw_url.strip()).netloc.lower()
        if netloc.startswith("www."):
            return netloc[4:]
        return netloc or "unknown"
    except Exception:
        return "unknown"


# Compatibility alias for quick_research_engine and speed_optimizer
extract_clean_domain = extract_domain


def canonicalize_url(raw_url: str) -> str:
    """
    Standardizes a URL for deduplication and caching:
      - Lowercases scheme & netloc
      - Strips 'www.' prefix
      - Strips fragment (#)
      - Strips tracking query parameters (utm_*, ref, etc.)
      - Strips trailing slash on path (ensures root is '/')
    """
    if not raw_url or not isinstance(raw_url, str):
        return ""

    raw_clean = raw_url.strip()
    try:
        parsed = urlparse(raw_clean)
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]

        path = parsed.path.rstrip("/")
        if not path:
            path = "/"

        # Filter query params
        if parsed.query:
            query_pairs = parse_qsl(parsed.query, keep_blank_values=False)
            filtered_pairs = [(k, v) for k, v in query_pairs if k.lower() not in TRACKING_PARAMS]
            filtered_pairs.sort()
            clean_query = urlencode(filtered_pairs)
        else:
            clean_query = ""

        return urlunparse((scheme, netloc, path, "", clean_query, ""))
    except Exception:
        return raw_clean.rstrip("/")
