"""
NEXUS Shared Research Primitives (core.research.common).
Extracts common citation validation, URL canonicalization, and domain taxonomy
primitives across deep and quick research pipelines.
"""

from core.research.common.citations import (
    validate_citations,
    validate_quick_citations,
    CITATION_TOKEN_REGEX,
)

from core.research.common.url_utils import (
    extract_domain,
    extract_clean_domain,
    canonicalize_url,
    TRACKING_PARAMS,
)

from core.research.common.domain_taxonomy import (
    STANDARDS_DOMAINS,
    NEWS_DOMAINS,
    COMMUNITY_DOMAINS,
    BLOG_DOMAINS,
    OFFICIAL_TLDS,
    ACADEMIC_TLDS,
    GOV_ACADEMIC_TLDS,
    COMPANY_PRIMARY_SUBDOMAINS,
    LOW_QUALITY_INDICATORS,
    FINGERPRINT_STOP_WORDS,
    BASE_OFFICIAL_DOMAINS,
    BASE_ACADEMIC_DOMAINS,
    BASE_TECH_PUB_DOMAINS,
    RESEARCH_OFFICIAL_DOMAINS,
    RESEARCH_ACADEMIC_DOMAINS,
    RESEARCH_TECH_PUB_DOMAINS,
    HIGH_AUTHORITY_DOMAINS,
    QUICK_OFFICIAL_DOMAINS,
    QUICK_ACADEMIC_DOMAINS,
    QUICK_TECH_PUB_DOMAINS,
    classify_research_source_type,
    classify_quick_source_type,
)

__all__ = [
    # Citations
    "validate_citations",
    "validate_quick_citations",
    "CITATION_TOKEN_REGEX",
    # URL utilities
    "extract_domain",
    "extract_clean_domain",
    "canonicalize_url",
    "TRACKING_PARAMS",
    # Domain Taxonomy
    "STANDARDS_DOMAINS",
    "NEWS_DOMAINS",
    "COMMUNITY_DOMAINS",
    "BLOG_DOMAINS",
    "OFFICIAL_TLDS",
    "ACADEMIC_TLDS",
    "GOV_ACADEMIC_TLDS",
    "COMPANY_PRIMARY_SUBDOMAINS",
    "LOW_QUALITY_INDICATORS",
    "FINGERPRINT_STOP_WORDS",
    "BASE_OFFICIAL_DOMAINS",
    "BASE_ACADEMIC_DOMAINS",
    "BASE_TECH_PUB_DOMAINS",
    "RESEARCH_OFFICIAL_DOMAINS",
    "RESEARCH_ACADEMIC_DOMAINS",
    "RESEARCH_TECH_PUB_DOMAINS",
    "HIGH_AUTHORITY_DOMAINS",
    "QUICK_OFFICIAL_DOMAINS",
    "QUICK_ACADEMIC_DOMAINS",
    "QUICK_TECH_PUB_DOMAINS",
    "classify_research_source_type",
    "classify_quick_source_type",
]
