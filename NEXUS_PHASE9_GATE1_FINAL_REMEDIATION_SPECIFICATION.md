# NEXUS — PHASE 9 GATE 1
# FINAL HTTPS & DATASTORE-ISOLATION REMEDIATION SPECIFICATION

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Status:** Read-Only Specification (Implementation and Test Execution Remain Unauthorized)

---

## 1. Executive Summary

Following the Phase 9 Gate 1 Post-Test Datastore Isolation & HTTPS Enforcement Audit (`GATE 1 TECHNICAL REVIEW — FAIL`), this specification defines the corrected technical design across Workstreams A–E:
- **Workstream A:** Complete removal of canonical datastore reads/hashes and `DatastoreProtectionHarness` from the Phase 9 test suite, replaced by pre-import temporary environment isolation, resolved-path containment, and symlink/traversal escape rejection.
- **Workstream B:** Fail-closed CA trust anchor verification requiring `BasicConstraints.ca=True`, `KeyUsage.key_cert_sign=True`, and certificate validity checks, with zero fallback to server leaf certificates.
- **Workstream C:** Wildcard-bind SAN validation driven by a single canonical environment variable (`NEXUS_TLS_ADVERTISED_HOST`).
- **Workstream D:** Clean separation of preflight port-occupancy detection, optional verified-HTTPS existing-instance identification, and post-bind readiness verification, grounded in the actual `server/server.py` startup call order.
- **Workstream E:** Explicit separation of five distinct verification tiers (MemoryBIO, standalone TCP TLS listener, `server.py` development startup, bridge-to-API HTTPS proxy, and Cheroot production WSGI).

No source files, tests, dependencies, or datastores are modified by this specification. **Implementation and test execution remain unauthorized.**

---

## 2. Findings and Severity

| ID | Workstream | Severity | Source Location | Summary |
|---|---|---|---|---|
| **F1** | A — Test Datastore Isolation | **High** | `tests/test_phase9_gate1_tls_and_tokens.py:47-63, 232-234`; `tests/datastore_guard.py:859-888` | Test harness reads and SHA-256 hashes canonical `data/trusted_phones.json` in `setUpClass`/`tearDownClass`, and `test_05` invokes `DatastoreProtectionHarness` which hashes 5 canonical production datastores. |
| **F2** | B — CA Certificate Config | **High** | `core/config/tls_config.py:111-115`; `server/pc_bridge.py:81-86` | `build_client_ssl_context()` falls back from `NEXUS_TLS_CA_CERT` to `NEXUS_TLS_CERT` (server leaf cert with `BasicConstraints ca=False`). Bridge calls `build_https_opener()` with `ca_cert_path=None`. |
| **F3** | C — Wildcard Bind & SAN | **High** | `core/config/tls_config.py:44-46` | `_check_san_matches_host()` returns `True` unconditionally for `0.0.0.0`, `::`, and `*`, bypassing client-facing SAN validation on wildcard binds. |
| **F4** | D — Startup Probe & Banner | **Medium** | `core/utils/startup_validator.py:56, 139`; `server/server.py:1650-1658, 1663-1666` | `execute_preflight_checks()` probes `http://{host}:{port}/api/auth/status` against an occupied port; against a running HTTPS NEXUS instance, the HTTP probe fails silently and triggers a false `PORT_OCCUPIED_OTHER` `sys.exit(1)`. `server.py` also logs `http://localhost:{PORT}` in its startup banner. |
| **F5** | D — CORS / CSRF / Diagnostics / Scope B | **Low** | `server/server.py:188-193`; `core/auth/csrf_validator.py:27-28`; `core/diagnostics/api_checker.py:445`; `server/phone_companion.html` | CORS origins depend on verified frontend origins; CSRF and diagnostics remain outside this implementation scope unless separately approved; `server/phone_companion.html` remains deferred under Phase 8 Scope B. |
| **F6** | E — Runtime & Cheroot Gap | **Medium** | `server/server.py:1701-1715`; `tests/test_phase9_gate1_tls_and_tokens.py:147-194` | `test_03` only tests `ssl.MemoryBIO`; standalone TCP TLS, `server.py` dev startup, bridge-to-API HTTPS proxy, and `cheroot` production WSGI remain runtime-unverified (`cheroot` not installed). |

---

## 3. Detailed Remediation Design (Workstreams A–E)

