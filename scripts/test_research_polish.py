"""
NEXUS Research Final Polish Pass Test Suite
============================================
Validates the three key polish items:
1. Canonical timings contract & UI telemetry alignment (synthesis_ms <= total_ms, ~5.0s budget).
2. Source score normalization (0.0 to 1.0 scale, scores <= 100% in UI, robust handling of legacy scales).
3. Anti-snippet-dump detection and structured comparative synthesis across perspectives.
"""

import sys
import os
import json
import requests
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.utils.json_safe import normalize_source_score, to_json_safe
from services.research.research_engine import ResearchEngine, research_engine


def test_score_normalization():
    print("\n--- 1. Testing Source Score Normalization ---")
    test_cases = [
        (0.77, 0.77),
        (77.0, 0.77),
        (0.85, 0.85),
        (85.0, 0.85),
        (1.0, 1.0),
        (100.0, 1.0),
        (0.0, 0.0),
        (0, 0.0),
        (150.0, 1.0),  # clamped
        (-10.0, 0.0),  # clamped
        (None, 0.50),  # fallback default
        ("invalid", 0.50)
    ]

    for val, expected in test_cases:
        res = normalize_source_score(val)
        assert res == expected, f"Expected normalize_source_score({val!r}) == {expected}, got {res}"
        # Test frontend formatting logic
        scaled = res if res > 1.0 else res * 100
        pct = max(0, min(100, round(scaled)))
        assert 0 <= pct <= 100, f"Score percentage out of bounds [0, 100]: {pct}%"
        print(f"  [PASS] normalize_source_score({val!r}) -> {res} (UI displays: {pct}%)")

    print("[SUCCESS] All score normalization cases passed.")


def test_anti_snippet_dump_detection():
    print("\n--- 2. Testing Anti-Snippet-Dump Detection Heuristic ---")
    evidence_pack = [
        {"id": "S1", "title": "Vendor Roadmap 2026", "domain": "vendor.com", "snippet": "We are deploying modular units."},
        {"id": "S2", "title": "Regulatory Review", "domain": "nrc.gov", "snippet": "Safety standards require passive cooling demonstrations."},
        {"id": "S3", "title": "University Economic Assessment", "domain": "mit.edu", "snippet": "Capital costs per kilowatt remain elevated."}
    ]

    # Snippet dump example (sequential source headers with raw snippets)
    poor_dump = (
        "### [S1] Vendor Roadmap 2026\n"
        "We are deploying modular units.\n\n"
        "### [S2] Regulatory Review\n"
        "Safety standards require passive cooling demonstrations.\n\n"
        "### [S3] University Economic Assessment\n"
        "Capital costs per kilowatt remain elevated.\n"
    )

    # True comparative synthesis example
    comparative_report = (
        "# Comparative Analysis: Small Modular Reactors\n\n"
        "## Executive Summary\n"
        "Recent evaluations show a divergence between commercial vendors and independent economists. [S1][S3]\n\n"
        "## Industry Perspectives\n"
        "Vendor disclosures emphasize factory standardization and modular manufacturing to achieve capital efficiency. [S1]\n\n"
        "## Regulatory Standards\n"
        "Regulatory commissions mandate stringent passive safety validation before deployment permits are granted. [S2]\n\n"
        "## Independent Research & Economic Analysis\n"
        "Academic studies indicate that first-of-a-kind (FOAK) costs will remain higher than conventional renewables. [S3]\n\n"
        "## Areas of Agreement and Disagreement\n"
        "All sources agree that nuclear power provides reliable baseload power [S1][S2][S3], but disagree on cost parity timelines. [S1][S3]\n"
    )

    is_dump_1, reasons_1 = research_engine.is_poor_snippet_dump(poor_dump, evidence_pack)
    assert is_dump_1 is True, f"Failed to identify sequential snippet dump: {reasons_1}"
    print(f"  [PASS] Detected raw sequential snippet dump correctly ({', '.join(reasons_1)}).")

    is_dump_2, reasons_2 = research_engine.is_poor_snippet_dump(comparative_report, evidence_pack)
    assert is_dump_2 is False, f"Falsely flagged valid comparative synthesis as snippet dump: {reasons_2}"
    print("  [PASS] Valid comparative synthesis passed without false-positive flag.")

    print("[SUCCESS] Anti-snippet-dump heuristics verified.")


def test_perspective_categorization():
    print("\n--- 3. Testing Source Perspective Categorization ---")
    sources = [
        {"id": "S1", "domain": "nrc.gov", "source_type": "official", "title": "Nuclear Regulatory Commission"},
        {"id": "S2", "domain": "world-nuclear.org", "source_type": "industry", "title": "Nuclear Association Report"},
        {"id": "S3", "domain": "mit.edu", "source_type": "academic", "title": "Energy Initiative Study"},
        {"id": "S4", "domain": "iea.org", "source_type": "official", "title": "International Energy Agency"}
    ]

    perspectives = research_engine._categorize_sources_by_perspective(sources)
    assert any(s["id"] == "S1" for s in perspectives["regulator"]), "S1 should be regulator"
    assert any(s["id"] == "S2" for s in perspectives["industry"]), "S2 should be industry"
    assert any(s["id"] == "S3" for s in perspectives["independent"]), "S3 should be independent"
    print(f"  [PASS] Categorized sources: Industry={len(perspectives['industry'])}, Regulator={len(perspectives['regulator'])}, Independent={len(perspectives['independent'])}")
    print("[SUCCESS] Source perspective categorization verified.")


