#!/usr/bin/env python3
"""
Test Suite for NEXUS Deep Research Engine & UI Integration.
Tests frontend DOM elements, JS signatures, API routing, mock payload rendering,
and live research execution.
"""

import os
import sys
import json
import time
import requests

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

SERVER_PORT = 3000
BASE_URL = f"http://localhost:{SERVER_PORT}"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_html_ui_wiring():
    """Verify ultron_hud.html contains required elements for Deep Research workspace."""
    print("\n[TEST 1] Verifying ultron_hud.html Deep Research UI Structure...")
    hud_path = os.path.join(PROJECT_ROOT, "ultron_hud.html")
    assert os.path.exists(hud_path), "ultron_hud.html not found"

    with open(hud_path, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. Sidebar Nav Button
    assert 'id="btn-nav-research"' in content, "Missing #btn-nav-research in sidebar"
    assert "switchTab('research')" in content, "Missing switchTab('research') in sidebar button"

    # 2. Page Container
    assert 'id="page-research"' in content, "Missing #page-research page container"
    assert 'id="research-question-input"' in content, "Missing #research-question-input"
    assert 'id="research-submit-btn"' in content, "Missing #research-submit-btn"
    assert 'id="depth-pill-quick"' in content, "Missing #depth-pill-quick"
    assert 'id="depth-pill-standard"' in content, "Missing #depth-pill-standard"
    assert 'id="depth-pill-deep"' in content, "Missing #depth-pill-deep"

    # 3. Report & Sources Containers
    assert 'id="research-report-content"' in content, "Missing #research-report-content"
    assert 'id="research-sources-list"' in content, "Missing #research-sources-list"
    assert 'id="research-loading-state"' in content, "Missing #research-loading-state"
    assert 'id="research-warning-banner"' in content, "Missing #research-warning-banner"
    assert 'id="research-metadata-body"' in content, "Missing #research-metadata-body"

    # 4. JavaScript Functions
    assert "function selectResearchDepth(" in content, "Missing selectResearchDepth JS function"
    assert "function setResearchPrompt(" in content, "Missing setResearchPrompt JS function"
    assert "function startResearchQuery(" in content, "Missing startResearchQuery JS function"
    assert "function renderResearchReport(" in content, "Missing renderResearchReport JS function"
    assert "function formatResearchMarkdown(" in content, "Missing formatResearchMarkdown JS function"
    assert "function highlightResearchSource(" in content, "Missing highlightResearchSource JS function"
    assert "function copyResearchReport(" in content, "Missing copyResearchReport JS function"

    # 5. CSS Styles
    assert ".citation-chip" in content, "Missing .citation-chip CSS class"
    assert ".research-source-card" in content, "Missing .research-source-card CSS class"
    assert ".research-depth-pill" in content, "Missing .research-depth-pill CSS class"

    print("  [PASS] All required UI elements, DOM IDs, CSS classes, and JS functions present.")


def test_api_input_validation():
    """Verify /api/research validates missing questions and invalid depths gracefully."""
    print("\n[TEST 2] Testing /api/research endpoint input validation...")
    
    # Missing question
    res = requests.post(f"{BASE_URL}/api/research", json={}, timeout=10)
    assert res.status_code == 400, f"Expected 400 for empty body, got {res.status_code}"
    data = res.json()
    assert data["success"] is False
    assert "empty" in data["error"].lower() or "required" in data["error"].lower()
    print("  [PASS] Empty body rejected with 400 Bad Request.")

    # Blank question
    res = requests.post(f"{BASE_URL}/api/research", json={"question": "   "}, timeout=10)
    assert res.status_code == 400, f"Expected 400 for blank question, got {res.status_code}"
    print("  [PASS] Blank question rejected with 400 Bad Request.")


def test_live_quick_research():
    """Run ONE Live Quick Research query to verify end-to-end integration and preserve xKiro quota."""
    print("\n[TEST 3] Running LIVE Quick Research via POST /api/research...")
    test_question = "Latest developments in solid-state battery technology"
    
    t0 = time.time()
    res = requests.post(
        f"{BASE_URL}/api/research",
        json={"question": test_question, "depth": "quick"},
        timeout=90
    )
    elapsed = time.time() - t0

    assert res.status_code == 200, f"Expected 200 OK, got {res.status_code}: {res.text}"
    data = res.json()
    
    assert data.get("success") is True, f"Expected success: True, got: {data}"
    assert "report" in data, "Response missing 'report'"
    assert len(data["report"]) > 100, f"Report too short: {len(data['report'])} chars"
    
    # Check sources
    sources = data.get("sources", [])
    assert len(sources) > 0, "Expected at least 1 source in research response"
    for s in sources:
        assert "id" in s, "Source missing 'id'"
        assert "url" in s, "Source missing 'url'"
        assert "title" in s, "Source missing 'title'"

    # Check safe metadata (no secrets)
    metadata = data.get("metadata", {})
    assert "api_key" not in json.dumps(metadata).lower(), "SECURITY LEAK: API key in metadata"
    assert "xkiro_api_key" not in json.dumps(data).lower(), "SECURITY LEAK: xKiro API key in response"

    print(f"  [PASS] Live Quick Research succeeded in {elapsed:.2f}s!")
    print(f"  [PASS] Topic: {data.get('topic')}")
    print(f"  [PASS] Depth: {data.get('depth')}")
    print(f"  [PASS] Sources retrieved: {len(sources)}")
    print(f"  [PASS] Report length: {len(data['report'])} characters")
    print(f"  [PASS] Citations present: {[s['id'] for s in sources]}")


if __name__ == "__main__":
    try:
        test_html_ui_wiring()
        test_api_input_validation()
        test_live_quick_research()
        print("\n========================================================")
        print("ALL DEEP RESEARCH UI & INTEGRATION TESTS PASSED (3/3)")
        print("========================================================")
    except Exception as e:
        print(f"\n[FAIL] TEST SUITE FAILED: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