### Workstream A — Test Datastore Isolation
- **Targets:** `tests/test_phase9_gate1_tls_and_tokens.py:24-67` (`setUpClass`/`tearDownClass`) and `L231-235` (`test_05_revoke_token_auth_cross_device_and_bridge_visibility`). `tests/datastore_guard.py` MUST NOT be modified.
- **Guard Scope Clarification:** Static inspection of `InterceptedProductionWriteGuard` (`tests/datastore_guard.py:527-585`) confirms it only blocks write/append/create/delete/rename intent (`WRITE_MODES = {"w", "a", "x", "+"}`, `O_WRONLY`/`O_RDWR`, `os.remove`/`os.replace`) and permits `mode="r"` reads. Therefore, **`InterceptedProductionWriteGuard` does NOT prove read isolation** and is not relied upon as proof of read isolation.
- **Required Changes:**
  1. Remove `cls._prod_trusted_path`, `exists()`, `read_bytes()`, and `hashlib.sha256()` checks on `data/trusted_phones.json` from `setUpClass` and `tearDownClass`.
  2. Remove `DatastoreProtectionHarness()` from `test_05` so `capture_pre_test_baseline()` and `verify_post_test_integrity()` never hash canonical `data/` files.
  3. Distinguish **test fixture path assertions** from **actual application path validation**:
     - **Inspected Application Path Resolution (`core/auth/companion_token.py:43-56`):** `get_trusted_devices_file()` returns `Path(override)` (if `NEXUS_TRUSTED_DEVICES_FILE` is set) or `Path(test_dir) / "trusted_phones.json"` under `NEXUS_TEST_MODE=1`, raising `RuntimeError` if unconfigured. It does **not** currently resolve `..` traversal, reject symlinks, or verify containment within a temporary root. Adding production-side traversal/symlink containment to `companion_token.py` requires an explicit owner scope expansion (**OD-6**) and is **not** assumed approved.
     - **Test Fixture Isolation & Assertions (`tests/test_phase9_gate1_tls_and_tokens.py`):**
       - **Pre-import environment setup:** Establish `NEXUS_TEST_MODE="1"`, `FREE_ONLY_MODE="true"`, `NEXUS_AUTH_DIR`, `NEXUS_TRUSTED_DEVICES_FILE`, `NEXUS_SHIELD_DIR`, `NEXUS_MEMORY_FILE`, and `NEXUS_CONVERSATIONS_FILE` inside `cls.base` (`tempfile.TemporaryDirectory`) **before** any import of `core.auth.companion_token`, `server.server`, or `server.pc_bridge`.
       - **Resolved-path containment:** Verify every configured test path and `companion_token.get_trusted_devices_file().resolve()` is strictly contained within `cls.base.resolve()` (`resolved.is_relative_to(cls.base.resolve())`) and distinct from repository `data/`.
       - **Symlink & traversal escape rejection (test-fixture boundary):** Assert `not p.is_symlink()` on the temporary root and test subdirectories, and verify test-suite path-guard helper assertions reject `..` traversal or symlink escapes outside `cls.base.resolve()`.
       - **Zero indirect canonical access:** Verify no test helper (`setUpClass`, `tearDownClass`, `test_01`–`test_08`) opens, reads, stats, or hashes any file under `<repo_root>/data/`.
       - **Fail-closed missing-test-path preservation:** Retain `test_04` verification that clearing `NEXUS_TRUSTED_DEVICES_FILE`, `NEXUS_TEST_DATA_DIR`, and `NEXUS_AUTH_DIR` under `NEXUS_TEST_MODE=1` raises `RuntimeError` rather than falling back to `DEFAULT_TRUSTED_DEVICES_PATH`.
       - **Token security assertions preserved:** Retain all token TTL expiry, legacy fail-closed pruning, cross-device `403`, self/owner revocation, and `BridgeHTTPHandler.check_auth` assertions.

### Workstream B — CA Certificate Trust Configuration
- **Targets:** `core/config/tls_config.py:101-129` (`build_client_ssl_context`), `server/pc_bridge.py:81-86` (`_bridge_https_urlopen`), `scripts/provision_local_tls.py:108-209`.
- **Distinct Certificate & Key Roles:**
  - `NEXUS_TLS_CA_CERT` -> Public NEXUS Root CA certificate (`nexus-ca.crt`). Client trust anchor only.
  - `NEXUS_TLS_CERT` -> Server leaf certificate (`nexus-server.crt`, `BasicConstraints ca=False`, `ExtendedKeyUsage SERVER_AUTH`). Server listener identity only.
  - `NEXUS_TLS_KEY` -> Server leaf private key (`nexus-server.key`). Server listener private key only; never exposed to clients or used as a CA.
