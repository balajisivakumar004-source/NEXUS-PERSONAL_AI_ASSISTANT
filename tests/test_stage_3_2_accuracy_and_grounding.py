"""
NEXUS Phase 3 Step 3.2 Accuracy, Grounding & Verification Test Suite (Remediated)
================================================================================
File: tests/test_stage_3_2_accuracy_and_grounding.py

Tests all 25 core verification scenarios and the complete set of adversarial cases:
1. Exact source-supported factual assertion.
2. Negation inversion.
3. Predicate substitution (high lexical overlap with opposing predicate).
4. Reversed subject/object roles.
5. Attribution stripping.
6. Numerical magnitude mismatch on the same metric.
7. Different entities and metrics with different numbers (disparate metrics).
8. Unit mismatch.
9. Date/year mismatch.
10. Partial phrase or n-gram overlap without factual support.
11. URL-only evidence.
12. Empty and missing snippets.
13. None and empty source collections.
14. Mixed corroborated and unsupported claims.
15. Unparseable factual assertions (grammatically fragmented/unresolvable factual text).
16. Missing grounding result in the validation pipeline.
17. Complete corroboration with all five prerequisites.
18. Contradictory sources.
19. Source-unavailable behavior.
20. General knowledge alongside live factual claims.
21. Existing arithmetic correction: 15 + 27 = 99 -> 15 + 27 = 42.
22. Existing tool-claim sanitization.
23. Existing citation validation.
24. Legacy standalone uncertainty-classification compatibility.
25. Fast-path accuracy and adversarial bypass routing (Finding 3.1-01).
26. Adversarial: destroyed vs preserved.
27. Adversarial: approved vs rejected.
28. Adversarial: increased vs decreased.
29. Adversarial: acquired vs abandoned.
30. Adversarial: sued A vs sued B.
31. Adversarial: keyword stuffing and irrelevant overlapping words.
32. Adversarial: unrecognized action verb fails closed.
"""

import os
import sys
import unittest
import tempfile
import shutil
from unittest.mock import patch, MagicMock

# Ensure repo root is on sys.path
_repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)

# Isolated test harness environment variables to prevent production datastore mutations
os.environ["NEXUS_TEST_MODE"] = "1"
_temp_dir = tempfile.mkdtemp(prefix="nexus_test_stage_3_2_")
os.environ["NEXUS_MEMORY_FILE"] = os.path.join(_temp_dir, "nexus_memory.json")
os.environ["NEXUS_AUTH_DIR"] = os.path.join(_temp_dir, "auth")
os.environ["NEXUS_SHIELD_DB"] = os.path.join(_temp_dir, "nexus_shield.db")
os.makedirs(os.environ["NEXUS_AUTH_DIR"], exist_ok=True)

from core.verification.claim_grounding import (
    ClaimGroundingEvaluator,
    GroundingVerdict,
    GroundingCheckResult
)
from core.verification.response_validator import (
    ResponseValidator,
    UncertaintyLevel
)
from ai.brain_manager import brain_manager


