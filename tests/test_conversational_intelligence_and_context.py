import sys
import os
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

from core.ultron_core import UltronCore
from ai.conversation_memory import conversation_memory
from core.memory.memory_manager import memory_manager, MemoryManager
from core.routing import model_router
import sync_manager


class TestConversationalIntelligenceAndContext(unittest.TestCase):
    def setUp(self):
        self.core = UltronCore()
        conversation_memory.clear()

    def test_01_what_is_python(self):
        """1. 'What is Python?' returns instant factual definition without generic fluff."""
        res = self.core.process_message("What is Python?")
        reply = res.get("reply", "")
        self.assertIn("Python is a programming language", reply)
        self.assertNotIn("I'm right here with you", reply)

    def test_02_preference_statement_my_favorite_language_python(self):
        """2. 'My favorite programming language is Python.' receives a natural conversational response, not a generic fallback."""
        res = self.core.process_message("My favorite programming language is Python.")
        reply = res.get("reply", "").lower()
        self.assertNotIn("i'm right here with you", reply)
        self.assertNotIn("tell me what you need, and i'll get it done", reply)
        # Verify natural acknowledgment of python
        self.assertTrue(any(word in reply for word in ["python", "choice", "versatile", "language", "code", "syntax"]))

    def test_03_followup_why_is_it_useful_for_ai(self):
        """3. 'Why is it useful for AI?' preserves conversation context from previous turn."""
        session_id = "test_conv_context_03"
        # Turn 1
        self.core.process_message("My favorite programming language is Python.", conversation_id=session_id)
        # Turn 2
        res2 = self.core.process_message("Why is it useful for AI?", conversation_id=session_id)
        reply2 = res2.get("reply", "").lower()
        self.assertNotIn("i'm right here with you", reply2)
        # Contextual understanding: knows 'it' is Python
        self.assertTrue(any(kw in reply2 for kw in ["python", "library", "libraries", "pytorch", "tensorflow", "syntax", "machine learning", "models"]))

    def test_04_preference_statement_dark_mode(self):
        """4. 'I prefer dark mode.' receives a natural conversational response."""
        res = self.core.process_message("I prefer dark mode.")
        reply = res.get("reply", "").lower()
        self.assertNotIn("i'm right here with you", reply)
        self.assertTrue(any(kw in reply for kw in ["dark", "mode", "eyes", "theme", "screen", "comfortable", "good"]))

    def test_05_explicit_memory_remember_that_i_like_python(self):
        """5. 'Remember that I like Python.' respects explicit memory rules and stores preference."""
        session_id = "test_mem_05"
        res = self.core.process_message("Remember that I like Python.", conversation_id=session_id)
        reply = res.get("reply", "")
        self.assertIn("remember that you like python", reply.lower())
        
        # Verify memory storage
        mems = memory_manager.get_memories(session_id=session_id)
        self.assertTrue(any("like python" in m.get("content", "").lower() for m in mems))

        # Test sensitive data rejection under memory rules
        res_sec = self.core.process_message("Remember that my password is SuperSecretPassword123!", conversation_id=session_id)
        self.assertIn("cannot store sensitive credentials", res_sec.get("reply", "").lower())

    def test_06_greeting_hello_nexus(self):
        """6. 'Hello NEXUS.' yields a friendly greeting."""
        res = self.core.process_message("Hello NEXUS.")
        reply = res.get("reply", "")
        self.assertTrue(any(g in reply.lower() for g in ["hey", "hello", "hi"]))
        self.assertNotIn("all cloud and local ai providers are currently unavailable", reply.lower())

    def test_07_cancellation_stop_it(self):
        """7. 'Stop it.' preserves previously implemented operational cancellation behavior."""
        res = self.core.process_message("Stop it.")
        reply = res.get("reply", "")
        self.assertIn("standing by", reply.lower())
        self.assertIn("operations halted", reply.lower())

    def test_08_ambiguous_or_unknown_statement(self):
        """8. Unknown or ambiguous conversational statement routes to AI model naturally."""
        res = self.core.process_message("Quantum blip florp?")
        reply = res.get("reply", "")
        self.assertNotIn("i'm right here with you", reply.lower())
        self.assertTrue(len(reply.strip()) > 5)

    def test_09_all_ai_providers_unavailable_reports_actual_limitation(self):
        """9. When all AI providers are unavailable, reports actual limitation instead of pretending to understand."""
        mock_error = {"status": "error", "reply": "All providers failed"}
        with patch.object(model_router, "execute_with_fallback", return_value=mock_error):
            res = self.core.process_message("My favorite programming language is Python.")
            reply = res.get("reply", "")
            self.assertIn("unable to process your request because ai services are unavailable", reply.lower())
            self.assertNotIn("i'm right here with you", reply.lower())

    def test_10_session_reload_with_existing_conversation_context(self):
        """10. Session reload restores existing conversation context from persistent store."""
        session_id = "test_reload_session_10"
        sync_manager.append_message("user", "My favorite programming language is Python.", session_id=session_id)
        sync_manager.append_message("assistant", "Python is an outstanding language! What projects are you working on?", session_id=session_id)
        
        # Simulate clean session reload (memory cleared in-memory)
        conversation_memory.clear(session_id=session_id)
        
        # Follow-up asked in reloaded session
        res = self.core.process_message("Why is it useful for AI?", conversation_id=session_id)
        reply = res.get("reply", "").lower()
        self.assertNotIn("i'm right here with you", reply)
        self.assertTrue(any(kw in reply for kw in ["python", "pytorch", "tensorflow", "libraries", "syntax", "models"]))


if __name__ == "__main__":
    unittest.main()
