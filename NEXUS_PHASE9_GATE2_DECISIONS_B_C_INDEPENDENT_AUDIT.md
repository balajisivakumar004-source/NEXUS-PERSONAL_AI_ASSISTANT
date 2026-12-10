# NEXUS — PHASE 9 GATE 2
# DECISIONS B & C — INDEPENDENT POST-IMPLEMENTATION AUDIT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Audit Mode:** Strictly read-only post-implementation audit  
**Final Verdict:** `PASS WITH LIMITATIONS — MINOR VERIFICATION GAPS`

*(Phase 9 Gate 2 is NOT declared accepted or closed by this audit.)*

---

## 1. Decision B — Tavily Authentication Audit

### 1.1 Decorator & Route Verification
- **Endpoint & Decorator (`server/blueprints/research.py:190-192`):** `@research_bp.route('/api/tavily/updates', methods=['GET', 'POST'])` is decorated directly with `@require_authenticated_principal` (imported at `server/blueprints/research.py:9` from `core.auth.decorators`).
- **Route Registration (`server/server.py:892, 914, 922`):** `research_bp` is registered on `app` via `app.register_blueprint(research_bp)`.
- **Shared Decorator Behavior (`core/auth/decorators.py:55-97, 99-221`):**
  - `@require_authenticated_principal` wraps `@require_auth(permission="USER")` and enforces a non-empty `request.current_user` (returning `403` if an entity lacks a bound tenant owner).
  - `@require_auth` extracts credentials via `get_request_session()` (`Authorization: Bearer <token>` web session or companion bearer token via `validate_companion_token`, or `nexus_session` cookie), returning `401` (`Authentication required. Please log in.`) when unauthenticated (unless `evaluate_dev_bypass` applies).
  - For mutating methods (`POST`, `PUT`, `DELETE`, `PATCH`) authenticated via `cookie` or `local_dev_bypass`, `@require_auth` enforces Origin/Referer and `X-CSRF-Token` validation (`core/auth/decorators.py:163-190`); `companion_bearer` and `bearer` token requests bypass cookie CSRF checks as designed.
- **No Unintended Endpoint Changes:** Only `tavily_updates()` in `server/blueprints/research.py` was modified for Decision B (`+1/-0` line); `fast_research()` (`L22-51`), `api_run_research()` (`L54-144`), and `cancel_research_request()` (`L147-187`) were not altered.
- **Preserved Contract (`server/blueprints/research.py:192-243`):** Query extraction (`data.get("query") or request.args.get("query") or "latest technology world news updates"`), `provider_manager.search_web(query, max_results=5)`, 110-char snippet truncation, JSON response schema, and failover/error handling remain intact.

### 1.2 Directly Tested vs. Inferred Behavior
- **Directly Tested:**
  1. `tests.test_search_provider_failover.TestSearchProviderFailover.test_o_browser_endpoint_tavily_updates_sanitization` (`tests/test_search_provider_failover.py:785-834`):
     - Unauthenticated `GET /api/tavily/updates?query=test` via raw `server.app.test_client()` (bypassing `self.app` monkeypatch in `setUp()` `L95-117`) -> `401`.
     - Unauthenticated `POST /api/tavily/updates` via raw `server.app.test_client()` -> `401`.
     - Authenticated companion Bearer (`Authorization: Bearer test_tavily_bearer_tok_123456` registered via `register_token`) `GET /api/tavily/updates?...` -> `200`, `success=True`, `len(updates) > 0` (with mocked `requests.Session.post` returning `432` and `requests.Session.get` returning Brave `200`, exercising failover and sanitization).
     - Authenticated companion Bearer `POST /api/tavily/updates` (`json={'query': 'Tamil Nadu updates'}`) -> `200`, `success=True`.
  2. `tests.test_stage_2_5b_blueprint_migration.TestStage25AFunctionalResponsesWithDatastoreIsolation.test_04_tavily_updates_response` (`tests/test_stage_2_5b_blueprint_migration.py:327-347`):
     - Unauthenticated `GET /api/tavily/updates` -> `401`.
     - Unauthenticated `POST /api/tavily/updates` -> `401`.
     - Authenticated web session (`nexus_session` cookie from `auth_decorators.session_manager.create_session`) `GET /api/tavily/updates?query=test` -> `200`, `success=True` (with `core.providers.provider_manager.search_web` mocked).
