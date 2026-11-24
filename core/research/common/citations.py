"""
Shared citation validation and normalization primitives for NEXUS research engines.
Extracts and centralizes citation validation logic across deep and quick research pipelines.
"""

import re
import logging
from typing import List, Tuple, Set, Union, Optional

logger = logging.getLogger("nexus.research.citations")

# Standard citation pattern: [S1], [S2], etc. (case-insensitive)
CITATION_TOKEN_REGEX = re.compile(r'\[(S\d+)\]', flags=re.IGNORECASE)


def validate_citations(
    report_text: str,
    valid_source_ids: Union[List[str], Set[str]],
    caller_label: Optional[str] = None
) -> Tuple[str, List[str]]:
    """
    Validates [S#] citations in report text.
    Preserves valid citations, strips unsupported/out-of-range citations,
    normalizes punctuation and whitespace, and returns cleaned text with a
    numerically sorted list of unique cited IDs.

    Args:
        report_text: Raw synthesized text containing citation tokens.
        valid_source_ids: Iterable of valid source IDs (e.g. ['S1', 'S2']).
        caller_label: Optional prefix for warning logs (e.g. 'ResearchEngine').

    Returns:
        Tuple of (cleaned_report_text, sorted_list_of_cited_ids).
    """
    if not report_text:
        return "", []

    valid_set = set(valid_source_ids) if valid_source_ids else set()
    found_citations: Set[str] = set()
    log_prefix = f"[{caller_label}] " if caller_label else "[CitationValidator] "

    def citation_replacer(match: re.Match) -> str:
        token = match.group(1).upper()
        if token in valid_set:
            found_citations.add(token)
            return f"[{token}]"
        logger.warning(f"{log_prefix}Stripped invalid citation [{token}].")
        return ""

    cleaned_report = CITATION_TOKEN_REGEX.sub(citation_replacer, report_text)
    cleaned_report = re.sub(r' +', ' ', cleaned_report)
    cleaned_report = re.sub(r' \.', '.', cleaned_report)
    cleaned_report = re.sub(r' \,', ',', cleaned_report)

    sorted_cited = sorted(
        list(found_citations),
        key=lambda x: int(x[1:]) if x[1:].isdigit() else 999
    )

    return cleaned_report, sorted_cited


# Compatibility alias for quick research engine callers
validate_quick_citations = validate_citations
