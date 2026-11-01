# NEXUS PHASE 4.4 — SHIELD CACHE AND FRESHNESS VALIDATION

## 1. Empirical Latency Measurements

Telemetry queries were measured in `scratch/phase4_4_measured_metrics.json` comparing cold (cache miss / forced refresh) against warm (cached) requests:

| Telemetry State | Cache Status | Execution Latency | Subprocess Activity | Returned Status |
|---|---|---|---|:---:|
| **Cold Cache Query** (`force_refresh=True`) | `cache_hit=False` | **7,301.54 ms** | WMI / PowerShell queries launched | `UNKNOWN` (CimException handled) |
| **Warm Cache Query** (`force_refresh=False`) | `cache_hit=True` | **0.010 ms** | Zero subprocesses (In-memory clone) | `UNKNOWN` |
| **Performance Multiplier** | — | **717,948.9x Speedup** | Subprocess Storm Eliminated | 100% Invariant |

---

## 2. Stampede Protection & Freshness Validation

1. **Stampede Resilience**:
   During 20-worker concurrent stress runs, multiple threads querying `/api/shield/status` simultaneously were de-duplicated by `_collection_lock`. Only a single leader thread performed collection; all other 19 threads received the cloned snapshot with `cache_hit=True`.

2. **TTL Expiry & Staleness Bounds**:
   - `cache_ttl_sec`: Set to `15.0s`. Requests within 15 seconds return cached data.
   - `max_stale_sec`: Set to `120.0s`. If collection fails, last-known good telemetry is served with explicit staleness metadata.
   - Freshness indicators (`checked_at`, `cache_age_sec`) are continuously surfaced in the API JSON response for UI consumption.

3. **Status Truth Invariant**:
   In both cold and warm cache evaluations, `snap.defender.status` and `snap.firewall.status` strictly returned `UNKNOWN` under non-elevated sandbox conditions. Neither cache hits nor fallback paths falsely converted `UNKNOWN` to `ENABLED`.