- **Inferred Through Shared Decorator (`MINOR` verification gap):**
  - Authenticated web-session (`nexus_session` cookie) `POST /api/tavily/updates` (including `X-CSRF-Token` validation) is not directly tested in `test_04_tavily_updates_response`; its behavior is inferred from `@require_authenticated_principal` -> `@require_auth` (`core/auth/decorators.py:163-195`).
  - Both test suites exercise the real `@require_authenticated_principal` and `@require_auth` decorators without mocking them out.

---

## 2. Decision C — Android Accessibility Cleanup Audit

- **Deleted Files Confirmed Absent:**
  - `ultron_companion/android/app/src/main/kotlin/com/ultron/companion/ultron_companion/NexusAccessibilityService.kt` — absent (`os.path.exists == False`).
  - `ultron_companion/android/app/src/main/res/xml/accessibility_service_config.xml` — absent (`os.path.exists == False`).
- **Manifest Cleanup (`ultron_companion/android/app/src/main/AndroidManifest.xml:1-61`):**
  - `<service android:name=".NexusAccessibilityService" ...>` and `<meta-data android:name="android.accessibilityservice" ...>` are removed (`-12` lines).
  - All unrelated permissions (`INTERNET`, `READ_CONTACTS`, `ACCESS_NETWORK_STATE`, `RECORD_AUDIO`, etc.), `.MainActivity`, `flutterEmbedding`, and `<queries>` (`com.whatsapp`, `com.whatsapp.w4b`, `RecognitionService`, `PROCESS_TEXT`) remain intact.
- **Kotlin Cleanup (`ultron_companion/android/app/src/main/kotlin/com/ultron/companion/ultron_companion/MainActivity.kt:1-393`):**
  - Removed `isAccessibilityServiceEnabled()`, `NexusAccessibilityService.requestAutoSend()`, `ACTION_ACCESSIBILITY_SETTINGS` prompt inside `SEND_WHATSAPP_MESSAGE`/`WHATSAPP_MESSAGE`, and `"OPEN_ACCESSIBILITY_SETTINGS"` branch (`-40` lines).
  - Preserved `MethodChannel` `"com.nexus.app/actions"` (`L24-39`), matching `ultron_companion/lib/services/action_manager.dart:4` (`MethodChannel('com.nexus.app/actions')`).
  - Preserved `"SEND_WHATSAPP_MESSAGE"`, `"WHATSAPP_MESSAGE"` (`L318-379`), contact lookup (`findPhoneNumberForContact`), phone formatting (`formatPhoneForWhatsApp`), `Intent.ACTION_VIEW` (`https://api.whatsapp.com/send?...` for `com.whatsapp` and `com.whatsapp.w4b` fallback), and clipboard + `Intent.ACTION_SEND` fallback.
- **Static Reference Scan:**
  - Scanned `ultron_companion/android` and `ultron_companion/lib` (`*.kt`, `*.xml`, `*.dart`, excluding `build/`) for `NexusAccessibilityService`, `accessibility_service_config`, `isAccessibilityServiceEnabled`, `requestAutoSend`, `ACTION_ACCESSIBILITY_SETTINGS`, and `OPEN_ACCESSIBILITY_SETTINGS` -> **`0` matches**.

---

## 3. Pre-existing Worktree Preservation & Allowlist Check

