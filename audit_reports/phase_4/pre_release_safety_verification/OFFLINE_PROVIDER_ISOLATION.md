# PRE-RELEASE SAFETY VERIFICATION — REPORT 8
## OFFLINE-BY-DEFAULT PROVIDER ISOLATION ARCHITECTURE

**Review Board**: Independent Production-Readiness Security Engineering and Verification Team  
**Evaluation Scope**: Provider Registry Hardening, Environment Gating, and Fail-Closed Safeguards  
**Date**: November 2, 2026  
**Status**: ARCHITECTURALLY ENFORCED — ZERO AUTOMATED EXTERNAL EGRESS  

---

### 1. Executive Summary

To close the security gap identified in Concern B, the engineering team designed and deployed an **Offline-by-Default Provider Isolation Architecture**.

Under this model, the NEXUS system guarantees that whenever `NEXUS_TEST_MODE=1` is active, no automated test suite, background script, or benchmark can establish outbound network connections to external AI or search providers unless the operator deliberately and explicitly sets `NEXUS_ALLOW_LIVE_PROVIDERS=1`.

---

### 2. Multi-Tiered Isolation Architecture

The isolation architecture operates across three distinct defensive layers:

```
+-------------------------------------------------------------------------+
| Layer 1: Credential Ingestion Gating                                     |
| core/providers/manager.py & ai/brain_manager.py                          |
| - If NEXUS_TEST_MODE=1 and NEXUS_ALLOW_LIVE_PROVIDERS!=1:                |
|   * Skip loading .env file into os.environ.                              |
|   * Return empty string ("") for all get_*_api_key() methods.            |
|   * Result: External providers initialize unconfigured (is_available=F)  |
+-------------------------------------------------------------------------+
                                    |
                                    v
+-------------------------------------------------------------------------+
| Layer 2: Model & Search Router Defense                                   |
| core/routing/model_router.py & search_provider_router.py                |
| - Candidate provider selection skips unconfigured providers.            |
| - If all providers are unconfigured:                                    |
|   * Fails closed to deterministic local offline fallback.               |
|   * Zero network sockets opened.                                         |
+-------------------------------------------------------------------------+
                                    |
                                    v
+-------------------------------------------------------------------------+
| Layer 3: Kernel Egress Denial Guard                                      |
| core/providers/base.py: assert_network_egress_allowed()                  |
| - Hard barrier inside all cloud provider generate() and search() methods.|
| - If un-mocked code is executed in test mode:                            |
|   * Raises RuntimeError("Network egress blocked in NEXUS_TEST_MODE")     |
|   * Drops execution before any TCP socket or DNS query is issued.        |
+-------------------------------------------------------------------------+
```

---

### 3. Implementation Details

#### Layer 1: Credential Gating (`core/providers/manager.py`)
```python
def _load_env_file(self):
    if os.environ.get("NEXUS_TEST_MODE") == "1" and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") != "1":
        return
    env_file = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../.env'))
    ...
```

#### Layer 1b: Brain Manager API Key Ingestion (`ai/brain_manager.py`)
```python
def get_gemini_api_key(self):
    if os.environ.get("NEXUS_TEST_MODE") == "1" and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") != "1":
        return ""
    ...

def get_tavily_api_key(self):
    if os.environ.get("NEXUS_TEST_MODE") == "1" and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") != "1":
        return ""
    ...
```

#### Layer 3: Network Egress Assertion (`core/providers/base.py`)
```python
def assert_network_egress_allowed(provider_name: str) -> None:
    """
    Guards against unauthorized network egress during automated testing.
    Fails closed when NEXUS_TEST_MODE is active unless explicitly overridden
    via NEXUS_ALLOW_LIVE_PROVIDERS=1.
    """
    if os.environ.get("NEXUS_TEST_MODE") == "1" and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") != "1":
        raise RuntimeError(
            f"Network egress blocked in NEXUS_TEST_MODE: Provider '{provider_name}' attempted outbound request "
            f"without NEXUS_ALLOW_LIVE_PROVIDERS=1"
        )
```

This assertion is integrated into the entry point of:
- `GeminiProvider.generate()`
- `NvidiaProvider.generate()`
- `GroqProvider.generate()`
- `OpenRouterProvider.generate()`
- `TavilyProvider.search()`
- `SerperProvider.search()`
- `BraveProvider.search()`
- `DuckDuckGoProvider.search()`
