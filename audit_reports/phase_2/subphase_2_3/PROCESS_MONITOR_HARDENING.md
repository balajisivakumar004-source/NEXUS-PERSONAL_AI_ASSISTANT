# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## PROCESS SECURITY MONITORING & ENUMERATION HARDENING

### Executive Summary
Process monitoring on Windows endpoints faces unique challenges:
1. Fast PID recycling by the Windows NT kernel causes false correlations if state is indexed solely by process ID.
2. Command line strings captured from running processes frequently contain plaintext credentials, bearer tokens, or API keys.
3. Spawning hashing routines on large binaries or during process bursts introduces excessive CPU and disk I/O spikes.

In Sub-Phase 2.3, `core/system_protection/process_monitor.py` was thoroughly hardened to resolve each of these endpoint visibility risks.

---

### 1. Composite Process Identity (`pid`, `create_time_raw`)

To defend against PID reuse, processes are indexed in memory using a composite key:
```python
key = (rec.pid, round(rec.create_time_raw, 2))
```
- `create_time_raw`: High-resolution floating point timestamp obtained via `psutil.Process(pid).create_time()`.
- Rounded to 2 decimal places to provide deterministic equality comparison across ticks.
- When an old process terminates and the operating system recycles its PID for a newly spawned process, the composite key differs, ensuring that:
  - The termination of the old process is recorded cleanly as `PROCESS_STOPPED`.
  - The launch of the new process is recorded accurately as `PROCESS_STARTED`.
  - No stale metadata or telemetry is conflated between distinct executions.

---

### 2. Command Line Credential Redaction

Processes often execute with sensitive parameters passed via CLI flags. A multi-pattern regex engine (`_sanitize_cmdline`) automatically scrubs credentials before the command line is persisted or broadcast:
```python
_SENSITIVE_ARG_PATTERNS = [
    re.compile(r'(--?(?:password|passwd|pwd|token|api[_-]?key|secret|auth)\s+[^\s]+)', re.IGNORECASE),
    re.compile(r'([/-]?(?:password|passwd|pwd|token|api[_-]?key|secret|auth)[:=][^\s]+)', re.IGNORECASE),
    re.compile(r'((?:password|passwd|pwd|token|api[_-]?key|secret|auth)=[^\s]+)', re.IGNORECASE),
]
```
Redaction was verified live against:
- `--api-key sk-proj-1234567890abcdef` -> `[REDACTED_CREDENTIAL]`
- `--password SecretPassword99!` -> `[REDACTED_CREDENTIAL]`
- `/token:bearer_abc_123` -> `[REDACTED_CREDENTIAL]`
- User path prefixes (e.g., `C:\Users\balaj\...`) are further sanitized using `_redact_user_path()`.

---

### 3. Parent Process Metadata & Bounded Hashing

1. **Parent Metadata Tracking**:
   - Captures `ppid`, `parent_name`, and `parent_create_time`.
   - Allows threat correlation engines to trace parent-child execution lineages across process lifecycles.

2. **Bounded Hashing**:
   - `MAX_HASH_PER_TICK = 5`: Strict cap on the number of SHA-256 hashes computed per monitoring cycle.
   - `MAX_FILE_SIZE_HASH = 50 * 1024 * 1024`: Executables larger than 50 MB are skipped for SHA-256 computation.
   - Hash cache indexed by `(path:mtime:size)` prevents redundant disk I/O on unchanged executables.

3. **Exception Resilience**:
   - Safe inspection catches `psutil.NoSuchProcess` and `psutil.AccessDenied` gracefully, ensuring ephemeral system processes do not terminate the monitoring thread.
