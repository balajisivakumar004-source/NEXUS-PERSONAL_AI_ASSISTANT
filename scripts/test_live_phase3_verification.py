"""
Comprehensive Live Phase 3 Verification Script for NEXUS Research Engine
========================================================================
Executes:
  1. Live STANDARD research via POST /api/research with claim cross-checking
  2. Verifies claim analysis telemetry, independence metrics, and attribution
  3. Verifies Exa is not called (0 Exa searches/cost)
  4. Application smoke tests and UI/Living Core health check
"""

import sys
import os
import json
import time
import requests

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

BASE_URL = "http://localhost:3000"


def run_standard_phase3_live_test():
    print("=" * 80)
    print("NEXUS LIVE TEST — STANDARD DEPTH (PHASE 3 CLAIM-LEVEL CROSS-CHECKING)")
    print("=" * 80)
    
    question = "Latest developments in solid-state battery technology"
    print(f"Target Query: {question}")
    print("Depth: standard")

    t0 = time.time()
    res = requests.post(
        f"{BASE_URL}/api/research",
        json={"question": question, "depth": "standard"},
        timeout=180
    )
    elapsed = round(time.time() - t0, 2)

    assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
    data = res.json()
    assert data.get("success") is True, f"Standard research failed: {data}"
    
    meta = data.get("metadata", {})
    providers_req = meta.get("providers_requested", [])
    providers_succ = meta.get("providers_succeeded", [])
    usage = meta.get("provider_usage", {})
    sel_meta = meta.get("source_selection_telemetry", {})
    cluster_meta = meta.get("near_duplicate_clustering", {})
    claim_meta = meta.get("claim_analysis", {})
    
    print(f"\nDuration: {elapsed}s")
    print(f"Success: {data.get('success')}")
    print(f"Providers Requested: {providers_req}")
    print(f"Providers Succeeded: {providers_succ}")
    print(f"Serper Searches: {usage.get('serper', {}).get('searches', 0)}")
    print(f"Exa Searches: {usage.get('exa', {}).get('searches', 0)}")
    print(f"Total Search Results Found: {meta.get('search_results_found')}")
    print(f"Unique URLs: {meta.get('unique_urls')}")
    print(f"Unique Domains Selected: {sel_meta.get('unique_domains_selected')}")
    print(f"Primary Sources Selected: {sel_meta.get('primary_sources_selected')}")
    print(f"Source Type Breakdown: {json.dumps(sel_meta.get('source_type_counts'), indent=2)}")
    
    print("\n--- NEAR-DUPLICATE CLUSTERING METRICS ---")
    c_candidates = cluster_meta.get("total_candidates") or cluster_meta.get("candidates_before_clustering", 0)
    c_formed = cluster_meta.get("clusters_formed") or cluster_meta.get("clusters_created", 0)
    c_multi = cluster_meta.get("multi_item_clusters") if cluster_meta.get("multi_item_clusters") is not None else cluster_meta.get("multi_source_clusters", 0)
    print(f"Candidates Clustered: {c_candidates}")
    print(f"Clusters Formed: {c_formed}")
    print(f"Multi-item Clusters: {c_multi}")
    
    print("\n--- CLAIM-LEVEL CROSS-CHECKING METRICS ---")
    print(f"Claims Extracted: {claim_meta.get('claims_extracted')}")
    print(f"Strongly Corroborated: {claim_meta.get('strongly_corroborated')}")
    print(f"Corroborated: {claim_meta.get('corroborated')}")
    print(f"Single Source: {claim_meta.get('single_source')}")
    print(f"Mixed / Disputed: {claim_meta.get('mixed')}")
    print(f"Contradicted: {claim_meta.get('contradicted')}")
    print(f"Insufficient: {claim_meta.get('insufficient')}")
    print(f"Claims with Conflicts: {claim_meta.get('claims_with_conflicts')}")
    
    # Assertions
    assert "xkiro" in providers_req
    assert "serper" in providers_req
    assert "exa" not in providers_req, "Exa MUST NOT be requested in STANDARD"
    assert usage.get("exa", {}).get("searches", 0) == 0, "Exa was called in STANDARD!"
    assert c_formed > 0, "No clusters were formed!"
    assert claim_meta.get("claims_extracted", 0) > 0, "No claims were extracted!"

    sources = data.get("sources", [])
    print(f"\nFinal Selected Sources ({len(sources)}):")
    for s in sources:
        print(
            f"  - [{s['id']}] {s['title'][:50]}... "
            f"| Type: {s.get('source_type')} "
            f"| Primary: {s.get('is_primary_source')} "
            f"| Cluster: {s.get('cluster_id')} "
            f"| Rep: {s.get('is_cluster_representative')} "
            f"| Extractor: {s.get('extractor')} "
            f"| Score: {s.get('score')}"
        )

    claims = claim_meta.get("claims", [])
    print(f"\nSample Structured Claims ({len(claims)}):")
    for c in claims[:4]:
        print(
            f"  - [{c['claim_id']}] ({c['evidence_status'].upper()}, Origins: {c['independent_support_count']}) "
            f"{c['statement'][:75]}... | Sources: {c['supporting_sources']} | Clusters: {c['supporting_clusters']}"
        )

    report = data.get("report", "")
    print(f"\nReport Length: {len(report)} characters")
    print(f"Cited Sources: {meta.get('cited_sources', [])}")
    print("\n[PASS] STANDARD Live Test with Claim Cross-Checking Passed Successfully!")
    return data


def run_smoke_tests():
    print("\n" + "=" * 80)
    print("APPLICATION SMOKE & REGRESSION TESTS")
    print("=" * 80)
    
    routes = [
        ("/", 200, "Home HUD"),
        ("/api/status", 200, "Status API"),
        ("/api/news", 200, "News API"),
        ("/api/weather?location=Chennai", 200, "Weather API"),
        ("/api/calendar/events", 200, "Calendar API"),
        ("/api/tasks", 200, "Tasks API")
    ]
    
    for path, expected_status, label in routes:
        r = requests.get(f"{BASE_URL}{path}", timeout=10)
        assert r.status_code == expected_status, f"{label} returned {r.status_code}"
        print(f"  [PASS] {label} ({path}) -> HTTP {r.status_code}")

    print("\n[PASS] All Application Workspaces & Routes Healthy!")


def main():
    std_data = run_standard_phase3_live_test()
    run_smoke_tests()
    
    out_file = os.path.join(os.path.dirname(__file__), "live_phase3_verification_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(std_data, f, indent=2)
    print(f"\nSaved full verification results to: {out_file}")


if __name__ == "__main__":
    main()
