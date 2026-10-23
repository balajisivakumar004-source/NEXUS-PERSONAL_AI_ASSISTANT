import unittest
from unittest.mock import patch, MagicMock
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.research.research_engine import ResearchEngine

class TestMockFailureHardening(unittest.TestCase):
    def setUp(self):
        self.engine = ResearchEngine()

    def test_case1_xkiro_search_failure_resilience(self):
        """CASE 1: xKiro search failure falls back to remaining providers (Serper/Exa)."""
        with patch.object(self.engine.provider, "search_web", side_effect=Exception("xKiro 500 error")), \
             patch.object(self.engine.serper, "search_web", return_value={"results": [{"title": "Serper result", "url": "https://serper.com/1", "snippet": "A", "source": "serper.com"}]}):
            warnings = []
            results, tel, _ = self.engine.search_subqueries_smart(
                question="battery tech",
                subqueries=["battery tech"],
                results_per_query=3,
                warnings=warnings,
                providers=["xkiro", "serper"],
                depth="standard"
            )
            self.assertEqual(len(results), 1)
            self.assertIn("xkiro", tel["providers_failed"])
            self.assertIn("serper", tel["providers_succeeded"])

    def test_case2_serper_429_rate_limit_resilience(self):
        """CASE 2: Serper 429 rate limit error is handled gracefully without crashing."""
        with patch.object(self.engine.serper, "search_web", side_effect=Exception("HTTP 429 Rate Limit Exceeded")), \
             patch.object(self.engine.provider, "search_web", return_value={"results": [{"title": "xKiro result", "url": "https://xkiro.com/1", "snippet": "B", "source": "xkiro.com"}]}):
            warnings = []
            results, tel, _ = self.engine.search_subqueries_smart(
                question="battery tech",
                subqueries=["battery tech"],
                results_per_query=3,
                warnings=warnings,
                providers=["xkiro", "serper"],
                depth="standard"
            )
            self.assertEqual(len(results), 1)
            self.assertIn("serper", tel["providers_failed"])
            self.assertIn("xkiro", tel["providers_succeeded"])

    def test_case3_exa_timeout_resilience(self):
        """CASE 3: Exa timeout is caught and logged, while other providers succeed."""
        with patch.object(self.engine.exa, "search_web", side_effect=Exception("Exa ReadTimeout")):
            warnings = []
            results, tel, _ = self.engine.search_subqueries_smart(
                question="battery tech",
                subqueries=["battery tech"],
                results_per_query=3,
                warnings=warnings,
                providers=["exa"],
                depth="deep"
            )
            self.assertEqual(len(results), 0)
            self.assertIn("exa", tel["providers_failed"])

    def test_case4_xkiro_fetch_402_circuit_breaker(self):
        """CASE 4: xKiro fetch 402 balance failure trips circuit breaker and directs to Jina."""
        with patch.object(self.engine.provider, "fetch_pages", side_effect=Exception("HTTP 402 Insufficient wallet balance")), \
             patch.object(self.engine.jina_reader, "read_url", return_value={"success": True, "content": "Jina fallback page content for testing."}):
            sources = [{"url": "https://test.com/1", "title": "Test 1"}]
            warnings = []
            fetched, succ, fail, stats, cb = self.engine.fetch_source_pages(
                sources=sources,
                max_fetch=1,
                warnings=warnings,
                depth="standard"
            )
            self.assertEqual(succ, 1)
            self.assertTrue(cb["xkiro_fetch_disabled"])
            self.assertEqual(cb["reason"], "insufficient_balance")
            self.assertEqual(stats["jina_fallback_success"], 1)

    def test_case5_jina_timeout_resilience(self):
        """CASE 5: Jina timeout during fallback is handled cleanly with failure status."""
        with patch.object(self.engine.provider, "fetch_pages", return_value={"results": []}), \
             patch.object(self.engine.jina_reader, "read_url", side_effect=Exception("Jina ReadTimeout")):
            sources = [{"url": "https://test.com/1", "title": "Test 1"}]
            warnings = []
            fetched, succ, fail, stats, cb = self.engine.fetch_source_pages(
                sources=sources,
                max_fetch=1,
                warnings=warnings,
                depth="standard"
            )
            self.assertEqual(fail, 1)
            self.assertEqual(stats["jina_fallback_failed"], 1)

    def test_case6_claim_model_malformed_json_fallback(self):
        """CASE 6: Claim model returning malformed JSON triggers deterministic fallback safely."""
        with patch.object(self.engine.provider, "chat", return_value={"content": "Not valid JSON at all!"}):
            evidence = [{"id": "S1", "title": "Title", "content": "Battery 500 Wh/kg in 2024."}]
            claims, tel = self.engine.cross_check_claims(
                question="battery",
                evidence_pack=evidence,
                depth="standard"
            )
            self.assertGreater(len(claims), 0)
            self.assertEqual(claims[0]["supporting_sources"], ["S1"])

    def test_case7_claim_model_unavailable_fallback(self):
        """CASE 7: When primary and fallback claim models fail, deterministic fallback handles it."""
        with patch.object(self.engine.provider, "chat", side_effect=Exception("503 Service Unavailable")):
            evidence = [{"id": "S1", "title": "Title", "content": "Battery 500 Wh/kg in 2024."}]
            claims, tel = self.engine.cross_check_claims(
                question="battery",
                evidence_pack=evidence,
                depth="standard"
            )
            self.assertGreater(len(claims), 0)

    def test_case8_synthesis_model_unavailable_fallback(self):
        """CASE 8: When synthesis model fails, deterministic structured summary is returned."""
        with patch.object(self.engine.provider, "chat", side_effect=Exception("503 Service Unavailable")):
            evidence = [{"id": "S1", "title": "Title", "url": "https://test.com", "content": "500 Wh/kg."}]
            rep = self.engine.synthesize_report(
                question="battery",
                evidence_pack=evidence,
                depth="standard",
                claim_matrix=[{"statement": "500 Wh/kg", "supporting_sources": ["S1"]}]
            )
            self.assertIn("Executive Summary", rep)
            self.assertIn("Key Findings", rep)
            self.assertIn("[S1]", rep)

if __name__ == "__main__":
    unittest.main()