- **Required Changes in `build_client_ssl_context(ca_cert_path=None)`:**
  1. Resolve `raw_ca` strictly from `ca_cert_path` (if provided) or `os.environ.get("NEXUS_TLS_CA_CERT", "").strip()`. **Remove** the `or os.environ.get("NEXUS_TLS_CERT")` fallback completely.
  2. Fail closed with `TlsConfigurationError` if `raw_ca` is unset/empty, `not ca_path.is_file()`, or PEM parsing via `x509.load_pem_x509_certificate()` fails.
  3. Enforce CA certificate constraints:
     - Require `BasicConstraints` extension present with `ca=True` (reject leaf certificates with `ca=False` or missing `BasicConstraints`).
     - Require `KeyUsage` extension present with `key_cert_sign=True` (reject leaf/non-signing certs).
     - Require validity window: `cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc` (reject expired or not-yet-valid CA certificates).
  4. Preserve `ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH, cafile=str(ca_path))`, `minimum_version = ssl.TLSVersion.TLSv1_2`, `verify_mode = ssl.CERT_REQUIRED`, and `check_hostname = True`. Never introduce `CERT_NONE`, `verify=False`, or hostname-check disabling.
  5. Call sites: `_bridge_https_urlopen()` (`server/pc_bridge.py:81-86`) and `build_https_opener()` (`core/config/tls_config.py:145-153`) automatically inherit strict `NEXUS_TLS_CA_CERT` verification.

### Workstream C — Single Advertised-Identity Configuration & Wildcard Bind SAN Validation
- **Targets:** `core/config/tls_config.py:42-57` (`_check_san_matches_host`) and `L156-207` (`validate_server_tls_config`).
- **Canonical Configuration Variable:** Use **exactly one** canonical configuration variable:
  `NEXUS_TLS_ADVERTISED_HOST`
  *(No competing fallback variable names.)*
- **Format & Validation Rules:**
  1. Remove the unconditional `return True` for `("0.0.0.0", "::", "*")` in `_check_san_matches_host()`. Never use a wildcard bind address as the advertised identity.
  2. When `bind_host` is a wildcard (`0.0.0.0`, `::`, `*`):
     - Read `NEXUS_TLS_ADVERTISED_HOST` (comma-separated list of DNS names and/or IPv4/IPv6 addresses).
     - If unset, empty, or contains empty/malformed tokens (e.g., whitespace-only, invalid IP/hostname syntax, wildcard `*` token, or trailing comma empty segment), fail closed with `TlsConfigurationError`.
     - Parse each entry after stripping optional `[...]` IPv6 brackets (e.g., `[::1]` -> `::1`, `[2001:db8::1]` -> `2001:db8::1`): if it parses as `ipaddress.ip_address(...)`, require exact membership in `x509.IPAddress` SANs (never treat an IPv6 address as a DNS name); otherwise treat as a DNS name (lowercased, validated as non-empty DNS label syntax) and require exact membership in `x509.DNSName` SANs.
     - Fail closed with `TlsConfigurationError` if **any** configured advertised identity is not covered by the certificate SANs.
  3. When `bind_host` is a concrete IPv4, IPv6, or DNS host:
     - Normalize concrete IPv6 `bind_host` values by stripping `[...]` brackets (e.g., `[::1]` -> `::1`, `[2001:db8::1]` -> `2001:db8::1`) before `ipaddress.ip_address(...)` / SAN comparison in `_check_san_matches_host()`; never treat an IPv6 address as a DNS name.
     - Validate `bind_host` directly against IP/DNS SANs; if `NEXUS_TLS_ADVERTISED_HOST` is also explicitly set, validate all advertised entries (with `[...]` IPv6 normalization) against SANs as well.
  4. Preserve loopback-only `validate_deployment_bind()` enforcement in `development` mode.

