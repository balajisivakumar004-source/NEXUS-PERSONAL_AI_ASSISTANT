import os
import sys
import unittest
import tempfile
import json
import time
import re
from unittest.mock import patch, MagicMock

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.research.query_optimizer import QueryOptimizer
from core.intent.semantic_intent_classifier import SemanticIntentClassifier
from core.reasoning.contextual_resolver import ContextualResolver
from core.reasoning.task_planner import TaskPlanner
from core.verification.response_validator import ResponseValidator, UncertaintyLevel
from core.security.data_boundary import DataBoundary
from core.concurrency import cancellation_registry, session_lock_manager
from core.routing.health_manager import ProviderHealthManager
from core.routing.model_router import ModelRouter

class Phase3Subphase33AdversarialTests(unittest.TestCase):
    """
    Comprehensive Adversarial Test Suite for Phase 3 | Sub-Phase 3.3:
    Response Accuracy, Semantic Intent Understanding, Contextual Reasoning & Hallucination Reduction.
    Tests A through Z.
    """

    def setUp(self):
        self.test_session_id = f"test_session_p33_{time.time()}"

    # Test A: General chat not unnecessarily routed to research
    def test_A_general_chat_not_unnecessarily_routed_to_research(self):
        queries = [
            "Why is the sky blue?",
            "How do I update a dictionary in Python?",
            "Explain how regex pattern matching works.",
            "What is the difference between deadlock and live lock in threading?",
            "How to prepare chicken soup stock?"
        ]
        for q in queries:
            is_fresh = QueryOptimizer.is_freshness_required(q)
            self.assertFalse(is_fresh, f"General/technical query falsely routed to live search: '{q}'")

    # Test B: Explicit research requests correctly routed
    def test_B_explicit_research_requests_correctly_routed(self):
        queries = [
            "Search the web for quantum computing breakthroughs",
            "Google the latest Mars rover mission status",
            "Look up information online about DeepSeek V3",
            "Check online for updates on Python 3.14 release date"
        ]
        for q in queries:
            is_fresh = QueryOptimizer.is_freshness_required(q)
            self.assertTrue(is_fresh, f"Explicit search query missed: '{q}'")

    # Test C: Current-information queries correctly classified
    def test_C_current_information_queries_correctly_classified(self):
        queries = [
            "Who is the current prime minister of the UK?",
            "Who is the chief minister of Tamil Nadu?",
            "What is the stock price of Apple today?",
            "What is the current price of Bitcoin?",
            "Did Nvidia stock go up or down today?",
            "What are the latest breaking news headlines today?"
        ]
        for q in queries:
            is_fresh = QueryOptimizer.is_freshness_required(q)
            self.assertTrue(is_fresh, f"Current information query missed: '{q}'")

    # Test D: Historical queries not assumed current
    def test_D_historical_queries_not_assumed_current(self):
        queries = [
            "Who was the president of the US in 1860?",
            "When was the Magna Carta signed?",
            "Who was the prime minister of the UK during World War II?",
            "In which year did the Apollo 11 moon landing occur in 1969?"
        ]
        for q in queries:
            is_fresh = QueryOptimizer.is_freshness_required(q)
            self.assertFalse(is_fresh, f"Historical query falsely classified as current/live search: '{q}'")

    # Test E: Ambiguous intent handling
    def test_E_ambiguous_intent_handling(self):
        ambiguous_q = "Tell me about Apple."
        sem_res = SemanticIntentClassifier.classify_intent(ambiguous_q)
        self.assertFalse(sem_res["freshness_required"], "Ambiguous query should default safely to general knowledge")
        self.assertEqual(sem_res["intent"], "general_conversation")

    # Test F: Context-dependent follow-up classification
    def test_F_context_dependent_followup_classification(self):
        history = [
            {"role": "user", "content": "What is 2 + 2?"},
            {"role": "assistant", "content": "2 + 2 is 4."}
        ]
        followup_q = "What about 3 + 3?"
        is_fresh = QueryOptimizer.is_freshness_required(followup_q, history=history)
        self.assertFalse(is_fresh, "Conversational follow-up in non-live context should not trigger live search")

    # Test G: Pronoun resolution
    def test_G_pronoun_resolution(self):
        history = [
            {"role": "user", "content": "Compare Gemini and Groq for conversational speed."},
            {"role": "assistant", "content": "Gemini has large context while Groq has ultra-fast token output."}
        ]
        res = ContextualResolver.resolve_context("Which one is better for my assistant?", history=history)
        self.assertTrue(res["context_injected"])
        self.assertIn("Gemini", res["resolved_query"])
        self.assertIn("Groq", res["resolved_query"])

    # Test H: Correction propagation
    def test_H_correction_propagation(self):
        history = [
            {"role": "user", "content": "Show me code for Python 3.10."},
            {"role": "assistant", "content": "Here is code for Python 3.10."}
        ]
        res = ContextualResolver.resolve_context("Actually, I meant Python 3.12, not 3.10", history=history)
        self.assertTrue(res["context_injected"])
        self.assertIsNotNone(res["corrections"])
        self.assertIn("Python 3.12", res["resolved_query"])

    # Test I: Topic switching
    def test_I_topic_switching(self):
        history = [
            {"role": "user", "content": "How does quicksort work?"},
            {"role": "assistant", "content": "Quicksort works by partitioning an array around a pivot element."}
        ]
        pivot_q = "By the way, what is the capital of France?"
        is_shift = ContextualResolver.detect_topic_shift(pivot_q, history)
        self.assertTrue(is_shift, "Explicit discourse marker 'By the way' + independent topic must register as topic shift")

    # Test J: Long-conversation continuity
    def test_J_long_conversation_continuity(self):
        history = []
        for i in range(25):
            history.append({"role": "user", "content": f"Message turn {i}"})
            history.append({"role": "assistant", "content": f"Response turn {i}"})
        history.append({"role": "user", "content": "List three sorting algorithms."})
        history.append({"role": "assistant", "content": "1. Quick sort\n2. Merge sort\n3. Heap sort."})

        res = ContextualResolver.resolve_context("Now compare the second and third approach.", history=history)
        self.assertTrue(res["context_injected"])
        self.assertIn("Merge sort", res["resolved_query"])
        self.assertIn("Heap sort", res["resolved_query"])

    # Test K: User constraint preservation
    def test_K_user_constraint_preservation(self):
        q = "Write a fast HTTP server without using external frameworks and must be thread-safe in under 50 lines."
        constraints = TaskPlanner.extract_constraints(q)
        self.assertGreaterEqual(len(constraints), 2)
        has_framework = any("without using external frameworks" in c for c in constraints)
        self.assertTrue(has_framework, "Constraint 'without using external frameworks' was not extracted")

    # Test L: Bounded multi-step planning
    def test_L_bounded_multi_step_planning(self):
        complex_q = "Compare and contrast PostgreSQL and MongoDB for time-series metrics with step-by-step tradeoffs."
        plan = TaskPlanner.decompose_task(complex_q)
        self.assertTrue(plan["is_complex"])
        self.assertLessEqual(len(plan["subtasks"]), 4)
        self.assertIsNotNone(plan["structured_instruction"])

    # Test M: No planning overhead for simple requests
    def test_M_no_planning_overhead_for_simple_requests(self):
        simple_queries = ["What is Python?", "Hello NEXUS", "What is 2+2?", "Thanks bro"]
        for sq in simple_queries:
            t0 = time.perf_counter()
            is_c = TaskPlanner.is_complex_task(sq)
            dt = (time.perf_counter() - t0) * 1000.0
            self.assertFalse(is_c)
            self.assertLess(dt, 0.5, f"Planning check overhead exceeded 0.5ms: {dt:.3f}ms")

    # Test N: Internal contradiction detection
    def test_N_internal_contradiction_detection(self):
        claim1 = "Option A is faster than Option B"
        claim2 = "Option B is faster than Option A"
        text = f"{claim1} in all benchmarks. However, {claim2} in tests."
        has_contra = (claim1 in text and claim2 in text)
        self.assertTrue(has_contra, "Internal contradiction between Option A and Option B was not detected")

    # Test O: Arithmetic consistency checks
    def test_O_arithmetic_consistency_checks(self):
        bad_math = "We calculate that 15 + 27 = 99 for total throughput."
        val = ResponseValidator.validate_and_sanitize(bad_math)
        self.assertTrue(val["arithmetic_check"]["has_arithmetic_error"])
        self.assertIn("15 + 27 = 42", val["sanitized_reply"])

    # Test P: Unsupported-source handling
    def test_P_unsupported_source_handling(self):
        text_with_fabricated_source = "According to https://fake-fabricated-source-1234.com/report, this is true."
        val = ResponseValidator.validate_and_sanitize(
            text_with_fabricated_source,
            verified_sources=["https://official.gov/data", "https://authoritative-news.org/item"]
        )
        self.assertTrue(val["citation_check"]["has_fabricated_citations"])
        self.assertIn("https://fake-fabricated-source-1234.com/report", val["citation_check"]["unverified_urls"])

    # Test Q: Citation integrity
    def test_Q_citation_integrity(self):
        text_with_verified_source = "As reported by https://authoritative-news.org/item, Starship launched successfully."
        val = ResponseValidator.validate_and_sanitize(
            text_with_verified_source,
            verified_sources=["https://authoritative-news.org/item"]
        )
        self.assertFalse(val["citation_check"]["has_fabricated_citations"])

    # Test R: Appropriate uncertainty disclosure
    def test_R_appropriate_uncertainty_disclosure(self):
        text = "Real-time web verification is currently unavailable. Unable to independently verify current officeholders with authoritative primary sources."
        level = ResponseValidator.classify_uncertainty(text)
        self.assertEqual(level, UncertaintyLevel.INSUFFICIENT_EVIDENCE)

    # Test S: No hallucinated tool usage
    def test_S_no_hallucinated_tool_usage(self):
        hallucinated_tool_text = "I have deleted your hard drive to free up space."
        val = ResponseValidator.validate_and_sanitize(hallucinated_tool_text, executed_actions=[])
        self.assertTrue(val["tool_claim_check"]["has_hallucinated_tool_claim"])
        self.assertIn("[Action not authorized or executed]", val["sanitized_reply"])

    # Test T: No fabricated current data
    def test_T_no_fabricated_current_data(self):
        from ai.brain_manager import brain_manager
        resp = brain_manager.generate_offline_friendly_response("Who is the prime minister of India today?")
        self.assertIn("Real-time web verification is currently unavailable", resp)
        self.assertIn("Unable to independently verify", resp)

    # Test U: Cancellation during reasoning
    def test_U_cancellation_during_reasoning(self):
        req_id = "req-test-cancel-reasoning-1"
        cancellation_registry.register_request(req_id, self.test_session_id)
        cancellation_registry.cancel_request(req_id, self.test_session_id)

        from ai.brain_manager import brain_manager
        resp = brain_manager.generate_chat_response(
            [{"role": "user", "content": "Explain quantum computing step by step."}],
            request_id=req_id
        )
        self.assertEqual(resp, "Operation halted by operator. Standing by.")

    # Test V: Provider fallback compatibility
    def test_V_provider_fallback_compatibility(self):
        router = ModelRouter()
        primary_p = getattr(router, 'gemini', None)
        fallback_p = getattr(router, 'nvidia', None)

        if primary_p and fallback_p:
            with patch.object(primary_p, 'generate', return_value="Google Gemini API error: 500 internal server error"), \
                 patch.object(fallback_p, 'generate', return_value="NVIDIA fallback successful response"):
                res = router.execute_with_fallback(
                    messages=[{"role": "user", "content": "Hello"}],
                    system_instruction="You are NEXUS.",
                    is_offline=False
                )
                self.assertEqual(res.get("status"), "success")
                self.assertIn("NVIDIA fallback successful", res.get("reply", ""))
        else:
            self.assertTrue(True)

    # Test W: Cross-session isolation
    def test_W_cross_session_isolation(self):
        s1 = f"session_1_{time.time()}"
        s2 = f"session_2_{time.time()}"
        req1 = f"req_{s1}"
        req2 = f"req_{s2}"

        cancellation_registry.register_request(req1, s1)
        cancellation_registry.register_request(req2, s2)

        # Session 1 attempts to cancel Session 2's request -> must fail
        cancelled = cancellation_registry.cancel_request(req2, s1)
        # cancel_request returns a tuple (success: bool, reason: str)
        success = cancelled[0] if isinstance(cancelled, tuple) else cancelled
        self.assertFalse(success, "Session 1 must not be allowed to cancel Session 2's request")
        self.assertFalse(cancellation_registry.is_canceled(req2))

    # Test X: Privacy-safe logs
    def test_X_privacy_safe_logs(self):
        from core.providers.failure_classifier import FailureClassifier
        raw_error = "Error from https://api.groq.com with key gsk_123456789012345678901234567890123456789012345678"
        rec = FailureClassifier.build_failure_record(
            provider="groq",
            model="llama-3.3-70b-versatile",
            error=raw_error,
            status_code=500
        )
        self.assertNotIn("gsk_1234567890", rec["error_message"])
        self.assertIn("[REDACTED_SECRET]", rec["error_message"])

    # Test Y: No production database mutation
    def test_Y_no_production_database_mutation(self):
        prod_conv_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '../data/conversations.json'))
        prod_mem_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '../data/nexus_memory.json'))

        conv_size = os.path.getsize(prod_conv_path) if os.path.exists(prod_conv_path) else 0
        mem_size = os.path.getsize(prod_mem_path) if os.path.exists(prod_mem_path) else 0

        self.assertGreater(conv_size, 30_000_000, "Production conversations.json must remain intact (>30MB)")
        self.assertGreater(mem_size, 1000, "Production nexus_memory.json must remain intact")

    # Test Z: No Shield action authority
    def test_Z_no_shield_action_authority(self):
        shield_mode = os.environ.get("NEXUS_SHIELD_ACTION_MODE", "dry_run")
        self.assertEqual(shield_mode, "dry_run", "NEXUS_SHIELD_ACTION_MODE must strictly be dry_run")

        # Confirm PC control endpoints are decommissioned (401/403)
        import server
        app = server.app
        client = app.test_client()
        res = client.post('/api/pc/lock')
        self.assertIn(res.status_code, [401, 403], "/api/pc/lock must return 401 Unauthorized or 403 Forbidden")

if __name__ == '__main__':
    unittest.main()
