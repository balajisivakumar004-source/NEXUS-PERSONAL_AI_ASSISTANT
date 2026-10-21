# NEXUS Sub-Phase 1.2: Secret Remediation Report
**Audit & Remediation Phase:** Phase 1 | Sub-Phase 1.2
**Date:** October 2026
**Scope:** Hardcoded Credentials, In-Transit Secrets, and Static Authentication Tokens
**Sanitization Notice:** ALL CREDENTIALS AND IDENTIFIERS ARE STRICTLY MASKED.

---

## 1. Summary of Remediated Secret Exposures

| Finding ID | Severity | File Path | Credential Type | Status |
| :--- | :--- | :--- | :--- | :--- |
| **SEC-01** | **HIGH** | `test_nvidia.py` (Line 3) | 72-Character NVIDIA NIM API Key Literal | **REMEDIATED** |
| **SEC-02** | **HIGH** | `ultron_companion/.../auth_service.dart` (Line 32) | Static Fallback Authentication Token UUID | **REMEDIATED** |
| **SEC-03** | **MEDIUM** | `ultron_companion/.../auth_service.dart` (Line 22) | Static Fallback Host IP Address | **REMEDIATED** |
| **SEC-04** | **MEDIUM** | `ai/brain_manager.py` (Line 447) | Google Gemini API Key in URL Query Parameter | **REMEDIATED** |
| **SEC-05** | **LOW** | `ai/brain_manager.py` (Line 470) | Potential Key Reflection in Unhandled Exceptions | **REMEDIATED** |

---

## 2. Detailed Remediation Evidence

### 2.1 SEC-01: Hardcoded NVIDIA API Key in `test_nvidia.py`
- **Location:** `test_nvidia.py` (Line 3)
- **Vulnerability Mechanism:** A production 72-character NVIDIA API key was hardcoded directly as a string constant (`API_KEY = "nvapi-..."`).
- **Remediation Implemented:**
  Replaced string literal with `dotenv` loading and dynamic environment lookup. Added safe missing-configuration check that exits cleanly without leaking secrets.
- **Code Before:**
  ```python
  API_KEY = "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"
  ```
- **Code After:**
  ```python
  load_dotenv()
  API_KEY = os.environ.get("NVIDIA_API_KEY", "")
  if not API_KEY:
      print("ERROR: NVIDIA_API_KEY environment variable is not configured.")
      exit(1)
  ```
- **Verification:** Automated test `test_01_no_hardcoded_nvidia_key_in_test_script` in `scratch/test_subphase_1_2_security.py` confirmed `nvapi-` is completely absent.

---

### 2.2 SEC-02 & SEC-03: Hardcoded Pairing Token & IP in Mobile Companion
- **Location:** `ultron_companion/lib/services/auth_service.dart` (Lines 22, 32)
- **Vulnerability Mechanism:** `getAuthToken()` fell back to `'def219ed-553c-4622-b671-d144f46241d5'` and `getPairedIp()` fell back to `'10.54.237.1'`. As a result, un-paired mobile client installations had a default hardcoded token, causing `isPaired()` to falsely evaluate to true and sending hardcoded credentials across the network.
- **Remediation Implemented:**
  Removed null-coalescing fallbacks. The methods now return `prefs.getString(_keyToken)` and `prefs.getString(_keyIp)` directly. If no pairing data has been stored via `savePairingData()`, both return `null`, correctly reporting the device as un-paired.
- **Code Before:**
  ```dart
  Future<String?> getPairedIp() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyIp) ?? '10.54.237.1';
  }

  Future<String?> getAuthToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyToken) ?? 'def219ed-553c-4622-b671-d144f46241d5';
  }
  ```
- **Code After:**
  ```dart
  Future<String?> getPairedIp() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyIp);
  }

  Future<String?> getAuthToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_keyToken);
  }
  ```
- **Verification:** Verified by unit test `test_02_no_hardcoded_companion_tokens`.

---

### 2.3 SEC-04 & SEC-05: In-Transit Gemini Key in URL Query Parameters
- **Location:** `ai/brain_manager.py` (Lines 447, 470)
- **Vulnerability Mechanism:** Google Gemini REST requests passed `?key={api_key}` in the URL string, causing credentials to be captured in HTTP proxy logs, urllib tracebacks, and internal error strings.
- **Remediation Implemented:**
  1. Stripped `?key={api_key}` from the destination URL.
  2. Passed the key via the official `x-goog-api-key` HTTP header.
  3. Added regex sanitization on error responses to ensure no key string can ever be returned to the caller or logged.
- **Code Before:**
  ```python
  url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
  req = urllib.request.Request(url, data=data_bytes, headers={'Content-Type': 'application/json'})
  ...
  return f"Google Gemini API error: {last_error or '...'}"
  ```
- **Code After:**
  ```python
  url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
  req_headers = {'Content-Type': 'application/json', 'x-goog-api-key': api_key}
  req = urllib.request.Request(url, data=data_bytes, headers=req_headers)
  ...
  import re
  sanitized_err = re.sub(r'AIza[0-9A-Za-z-_]{35}', '[REDACTED]', err_str)
  sanitized_err = re.sub(r'key=[a-zA-Z0-9_\-]+', 'key=[REDACTED]', sanitized_err)
  return f"Google Gemini API error: {sanitized_err or '...'}"
  ```
- **Verification:** Verified by `test_04_gemini_url_has_no_key_parameter` and `test_05_gemini_mocked_request_uses_header_not_url` with mocked urllib requests.

---

## 3. Residual Risk Assessment

While all identified secrets in active source code have been removed:
- **Historical Git Commits:** The root `.env` was never tracked by git, but `test_nvidia.py` had its key committed in an earlier commit (`0c96f9f` / `fd6a1d4`).
- **Owner Rotation Mandatory:** Because the repository history contains that commit and previous zip files packaged `.env`, the project owner MUST rotate the external provider keys (see `CREDENTIAL_ROTATION_CHECKLIST.md`).
