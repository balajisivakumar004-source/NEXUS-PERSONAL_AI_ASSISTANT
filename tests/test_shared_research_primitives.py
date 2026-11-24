"""
Unit test suite for NEXUS Shared Research Primitives (core.research.common).
Covers citation validation, URL canonicalization, and domain taxonomy classification.
"""

import unittest
from core.research.common.citations import (
    validate_citations,
    validate_quick_citations,
    CITATION_TOKEN_REGEX
)
from core.research.common.url_utils import (
    canonicalize_url,
    extract_domain,
    extract_clean_domain,
    TRACKING_PARAMS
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
    classify_quick_source_type
)


class TestSharedCitationPrimitives(unittest.TestCase):
    """Tests for shared citation validation logic."""

    def test_valid_citation_ids(self):
        text = "Evidence point A [S1] and evidence point B [S2]."
        cleaned, cited = validate_citations(text, ["S1", "S2"])
        self.assertEqual(cited, ["S1", "S2"])
        self.assertIn("[S1]", cleaned)
        self.assertIn("[S2]", cleaned)

    def test_case_insensitivity_and_normalization(self):
        text = "Lower case token [s1] and [S2]."
        cleaned, cited = validate_citations(text, ["S1", "S2"])
        self.assertEqual(cited, ["S1", "S2"])
        self.assertIn("[S1]", cleaned)
        self.assertNotIn("[s1]", cleaned)

    def test_unknown_citation_ids_stripped(self):
        text = "Known point [S1] and fabricated point [S99]."
        cleaned, cited = validate_citations(text, ["S1"])
        self.assertEqual(cited, ["S1"])
        self.assertIn("[S1]", cleaned)
        self.assertNotIn("[S99]", cleaned)

    def test_mixed_valid_and_invalid_citations(self):
        text = "Data [S1], [S3], [S5] alongside invalid [S2] and [S10]."
        cleaned, cited = validate_citations(text, ["S1", "S3", "S5"])
        self.assertEqual(cited, ["S1", "S3", "S5"])
        self.assertIn("[S1]", cleaned)
        self.assertIn("[S3]", cleaned)
        self.assertIn("[S5]", cleaned)
        self.assertNotIn("[S2]", cleaned)
        self.assertNotIn("[S10]", cleaned)

    def test_numeric_sorting_order(self):
        text = "Citations out of order: [S10] then [S2] then [S1]."
        cleaned, cited = validate_citations(text, ["S1", "S2", "S10"])
        self.assertEqual(cited, ["S1", "S2", "S10"])

    def test_empty_source_sets(self):
        text = "Report with [S1] and [S2]."
        cleaned, cited = validate_citations(text, [])
        self.assertEqual(cited, [])
        self.assertNotIn("[S1]", cleaned)
        self.assertNotIn("[S2]", cleaned)

    def test_empty_content(self):
        cleaned, cited = validate_citations("", ["S1", "S2"])
        self.assertEqual(cleaned, "")
        self.assertEqual(cited, [])

        cleaned_none, cited_none = validate_citations(None, ["S1"])
        self.assertEqual(cleaned_none, "")
        self.assertEqual(cited_none, [])

    def test_whitespace_and_punctuation_normalization(self):
        text = "Punctuation test before period [S9] . Also before comma [S9] , and double   spaces."
        cleaned, cited = validate_citations(text, ["S1"])
        self.assertEqual(cited, [])
        self.assertNotIn(" .", cleaned)
        self.assertNotIn(" ,", cleaned)
        self.assertNotIn("  ", cleaned)

    def test_compatibility_alias_validate_quick_citations(self):
        text = "Quick citation test [S1] [S4]."
        cleaned, cited = validate_quick_citations(text, ["S1"])
        self.assertEqual(cited, ["S1"])
        self.assertIn("[S1]", cleaned)
        self.assertNotIn("[S4]", cleaned)


class TestSharedURLUtilities(unittest.TestCase):
    """Tests for shared URL canonicalization and domain extraction."""

    def test_extract_domain_standard(self):
        self.assertEqual(extract_domain("https://www.example.com/path"), "example.com")
        self.assertEqual(extract_domain("http://sub.domain.org/page"), "sub.domain.org")
        self.assertEqual(extract_domain("https://nature.com/articles/123"), "nature.com")

    def test_extract_domain_edge_cases(self):
        self.assertEqual(extract_domain(""), "unknown")
        self.assertEqual(extract_domain(None), "unknown")
        self.assertEqual(extract_domain("not-a-valid-url"), "unknown")
        self.assertEqual(extract_domain("   "), "unknown")

    def test_compatibility_alias_extract_clean_domain(self):
        self.assertEqual(extract_clean_domain("https://www.ieee.org/"), "ieee.org")
        self.assertEqual(extract_clean_domain("http://github.com/repo"), "github.com")

    def test_canonicalize_url_scheme_and_netloc(self):
        c1 = canonicalize_url("https://www.example.com/test")
        c2 = canonicalize_url("http://www.example.com/test")
        self.assertEqual(c1, "https://example.com/test")
        self.assertEqual(c2, "http://example.com/test")

    def test_canonicalize_url_strips_fragments_and_tracking(self):
        url = "https://www.example.com/page?utm_source=twitter&utm_medium=cpc&id=42#header"
        c = canonicalize_url(url)
        self.assertEqual(c, "https://example.com/page?id=42")
        self.assertNotIn("utm_source", c)
        self.assertNotIn("header", c)

    def test_canonicalize_url_trailing_slashes(self):
        self.assertEqual(canonicalize_url("https://example.com/path/"), "https://example.com/path")
        self.assertEqual(canonicalize_url("https://example.com/"), "https://example.com/")

    def test_canonicalize_url_empty_and_invalid(self):
        self.assertEqual(canonicalize_url(""), "")
        self.assertEqual(canonicalize_url(None), "")
        self.assertEqual(canonicalize_url(123), "")