### Workstream D — Startup Call Order & Startup Probe Redesign
- **Inspected Startup Call Order (`server/server.py:1644-1724`):**
  1. `L1644-1658`: Prints startup banner (currently hardcoded `http://localhost:{PORT}`).
  2. `L1663-1666`: Imports and calls `print_sanitized_config_summary()` and `execute_preflight_checks(NEXUS_HOST, PORT)` (`core/utils/startup_validator.py:129-149`), which runs:
     - `verify_python_version()` (`L134`)
     - `check_port_availability(host, port)` (`L32-66`): binds a test TCP socket (`SO_REUSEADDR=0`); if bind fails, currently probes `http://{host}:{port}/api/auth/status` (`L56`).
     - `acquire_pid_file()` and `register_shutdown_handlers()` (`L147-148`).
  3. `L1670-1689`: Evaluates local dev auth bypass (`evaluate_dev_bypass`).
  4. `L1691-1724`: Validates deployment bind (`validate_deployment_bind`), mandatory TLS cert/key (`validate_server_tls_config`), builds server SSL context (`build_server_ssl_context`), and starts Cheroot (`production`) or loopback Werkzeug (`development`).
- **Why the Current Probe Causes False `PORT_OCCUPIED_OTHER`:** When an HTTPS NEXUS instance is already listening on `(host, port)`, the test socket bind fails as expected, and `check_port_availability` sends a plain `http://` request (`L56`) to the TLS socket. The TLS handshake rejects the cleartext HTTP request, `except Exception: pass` (`L63-64`) swallows the error, and `check_port_availability` returns `"PORT_OCCUPIED_OTHER"`, causing `execute_preflight_checks` to `sys.exit(1)` (`L142-145`) instead of recognizing `"NEXUS_RUNNING"`.
- **Redesigned Three-Stage Architecture (`core/utils/startup_validator.py`, pending owner approval):**
  1. **Advisory Port Occupancy Detection (`is_port_available(host, port)`):**
     - Pure TCP socket bind check (`SO_REUSEADDR=0`), selecting `socket.AF_INET` for IPv4 concrete/wildcard (`0.0.0.0`) binds and `socket.AF_INET6` for IPv6 concrete (bracket-stripped)/wildcard (`::`) binds. No HTTP or HTTPS traffic.
     - **TOCTOU Race & Authority:** `is_port_available()` binds a temporary socket and closes it before Werkzeug or Cheroot binds. Another process may acquire the port in that window, and `SO_REUSEADDR=0` does not eliminate platform-specific address-family or dual-stack (`::` + IPv4-mapped) bind races. Therefore, this check is **strictly advisory**, not a port reservation, and does **not** eliminate the race. The actual Werkzeug/Cheroot listener bind remains authoritative; if the actual bind fails, `server.py` reports a clear startup failure without misclassifying it as a verified existing NEXUS instance.
  2. **Optional Existing-Instance Identification (`identify_running_nexus_https(host, port)`):** Invoked **only** when advisory port occupancy reports the port is bound:
     - Determines probe host (if `host` is wildcard `0.0.0.0`/`::`, uses `NEXUS_TLS_ADVERTISED_HOST` first entry or `127.0.0.1` if SAN-covered).
     - Uses `build_https_opener()` (strict `NEXUS_TLS_CA_CERT` verification + `NoRedirectHTTPRedirectHandler`, TLS >= 1.2) against `https://{probe_host}:{port}/api/auth/status`.
     - **Internal Exception Boundary:** `identify_running_nexus_https()` MUST catch `TlsConfigurationError`, `urllib.error.URLError`, `urllib.error.HTTPError` (including redirect rejections), `ssl.SSLError`, `ConnectionRefusedError`, `TimeoutError`, and invalid/unexpected JSON responses **internally**, never allowing them to propagate into `server/server.py:1667`'s broad `except Exception` handler.
     - **Deterministic Return Behavior:**
       - Verified HTTPS + expected NEXUS `/api/auth/status` JSON -> `"NEXUS_RUNNING"` (clean `sys.exit(0)` duplicate-instance guard).
       - Occupied port with non-NEXUS response, `NEXUS_TLS_CA_CERT` unconfigured, TLS/SAN failure, timeout, or redirect -> `"PORT_OCCUPIED_OTHER"` (`sys.exit(1)`). Never fall back to `http://`, `CERT_NONE`, or disabled hostname verification.
  3. **Post-Start Readiness Verification:** Performed **only after** the new HTTPS listener binds (never in preflight before listener startup), using `build_https_opener()` against `https://{probe_host}:{port}/api/auth/status` if a caller/launcher requests post-bind readiness confirmation.