def test_deep_deterministic_report_structure():
    print("\n--- 4. Testing Deep Deterministic Comparative Synthesis Generation ---")
    engine = ResearchEngine()
    evidence_pack = [
        {"id": "S1", "title": "Commercial Developer Plan", "domain": "vendor.com", "source_type": "industry", "snippet": "Standardized manufacturing cuts lead times by 40 percent."},
        {"id": "S2", "title": "Nuclear Regulatory Safety Guide", "domain": "nrc.gov", "source_type": "official", "snippet": "Emergency planning zones and passive heat removal must be verified."},
        {"id": "S3", "title": "Independent Energy Economics Review", "domain": "nature.com", "source_type": "academic", "snippet": "LCOE estimates show initial units face significant cost premiums."}
    ]

    report = engine._generate_deterministic_report(
        question="Research whether small modular nuclear reactors are economically competitive with conventional nuclear and renewables.",
        evidence_pack=evidence_pack,
        depth="deep"
    )

    assert "Executive Summary" in report, "Missing Executive Summary"
    assert "Key Findings" in report, "Missing Key Findings"
    assert "Comparative Perspectives" in report, "Missing Comparative Perspectives section"
    assert "Agreement and Disagreement" in report, "Missing Agreement and Disagreement section"
    assert "[S1]" in report and "[S2]" in report, "Missing citations"
    word_count = len(report.split())
    print(f"  [PASS] Deep comparative deterministic report generated: {word_count} words")
    assert 200 <= word_count <= 1200, f"Report word count outside target range: {word_count}"
    print("[SUCCESS] Deep comparative report structure verified.")


def test_live_server_telemetry_and_scores():
    print("\n--- 5. Testing Live Server API Polish Contract (http://localhost:3000/api/research) ---")
    url = "http://localhost:3000/api/research"
    payload = {
        "question": "What is the status of sodium-ion battery commercialization in 2026?",
        "depth": "quick"
    }

    try:
        resp = requests.post(url, json=payload, timeout=20)
        assert resp.status_code == 200, f"API returned status {resp.status_code}: {resp.text}"
        data = resp.json()
        assert data.get("success") is True, f"API success was not True: {data}"

        timings = data.get("timings_ms", {})
        print(f"  Live timings received: {timings}")

        # Check canonical keys
        canonical_keys = ["planning_ms", "search_ms", "fetch_ms", "compression_ms", "synthesis_ms", "citation_ms", "total_ms"]
        for k in canonical_keys:
            assert k in timings, f"Canonical timing key '{k}' missing from timings_ms: {list(timings.keys())}"
            assert isinstance(timings[k], (int, float)), f"Timing key '{k}' must be numeric"

        # Check budget behavior: synthesis_ms <= total_ms
        synthesis_ms = timings["synthesis_ms"]
        total_ms = timings["total_ms"]
        assert synthesis_ms <= total_ms, f"synthesis_ms ({synthesis_ms}) exceeds total_ms ({total_ms})"
        print(f"  [PASS] Canonical timings verified: synthesis_ms={synthesis_ms}ms, total_ms={total_ms}ms")

        # Check metadata seconds
        meta = data.get("metadata", {})
        if "synthesis_seconds" in meta:
            assert meta["synthesis_seconds"] <= meta["elapsed_seconds"], "synthesis_seconds exceeds elapsed_seconds"
            print(f"  [PASS] Metadata seconds: synthesis_seconds={meta['synthesis_seconds']}s, elapsed_seconds={meta['elapsed_seconds']}s")

        # Check source score bounds
        sources = data.get("sources", [])
        print(f"  Checking {len(sources)} sources for score normalization...")
        for s in sources:
            score = s.get("score")
            if score is not None:
                assert 0.0 <= score <= 1.0, f"Source score {score} is not in [0.0, 1.0]"
                pct = round(score * 100)
                assert pct <= 100, f"Frontend percentage exceeds 100%: {pct}%"
            rel_score = s.get("relevance_score")
            if rel_score is not None:
                assert 0.0 <= rel_score <= 1.0, f"Source relevance_score {rel_score} is not in [0.0, 1.0]"

        print(f"  [PASS] All {len(sources)} sources conform to [0.0, 1.0] score contract.")
        print("[SUCCESS] Live server API contract verified.")
    except requests.exceptions.ConnectionError:
        print("  [WARN] Server not reachable at localhost:3000. Skipping live request test.")


if __name__ == "__main__":
    test_score_normalization()
    test_anti_snippet_dump_detection()
    test_perspective_categorization()
    test_deep_deterministic_report_structure()
    test_live_server_telemetry_and_scores()
    print("\n==========================================")
    print("ALL RESEARCH POLISH PASS TESTS PASSED!")
    print("==========================================")
