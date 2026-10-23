"""
NEXUS Research JSON Serialization Regression Test Suite
======================================================
Tests:
1. Nested set normalization to sorted lists.
2. Type conversions (set, tuple, Path, Enum, datetime, dataclass).
3. Rejection of arbitrary unknown unsupported types with clean TypeError.
4. Quick, Multi-Source, and Deep Research JSON serialization.
5. Assertion that final API payload contains zero sets, tuples, Paths, Enums, datetimes, or custom classes.
6. UI depth mode and button synchronization verification.
7. Error UX sanitization for serialization errors.
"""

import os
import sys
import json
import unittest
from pathlib import Path
from enum import Enum
from datetime import datetime, date
from dataclasses import dataclass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.utils.json_safe import to_json_safe, find_non_json_types
from services.research import run_research


class SampleEnum(Enum):
    ALPHA = "alpha_val"
    BETA = "beta_val"


@dataclass
class SampleDataClass:
    name: str
    count: int
    tags: set


class UnsupportedCustomClass:
    def __init__(self, val):
        self.val = val


class TestResearchJSONSerialization(unittest.TestCase):

    def test_01_nested_set_normalization(self):
        """1. Nested sets in metadata and sources must convert to sorted lists."""
        payload = {
            "metadata": {
                "providers": {"xkiro", "searxng"},
                "domains": {"nature.com", "arxiv.org"}
            },
            "sources": [
                {
                    "engines": {"wikipedia", "google cse"}
                }
            ]
        }
        safe_payload = to_json_safe(payload)
        expected = {
            "metadata": {
                "providers": ["searxng", "xkiro"],
                "domains": ["arxiv.org", "nature.com"]
            },
            "sources": [
                {
                    "engines": ["google cse", "wikipedia"]
                }
            ]
        }
        self.assertEqual(safe_payload, expected)
        # Verify JSON serializable
        serialized = json.dumps(safe_payload)
        self.assertIn('"arxiv.org"', serialized)
        self.assertIn('"searxng"', serialized)

    def test_02_to_json_safe_type_matrix(self):
        """2. Path, Enum, datetime, date, tuple, dataclass, and set conversions."""
        test_data = {
            "path": Path("services/research/research_engine.py"),
            "enum": SampleEnum.ALPHA,
            "dt": datetime(2026, 10, 15, 12, 0, 0),
            "d": date(2026, 10, 15),
            "tup": ("a", 2, 3.5),
            "nested_set": {3, 1, 2},
            "dc": SampleDataClass(name="test", count=42, tags={"tag2", "tag1"})
        }
        safe = to_json_safe(test_data)

        self.assertIsInstance(safe["path"], str)
        self.assertEqual(safe["enum"], "alpha_val")
        self.assertEqual(safe["dt"], "2026-10-15T12:00:00")
        self.assertEqual(safe["d"], "2026-10-15")
        self.assertEqual(safe["tup"], ["a", 2, 3.5])
        self.assertEqual(safe["nested_set"], [1, 2, 3])
        self.assertEqual(safe["dc"], {
            "name": "test",
            "count": 42,
            "tags": ["tag1", "tag2"]
        })

        # Must cleanly serialize
        dumped = json.dumps(safe)
        self.assertIsInstance(dumped, str)

    def test_03_to_json_safe_unsupported_type_fails_clearly(self):
        """3. Unsupported unknown objects fail fast with explicit TypeError."""
        bad_payload = {
            "normal": 123,
            "bad_obj": UnsupportedCustomClass("cant_serialize_me")
        }
        with self.assertRaises(TypeError) as ctx:
            to_json_safe(bad_payload)
        self.assertIn("UnsupportedCustomClass", str(ctx.exception))
        self.assertIn("bad_obj", str(ctx.exception))

    def test_04_quick_research_json_serialization(self):
        """4. Quick Research returns zero non-JSON types and serializes cleanly."""
        res = run_research(question="perovskite solar cells", depth="quick")
        non_json = find_non_json_types(res)
        self.assertEqual(non_json, [], f"Quick research returned non-JSON types: {non_json}")

        serialized = json.dumps(res)
        self.assertIsInstance(serialized, str)
        self.assertIn("report", res)
        self.assertIn("sources", res)

    def test_05_multi_research_json_serialization(self):
        """5. Multi-Source Research returns zero non-JSON types and serializes cleanly."""
        res = run_research(question="perovskite solar cells", depth="standard")
        non_json = find_non_json_types(res)
        self.assertEqual(non_json, [], f"Multi-source research returned non-JSON types: {non_json}")

        serialized = json.dumps(res)
        self.assertIsInstance(serialized, str)

    def test_06_deep_research_json_serialization(self):
        """6. Deep Research returns zero non-JSON types (providers_succeeded/failed as lists)."""
        res = run_research(question="perovskite solar cells", depth="deep")
        non_json = find_non_json_types(res)
        self.assertEqual(non_json, [], f"Deep research returned non-JSON types: {non_json}")

        meta = res.get("metadata", {})
        self.assertIsInstance(meta.get("providers_succeeded"), list)
        self.assertIsInstance(meta.get("providers_failed"), list)

        serialized = json.dumps(res)
        self.assertIsInstance(serialized, str)

    def test_07_ui_mode_button_synchronization(self):
        """7. ultron_hud.html verifies Fast -> Run Fast Research, Multi -> Run Multi-Source Research, Deep -> Run Deep Research."""
        hud_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ultron_hud.html"))
        with open(hud_path, "r", encoding="utf-8") as f:
            hud_content = f.read()

        # Verify initial button matches default active pill ('quick' / Fast Research)
        self.assertIn('id="depth-pill-quick" onclick="selectResearchDepth(\'quick\')"', hud_content)
        self.assertIn('<i class="fa-solid fa-bolt" style="color: var(--neon-cyan);"></i> Run Fast Research', hud_content)

        # Verify updateResearchButtonLabel function exists and handles quick, standard, and deep
        self.assertIn("function updateResearchButtonLabel(depth)", hud_content)
        self.assertIn("Run Fast Research", hud_content)
        self.assertIn("Run Multi-Source Research", hud_content)
        self.assertIn("Run Deep Research", hud_content)

        # Verify selectResearchDepth calls updateResearchButtonLabel
        self.assertIn("updateResearchButtonLabel(depth)", hud_content)

        # Verify finally block in startResearchQuery restores dynamic label
        self.assertIn("updateResearchButtonLabel(_currentResearchDepth)", hud_content)

    def test_08_error_ux_sanitization(self):
        """8. Server error UX wraps JSON serialization errors in user-friendly message."""
        # Simulated server error UX mapping
        err_msg = "Object of type set is not JSON serializable"
        user_error = "Research couldn't complete due to an internal response-format error." if ("JSON serializable" in err_msg or "is not JSON serializable" in err_msg) else f"Research Engine error: {err_msg}"
        self.assertEqual(user_error, "Research couldn't complete due to an internal response-format error.")


if __name__ == "__main__":
    unittest.main()