- **Additional Scope D Boundaries:**
  - **Startup Banner Identity (`server/server.py:1650-1658`):** Keep `NEXUS_HOST` as the listener bind address, but use `NEXUS_TLS_ADVERTISED_HOST` (when configured) or concrete non-wildcard `NEXUS_HOST` for the client-facing banner URL. Wildcard addresses (`0.0.0.0`, `::`, `*`) must **never** be printed as client-facing URLs; if no usable advertised identity is available, print an informational message (e.g., `Listening on bind address {NEXUS_HOST}:{PORT} (no client-facing URL configured)`) rather than inventing a URL.
  - `server/server.py:187-194` (`ALLOWED_ORIGINS`): Update `http://` origins to `https://` **conditional on owner verification of actual frontend origins (OD-3)**.
  - `core/auth/csrf_validator.py:27-28` and `core/diagnostics/api_checker.py:445`: Keep **outside** this implementation scope unless separately approved (**OD-3**).
  - `server/phone_companion.html`: Remains **deferred** under Phase 8 Scope B (**OD-2**).
  - `ai/brain_manager.py`, `core/providers/ollama_provider.py`, `core/providers/searxng_provider.py`: Unrelated local AI/search backend integrations (**OD-4**).

### Workstream E — Distinct Runtime Verification Tiers
Each tier verifies a distinct layer; **no tier substitutes for or proves another**:
1. **Tier 1 — MemoryBIO Unit Verification:** In-memory `ssl.MemoryBIO` TLS handshake + unit tests (`build_client_ssl_context`, `validate_server_tls_config`, wildcard SAN logic, URL/redirect handlers, isolated token lifecycle). *Does not prove TCP socket binding or server framework integration.*
2. **Tier 2 — Standalone TCP TLS Listener Test:** `HTTPServer` on `127.0.0.1:0` wrapped with `build_server_ssl_context()`, probed by `build_https_opener()` over a real loopback TCP socket (including live `302` redirect rejection). *Does not prove Flask/`server.py` or Cheroot startup.*
3. **Tier 3 — `server/server.py` Development-Mode Startup:** Actual `server/server.py` process/thread startup in `NEXUS_DEPLOYMENT_MODE=development` (loopback-only Werkzeug with `ssl_context`) + verified HTTPS `/api/auth/status` check. *Does not prove bridge proxy or Cheroot production WSGI.*
4. **Tier 4 — Bridge-to-API HTTPS Proxy Integration:** `BridgeHTTPHandler` (`server/pc_bridge.py`) on `127.0.0.1:0` forwarding `/api/...` to a live HTTPS API listener on `127.0.0.1:0` with `NEXUS_TLS_CA_CERT` verification and `[REDACTED]` log check.
5. **Tier 5 — Cheroot Production WSGI Startup:** `NEXUS_DEPLOYMENT_MODE=production` with `CherootWSGIServer` + `BuiltinSSLAdapter`. **Cheroot installation remains unauthorized and production runtime verification remains outstanding until separately approved.**

All future runtime tiers must execute with `NEXUS_TEST_MODE=1`, `FREE_ONLY_MODE=true`, temporary directories, and zero canonical `data/` access.

---

## 4. Exact File-Scope Matrix

| File | Category | Existing Finding / Role | Proposed Change | Owner Auth Status |
|---|---|---|---|---|
| `core/config/tls_config.py` | Existing previously authorized Gate 1 file | F2 (leaf CA fallback), F3 (wildcard SAN bypass) | Remove leaf fallback; enforce `ca=True`, `key_cert_sign=True`, validity; enforce `NEXUS_TLS_ADVERTISED_HOST` on wildcard binds | Re-authorization required for remediation pass |
| `tests/test_phase9_gate1_tls_and_tokens.py` | Existing previously authorized Gate 1 file | F1 (canonical `data/trusted_phones.json` hash & `DatastoreProtectionHarness`) | Remove canonical reads/hashes & `DatastoreProtectionHarness`; add path-containment, symlink/traversal, CA-role, and advertised-host tests | Re-authorization required for remediation pass |
| `server/server.py` | Existing previously authorized Gate 1 file | F4 (`http://` startup banner; conditional `ALLOWED_ORIGINS`) | Update banner `http://` -> `https://`; align `ALLOWED_ORIGINS` if approved under OD-3 | Re-authorization required for remediation pass |
| `server/pc_bridge.py` | Existing previously authorized Gate 1 file | Bridge HTTPS client caller | No code change required (inherits strict `NEXUS_TLS_CA_CERT` from `tls_config.py`); verify only | Verification-only |
| `scripts/provision_local_tls.py` | Existing previously authorized Gate 1 file | Provisions distinct Root CA (`ca=True`) and leaf (`ca=False`) | No change required | Verification-only |
| `core/auth/companion_token.py` | Existing previously authorized Gate 1 file | `get_trusted_devices_file()` lacks `..`/symlink containment checks | No change under current scope; optional production-side containment requires scope expansion (**OD-6**) | Verification-only (unless **OD-6** approved) |
| `server/blueprints/sync.py` | Existing previously authorized Gate 1 file | Token revocation routes | No change required | Verification-only |
| `core/utils/startup_validator.py` | **Newly proposed file** | F4 (`http://` probe causing false `PORT_OCCUPIED_OTHER`) | Separate port occupancy check, verified-HTTPS instance ID, and post-bind readiness | **Requires explicit owner approval** |
| `core/diagnostics/api_checker.py` | **Explicitly excluded** (unless OD-3 approved) | F5 (`http://127.0.0.1:3000/api/status`) | Excluded from Gate 1 unless separately approved | Excluded |
| `core/auth/csrf_validator.py` | **Explicitly excluded** (unless OD-3 approved) | F5 (`http://` origin prefixes) | Excluded from Gate 1 unless separately approved | Excluded |
| `server/phone_companion.html` | **Explicitly excluded (Deferred)** | Phase 8 Scope B browser UI | Deferred under Phase 8 Scope B | Excluded |
| `tests/datastore_guard.py` | **Explicitly excluded** | Shared datastore guard | Do not modify | Excluded |
| `requirements.txt` / Python env | **Explicitly excluded** | `cheroot` not installed | Do not modify or install dependencies | Excluded |

