# NEXUS — PHASE 9 GATE 2
# REMAINING OWNER DECISIONS READINESS AUDIT

**Repository:** `C:\Users\balaj\Downloads\NEXUS_project`  
**Branch:** `rc1-readiness-assessment`  
**HEAD:** `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`  
**Overall Readiness Verdict:** `PARTIALLY READY — DECISIONS B & C READY FOR IMPLEMENTATION AUTHORIZATION; OD-3 BLOCKED`

---

## 1. Decision B — Tavily Backend Authentication (`READY FOR SEPARATE IMPLEMENTATION AUTHORIZATION`)
- **Endpoint (`server/blueprints/research.py:190-191`):** `@research_bp.route('/api/tavily/updates', methods=['GET', 'POST']) def tavily_updates():` currently has no authentication decorator.
- **Decorator Compatibility (`core/auth/decorators.py:205-223`):** `require_authenticated_principal` is already imported at `server/blueprints/research.py:9`. It wraps `@require_auth(permission="USER")`, validates both web `nexus_session` cookies and companion `Authorization: Bearer <token>` tokens (`validate_companion_token()`), attaches `request.current_user`, and returns `401`/`403` for unauthenticated or unbound callers.
- **Caller Impact:**
  - `ultron_companion/lib/services/tavily_search_service.dart:134` already sends `Authorization: Bearer <token>`.
  - `ultron_hud.html` has zero references to `/api/tavily/updates`.
  - `tests/test_search_provider_failover.py:784-810` (`test_o_browser_endpoint_tavily_updates_sanitization`) calls `self.app.get('/api/tavily/updates?...')` unauthenticated and will require a test session/Bearer token or auth mock once `@require_authenticated_principal` is applied.
  - `tests/test_stage_2_5b_blueprint_migration.py:324` (`test_04_tavily_updates_response`) already accepts `(200, 401, 403)` and can be tightened/extended to verify `401` unauthenticated vs `200` authenticated.
- **Minimal Allowlist:** `server/blueprints/research.py`, `tests/test_search_provider_failover.py`, `tests/test_stage_2_5b_blueprint_migration.py`.

## 2. Decision C — Accessibility-Service Dependency (`READY FOR SEPARATE IMPLEMENTATION AUTHORIZATION`)
- **Inspection Results:**
  - `NexusAccessibilityService.kt` (`L1-28`) is a complete **no-op stub**: `requestAutoSend()` (`L17-19`) and `onAccessibilityEvent()` (`L22-24`) contain empty bodies with comments noting auto-send/auto-touch were permanently disabled.
  - `AndroidManifest.xml` (`L44-54`) registers `.NexusAccessibilityService` with `BIND_ACCESSIBILITY_SERVICE` and `@xml/accessibility_service_config`.
  - `MainActivity.kt` (`L102-107`, `L342-351`, `L419-420`): `"SEND_WHATSAPP_MESSAGE"` / `"WHATSAPP_MESSAGE"` (invoked via `com.nexus.app/actions` in `ultron_companion/lib/services/action_manager.dart:4`) calls the no-op `NexusAccessibilityService.requestAutoSend()` and prompts `Settings.ACTION_ACCESSIBILITY_SETTINGS` if `!isAccessibilityServiceEnabled()`, then proceeds independently to WhatsApp `Intent` handling (`L352+`).
  - Zero Dart files in `ultron_companion/lib/` reference `NexusAccessibilityService` or `accessibility`.
- **Safety Conclusion:** **Condition satisfied.** No active Android or Flutter feature depends on `NexusAccessibilityService.kt`. Removing `NexusAccessibilityService.kt`, `accessibility_service_config.xml`, the `<service>` declaration in `AndroidManifest.xml:44-54`, and the dead `isAccessibilityServiceEnabled()` / `requestAutoSend()` / `ACTION_ACCESSIBILITY_SETTINGS` references in `MainActivity.kt` is safe.
- **Minimal Allowlist:** `ultron_companion/android/app/src/main/kotlin/com/ultron/companion/ultron_companion/NexusAccessibilityService.kt` (delete), `ultron_companion/android/app/src/main/res/xml/accessibility_service_config.xml` (delete), `ultron_companion/android/app/src/main/kotlin/com/ultron/companion/ultron_companion/MainActivity.kt`, `ultron_companion/android/app/src/main/AndroidManifest.xml`.

## 3. OD-3 — Verified Frontend Origins (`BLOCKED`)
- **Current Backend Config (`server/server.py:187-194`):**
  `ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8080", "http://127.0.0.1:8080"]`.
- **Deployment Evidence Search:** No production or staging frontend deployment configuration (`Dockerfile`, `nginx.conf`, `vercel.json`, `netlify.toml`, or domain manifest) exists in the repository to establish authoritative HTTPS production or staging frontend origins.
- **Exact Evidence Required to Unblock:** Explicit owner-confirmed list of authoritative production/staging HTTPS frontend origin(s) (or confirmation that only local `https://127.0.0.1:3000` / `https://localhost:3000` origins are permitted).

## 4. Implementation Readiness Matrix

| Decision | Owner Approval Status | Evidence Reviewed | Implementation-Ready Status | Exact Source / Test Allowlist Required | Remaining Dependency / Blocker |
|---|---|---|---|---|---|
| **Decision B** (`/api/tavily/updates` auth) | **APPROVED** | `server/blueprints/research.py:9,190-191`, `core/auth/decorators.py:205-223`, `tavily_search_service.dart:134`, `test_search_provider_failover.py:784-810`, `test_stage_2_5b_blueprint_migration.py:324` | **READY FOR SEPARATE IMPLEMENTATION AUTHORIZATION** | `server/blueprints/research.py`, `tests/test_search_provider_failover.py`, `tests/test_stage_2_5b_blueprint_migration.py` | Separate implementation authorization |
| **Decision C** (Accessibility removal) | **CONDITIONALLY APPROVED** | `NexusAccessibilityService.kt:1-28`, `MainActivity.kt:24,102-107,342-351,419-420`, `AndroidManifest.xml:44-54`, `accessibility_service_config.xml`, `action_manager.dart:4` | **READY FOR SEPARATE IMPLEMENTATION AUTHORIZATION** *(dependency condition verified clear)* | `NexusAccessibilityService.kt` (delete), `accessibility_service_config.xml` (delete), `MainActivity.kt`, `AndroidManifest.xml` | Separate implementation authorization |
| **OD-3** (`ALLOWED_ORIGINS` CORS) | **CONDITIONALLY APPROVED** *(in principle)* | `server/server.py:187-202`, `ultron_hud.html`, repo root deployment search | **BLOCKED** | `server/server.py` (plus CORS unit test when unblocked) | Authoritative production/staging HTTPS frontend origin(s) from owner |

## 5. Non-Mutation & Baseline Confirmation
- **Branch / HEAD:** `rc1-readiness-assessment` / `4e1be1eb5b2e0d4a9ae25e97c789e79d22a25c1d`.
- **Non-Mutation:** Strictly read-only investigation; zero source/test/config/doc edits, zero test runs, zero service startups, zero `.env`/canonical/DB accesses, and zero Git mutations occurred.
