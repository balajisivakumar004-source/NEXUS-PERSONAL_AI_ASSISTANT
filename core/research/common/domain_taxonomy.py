"""
Shared domain taxonomy, authority metadata, and source classification rules for NEXUS.
Centralizes genuinely shared domain metadata while preserving engine-specific
classification precedence and scoring rules.
"""

from urllib.parse import urlparse
from typing import Dict, Any, Set, Tuple

# ---------------------------------------------------------------------
# 1. Genuinely Shared Domain Sets (100% Identical Across Engines)
# ---------------------------------------------------------------------

STANDARDS_DOMAINS: Set[str] = {
    'w3.org', 'ieee.org', 'iso.org', 'ietf.org', 'nist.gov', 'sae.org',
    'iec.ch', 'itu.int', '3gpp.org', 'ansi.org', 'bluetooth.com', 'usb.org'
}

NEWS_DOMAINS: Set[str] = {
    'reuters.com', 'apnews.com', 'bloomberg.com', 'bbc.com', 'wsj.com',
    'ft.com', 'nytimes.com', 'theguardian.com', 'thehindu.com', 'economist.com',
    'cnbc.com', 'forbes.com', 'marketwatch.com', 'nikkei.com', 'politico.com',
    'washingtonpost.com'
}

COMMUNITY_DOMAINS: Set[str] = {
    'reddit.com', 'quora.com', 'stackoverflow.com', 'stackexchange.com',
    'news.ycombinator.com', 'discord.com'
}

BLOG_DOMAINS: Set[str] = {
    'medium.com', 'substack.com', 'blogspot.com', 'wordpress.com',
    'ghost.io', 'hashnode.dev', 'dev.to'
}

OFFICIAL_TLDS: Tuple[str, ...] = (
    '.gov', '.mil', '.int', '.gov.in', '.nic.in', '.gov.uk', '.gov.au', '.gc.ca', '.europa.eu'
)

ACADEMIC_TLDS: Tuple[str, ...] = (
    '.edu', '.ac.uk', '.edu.in', '.ac.in'
)

GOV_ACADEMIC_TLDS: Set[str] = set(OFFICIAL_TLDS).union(set(ACADEMIC_TLDS))

COMPANY_PRIMARY_SUBDOMAINS: Tuple[str, ...] = (
    'investor.', 'ir.', 'newsroom.', 'press.', 'developer.', 'docs.', 'engineering.', 'research.', 'about.'
)

LOW_QUALITY_INDICATORS: Set[str] = {
    'buzzfeed', 'clickbait', 'pinterest', 'answers.yahoo', 'brainly',
    'answers.com', 'coupon', 'deals', 'survey', 'freebie', 'keygen', 'crack'
}

FINGERPRINT_STOP_WORDS: Set[str] = {
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'have', 'about',
    'will', 'into', 'after', 'more', 'than', 'over', 'says', 'said', 'what',
    'where', 'when', 'which', 'who', 'how', 'why', 'are', 'was', 'were',
    'has', 'had', 'been', 'its', 'their', 'they', 'them', 'his', 'her',
    'new', 'top', 'best', 'out', 'all', 'can', 'could', 'may', 'might',
    'report', 'reports', 'article', 'news', 'update', 'updates', 'latest'
}

# ---------------------------------------------------------------------
# 2. Base Domain Registries & Engine-Specific Compositions
# ---------------------------------------------------------------------

BASE_OFFICIAL_DOMAINS: Set[str] = {
    'who.int', 'nasa.gov', 'un.org', 'cdc.gov', 'fda.gov', 'energy.gov',
    'whitehouse.gov', 'epa.gov', 'nhtsa.gov', 'darpa.mil', 'uspto.gov',
    'ornl.gov', 'anl.gov', 'lbl.gov', 'nrel.gov', 'pnl.gov', 'sandia.gov'
}