---

## 5. Remaining Owner Decisions

| ID | Decision Required |
|---|---|
| **OD-1** | Approve `NEXUS_TLS_ADVERTISED_HOST` as the single canonical configuration variable for wildcard-bind SAN validation. |
| **OD-2** | Confirm `server/phone_companion.html` remains deferred under Phase 8 Scope B. |
| **OD-3** | Approve adding `core/utils/startup_validator.py` to Gate 1 implementation scope, confirm verified frontend origins for `server/server.py` `ALLOWED_ORIGINS`, and confirm `csrf_validator.py` / `api_checker.py` remain excluded for now. |
| **OD-4** | Confirm Ollama (`11434`) and SearXNG (`8888`) local HTTP integrations remain excluded. |
| **OD-5** | Decide when to authorize `cheroot` installation and Tier 5 production runtime verification. |
| **OD-6** | Decide whether `core/auth/companion_token.py` (`get_trusted_devices_file()`) should remain verification-only (relying on test-fixture containment assertions) or receive scope expansion to reject `..` traversal and symlinks in `NEXUS_TEST_MODE=1` at the application layer. |

---

## 6. Updated Acceptance Criteria

1. `tests/test_phase9_gate1_tls_and_tokens.py` performs zero reads, hashes, or writes against canonical `data/` paths, verifies pre-import env setup, test-fixture resolved-path containment, test-side symlink/traversal escape rejection, and `test_04` fail-closed missing-test-path `RuntimeError` (plus application-side containment if **OD-6** is approved).
2. `build_client_ssl_context()` accepts only explicit CA certificates (`BasicConstraints.ca=True`, `KeyUsage.key_cert_sign=True`, valid time window), rejects leaf certs, and enforces TLS >= 1.2, `CERT_REQUIRED`, and `check_hostname=True`.
3. Wildcard binds (`0.0.0.0`, `::`, `*`) require `NEXUS_TLS_ADVERTISED_HOST` and fail closed on missing, empty, malformed, or SAN-mismatched entries; concrete and advertised IPv6 values normalize `[...]` brackets before IP SAN matching.
4. `startup_validator.py` (if authorized) separates advisory port occupancy from verified-HTTPS instance identification, handles network/TLS exceptions internally, recognizes an active HTTPS NEXUS instance as `NEXUS_RUNNING`, and leaves actual listener bind authoritative.
5. `server/server.py` banner never prints wildcard addresses as client-facing URLs, and each verification tier (Tiers 1–4) passes independently before Gate 1 acceptance; Tier 5 remains explicitly pending Cheroot authorization.

---

## 7. Git Baseline & Read-Only Compliance

- **Branch:** `rc1-readiness-assessment`
- **HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`
- **Modified Artifact:** `NEXUS_PHASE9_GATE1_FINAL_REMEDIATION_SPECIFICATION.md`
- **Compliance:** No production source files, test files, dependencies, `requirements.txt`, canonical datastores, or `.env` files were accessed or modified; no tests or application code were executed; no Git mutations were performed. **Implementation and test execution remain unauthorized.**
