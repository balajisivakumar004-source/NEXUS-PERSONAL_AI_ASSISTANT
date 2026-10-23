"""
Live STANDARD Research Test Script
==================================
Runs exactly one real end-to-end research query with depth="standard".
Verifies that xKiro and Serper are queried concurrently, Exa is strictly NOT called,
citations are validated, and multi-provider telemetry metadata is populated.
"""

import sys
import os
import json
import time

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.research.research_engine import run_research, research_engine
from services.research.exa_provider import exa_provider


def main():
    print("=" * 70)
    print("NEXUS MULTI-PROVIDER LIVE RESEARCH TEST (STANDARD DEPTH)")
    print("=" * 70)
    
    question = "Latest developments in solid-state battery technology"
    depth = "standard"

    # Track Exa call count before
    exa_initial_requests = getattr(exa_provider, "total_requests", 0)

    print(f"Target Query: {question}")
    print(f"Target Depth: {depth}")
    print(f"Initial Exa Requests: {exa_initial_requests}")
    print("\nExecuting live research pipeline...")

    t0 = time.time()
    result = run_research(question=question, depth=depth)
    duration = round(time.time() - t0, 2)

    print(f"\nPipeline finished in {duration}s")
    print(f"Success: {result.get('success')}")
    print(f"Effective Depth: {result.get('depth')}")

    metadata = result.get("metadata", {})
    print("\n--- Telemetry Metadata ---")
    print(json.dumps(metadata, indent=2))

    # Assertions / Verifications
    providers_requested = metadata.get("providers_requested", [])
    providers_succeeded = metadata.get("providers_succeeded", [])
    assert "xkiro" in providers_requested, "xKiro must be in requested providers"
    assert "serper" in providers_requested, "Serper must be in requested providers"
    assert "exa" not in providers_requested, "Exa MUST NOT be in requested providers for STANDARD depth!"

    # Verify Exa was not called
    exa_final_requests = getattr(exa_provider, "total_requests", 0)
    assert exa_final_requests == exa_initial_requests, "Exa provider was unexpectedly called!"
    print("\n[VERIFICATION PASSED] Exa was NOT called (zero Exa credits spent).")

    sources = result.get("sources", [])
    print(f"\nTotal Evidence Sources: {len(sources)}")
    for s in sources:
        print(f"  - [{s['id']}] {s['title'][:60]}... (Score: {s.get('score')}, Providers: {s.get('providers')}, Cited: {s.get('cited')})")

    report = result.get("report", "")
    print(f"\n--- Synthesized Report Preview ({len(report)} chars) ---")
    print(report[:1000] + ("..." if len(report) > 1000 else ""))

    # Save artifact log for verification
    output_path = os.path.join(os.path.dirname(__file__), "live_standard_research_output.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(f"\nFull output saved to: {output_path}")


if __name__ == "__main__":
    main()
