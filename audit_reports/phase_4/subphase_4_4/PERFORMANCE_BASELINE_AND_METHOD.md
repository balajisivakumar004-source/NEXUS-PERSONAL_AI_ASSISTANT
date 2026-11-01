# NEXUS PHASE 4.4 — PERFORMANCE BASELINE AND METHODOLOGY

## 1. Objective & Scope

Sub-Phase 4.4 establishes reproducible performance baselines across backend conversation persistence, concurrency scaling, telemetry caching, and static asset delivery. All measurements compare matched environments and synthetic datasets to eliminate external network jitter and ensure 100% reproducible results.

---

## 2. Measurement Environment & Parameters

- **Hardware/Host**: Windows 11 Enterprise (x64)
- **Runtime**: Python 3.14.0a4 (C runtime with `msvcrt.locking`)
- **Web Framework**: Flask with Werkzeug WSGI server
- **Timing Tool**: `time.perf_counter()` high-resolution monotonic timer (sub-microsecond resolution)
- **Synthetic Conversation Payload**:
  - 100 conversational turns (50 user, 50 assistant)
  - Typical message payload structure: `id`, `role`, `content`, `timestamp`
  - Uncompressed JSON payload size: ~33.5 KB – 50.0 KB
- **Isolated Storage Path**: `tempfile.mkdtemp(prefix="nexus_p44_bench_")`
- **Concurrency Test Matrix**:
  - 1 Worker (2 sequential requests)
  - 5 Workers (10 concurrent requests)
  - 10 Workers (20 concurrent requests)
  - 20 Workers (40 concurrent requests)

---

## 3. Profiling Dimensions & Tools

1. **Static Asset Delivery**:
   - Cold-load latency: Uncached HTTP GET to `/ultron_hud.html` and `/nexus-ai-core-final.webp`.
   - Warm-load latency: Conditional HTTP GET with `If-None-Match` header testing HTTP 304 Not Modified.
   - Network transfer bytes: Comparison of response payload size between cold and warm responses.

2. **Conversation Storage Latency**:
   - Read latency: 50 iterations of `load_conversations()` under isolated test store.
   - Write latency: 50 iterations of `append_message()` under isolated test store.
   - Micro-step timing: Lock acquisition, disk read, in-memory serialization, `fsync()`, and `os.replace()`.

3. **Concurrency Scaling**:
   - Thread pool execution simulating simultaneous client requests.
   - Wall-clock execution time, throughput (requests per second), P50 median latency, P95 tail latency, and error count.

4. **NEXUS Shield Telemetry Caching**:
   - Cold query: `get_security_snapshot(force_refresh=True)` forcing live WMI / registry collection.
   - Warm query: `get_security_snapshot(force_refresh=False)` retrieving from TTL cache.

5. **Resource Profiling**:
   - Resident Set Size (RSS) memory in megabytes via `psutil`.
   - Active OS thread count.
   - CPU utilization percentage.