BASE_ACADEMIC_DOMAINS: Set[str] = {
    'arxiv.org', 'nature.com', 'sciencedirect.com', 'cell.com', 'springer.com',
    'pnas.org', 'biorxiv.org', 'chemrxiv.org', 'medrxiv.org', 'science.org',
    'thelancet.com', 'nejm.org', 'royalsocietypublishing.org', 'frontiersin.org',
    'mdpi.com', 'plos.org', 'wiley.com', 'tandfonline.com', 'cambridge.org',
    'oxfordacademic.com', 'iop.org', 'aps.org', 'acs.org', 'rsc.org'
}

BASE_TECH_PUB_DOMAINS: Set[str] = {
    'spectrum.ieee.org', 'arstechnica.com', 'anandtech.com', 'semianalysis.com',
    'battery-news.com', 'electrek.co', 'chargedevs.com', 'cleantechnica.com',
    'techcrunch.com', 'theverge.com', 'wired.com', 'developer.mozilla.org',
    'docs.python.org', 'github.com', 'tomshardware.com', 'venturebeat.com',
    'zdnet.com', 'engadget.com', 'slashdot.org', 'thenextweb.com', 'eetimes.com',
    'electronicdesign.com', 'batteriesnews.com', 'green-car-congress.com'
}

# Research Engine specific domain sets (preserves exact historical definitions)
RESEARCH_OFFICIAL_DOMAINS: Set[str] = set(BASE_OFFICIAL_DOMAINS)
RESEARCH_ACADEMIC_DOMAINS: Set[str] = BASE_ACADEMIC_DOMAINS.union({
    'nih.gov', 'ncbi.nlm.nih.gov', 'pubmed.ncbi.nlm.nih.gov'
})
RESEARCH_TECH_PUB_DOMAINS: Set[str] = BASE_TECH_PUB_DOMAINS.union({'greencarreports.com'})
HIGH_AUTHORITY_DOMAINS: Set[str] = RESEARCH_OFFICIAL_DOMAINS.union(
    RESEARCH_ACADEMIC_DOMAINS
).union(STANDARDS_DOMAINS).union(NEWS_DOMAINS)

# Quick Research Engine specific domain sets (preserves exact historical definitions)
QUICK_OFFICIAL_DOMAINS: Set[str] = BASE_OFFICIAL_DOMAINS.union({'ncbi.nlm.nih.gov', 'nih.gov'})
QUICK_ACADEMIC_DOMAINS: Set[str] = set(BASE_ACADEMIC_DOMAINS)
QUICK_TECH_PUB_DOMAINS: Set[str] = set(BASE_TECH_PUB_DOMAINS)


# ---------------------------------------------------------------------
# 3. Deterministic Classification Functions
# ---------------------------------------------------------------------

