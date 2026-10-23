import urllib.request
import json
import time

query = "Research neutral atom quantum computing in 2026: hardware progress, logical qubits, error correction, scaling challenges, leading companies/labs, and realistic commercialization outlook. Cite reliable sources."

payload = {
    "question": query,
    "depth": "deep",
    "requestId": f"test-deep-{int(time.time()*1000)}"
}

req = urllib.request.Request(
    "http://localhost:3000/api/research",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)

print(f"Sending Deep research request to http://localhost:3000/api/research ...")
t0 = time.time()
with urllib.request.urlopen(req, timeout=90) as response:
    dur = round(time.time() - t0, 2)
    print(f"HTTP Status Code: {response.status} in {dur}s")
    data = json.loads(response.read().decode("utf-8"))
    print(f"Response success: {data.get('success')}")
    print(f"Response report length: {len(data.get('report') or '')}")
    print(f"Response sources count: {len(data.get('sources', []))}")
    print(f"Metadata providers_succeeded: {data.get('metadata', {}).get('providers_succeeded')}")
    print(f"Metadata providers_failed: {data.get('metadata', {}).get('providers_failed')}")
    sources = data.get("sources", [])
    report = data.get("report", "")
    citations_found = [s["id"] for s in sources if f"[{s['id']}]" in report]
    print(f"Citations verified: {len(citations_found)} found in report ({citations_found})")
    assert response.status == 200, f"Expected 200, got {response.status}"
    assert data.get("success") is True, f"Expected success=True"
    assert len(report) > 100, f"Report too short: {len(report)}"
    assert len(sources) >= 2, f"Sources too few: {len(sources)}"
    print("\nALL REQUIRED DEEP REGRESSION QUERY ASSERTIONS PASSED!")
