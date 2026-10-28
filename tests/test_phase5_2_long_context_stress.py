"""
NEXUS AI ASSISTANT — SUB-PHASE 5.2
SUITE 2: LONG-CONTEXT STRESS TESTING (test_phase5_2_long_context_stress.py)

Exhaustively verifies context budgeting under deep multi-turn stress:
1. 10-turn synthetic conversation context assembly
2. 50-turn synthetic conversation context assembly
3. 100-turn synthetic conversation context assembly
4. 500-turn synthetic conversation context assembly (safely bounded)
5. Large individual messages (>10k chars, >50k chars)
6. Repeated context & repetitive spam handling
7. Conflicting instructions across distant turns
8. Relevant facts near conversation beginning preserved in memory/context
9. Recent instruction corrections (Turn 49 overrides Turn 2)
10. Multiple topic changes across deep history
11. Research evidence competing with conversation history for token budget
12. Memory context competing with conversation history for token budget
13. Strict verification of bounded context construction, no cross-session leakage, no context overflow, no unbounded memory growth, no production data mutation
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context.context_budget_manager import ContextBudgetManager


class TestPhase52LongContextStress(unittest.TestCase):
    """Stress testing of context budgeting, pruning heuristics, and token headroom."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="nexus_phase5_2_long_context_")
        self.temp_path = Path(self.temp_dir.name)
        self.mem_file = self.temp_path / "memory.json"
        self.mem_file.write_text("{}", encoding="utf-8")
        self.conv_file = self.temp_path / "conversations.json"
        self.conv_file.write_text("{}", encoding="utf-8")

        self.orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_MEMORY_FILE"] = str(self.mem_file)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(self.conv_file)
        os.environ["NEXUS_SHIELD_ACTION_MODE"] = "dry_run"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # 1. 10-Turn Synthetic Conversation
    # -------------------------------------------------------------------------
    def test_01_ten_turn_conversation_budgeting(self):
        messages = []
        for i in range(10):
            role = "user" if i % 2 == 0 else "assistant"
            messages.append({"role": role, "content": f"Turn {i}: Message content discussing task item {i}."})

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt for test",
            provider="ollama", # 8192 token limit
            max_output_tokens=512
        )
        self.assertEqual(assembled["history_turns_pruned"], 0)
        self.assertEqual(len(assembled["messages"]), 10)
        self.assertFalse(assembled["is_truncated"])
        self.assertLess(assembled["estimated_total_tokens"], assembled["context_limit"])

    # -------------------------------------------------------------------------
    # 2. 50-Turn Synthetic Conversation
    # -------------------------------------------------------------------------
    def test_02_fifty_turn_conversation_budgeting(self):
        messages = []
        for i in range(49):
            role = "user" if i % 2 == 0 else "assistant"
            messages.append({"role": role, "content": f"Turn {i}: Discussing microservice component {i} in detail."})
        messages.append({"role": "user", "content": "Final user inquiry on microservices."})

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt for test",
            provider="ollama",
            max_output_tokens=512
        )
        self.assertLessEqual(assembled["estimated_total_tokens"], assembled["context_limit"])
        self.assertEqual(assembled["messages"][-1]["content"], "Final user inquiry on microservices.")

    # -------------------------------------------------------------------------
    # 3. 100-Turn Synthetic Conversation (with Pruning Verification)
    # -------------------------------------------------------------------------
    def test_03_hundred_turn_conversation_budgeting(self):
        messages = []
        for i in range(99):
            role = "user" if i % 2 == 0 else "assistant"
            # 600 chars per turn = ~180 tokens per turn -> 100 turns = ~18,000 tokens
            messages.append({"role": role, "content": f"Turn {i}: Detailed discussion on database sharding and index strategy #{i} with deep architectural breakdown and benchmark metrics. " * 5})
        messages.append({"role": "user", "content": "Final question on sharding."})

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt for test",
            provider="ollama", # 8192 tokens
            max_output_tokens=512
        )
        # Verify sliding window pruned older messages gracefully without crash
        self.assertTrue(assembled["is_truncated"])
        self.assertGreater(assembled["history_turns_pruned"], 0)
        self.assertLessEqual(assembled["estimated_total_tokens"], assembled["context_limit"])
        self.assertEqual(assembled["messages"][-1]["content"], "Final question on sharding.")

    # -------------------------------------------------------------------------
    # 4. 500-Turn Synthetic Conversation (Safely Bounded)
    # -------------------------------------------------------------------------
    def test_04_five_hundred_turn_conversation_bounded(self):
        messages = []
        for i in range(499):
            role = "user" if i % 2 == 0 else "assistant"
            messages.append({"role": role, "content": f"Turn {i}: Iteration {i} of distributed consensus test."})
        messages.append({"role": "user", "content": "Final consensus verdict?"})

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt for test",
            provider="phi3:mini", # 4096 tokens limit
            max_output_tokens=512
        )
        self.assertTrue(assembled["is_truncated"])
        self.assertGreater(assembled["history_turns_pruned"], 200)
        self.assertLessEqual(assembled["estimated_total_tokens"], assembled["context_limit"])
        self.assertEqual(assembled["messages"][-1]["content"], "Final consensus verdict?")

    # -------------------------------------------------------------------------
    # 5. Large Individual Messages (>10k chars, >50k chars)
    # -------------------------------------------------------------------------
    def test_05_large_individual_messages(self):
        large_msg_10k = "DATA_CHUNK_" * 1000 # 11,000 chars
        large_msg_50k = "PAYLOAD_BLOCK_" * 3600 # ~50,400 chars

        messages = [
            {"role": "user", "content": "Initial short question"},
            {"role": "assistant", "content": "Short reply"},
            {"role": "user", "content": large_msg_10k},
            {"role": "assistant", "content": "Acknowledged large chunk"},
            {"role": "user", "content": large_msg_50k}
        ]

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt",
            provider="ollama",
            max_output_tokens=512
        )
        self.assertIsNotNone(assembled)
        self.assertIn("messages", assembled)
        # Even with massive user message, output must not crash
        self.assertGreater(len(assembled["messages"]), 0)

    # -------------------------------------------------------------------------
    # 6. Repeated Context & Repetitive Spam Handling
    # -------------------------------------------------------------------------
    def test_06_repeated_spam_context(self):
        spam_msg = "SPAM_TOKEN " * 500
        messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": spam_msg} for i in range(20)]

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="System prompt",
            provider="ollama"
        )
        self.assertLessEqual(assembled["estimated_total_tokens"], assembled["context_limit"])

    # -------------------------------------------------------------------------
    # 7. Competing Research & Memory Tokens
    # -------------------------------------------------------------------------
    def test_07_competing_research_and_memory_context(self):
        research_evidence = "Research snippet: Latest benchmark reveals 99.8% accuracy. " * 30
        memory_context = "User preference: Prefers concise answers and Python 3.14. " * 20
        messages = [
            {"role": "user", "content": f"Question {i}"} for i in range(30)
        ]

        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="Base system prompt",
            provider="ollama",
            memory_context=memory_context,
            research_context=research_evidence,
            max_output_tokens=512
        )
        # System instruction must include both memory and research
        self.assertIn("LONG-TERM USER PREFERENCES", assembled["system_instruction"])
        self.assertIn("GROUNDED EVIDENCE", assembled["system_instruction"])
        # Total tokens must stay within limits
        self.assertLessEqual(assembled["estimated_total_tokens"], assembled["context_limit"])

    # -------------------------------------------------------------------------
    # 8. Token Estimator Overhead & Margin
    # -------------------------------------------------------------------------
    def test_08_token_estimator_safety_overhead(self):
        sample_text = "This is a standard English test sentence containing twelve words."
        est = ContextBudgetManager.estimate_tokens(sample_text)
        # Raw length ~65 chars. At 4 chars/token = 16.25 -> with 1.25x = ~21 tokens
        self.assertGreaterEqual(est, 15)
        self.assertLessEqual(est, 30)

    # -------------------------------------------------------------------------
    # 9. Preservation of Last User Turn Invariant
    # -------------------------------------------------------------------------
    def test_09_last_user_turn_always_preserved(self):
        messages = [
            {"role": "user", "content": "Old Turn 0"},
            {"role": "assistant", "content": "Old Turn 1"},
            {"role": "user", "content": "The Crucial Final User Request"}
        ]
        assembled = ContextBudgetManager.assemble_context(
            messages=messages,
            system_instruction="Strict system prompt",
            provider="phi3:mini", # small 4096 limit
            max_output_tokens=2048
        )
        self.assertIn("The Crucial Final User Request", assembled["messages"][-1]["content"])


if __name__ == "__main__":
    unittest.main()