- **Branch / HEAD:** Verified `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`.
- **7-Path Allowlist Diffstat:**
  - `server/blueprints/research.py`: `102` insertions, `1` deletion total vs. `HEAD` (pre-existing `99/2` preserved; Decision B added `@require_authenticated_principal` on `L191`).
  - `tests/test_search_provider_failover.py`: `38` insertions, `14` deletions (Decision B test updates).
  - `tests/test_stage_2_5b_blueprint_migration.py`: `28` insertions, `4` deletions (Decision B isolation & test updates).
  - `ultron_companion/android/app/src/main/AndroidManifest.xml`: `15` line changes total vs. `HEAD` (pre-existing `android:usesCleartextTraffic="false"` and `android:networkSecurityConfig="@xml/network_security_config"` preserved; Decision C removed `-12` accessibility service lines).
  - `ultron_companion/android/app/src/main/kotlin/com/ultron/companion/ultron_companion/MainActivity.kt`: `40` deletions.
  - `NexusAccessibilityService.kt`: deleted (`28` lines).
  - `accessibility_service_config.xml`: deleted (`8` lines).
- **No Unauthorized Edits:** No other files were modified by Decisions B & C implementation; `server/server.py` (`ALLOWED_ORIGINS` / OD-3) was not touched.

---

## 4. Evidence & Verification Reconciliation

- **Transcript & Task Logs (`task-85361`):**
  - Earlier test attempts `task-85345`, `task-85351`, and `task-85356` exited with `RC=1` during test setup/mocking iteration (e.g., `NEXUS_TEST_MODE` egress assertion on fallback providers before patching `assert_network_egress_allowed` and auth singleton reset).
  - Final execution `task-85361` ran both targets in isolated `TemporaryDirectory` subprocesses with `NEXUS_TEST_MODE=1` and exited **`RC=0`**:
    - `tests.test_search_provider_failover.TestSearchProviderFailover.test_o_browser_endpoint_tavily_updates_sanitization` -> `ok` (`Ran 1 test in 23.058s`)
    - `tests.test_stage_2_5b_blueprint_migration.TestStage25AFunctionalResponsesWithDatastoreIsolation.test_04_tavily_updates_response` -> `ok` (`Ran 1 test in 25.281s`)
- **XML Validation:** Independently verified via `xml.etree.ElementTree.parse`: all `6` XML files under `ultron_companion/android/app/src/main` (`AndroidManifest.xml`, `launch_background.xml` x2, `styles.xml` x2, `network_security_config.xml`) parse cleanly.
- **Static Scan Scope:** Independently verified `0` matches across `ultron_companion/android` and `ultron_companion/lib` (`*.kt`, `*.xml`, `*.dart`, excluding `build/`).

---

## 5. Findings & Retained Outstanding Items

### Findings
1. **`[INFO]` Authenticated Web-Session `POST /api/tavily/updates` Inferred (`tests/test_stage_2_5b_blueprint_migration.py:327-347`):** `test_04_tavily_updates_response` directly verifies unauthenticated `GET`/`POST` (`401`) and web-session `GET` (`200`), while web-session `POST` with CSRF is inferred from shared `@require_authenticated_principal` / `@require_auth` (`core/auth/decorators.py:163-220`) and companion Bearer `POST` (`200`) is directly tested in `test_o_browser_endpoint_tavily_updates_sanitization` (`tests/test_search_provider_failover.py:831-834`).
2. **`[INFO]` Canonical Datastore Invariance Suite Skipped (`tests/test_stage_2_5b_blueprint_migration.py:24-59`):** `TestStage25BDatastoreInvariance` was intentionally not executed because it hashes canonical `data/` files.

### Retained Gate 2 Limitations & Outstanding Items
- **Kotlin/Gradle compilation not executed.**
- **Live Android device integration not executed.**
- **Android TLS and secure-storage runtime checks remain outstanding.**
- **OD-3 remains blocked pending verified frontend origins.**
- **POSIX `flock` and Windows symlink verification remain outstanding.**
- **OD-5 remains deferred.**