class TestStage32AccuracyAndGrounding(unittest.TestCase):

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_temp_dir, ignore_errors=True)

    # 1. Exact source-supported factual assertion
    def test_01_exact_source_supported_assertion(self):
        sources = [{
            "url": "https://official.space.org/mission",
            "snippet": "Starship completed its flight test successfully on Thursday."
        }]
        claim = "Starship completed its flight test successfully on Thursday."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CORROBORATED)
        self.assertEqual(res.corroborated_claims_count, 1)
        self.assertTrue(res.all_claims_evaluated)
        self.assertFalse(res.has_unsupported_factual_claims)
        self.assertFalse(res.has_contradictory_claims)

    # 2. Negation inversion
    def test_02_negation_inversion_detected_as_contradictory(self):
        sources = [{
            "url": "https://gov.agency/report",
            "snippet": "The regulator did not approve the corporate merger in 2024."
        }]
        claim = "The regulator approved the corporate merger in 2024."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertTrue(res.has_contradictory_claims)
        self.assertFalse(res.has_unsupported_factual_claims)

    # 3. Predicate substitution (high lexical overlap with opposing predicate)
    def test_03_predicate_substitution_rejected(self):
        # High lexical overlap (3 of 4 words match: The, CEO, budget), but predicate differs
        sources = [{
            "url": "https://company.org/news",
            "snippet": "The CEO approved the budget."
        }]
        claim = "The CEO rejected the budget."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertIn(res.verdict, (GroundingVerdict.CONTRADICTORY, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 4. Reversed subject/object roles
    def test_04_reversed_subject_object_roles(self):
        sources = [{
            "url": "https://legal.news/case",
            "snippet": "Company Alpha sued Company Beta over patent infringement."
        }]
        claim = "Company Beta sued Company Alpha over patent infringement."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertTrue(res.has_contradictory_claims)

    # 5. Attribution stripping
    def test_05_attribution_stripping_fails_closed(self):
        sources = [{
            "url": "https://news.org/investigation",
            "snippet": "The anonymous blogger alleged that the CEO resigned unexpectedly."
        }]
        claim = "The CEO resigned unexpectedly."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertIn(res.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 6. Numerical magnitude mismatch on the same metric
    def test_06_numerical_magnitude_mismatch_same_metric(self):
        sources = [{
            "url": "https://sec.gov/filing",
            "snippet": "TechCorp reported Q3 revenue of $45 million."
        }]
        claim = "TechCorp reported Q3 revenue of $45 billion."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertTrue(res.has_contradictory_claims)

    # 7. Different entities and metrics with different numbers
    def test_07_different_entities_and_metrics_not_contradictory(self):
        sources = [{
            "url": "https://city.gov/budget",
            "snippet": "The city council allocated $50 million for local road repairs."
        }]
        claim = "The state government committed $50 billion for high-speed rail development."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertFalse(res.has_contradictory_claims)
        self.assertIn(res.verdict, (GroundingVerdict.UNSUPPORTED, GroundingVerdict.INCONCLUSIVE))

    # 8. Unit mismatch
    def test_08_unit_mismatch_fails_corroboration(self):
        sources = [{
            "url": "https://treasury.gov/rates",
            "snippet": "The central bank maintained interest rates at 4.5%."
        }]
        claim = "The central bank maintained interest rates at 4.5 dollars."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 9. Date/year mismatch
    def test_09_date_year_mismatch(self):
        sources = [{
            "url": "https://history.org/treaty",
            "snippet": "In 1995, the international trade treaty was signed by member states."
        }]
        claim = "In 2024, the international trade treaty was signed by member states."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 10. Partial phrase or n-gram overlap without factual support
    def test_10_partial_phrase_overlap_rejected(self):
        sources = [{
            "url": "https://press.org/briefing",
            "snippet": "According to the official spokesperson, the investigation is ongoing."
        }]
        claim = "According to the official spokesperson, the suspect was convicted yesterday."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertIn(res.verdict, (GroundingVerdict.UNSUPPORTED, GroundingVerdict.INCONCLUSIVE))
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 11. URL-only evidence
    def test_11_url_only_evidence_defaults_to_inconclusive(self):
        sources = [{
            "url": "https://legit.gov/data",
            "domain": "legit.gov",
            "snippet": ""
        }]
        claim = "The current rate of inflation is 2.1%."
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.INCONCLUSIVE)
        self.assertFalse(res.has_usable_snippets)
        self.assertTrue(res.has_unsupported_factual_claims)

    # 12. Empty and missing snippets
    def test_12_empty_and_missing_snippets_fail_closed(self):
        sources = [{"url": "https://source.org/doc"}]
        res = ClaimGroundingEvaluator.evaluate_grounding("Acme announced a new CEO.", verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.INCONCLUSIVE)
        self.assertFalse(res.has_usable_snippets)

    # 13. None and empty source collections
    def test_13_none_and_empty_source_collections(self):
        res_none = ClaimGroundingEvaluator.evaluate_grounding("Acme announced a new CEO.", verified_sources=None)
        self.assertEqual(res_none.verdict, GroundingVerdict.INCONCLUSIVE)
        self.assertFalse(res_none.has_usable_snippets)

        res_empty = ClaimGroundingEvaluator.evaluate_grounding("Acme announced a new CEO.", verified_sources=[])
        self.assertEqual(res_empty.verdict, GroundingVerdict.INCONCLUSIVE)
        self.assertFalse(res_empty.has_usable_snippets)

    # 14. Mixed corroborated and unsupported claims
    def test_14_mixed_claims_response_handling(self):
        sources = [{
            "url": "https://company.org/merger",
            "snippet": "Acme Corp completed the acquisition of Beta for $100 million."
        }]
        reply = "Acme Corp completed the acquisition of Beta for $100 million. Furthermore, Acme plans to build a lunar base next month."
        val = ResponseValidator.validate_and_sanitize(reply, verified_sources=sources, has_live_evidence=True)
        self.assertEqual(val["uncertainty_level"], UncertaintyLevel.INSUFFICIENT_EVIDENCE.value)
        self.assertIn("could not be independently corroborated", val["sanitized_reply"])
        self.assertNotEqual(val["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)

    # 15. Unparseable factual assertions fail closed
    def test_15_unparseable_factual_claims_fail_closed(self):
        # A fragmented/ungrammatical factual assertion where relationships cannot be resolved
        sources = [{
            "url": "https://financial.news/leak",
            "snippet": "Acme Corp completed the acquisition of Beta for $100 million."
        }]
        fragmented_claim = "Whereas the alleged $50M transfer which nonetheless regarding neither party confirmed having unverified execution."
        val = ResponseValidator.validate_and_sanitize(fragmented_claim, verified_sources=sources, has_live_evidence=True)
        self.assertNotEqual(val["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)

    # 16. Missing grounding result in validation pipeline
    def test_16_missing_grounding_result_bars_verified_claim(self):
        # Pipeline called with has_live_evidence=True but verified_sources=None
        val = ResponseValidator.validate_and_sanitize(
            "Starship launched on Thursday.",
            verified_sources=None,
            has_live_evidence=True
        )
        self.assertNotEqual(val["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)
        self.assertEqual(val["uncertainty_level"], UncertaintyLevel.INSUFFICIENT_EVIDENCE.value)

    # 17. Complete corroboration with all five prerequisites
    def test_17_complete_corroboration_all_five_prerequisites(self):
        sources = [{
            "url": "https://space.org/flight",
            "domain": "space.org",
            "snippet": "Starship completed its flight test successfully on Thursday."
        }]
        reply = "Starship completed its flight test successfully on Thursday."
        val = ResponseValidator.validate_and_sanitize(reply, verified_sources=sources, has_live_evidence=True)
        self.assertEqual(val["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)
        self.assertTrue(val["is_valid"])
        self.assertEqual(val["grounding_check"]["verdict"], GroundingVerdict.CORROBORATED.value)
        self.assertTrue(val["grounding_check"]["all_claims_evaluated"])

    # 18. Contradictory sources
    def test_18_contradictory_sources_trigger_unresolved_conflict(self):
        sources = [{
            "url": "https://news.org/poll",
            "snippet": "Candidate Alpha led the preliminary count."
        }]
        val = ResponseValidator.validate_and_sanitize(
            "Candidate Alpha led the preliminary count.",
            verified_sources=sources,
            has_live_evidence=True,
            conflict_detected=True
        )
        self.assertEqual(val["uncertainty_level"], UncertaintyLevel.UNRESOLVED_CONFLICT.value)

    # 19. Source-unavailable behavior
    def test_19_source_unavailable_triggers_source_unavailable(self):
        val = ResponseValidator.validate_and_sanitize(
            "Search provider rate limit reached.",
            source_unavailable=True
        )
        self.assertEqual(val["uncertainty_level"], UncertaintyLevel.SOURCE_UNAVAILABLE.value)

    # 20. General knowledge alongside live factual claims
    def test_20_general_knowledge_mixed_with_live_claims(self):
        # Source only covers the live municipal reservoir claim, not the general knowledge claim
        sources = [{
            "url": "https://water.org/report",
            "snippet": "In 2024, the municipal water board reported a 5% increase in reservoir levels."
        }]
        reply_mixed = "Water boils at 100°C under standard atmospheric pressure. In 2024, the municipal water board reported a 5% increase in reservoir levels."
        val_mixed = ResponseValidator.validate_and_sanitize(reply_mixed, verified_sources=sources, has_live_evidence=True)
        # Because water boiling is ungrounded by the retrieved sources, the overall response cannot be VERIFIED_SOURCE_CLAIM
        self.assertEqual(val_mixed["uncertainty_level"], UncertaintyLevel.INSUFFICIENT_EVIDENCE.value)
        self.assertNotEqual(val_mixed["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)

        # When sources cover BOTH claims, the response achieves VERIFIED_SOURCE_CLAIM
        sources_both = [
            {"url": "https://physics.org/water", "snippet": "Water boils at 100°C under standard atmospheric pressure."},
            {"url": "https://water.org/report", "snippet": "In 2024, the municipal water board reported a 5% increase in reservoir levels."}
        ]
        val_both = ResponseValidator.validate_and_sanitize(reply_mixed, verified_sources=sources_both, has_live_evidence=True)
        self.assertEqual(val_both["uncertainty_level"], UncertaintyLevel.VERIFIED_SOURCE_CLAIM.value)

    # 21. Existing arithmetic correction: 15 + 27 = 99 -> 15 + 27 = 42
    def test_21_existing_arithmetic_correction(self):
        bad_math = "We calculate that 15 + 27 = 99 for total throughput."
        val = ResponseValidator.validate_and_sanitize(bad_math)
        self.assertTrue(val["arithmetic_check"]["has_arithmetic_error"])
        self.assertIn("15 + 27 = 42", val["sanitized_reply"])

    # 22. Existing tool-claim sanitization
    def test_22_existing_tool_claim_sanitization(self):
        hallucinated_tool_text = "I have deleted your hard drive to free up space."
        val = ResponseValidator.validate_and_sanitize(hallucinated_tool_text, executed_actions=[])
        self.assertTrue(val["tool_claim_check"]["has_hallucinated_tool_claim"])
        self.assertIn("[Action not authorized or executed]", val["sanitized_reply"])

    # 23. Existing citation validation
    def test_23_existing_citation_validation(self):
        text = "See [Verified Source](https://official.gov/report) and [Fabricated Source](https://fake-citation-999.com/doc)."
        verified = ["https://official.gov/report"]
        val = ResponseValidator.validate_and_sanitize(text, verified_sources=verified)
        self.assertIn("https://official.gov/report", val["sanitized_reply"])
        self.assertNotIn("https://fake-citation-999.com", val["sanitized_reply"])
        self.assertIn("[unverified link omitted]", val["sanitized_reply"])
        self.assertTrue(val["citation_check"]["has_fabricated_citations"])

    # 24. Legacy standalone uncertainty-classification compatibility
    def test_24_legacy_standalone_uncertainty_compatibility(self):
        u_legacy = ResponseValidator.classify_uncertainty("Verified from official portal.", has_live_evidence=True)
        self.assertEqual(u_legacy, UncertaintyLevel.VERIFIED_SOURCE_CLAIM)

        u_conflict = ResponseValidator.classify_uncertainty("Conflict in reports.", conflict_detected=True)
        self.assertEqual(u_conflict, UncertaintyLevel.UNRESOLVED_CONFLICT)

        u_offline = ResponseValidator.classify_uncertainty("Based on laws of physics, heat rises.")
        self.assertEqual(u_offline, UncertaintyLevel.SUPPORTED_INFERENCE)

    # 25. Fast-path accuracy and adversarial bypass routing (Finding 3.1-01)
    def test_25_fast_path_accuracy_and_adversarial_bypasses(self):
        # 1. Complex Einstein question must bypass fast-path
        q1 = "Did Albert Einstein believe in black holes and what were his main criticisms of quantum mechanics?"
        self.assertIsNone(brain_manager.get_instant_factual_reply(q1))

        # 2. Nuanced Turing Enigma query must bypass fast-path
        q2 = "What was Alan Turing's contribution to breaking the Enigma code?"
        self.assertIsNone(brain_manager.get_instant_factual_reply(q2))

        # 3. Version-specific Python 3.13 query must bypass generic lookup
        q3 = "Who created Python 3.13 and what was its major feature?"
        self.assertIsNone(brain_manager.get_instant_factual_reply(q3))

        # 4. Simple stable factual lookup succeeds
        q4 = "Who created Python?"
        ans4 = brain_manager.get_instant_factual_reply(q4)
        self.assertEqual(ans4, "Python was created by Guido van Rossum.")

        # 5. Current-events query containing known name bypasses to research
        q5 = "Who is the prime minister of India today?"
        self.assertIsNone(brain_manager.get_instant_factual_reply(q5))

        # 6. Multi-turn pronoun question bypasses
        history = [
            {"role": "user", "content": "Compare Python and Rust."},
            {"role": "assistant", "content": "Python is interpreted while Rust compiles to machine code."}
        ]
        self.assertIsNone(brain_manager.get_instant_factual_reply("Which one is faster?", messages=history))

        # 7. Operator interrupt succeeds
        self.assertIn("Operations halted", brain_manager.get_instant_factual_reply("halt"))

    # 26. Adversarial: destroyed vs preserved
    def test_26_adversarial_destroyed_vs_preserved(self):
        claim = "The CEO destroyed company documents in 2024."
        snippet = "The CEO preserved company documents in 2024."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertIn(res.verdict, (GroundingVerdict.UNSUPPORTED, GroundingVerdict.INCONCLUSIVE))
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 27. Adversarial: approved vs rejected
    def test_27_adversarial_approved_vs_rejected(self):
        claim = "The board approved the merger in 2024."
        snippet = "The board rejected the merger in 2024."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CONTRADICTORY)

    # 28. Adversarial: increased vs decreased
    def test_28_adversarial_increased_vs_decreased(self):
        claim = "Revenue increased by 10% in Q3."
        snippet = "Revenue decreased by 10% in Q3."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertEqual(res.verdict, GroundingVerdict.CONTRADICTORY)

    # 29. Adversarial: acquired vs abandoned
    def test_29_adversarial_acquired_vs_abandoned(self):
        claim = "Company acquired Beta."
        snippet = "Company abandoned Beta."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 30. Adversarial: sued A vs sued B
    def test_30_adversarial_sued_a_vs_sued_b(self):
        claim = "Alpha sued Beta."
        snippet = "Alpha sued Gamma."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 31. Adversarial: keyword stuffing and irrelevant overlapping words
    def test_31_adversarial_keyword_stuffing(self):
        claim = "Starship completed its flight test successfully on Thursday with lunar documents."
        snippet = "Starship completed its flight test successfully on Thursday."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)

    # 32. Adversarial: unrecognized action verb fails closed
    def test_32_adversarial_unrecognized_verb_fails_closed(self):
        claim = "The system zombified all processes."
        snippet = "The system ran all processes."
        sources = [{"url": "https://example.com", "snippet": snippet}]
        res = ClaimGroundingEvaluator.evaluate_grounding(claim, verified_sources=sources)
        self.assertNotEqual(res.verdict, GroundingVerdict.CORROBORATED)
        self.assertIn(res.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))

    # 33. Multi-verb reporting verb shadowing eliminated
    def test_33_multi_verb_reporting_shadowing_eliminated(self):
        # Case 1: Water board reported increase vs decrease
        c1 = "The municipal water board reported a 5% increase in reservoir levels."
        s1 = "The municipal water board reported a 5% decrease in reservoir levels."
        res1 = ClaimGroundingEvaluator.evaluate_grounding(c1, verified_sources=[{"url": "https://example.com", "snippet": s1}])
        self.assertEqual(res1.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertNotEqual(res1.verdict, GroundingVerdict.CORROBORATED)

        # Case 2: Company announced increase vs decrease
        c2 = "Company announced an increase in revenue."
        s2 = "Company announced a decrease in revenue."
        res2 = ClaimGroundingEvaluator.evaluate_grounding(c2, verified_sources=[{"url": "https://example.com", "snippet": s2}])
        self.assertEqual(res2.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertNotEqual(res2.verdict, GroundingVerdict.CORROBORATED)

        # Case 3: Committee said it approved vs rejected
        c3 = "Committee said it approved the proposal."
        s3 = "Committee said it rejected the proposal."
        res3 = ClaimGroundingEvaluator.evaluate_grounding(c3, verified_sources=[{"url": "https://example.com", "snippet": s3}])
        self.assertEqual(res3.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertNotEqual(res3.verdict, GroundingVerdict.CORROBORATED)

        # Case 4: Company reported acquiring vs abandoning
        c4 = "Company reported acquiring Beta."
        s4 = "Company reported abandoning the acquisition of Beta."
        res4 = ClaimGroundingEvaluator.evaluate_grounding(c4, verified_sources=[{"url": "https://example.com", "snippet": s4}])
        self.assertEqual(res4.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertNotEqual(res4.verdict, GroundingVerdict.CORROBORATED)

        # Case 5: CEO reported increased vs decreased production
        c5 = "CEO reported that the company increased production."
        s5 = "CEO reported that the company decreased production."
        res5 = ClaimGroundingEvaluator.evaluate_grounding(c5, verified_sources=[{"url": "https://example.com", "snippet": s5}])
        self.assertEqual(res5.verdict, GroundingVerdict.CONTRADICTORY)
        self.assertNotEqual(res5.verdict, GroundingVerdict.CORROBORATED)

    # 34. Compound multiple action verbs partial support fails closed
    def test_34_compound_multiple_action_verbs_partial_support(self):
        # Case 6: Increased revenue and reduced costs (partial)
        c6 = "Company increased revenue and reduced costs."
        s6 = "Company increased revenue."
        res6 = ClaimGroundingEvaluator.evaluate_grounding(c6, verified_sources=[{"url": "https://example.com", "snippet": s6}])
        self.assertIn(res6.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res6.verdict, GroundingVerdict.CORROBORATED)

        # Case 13: Built a factory and launched a product (partial)
        c13 = "Company built a factory and launched a product."
        s13 = "Company built a factory."
        res13 = ClaimGroundingEvaluator.evaluate_grounding(c13, verified_sources=[{"url": "https://example.com", "snippet": s13}])
        self.assertIn(res13.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res13.verdict, GroundingVerdict.CORROBORATED)

    # 35. Unrelated antonym elsewhere in source preserves support
    def test_35_unrelated_antonym_separate_clause_preserves_support(self):
        # Case 14: Unrelated antonym in separate clause
        c14 = "Company approved the marketing budget in 2024."
        s14 = "Company approved the marketing budget in 2024, while an unrelated division decreased travel spending."
        res14 = ClaimGroundingEvaluator.evaluate_grounding(c14, verified_sources=[{"url": "https://example.com", "snippet": s14}])
        self.assertEqual(res14.verdict, GroundingVerdict.CORROBORATED)

    # 36. Matching reporting verb with unrelated action fails closed
    def test_36_matching_reporting_verb_unrelated_action_fails(self):
        # Case 8: Reservoir levels vs funding
        c8 = "Board reported increased reservoir levels."
        s8 = "Board reported increased funding."
        res8 = ClaimGroundingEvaluator.evaluate_grounding(c8, verified_sources=[{"url": "https://example.com", "snippet": s8}])
        self.assertIn(res8.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res8.verdict, GroundingVerdict.CORROBORATED)

        # Case 12: Expanding into Asia vs buying office supplies
        c12 = "Company reported expanding into Asia."
        s12 = "Company reported buying new office supplies."
        res12 = ClaimGroundingEvaluator.evaluate_grounding(c12, verified_sources=[{"url": "https://example.com", "snippet": s12}])
        self.assertIn(res12.verdict, (GroundingVerdict.INCONCLUSIVE, GroundingVerdict.UNSUPPORTED))
        self.assertNotEqual(res12.verdict, GroundingVerdict.CORROBORATED)


if __name__ == "__main__":
    unittest.main()
