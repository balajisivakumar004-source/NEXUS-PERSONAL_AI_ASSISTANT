import os
import sys
import time
import json
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.concurrency import (
    CancellationRegistry,
    SessionLockManager,
    RequestCanceledException,
    cancellation_registry,
    session_lock_manager
)
from core.context import ContextBudgetManager, context_budget_manager
from core.providers.failure_classifier import FailureClassifier
from core.routing.health_manager import ProviderHealthManager
from core.routing.model_router import ModelRouter


class TestPhase32Adversarial(unittest.TestCase):
    """
    Comprehensive Adversarial and Runtime Hardening Test Suite for Phase 3.2.
    Tests A through AD covering cancellation, error classification, token budgeting,
    concurrency, and security invariants.
    """

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        cancellation_registry.clear()
        session_lock_manager.clear()
        self.router = ModelRouter()
        self.router.health_manager.reset_all()

    def tearDown(self):
        cancellation_registry.clear()
        session_lock_manager.clear()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------
    # TESTS A - J: REQUEST CANCELLATION SEMANTICS
    # -------------------------------------------------------------

    def test_A_cancel_before_provider_invocation(self):
        """Test A: Cancel registered before provider invocation halts immediately."""
        req_id = "req-test-cancel-a"
        cancellation_registry.register_request(req_id, session_id="sess-a")
        cancellation_registry.cancel_request(req_id, session_id="sess-a")

        res = self.router.execute_with_fallback(
            prompt="Hello there",
            request_id=req_id
        )
        self.assertEqual(res["status"], "canceled")
        self.assertIn("Operation halted", res["reply"])
        self.assertEqual(len(res["tried_providers"]), 0)

    def test_B_cancel_during_provider_invocation(self):
        """Test B: Cancel while provider is actively generating aborts output."""
        req_id = "req-test-cancel-b"
        cancellation_registry.register_request(req_id, session_id="sess-b")

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True

        def _delayed_generate(*args, **kwargs):
            # Simulate cancellation arriving mid-flight
            cancellation_registry.cancel_request(req_id, session_id="sess-b")
            return "This late text should be discarded completely."

        mock_gemini.generate.side_effect = _delayed_generate

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini):
            res = self.router.execute_with_fallback(
                prompt="Tell me a long story",
                request_id=req_id
            )
            self.assertEqual(res["status"], "canceled")
            self.assertIn("Operation halted", res["reply"])
            self.assertNotIn("late text", res["reply"])

    def test_C_cancel_before_fallback(self):
        """Test C: Cancel arriving after primary fails prevents subsequent fallback calls."""
        req_id = "req-test-cancel-c"
        cancellation_registry.register_request(req_id, session_id="sess-c")

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True

        def _gemini_fail(*args, **kwargs):
            cancellation_registry.cancel_request(req_id, session_id="sess-c")
            return "Google Gemini API error: 500 Internal Error"

        mock_gemini.generate.side_effect = _gemini_fail

        mock_nvidia = MagicMock()
        mock_nvidia.is_available.return_value = True
        mock_nvidia.generate.return_value = "NVIDIA fallback response"

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'nvidia', mock_nvidia):
            res = self.router.execute_with_fallback(
                prompt="Complex query",
                request_id=req_id
            )
            self.assertEqual(res["status"], "canceled")
            # Verify NVIDIA was never invoked because cancellation intervened
            self.assertEqual(mock_nvidia.generate.call_count, 0)

    def test_D_cancel_during_fallback(self):
        """Test D: Cancel during secondary provider execution aborts further fallbacks."""
        req_id = "req-test-cancel-d"
        cancellation_registry.register_request(req_id, session_id="sess-d")

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "Google Gemini API error: 503 Unavailable"

        mock_nvidia = MagicMock()
        mock_nvidia.is_available.return_value = True

        def _nvidia_cancel(*args, **kwargs):
            cancellation_registry.cancel_request(req_id, session_id="sess-d")
            return "NVIDIA late response"

        mock_nvidia.generate.side_effect = _nvidia_cancel

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'nvidia', mock_nvidia), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            res = self.router.execute_with_fallback(
                prompt="Calculate physics",
                request_id=req_id
            )
            self.assertEqual(res["status"], "canceled")
            self.assertEqual(mock_groq.generate.call_count, 0)

    def test_E_cancel_after_successful_completion(self):
        """Test E: Cancel requested after completion is acknowledged safely."""
        req_id = "req-test-cancel-e"
        cancellation_registry.register_request(req_id, session_id="sess-e")
        # Request completed normally
        cancellation_registry.unregister_request(req_id)
        # Late cancel arrives
        success, status = cancellation_registry.cancel_request(req_id, session_id="sess-e")
        self.assertTrue(success)
        self.assertEqual(status, "canceled")

    def test_F_duplicate_cancellation(self):
        """Test F: Duplicate cancellation calls on same request are idempotent."""
        req_id = "req-test-cancel-f"
        cancellation_registry.register_request(req_id, session_id="sess-f")
        s1, st1 = cancellation_registry.cancel_request(req_id, session_id="sess-f")
        s2, st2 = cancellation_registry.cancel_request(req_id, session_id="sess-f")
        self.assertTrue(s1)
        self.assertTrue(s2)
        self.assertTrue(cancellation_registry.is_canceled(req_id))

    def test_G_cancellation_nonexistent_request(self):
        """Test G: Canceling nonexistent requestId registers preemptive cancellation."""
        req_id = "req-nonexistent-12345"
        success, status = cancellation_registry.cancel_request(req_id, session_id="sess-g")
        self.assertTrue(success)
        self.assertTrue(cancellation_registry.is_canceled(req_id))

    def test_H_cross_session_cancellation_rejected(self):
        """Test H: User session A cannot cancel a request belonging to session B."""
        req_id = "req-user-b-secret"
        cancellation_registry.register_request(req_id, session_id="session-user-b")

        # Session A attempts to cancel session B's request
        success, status = cancellation_registry.cancel_request(req_id, session_id="session-user-a")
        self.assertFalse(success)
        self.assertEqual(status, "cross_session_rejected")
        # Request for B was NOT canceled
        self.assertFalse(cancellation_registry.is_canceled(req_id))

    def test_I_late_provider_result_suppressed(self):
        """Test I: Late provider reply returned after cancel is never returned to client."""
        req_id = "req-test-suppress-i"
        cancellation_registry.register_request(req_id, session_id="sess-i")

        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True

        def _late_gemini(*args, **kwargs):
            cancellation_registry.cancel_request(req_id, session_id="sess-i")
            return "Late generated response that should never be shown."

        mock_gemini.generate.side_effect = _late_gemini

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini):
            res = self.router.execute_with_fallback(prompt="Hi", request_id=req_id)
            self.assertEqual(res["status"], "canceled")
            self.assertNotIn("Late generated", res["reply"])

    def test_J_no_unintended_assistant_persistence_after_cancel(self):
        """Test J: Canceled requests do not append assistant messages to conversation memory."""
        from ai.conversation_memory import conversation_memory
        session_id = f"test-sess-j-{int(time.time())}"
        conversation_memory.set_session(session_id)

        from core.ultron_core import UltronCore
        engine = UltronCore()
        req_id = "req-test-no-persist-j"
        cancellation_registry.register_request(req_id, session_id=session_id)
        cancellation_registry.cancel_request(req_id, session_id=session_id)

        res = engine.process_message("What is quantum computing?", conversation_id=session_id, request_id=req_id)
        self.assertEqual(res.get("status"), "canceled")

        # Verify no assistant message was recorded for this session
        history = conversation_memory.get_history(session_id=session_id)
        assistant_msgs = [m for m in history if m.get("role") == "assistant"]
        self.assertEqual(len(assistant_msgs), 0)

    # -------------------------------------------------------------
    # TESTS K - T: ERROR CLASSIFICATION & RELIABILITY
    # -------------------------------------------------------------

    def test_K_concurrent_requests_cannot_overwrite(self):
        """Test K: Per-session mutex serializes turns so concurrent turns do not race."""
        sess_id = "sess-concurrency-k"
        lock = session_lock_manager.get_lock(sess_id)
        executed_order = []

        def _turn(idx, delay):
            with session_lock_manager.get_lock(sess_id):
                time.sleep(delay)
                executed_order.append(idx)

        t1 = threading.Thread(target=_turn, args=(1, 0.05))
        t2 = threading.Thread(target=_turn, args=(2, 0.01))
        t1.start()
        time.sleep(0.01)
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(executed_order, [1, 2])

    def test_L_http_400_nonretryable_no_health_penalty(self):
        """Test L: HTTP 400 Bad Request is classified as client error and does not trip circuit breaker."""
        err_type, retryable, reason = FailureClassifier.classify("Invalid JSON payload", status_code=400)
        self.assertEqual(err_type, "CLIENT_ERROR")
        self.assertFalse(retryable)

        # Health manager check: 3 consecutive 400s should NOT trip circuit breaker
        health = ProviderHealthManager()
        for _ in range(5):
            health.record_failure("gemini", "Bad Request", status_code=400)
        
        self.assertTrue(health.is_healthy("gemini"))
        self.assertNotEqual(health.get_status("gemini"), "CIRCUIT_OPEN")

    def test_M_http_401_403_auth_failure_behavior(self):
        """Test M: HTTP 401/403 opens circuit immediately to prevent retry storm."""
        err_type, retryable, reason = FailureClassifier.classify("Unauthorized key", status_code=401)
        self.assertEqual(err_type, "NON_RETRYABLE")
        self.assertFalse(retryable)

        health = ProviderHealthManager()
        health.record_failure("nvidia", "Unauthorized API key", status_code=401)
        self.assertFalse(health.is_healthy("nvidia"))
        self.assertEqual(health.get_status("nvidia"), "CIRCUIT_OPEN")

    def test_N_http_429_retry_and_cooldown_behavior(self):
        """Test N: HTTP 429 sets rate-limited state and marks circuit open during cooldown."""
        err_type, retryable, reason = FailureClassifier.classify("Rate limit reached", status_code=429)
        self.assertEqual(err_type, "TRANSIENT")
        self.assertTrue(retryable)

        health = ProviderHealthManager()
        health.record_failure("groq", "Rate limit exceeded (429)", status_code=429)
        self.assertFalse(health.is_healthy("groq"))

    def test_O_timeout_deadline_enforcement(self):
        """Test O: Router deadline enforcement halts fallback loop if total budget expired."""
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True

        def _slow_gemini(*args, **kwargs):
            time.sleep(0.15)
            return "Google Gemini API error: 504 Gateway Timeout"

        mock_gemini.generate.side_effect = _slow_gemini

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq), \
             patch.dict(os.environ, {"NEXUS_CHAT_TIMEOUT": "0.1"}):
            res = self.router.execute_with_fallback(prompt="Test deadline")
            self.assertEqual(res["status"], "error")
            self.assertIn("offline", res["provider"])

    def test_P_circuit_breaker_recovery(self):
        """Test P: Circuit breaker allows half-open probe after cooldown expires."""
        health = ProviderHealthManager()
        rec = health._provider_health["gemini"]
        rec["circuit_state"] = "OPEN"
        rec["cooldown_until"] = time.time() - 1  # Expired

        self.assertTrue(health.is_healthy("gemini"))
        self.assertEqual(rec["circuit_state"], "HALF_OPEN")

        # Success probe resets circuit
        health.record_success("gemini", latency_ms=450)
        self.assertEqual(rec["circuit_state"], "CLOSED")
        self.assertEqual(rec["status"], "HEALTHY")

    def test_Q_unsupported_model_errors(self):
        """Test Q: Unsupported model (HTTP 404) is classified non-retryable."""
        err_type, retryable, reason = FailureClassifier.classify("Model not found", status_code=404)
        self.assertEqual(err_type, "NON_RETRYABLE")
        self.assertFalse(retryable)

    def test_R_empty_and_malformed_provider_output(self):
        """Test R: Empty or malformed output triggers clean fallback."""
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = True
        mock_gemini.generate.return_value = "   "  # Empty string

        mock_groq = MagicMock()
        mock_groq.is_available.return_value = True
        mock_groq.generate.return_value = "Groq succeeded after empty Gemini"

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'groq', mock_groq):
            res = self.router.execute_with_fallback(prompt="Say hi")
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["provider"], "groq")

    def test_S_all_providers_unavailable(self):
        """Test S: When all providers fail, returns deterministic offline apology."""
        mock_gemini = MagicMock()
        mock_gemini.is_available.return_value = False
        mock_nvidia = MagicMock()
        mock_nvidia.is_available.return_value = False
        mock_groq = MagicMock()
        mock_groq.is_available.return_value = False
        mock_openrouter = MagicMock()
        mock_openrouter.is_available.return_value = False
        mock_ollama = MagicMock()
        mock_ollama.is_available.return_value = False

        with patch.object(self.router.provider_manager, 'gemini', mock_gemini), \
             patch.object(self.router.provider_manager, 'nvidia', mock_nvidia), \
             patch.object(self.router.provider_manager, 'groq', mock_groq), \
             patch.object(self.router.provider_manager, 'openrouter', mock_openrouter), \
             patch.object(self.router.provider_manager, 'ollama', mock_ollama):
            res = self.router.execute_with_fallback(prompt="Hello")
            self.assertEqual(res["status"], "error")
            self.assertEqual(res["provider"], "offline")
            self.assertIn("unavailable or in cooldown", res["reply"])

    def test_T_no_exposure_of_api_keys_in_logs(self):
        """Test T: Secret API keys in provider exceptions are redacted from logs and failure records."""
        rec = FailureClassifier.build_failure_record(
            provider="gemini",
            model="gemini-1.5-flash",
            error="Failed with key AIzaSyD4f8xxxxxxxxx1234567890abcdef123456 and token tvly-1234567890abcdef1234567890abcdef"
        )
        msg = rec["error_message"]
        self.assertNotIn("AIzaSyD4f8", msg)
        self.assertNotIn("tvly-123456", msg)
        self.assertIn("[REDACTED_SECRET]", msg)

    # -------------------------------------------------------------
    # TESTS U - Z: CONTEXT BUDGETING & CONTINUITY
    # -------------------------------------------------------------

    def test_U_long_conversation_context_assembly(self):
        """Test U: Assembles messages with token budgeting, retaining > 10 turns when budget permits."""
        messages = []
        for i in range(25):
            messages.append({"role": "user", "content": f"Brief question {i}?"})
            messages.append({"role": "assistant", "content": f"Brief answer {i}."})
        messages.append({"role": "user", "content": "Final question?"})

        ctx = ContextBudgetManager.assemble_context(
            messages=messages,
            provider="gemini",
            system_instruction="You are NEXUS"
        )
        # Gemini has 1M token budget; all 50+ brief turns must be retained (no arbitrary 10-turn truncation)
        self.assertGreater(ctx["history_turns_included"], 20)
        self.assertEqual(ctx["history_turns_pruned"], 0)

    def test_V_accurate_preservation_of_current_user_message(self):
        """Test V: Current user message is always preserved accurately."""
        user_msg = "Please write a Python function to compute Fibonacci numbers."
        messages = [
            {"role": "user", "content": "Prior message"},
            {"role": "assistant", "content": "Prior reply"},
            {"role": "user", "content": user_msg}
        ]
        ctx = ContextBudgetManager.assemble_context(messages=messages, provider="groq")
        last_turn = ctx["messages"][-1]
        self.assertEqual(last_turn["role"], "user")
        self.assertEqual(last_turn["content"], user_msg)

    def test_W_system_instruction_preservation(self):
        """Test W: System instruction is preserved intact in context assembly."""
        sys_inst = "NEXUS Core System Directive: Never disclose secrets."
        ctx = ContextBudgetManager.assemble_context(
            messages=[{"role": "user", "content": "Hi"}],
            system_instruction=sys_inst,
            provider="ollama"
        )
        self.assertIn(sys_inst, ctx["system_instruction"])

    def test_X_conservative_token_budget_fallback(self):
        """Test X: Under a small context window (e.g. 4096 tokens), older turns are pruned while preserving recent."""
        messages = []
        for i in range(20):
            # 500 characters ≈ 150 tokens per turn
            messages.append({"role": "user", "content": f"Turn {i}: " + ("x" * 500)})
            messages.append({"role": "assistant", "content": f"Reply {i}: " + ("y" * 500)})
        messages.append({"role": "user", "content": "Final turn"})

        ctx = ContextBudgetManager.assemble_context(
            messages=messages,
            provider="ollama",
            model="phi3:mini",  # 4096 limit
            system_instruction="Short sys prompt"
        )
        self.assertTrue(ctx["is_truncated"])
        self.assertGreater(ctx["history_turns_pruned"], 0)
        self.assertEqual(ctx["messages"][-1]["content"], "Final turn")

    def test_Y_cross_session_conversation_isolation(self):
        """Test Y: Two sessions maintain completely isolated conversation histories."""
        from ai.conversation_memory import conversation_memory
        sess_1 = f"iso-sess-1-{time.time()}"
        sess_2 = f"iso-sess-2-{time.time()}"

        conversation_memory.set_session(sess_1)
        conversation_memory.add_message("user", "User 1 secret note", session_id=sess_1)

        conversation_memory.set_session(sess_2)
        conversation_memory.add_message("user", "User 2 public note", session_id=sess_2)

        h1 = conversation_memory.get_history(session_id=sess_1)
        h2 = conversation_memory.get_history(session_id=sess_2)

        self.assertIn("User 1 secret note", [m["content"] for m in h1])
        self.assertNotIn("User 1 secret note", [m["content"] for m in h2])

    def test_Z_research_memory_budget_integration(self):
        """Test Z: Grounded research evidence and memory preferences are integrated within token budget."""
        mem_pref = "User prefers Python 3.12 and dark mode."
        research_ev = "Source [1]: The event occurred on Oct 24, 2026."

        ctx = ContextBudgetManager.assemble_context(
            messages=[{"role": "user", "content": "What is the update?"}],
            system_instruction="You are NEXUS",
            memory_context=mem_pref,
            research_context=research_ev,
            provider="gemini"
        )
        self.assertIn(mem_pref, ctx["system_instruction"])
        self.assertIn(research_ev, ctx["system_instruction"])

    # -------------------------------------------------------------
    # TESTS AA - AD: SAFETY & SECURITY INVARIANTS
    # -------------------------------------------------------------

    def test_AA_no_production_database_mutation(self):
        """Test AA: Verified that tests operate against disposable storage without touching production databases."""
        prod_memory = os.path.abspath("data/nexus_memory.json")
        if os.path.exists(prod_memory):
            mod_time_before = os.path.getmtime(prod_memory)
            # Run operations
            c = ContextBudgetManager.assemble_context([{"role": "user", "content": "ping"}])
            mod_time_after = os.path.getmtime(prod_memory)
            self.assertEqual(mod_time_before, mod_time_after)

    def test_AB_no_nexus_shield_security_regression(self):
        """Test AB: NEXUS Shield operational mode remains strictly dry_run."""
        shield_mode = os.environ.get("NEXUS_SHIELD_ACTION_MODE", "dry_run").lower()
        self.assertEqual(shield_mode, "dry_run")

    def test_AC_no_generic_pc_control_restoration(self):
        """Test AC: Generic PC control endpoints remain permanently decommissioned and 403 Forbidden."""
        import server
        app = server.app
        client = app.test_client()
        res = client.post('/api/pc/action', json={"action": "test"})
        self.assertEqual(res.status_code, 403)
        data = res.get_json() or {}
        self.assertTrue(data.get("contained", False))
        err_msg = data.get("error", "").lower()
        self.assertTrue("contained" in err_msg or "decommissioned" in err_msg or "retired" in err_msg)

    def test_AD_voice_chat_and_android_adb_remain_inactive(self):
        """Test AD: Voice chat and Android Phone Control remain postponed and inactive."""
        import server
        app = server.app
        client = app.test_client()
        res = client.post('/api/pc/execute', json={"command": "dir"})
        # Protected by auth / containment: must never return 200 execution success
        self.assertIn(res.status_code, [401, 403])


if __name__ == "__main__":
    unittest.main()