class TestSharedDomainTaxonomy(unittest.TestCase):
    """Tests for shared domain taxonomy sets and classification policies."""

    def test_exact_shared_domain_sets_populated(self):
        self.assertEqual(len(STANDARDS_DOMAINS), 12)
        self.assertIn("w3.org", STANDARDS_DOMAINS)
        self.assertIn("ieee.org", STANDARDS_DOMAINS)

        self.assertEqual(len(NEWS_DOMAINS), 16)
        self.assertIn("reuters.com", NEWS_DOMAINS)
        self.assertIn("apnews.com", NEWS_DOMAINS)

        self.assertEqual(len(COMMUNITY_DOMAINS), 6)
        self.assertIn("reddit.com", COMMUNITY_DOMAINS)
        self.assertIn("stackoverflow.com", COMMUNITY_DOMAINS)

        self.assertEqual(len(BLOG_DOMAINS), 7)
        self.assertIn("medium.com", BLOG_DOMAINS)
        self.assertIn("substack.com", BLOG_DOMAINS)

    def test_tld_classification(self):
        self.assertTrue(all(tld.startswith('.') for tld in OFFICIAL_TLDS))
        self.assertTrue(all(tld.startswith('.') for tld in ACADEMIC_TLDS))
        self.assertEqual(GOV_ACADEMIC_TLDS, set(OFFICIAL_TLDS).union(set(ACADEMIC_TLDS)))

    def test_classify_research_source_type_precedence(self):
        # 1. Tech publication priority (spectrum.ieee.org categorized as tech_pub despite ieee.org being standards)
        res = classify_research_source_type({"url": "https://spectrum.ieee.org/story"})
        self.assertEqual(res, "technical_publication")

        # 2. Standards
        res = classify_research_source_type({"url": "https://www.w3.org/TR/html5"})
        self.assertEqual(res, "standards")

        # 3. Official government
        res = classify_research_source_type({"url": "https://www.whitehouse.gov/briefing"})
        self.assertEqual(res, "official")

        # 4. Academic
        res = classify_research_source_type({"url": "https://www.nature.com/articles/123"})
        self.assertEqual(res, "academic")

        # 5. News
        res = classify_research_source_type({"url": "https://www.reuters.com/business"})
        self.assertEqual(res, "news")

        # 6. Community
        res = classify_research_source_type({"url": "https://reddit.com/r/python"})
        self.assertEqual(res, "community")

        # 7. Blog
        res = classify_research_source_type({"url": "https://medium.com/@author/post"})
        self.assertEqual(res, "blog")

        # 8. Unknown fallback
        res = classify_research_source_type({"url": "https://unregistered-domain-12345.com"})
        self.assertEqual(res, "unknown")

    def test_classify_quick_source_type_precedence(self):
        # 1. Official
        res = classify_quick_source_type("https://www.cdc.gov/flu")
        self.assertEqual(res, "official")

        # 2. Academic
        res = classify_quick_source_type("https://arxiv.org/abs/2101.00001")
        self.assertEqual(res, "academic")

        # 3. Standards
        res = classify_quick_source_type("https://www.ietf.org/rfc/rfc1234.txt")
        self.assertEqual(res, "standards")

        # 4. Company primary
        res = classify_quick_source_type("https://developer.mozilla.org/en-US/")
        self.assertEqual(res, "company_primary")

        # 5. General fallback
        res = classify_quick_source_type("https://unregistered-random-xyz.org")
        self.assertEqual(res, "general")

    def test_feature_specific_differences_preserved(self):
        # greencarreports.com is in research_engine's tech pub, but not quick_research_engine
        re_res = classify_research_source_type({"url": "https://greencarreports.com/news/123"})
        qre_res = classify_quick_source_type("https://greencarreports.com/news/123")
        self.assertEqual(re_res, "technical_publication")
        self.assertEqual(qre_res, "general")


if __name__ == "__main__":
    unittest.main()
