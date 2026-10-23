import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Ensure project root is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.research.query_optimizer import QueryOptimizer
from core.research.fast_research_engine import fast_research_engine
from ai.brain_manager import brain_manager


class TestCurrentInfoFreshness(unittest.TestCase):

    def setUp(self):
        self.brain = brain_manager

    def test_query_optimizer_freshness_classification(self):
        """Verify that current-information and leadership queries require freshness."""
        fresh_queries = [
            "who's the chief minister of Tamil Nadu?",
            "who is the chief minister of Tamil Nadu",
            "who is the current prime minister of India?",
            "who is president of the United States?",
            "who won the IPL match yesterday?",
            "latest stock price of Apple",
            "weather in Chennai today",
            "who is the governor of California now",
            "current gold price in India"
        ]
        for q in fresh_queries:
            self.assertTrue(
                QueryOptimizer.is_freshness_required(q),
                f"Query '{q}' should be classified as requiring freshness!"
            )

        general_queries = [
            "What is Python?",
            "Explain recursion in computer science",
            "How does a neural network work?",
            "Write a function to sort a list in Python"
        ]
        for q in general_queries:
            self.assertFalse(
                QueryOptimizer.is_freshness_required(q),
                f"Query '{q}' should NOT be classified as requiring freshness!"
            )

    @patch('core.providers.provider_manager.tavily.search_web')
    @patch('core.routing.model_router.model_router.execute_with_fallback')
    def test_freshness_wins_over_conversation_memory(self, mock_router, mock_search):
        """
        Step 1: Ask "Who is the current Chief Minister of Tamil Nadu?" (Source A).
        Step 2: Put previous response in conversation history.
        Step 3: New search returns Source B (updated leader in 2026).
        Step 4: Ask again with conversation history containing Source A.
        Verify: Fresh evidence (Source B) is synthesized and passed, ignoring stale memory.
        """
        # Step 1: Initial search returns leader A
        mock_search.return_value = {
            "success": True,
            "results": [
                {
                    "title": "TN Govt Official",
                    "url": "https://tn.gov.in/leader",
                    "content": "Official Government Portal: M. K. Stalin is the Chief Minister of Tamil Nadu."
                }
            ],
            "latency_ms": 120.0
        }
        mock_router.return_value = {
            "status": "success",
            "reply": "The Chief Minister of Tamil Nadu is M. K. Stalin [1].",
            "provider": "gemini",
            "model": "gemini-flash-lite-latest",
            "duration_ms": 250.0
        }

        query = "who's the chief minister of Tamil Nadu?"
        res1 = self.brain.generate_chat_response([{"role": "user", "content": query}])
        self.assertIn("M. K. Stalin", res1)

        # Step 2 & 3: Simulate changed real-world fact (Source B)
        mock_search.return_value = {
            "success": True,
            "results": [
                {
                    "title": "TN Election News 2026",
                    "url": "https://news.example.com/cm-2026",
                    "content": "Breaking: After the 2026 assembly election, Leader NewPerson has assumed office as the Chief Minister of Tamil Nadu."
                }
            ],
            "latency_ms": 115.0
        }
        mock_router.return_value = {
            "status": "success",
            "reply": "The current Chief Minister of Tamil Nadu is Leader NewPerson [1].",
            "provider": "gemini",
            "model": "gemini-flash-lite-latest",
            "duration_ms": 240.0
        }

        # Step 4: Pass stale previous conversation in messages history
        messages_with_stale_history = [
            {"role": "user", "content": "who's the chief minister of Tamil Nadu?"},
            {"role": "assistant", "content": "The Chief Minister of Tamil Nadu is M. K. Stalin [1]."},
            {"role": "user", "content": "who is the current chief minister of Tamil Nadu?"}
        ]

        res2 = self.brain.generate_chat_response(messages_with_stale_history)

        # Verify that fresh verified source (Leader NewPerson) is returned
        self.assertIn("Leader NewPerson", res2)
        self.assertNotIn("M. K. Stalin", res2)

    @patch('core.providers.provider_manager.search_web')
    def test_search_outage_does_not_guess_or_use_stale_memory(self, mock_search):
        """
        When web search is down / fails, current-information queries must return
        the controlled unavailable notice and NOT guess or pull stale facts.
        """
        mock_search.return_value = {
            "success": False,
            "status": "SEARCH_FAILED",
            "error": "Live web search is temporarily unavailable. Please try again later.",
            "results": [],
            "latency_ms": 500.0
        }

        query = "who is the current Chief Minister of Tamil Nadu?"
        stale_history = [
            {"role": "user", "content": query},
            {"role": "assistant", "content": "The Chief Minister of Tamil Nadu is M. K. Stalin."}
        ]

        response = self.brain.generate_chat_response(stale_history)
        
        # Must indicate unavailable and never state stale ungrounded fact
        self.assertTrue(
            "Live information could not be verified" in response or 
            "unavailable" in response.lower() or 
            "couldn't retrieve live web information" in response.lower(),
            f"Expected graceful unavailable response, got: '{response}'"
        )
        self.assertNotIn("M. K. Stalin", response)

    @patch('core.routing.model_router.model_router.execute_with_fallback')
    def test_general_knowledge_uses_chat_pipeline(self, mock_router):
        """General knowledge queries (non-freshness) operate normally."""
        mock_router.return_value = {
            "status": "success",
            "reply": "Python is a popular general-purpose programming language.",
            "provider": "gemini",
            "model": "gemini-flash-lite-latest",
            "duration_ms": 200.0
        }

        query = "What is Python?"
        response = self.brain.generate_chat_response([{"role": "user", "content": query}])
        self.assertIn("Python", response)


if __name__ == '__main__':
    unittest.main()
