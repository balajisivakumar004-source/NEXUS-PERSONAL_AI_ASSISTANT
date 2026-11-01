# NEXUS PHASE 4.4 — CONVERSATION LOCK PROFILING

## 1. Architecture of `_CrossProcessFileLock`

Conversation persistence in `server/sync_manager.py` utilizes a hybrid two-tier locking model:
1. **Intra-Process Thread Synchronization**: Handled via `threading.RLock()`.
2. **Cross-Process OS File Locking**: Handled via Windows `msvcrt.locking` on the dedicated lock file (`<conversations_file>.lock`).

Under Windows, non-blocking lock acquisition (`msvcrt.LK_NBLCK`) is attempted in a polling loop with fallback to blocking lock acquisition (`msvcrt.LK_LOCK`) after a 10.0-second timeout window.

---

## 2. Micro-Step Latency Breakdown (Baseline)

Profiling a single append operation (`append_message`) under the baseline implementation revealed the following step-by-step breakdown across 10 samples on a 50 KB conversation store:

| Step | Operation Description | Baseline Duration | % of Total Hold Time |
|---|---|---|:---:|
| **Step 1** | `lock_acquire_ms` (Wait for lock availability) | 1.57 ms | — |
| **Step 2** | `read_json_ms` (Read entire file from disk + `json.load`) | 16.14 ms | **70.1%** |
| **Step 3** | `dump_json_ms` (Serialize & write to temp file) | 2.89 ms | 12.5% |
| **Step 4** | `fsync_ms` (`os.fsync` disk flush) | 2.06 ms | 8.9% |
| **Step 5** | `atomic_replace_ms` (`os.replace` temp to target) | 1.95 ms | 8.5% |
| **TOTAL** | **Total Lock Hold Time** | **23.03 ms** | **100.0%** |

---

## 3. Key Bottlenecks Identified

### Bottleneck A: Repeated Disk Reads During Lock Hold (Critical)
In the baseline implementation, every call to `append_message()` invoked `load_conversations()` inside the lock. `load_conversations()` opened the file on disk and parsed the entire JSON document from scratch. At 16.14 ms, reading and parsing represented **70.1% of the total lock hold time**. Under high concurrency, 10 or 20 threads waited while one thread repeatedly re-read the identical JSON payload.

### Bottleneck B: High Polling Sleep Interval on Windows (Significant)
The lock polling loop in `_CrossProcessFileLock` used `time.sleep(0.01)` (10 ms). On the Windows NT kernel, the default timer resolution typically rounds `time.sleep(0.01)` up to the 15.6 ms system clock interrupt tick. When a thread released the lock in 2 ms, waiting threads remained asleep for up to 15.6 ms before retrying, multiplying queueing delay under contention.

### Bottleneck C: In-Lock Direct File JSON Streaming
The baseline streamed Python objects directly to the open temporary file via `json.dump(data, f, indent=4)`. While streaming, formatting operations, string encoding, and I/O writes occurred simultaneously while holding the cross-process lock.

---

## 4. Remediation Strategy

1. Implement an in-memory cache validated by `os.stat` (`st_mtime` and `st_size`) to eliminate unnecessary disk reads and JSON parsing while preserving multi-process cache invalidation.
2. Reduce the lock polling interval from `0.01s` (10 ms) to `0.002s` (2 ms) to minimize wait jitter on Windows.
3. Serialize JSON to string via `json.dumps(data, indent=4)` before writing to file, maintaining strict atomic replace and `fsync` guarantees.