def classify_research_source_type(item: Dict[str, Any]) -> str:
    """
    Deterministically classifies a search result candidate into a standardized source type:
      - 'official'
      - 'academic'
      - 'standards'
      - 'company_primary'
      - 'technical_publication'
      - 'news'
      - 'community'
      - 'blog'
      - 'unknown'
    """
    url = (item.get("url") or "").lower().strip()
    source = (item.get("source") or "").lower().strip()
    title = (item.get("title") or "").lower().strip()

    try:
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = parsed.path.lower()
    except Exception:
        netloc = ""
        path = ""

    # 1. Technical Publications & Deep Industry Analysis (check first to catch specific tech media subdomains like spectrum.ieee.org)
    if any(t_dom in netloc or netloc == t_dom for t_dom in RESEARCH_TECH_PUB_DOMAINS):
        return "technical_publication"

    # 2. Standards Bodies (check standards paths or specific standards org domains)
    if any(s_dom == netloc or netloc.endswith('.' + s_dom) for s_dom in STANDARDS_DOMAINS) or any(s in path for s in ('/standards/', '/spec/', '/rfc/')):
        if not any(t_dom in netloc for t_dom in RESEARCH_TECH_PUB_DOMAINS):
            return "standards"

    # 3. Official / Government
    if any(netloc.endswith(tld) for tld in ('.gov', '.mil', '.int', '.gov.in', '.nic.in', '.gov.uk', '.gov.au', '.gc.ca', '.europa.eu')):
        return "official"
    if any(o_dom == netloc or netloc.endswith('.' + o_dom) for o_dom in RESEARCH_OFFICIAL_DOMAINS):
        return "official"

    # 4. Academic & Scientific Research
    if any(netloc.endswith(tld) for tld in ('.edu', '.ac.uk', '.edu.in', '.ac.in')):
        return "academic"
    if any(a_dom == netloc or netloc.endswith('.' + a_dom) for a_dom in RESEARCH_ACADEMIC_DOMAINS):
        return "academic"
    if any(kw in path or kw in url for kw in ('/doi/', '/pmc/articles/', '/abs/', 'academic.oup.com', 'journals.', '/article/s')):
        return "academic"

    # 5. Community / Forums / Q&A
    if any(c_dom in netloc for c_dom in COMMUNITY_DOMAINS) or any(ind in netloc for ind in ('forum.', 'discuss.', 'community.')):
        return "community"

    # 6. Blogs & User-generated Publish Platforms
    if any(b_dom in netloc for b_dom in BLOG_DOMAINS) or '.blogspot.' in netloc or '.wordpress.' in netloc:
        return "blog"

    # 7. Major Reputable News Agencies
    if any(n_dom in netloc for n_dom in NEWS_DOMAINS):
        return "news"

    # 8. Company Primary / Official Announcements / Engineering Specs
    company_subdomains = ('investor.', 'ir.', 'newsroom.', 'press.', 'developer.', 'docs.', 'engineering.', 'research.', 'about.')
    if any(netloc.startswith(sub) for sub in company_subdomains):
        return "company_primary"
    if any(term in path or term in title for term in ('press-release', 'press release', 'investor relations', 'whitepaper', 'datasheet', 'technical specifications')):
        if not any(n_dom in netloc for n_dom in NEWS_DOMAINS) and not any(t_dom in netloc for t_dom in RESEARCH_TECH_PUB_DOMAINS):
            return "company_primary"

    # Fallback heuristics
    if "news" in netloc or "times" in netloc or "post" in netloc or "daily" in netloc or "journal" in netloc:
        return "news"
    if "tech" in netloc or "dev" in netloc or "code" in netloc or "eng" in netloc:
        return "technical_publication"

    return "unknown"


def classify_quick_source_type(url: str, title: str = "") -> str:
    """
    Classifies a search result candidate using QuickResearchEngine precedence rules:
      1. Official TLDs or Official domains
      2. Academic TLDs or Academic domains or DOI/PMC/abs paths
      3. Standards domains or spec/standards paths
      4. Company primary subdomains
      5. Technical publications
      6. News
      7. Blog
      8. Community
      9. General (fallback)
    """
    try:
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = parsed.path.lower()
    except Exception:
        netloc = "unknown"
        path = ""

    domain = netloc or "unknown"

    if any(domain.endswith(tld) for tld in OFFICIAL_TLDS) or domain in QUICK_OFFICIAL_DOMAINS:
        return "official"
    if any(domain.endswith(tld) for tld in ACADEMIC_TLDS) or domain in QUICK_ACADEMIC_DOMAINS or '/doi/' in path or '/pmc/' in path or '/abs/' in path:
        return "academic"
    if domain in STANDARDS_DOMAINS or any(s in path for s in ('/standards/', '/spec/', '/rfc/')):
        return "standards"
    if any(domain.startswith(sub) for sub in COMPANY_PRIMARY_SUBDOMAINS):
        return "company_primary"
    if domain in QUICK_TECH_PUB_DOMAINS:
        return "technical_publication"
    if domain in NEWS_DOMAINS:
        return "news"
    if domain in BLOG_DOMAINS:
        return "blog"
    if domain in COMMUNITY_DOMAINS:
        return "community"
    return "general"
