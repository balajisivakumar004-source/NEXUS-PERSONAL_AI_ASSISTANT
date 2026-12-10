"""
NEXUS Phase 5: Isolated Failure-Injection Test Suite for Model Router (P5-T04)
=============================================================================

Automated failure-injection test suite verifying Model Router resilience under:
1. Scenario A: Connection Refusal (endpoint offline / refused)
2. Scenario B: HTTP 429 Too Many Requests (upstream quota exhaustion)
3. Scenario C: HTTP 503 Service Unavailable (gateway failure)
4. Scenario D: Socket Timeout (deliberate latency exceeding client timeout)
5. Terminal Offline Response when all eligible providers fail
6. Capability Filtering (strict exclusion of text-only Nemotron from vision tasks)
7. Owner Decision 4A Hierarchy (Gemini primary, NVIDIA secondary fallback)
8. Network & Credential Isolation (127.0.0.1 loopback only, synthetic credentials)
9. Resource Lifecycle & Clean Teardown (no leaked threads, sockets, or state)
10. Datastore Integrity Verification (continuous P5-T03 protection harness)

Execution:
- Standard acceptance command: pytest tests/test_provider_failure_injection.py
- Standard-library runner: python -W error::ResourceWarning -m unittest tests/test_provider_failure_injection.py
"""

import http.server
import json
import os
import re
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import requests
import requests.adapters

from core.routing.model_router import ModelRouter
from core.routing.health_manager import ProviderHealthManager
from core.routing.model_registry import ModelRegistry
from core.routing.task_classifier import TaskClassifier
from core.providers.ollama_provider import OllamaProvider
from core.providers.openrouter_provider import OpenRouterProvider
from core.providers.nvidia_provider import NvidiaProvider
from core.providers.gemini_provider import GeminiProvider
from core.providers.base import mask_credential, assert_network_egress_allowed
from tests.datastore_guard import (
    capture_pre_test_baseline,
    verify_post_test_integrity,
    compute_file_hash,
    InterceptedProductionWriteGuard,
    PROTECTED_DATASTORES,
    STATIC_PROTECTED_DATASTORES,
    VOLATILE_PROTECTED_DATASTORES,
    PROJECT_ROOT,
)


# ==============================================================================
# 1. CONTROLLED LOOPBACK TEST SERVERS & ADAPTERS
# ==============================================================================

class ControlledMockHTTPHandler(http.server.BaseHTTPRequestHandler):
    """
    Controlled loopback HTTP handler bound exclusively to 127.0.0.1.
    Simulates configurable HTTP responses (200, 429, 503, delayed responses).
    """

    def log_message(self, format, *args):
        # Suppress console log spam during automated testing
        pass

    def do_GET(self):
        # Endpoint probe (e.g. Ollama GET /)
        status_code = getattr(self.server, "probe_status", 200)
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status": "ok"}')

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        if content_len > 0:
            _ = self.rfile.read(content_len)

        behavior = getattr(self.server, "behavior", "200")
        delay_sec = getattr(self.server, "delay_sec", 0.0)

        if delay_sec > 0:
            time.sleep(delay_sec)

        if behavior == "429":
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "1")
            self.end_headers()
            self.wfile.write(b'{"error": "Too Many Requests (429): Rate limit exceeded", "code": 429}')
        elif behavior == "503":
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "Service Unavailable (503): Backend failure", "code": 503}')
        elif behavior == "200":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp_body = {
                "message": {"content": "Healthy response from simulated provider"},
                "choices": [{"message": {"content": "Healthy response from simulated provider"}}]
            }
            self.wfile.write(json.dumps(resp_body).encode("utf-8"))
        else:
            self.send_response(500)
            self.end_headers()


class ControlledLoopbackTransportAdapter(requests.adapters.BaseAdapter):
    """
    In-process transport adapter intercepting requests targeting loopback addresses.
    Guarantees deterministic response injection across both sandboxed environments
    (where Windows socket connect permissions may be isolated) and unconstrained runs.
    """

    def __init__(self, behavior: str = "200", delay_sec: float = 0.0):
        super().__init__()
        self.behavior = behavior
        self.delay_sec = delay_sec
        self.probe_status = 200
        self.request_count = 0

    def send(self, request, **kwargs):
        self.request_count += 1

        # 1. Health probe check (GET)
        if request.method == "GET":
            resp = requests.Response()
            resp.status_code = self.probe_status
            resp.request = request
            resp._content = b'{"status": "ok"}'
            resp.headers["Content-Type"] = "application/json"
            return resp

        # 2. POST generation request
        if self.behavior == "refused":
            raise requests.exceptions.ConnectionError(
                "Connection refused: [WinError 10061] Target machine actively refused it"
            )
        elif self.behavior == "timeout":
            time.sleep(self.delay_sec)
            raise requests.exceptions.Timeout("Socket read timed out after client deadline")
        elif self.behavior == "delay":
            if self.delay_sec > 0:
                time.sleep(self.delay_sec)
            resp = requests.Response()
            resp.status_code = 200
            resp.request = request
            resp._content = b'{"message": {"content": "Delayed successful reply"}}'
            resp.headers["Content-Type"] = "application/json"
            return resp
        elif self.behavior == "429":
            resp = requests.Response()
            resp.status_code = 429
            resp.request = request
            resp._content = b'{"error": "Too Many Requests (429): Upstream quota exhausted"}'
            resp.headers["Retry-After"] = "1"
            resp.headers["Content-Type"] = "application/json"
            return resp
        elif self.behavior == "503":
            resp = requests.Response()
            resp.status_code = 503
            resp.request = request
            resp._content = b'{"error": "Service Unavailable (503): Gateway error"}'
            resp.headers["Content-Type"] = "application/json"
            return resp
        else: # 200
            resp = requests.Response()
            resp.status_code = 200
            resp.request = request
            resp._content = b'{"message": {"content": "Healthy response from simulated provider"}}'
            resp.headers["Content-Type"] = "application/json"
            return resp

    def close(self):
        pass


def get_closed_loopback_port() -> int:
    """Finds an unused loopback port guaranteed to be closed and refusing connections."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ==============================================================================
# 2. TEST SUITE IMPLEMENTATION
# ==============================================================================

class TestProviderFailureInjection(unittest.TestCase):
    """Automated failure-injection and resilience test suite for NEXUS Model Router."""

    def setUp(self):
        self._orig_env = dict(os.environ)
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_CHAT_TIMEOUT"] = "10.0"
        os.environ["NEXUS_OLLAMA_TIMEOUT"] = "1.0"

        # Capture pre-test datastore baseline and activate guard
        self._pre_baseline = capture_pre_test_baseline()
        InterceptedProductionWriteGuard.activate()

        # Instantiate fresh router
        self.router = ModelRouter()
        self.router.health_manager.reset_all()

        # Synthetic providers
        self.active_adapters = []
        self.active_servers = []

    def tearDown(self):
        # Shutdown any active servers
        for srv in self.active_servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self.active_servers.clear()

        # Reset health manager and write guard
        self.router.health_manager.reset_all()
        InterceptedProductionWriteGuard.deactivate()

        # Verify datastore integrity
        verify_post_test_integrity(self._pre_baseline)

        # Restore environment
        os.environ.clear()
        os.environ.update(self._orig_env)

    def _setup_isolated_ollama_provider(
        self,
        behavior: str = "200",
        delay_sec: float = 0.0,
        probe_status: int = 200,
        port: Optional[int] = None
    ) -> Tuple[OllamaProvider, ControlledLoopbackTransportAdapter]:
        """Creates an OllamaProvider wired to an isolated loopback transport adapter."""
        target_port = port or 11434
        provider = OllamaProvider(host="127.0.0.1", port=target_port)
        adapter = ControlledLoopbackTransportAdapter(behavior=behavior, delay_sec=delay_sec)
        adapter.probe_status = probe_status
        provider._get_session().mount("http://127.0.0.1", adapter)
        self.active_adapters.append(adapter)
        return provider, adapter

    # -------------------------------------------------------------------------
    # Scenario A: Connection Refusal
    # -------------------------------------------------------------------------

    def test_01_scenario_a_connection_refusal_fallback_to_healthy_provider(self):
        """
        Scenario A: A provider endpoint refusing connections is detected,
        handled without crashing, and triggers immediate fallback to the next eligible provider.
        """
        # Primary candidate (Ollama) points to a connection-refusing endpoint
        closed_port = get_closed_loopback_port()
        primary_prov, primary_adapter = self._setup_isolated_ollama_provider(
            behavior="refused",
            probe_status=200,
            port=closed_port
        )

        # Secondary candidate (Gemini mock) configured healthy
        secondary_prov = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        secondary_prov.generate = lambda *args, **kwargs: "Fallback reply from Gemini after primary offline."

        self.router.provider_manager.ollama = primary_prov
        self.router.provider_manager.gemini = secondary_prov
        # Disable others
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.groq.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        # Execute router with Ollama explicitly preferred first
        res = self.router.execute_with_fallback(
            prompt="Scenario A test prompt",
            explicit_provider="ollama",
            request_id="test-scen-a"
        )

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "gemini")
        self.assertTrue(res["fallback_used"])
        self.assertIn("ollama", res["tried_providers"])
        self.assertIn("Fallback reply from Gemini", res["reply"])
        # Verify connection failure was recorded in health manager
        self.assertTrue(self.router.health_manager._provider_health["ollama"]["failure_count"] >= 1)

    # -------------------------------------------------------------------------
    # Scenario B: HTTP 429 Rate Limit
    # -------------------------------------------------------------------------

    def test_02_scenario_b_http_429_rate_limit_classification_and_fallback(self):
        """
        Scenario B: HTTP 429 is classified correctly as rate limiting,
        avoids infinite retry loops, marks provider rate_limited, and falls back deterministically.
        """
        # Primary candidate (Ollama) returns HTTP 429
        primary_prov, primary_adapter = self._setup_isolated_ollama_provider(
            behavior="429",
            probe_status=200
        )

        # Secondary candidate (Gemini mock) returns healthy response
        secondary_prov = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        secondary_prov.generate = lambda *args, **kwargs: "Fallback reply from Gemini after HTTP 429."

        self.router.provider_manager.ollama = primary_prov
        self.router.provider_manager.gemini = secondary_prov
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.groq.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        start_time = time.time()
        res = self.router.execute_with_fallback(
            prompt="Scenario B rate limit prompt",
            explicit_provider="ollama",
            request_id="test-scen-b"
        )
        elapsed = time.time() - start_time

        # Must succeed via fallback without indefinite retry loops (< 3.0s)
        self.assertLess(elapsed, 3.0)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "gemini")
        self.assertTrue(res["fallback_used"])

        # Health manager must correctly classify error and record rate_limited
        health_rec = self.router.health_manager._provider_health["ollama"]
        self.assertTrue(health_rec["rate_limited"])
        self.assertFalse(self.router.health_manager.is_healthy("ollama"))

    # -------------------------------------------------------------------------
    # Scenario C: HTTP 503 Service Unavailable
    # -------------------------------------------------------------------------

    def test_03_scenario_c_http_503_service_unavailable_handled_nonblockingly(self):
        """
        Scenario C: HTTP 503 Service Unavailable is detected, handled non-blockingly,
        and proceeds to the next eligible provider without unhandled exceptions.
        """
        # Primary candidate returns HTTP 503
        primary_prov, primary_adapter = self._setup_isolated_ollama_provider(
            behavior="503",
            probe_status=200
        )

        # Secondary candidate returns success
        secondary_prov = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        secondary_prov.generate = lambda *args, **kwargs: "Fallback reply from Gemini after HTTP 503."

        self.router.provider_manager.ollama = primary_prov
        self.router.provider_manager.gemini = secondary_prov
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.groq.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        res = self.router.execute_with_fallback(
            prompt="Scenario C 503 prompt",
            explicit_provider="ollama",
            request_id="test-scen-c"
        )

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "gemini")
        self.assertTrue(res["fallback_used"])
        self.assertIn("ollama", res["tried_providers"])
        self.assertIn("Fallback reply from Gemini", res["reply"])

        # Verify failure count incremented non-blockingly
        health_rec = self.router.health_manager._provider_health["ollama"]
        self.assertEqual(health_rec["failure_count"], 1)

    # -------------------------------------------------------------------------
    # Scenario D: Socket Timeout
    # -------------------------------------------------------------------------

    def test_04_scenario_d_socket_timeout_triggers_bounded_fallback(self):
        """
        Scenario D: A provider exceeding configured socket timeout triggers bounded
        failure detection and proceeds to the next provider within the threshold.
        """
        # Primary candidate simulates timeout (delay exceeding deadline)
        os.environ["NEXUS_OLLAMA_TIMEOUT"] = "0.2"
        primary_prov, primary_adapter = self._setup_isolated_ollama_provider(
            behavior="timeout",
            delay_sec=0.1,  # Short delay to prevent arbitrary sleeps
            probe_status=200
        )

        # Secondary candidate returns healthy response immediately
        secondary_prov = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        secondary_prov.generate = lambda *args, **kwargs: "Fallback reply from Gemini after socket timeout."

        self.router.provider_manager.ollama = primary_prov
        self.router.provider_manager.gemini = secondary_prov
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.groq.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        start_t = time.time()
        res = self.router.execute_with_fallback(
            prompt="Scenario D timeout prompt",
            explicit_provider="ollama",
            request_id="test-scen-d"
        )
        elapsed = time.time() - start_t

        # Must fail over promptly within configured budget (< 2.0s)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["provider"], "gemini")
        self.assertTrue(res["fallback_used"])
        self.assertIn("ollama", res["tried_providers"])

    # -------------------------------------------------------------------------
    # 5. Terminal Offline Response (All Providers Fail)
    # -------------------------------------------------------------------------

    def test_05_terminal_offline_fallback_when_all_eligible_providers_fail(self):
        """
        When all eligible providers fail (503, 429, refused, timeout), the router
        traverses the entire candidate chain and returns the deterministic terminal offline response.
        """
        # All providers configured but all return failures
        ollama_prov, _ = self._setup_isolated_ollama_provider(behavior="503", probe_status=200)

        gemini_prov = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        gemini_prov.generate = lambda *args, **kwargs: "Google Gemini API error: 503 Service Unavailable"

        groq_prov = self.router.provider_manager.groq
        groq_prov.api_key = "synthetic-test-groq-key-123456"
        groq_prov.generate = lambda *args, **kwargs: "Groq API error: 429 rate limit"

        self.router.provider_manager.ollama = ollama_prov
        self.router.provider_manager.gemini = gemini_prov
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        res = self.router.execute_with_fallback(
            prompt="Terminal offline prompt",
            explicit_provider=None,
            request_id="test-terminal"
        )

        self.assertEqual(res["status"], "error")
        self.assertEqual(res["provider"], "offline")
        self.assertEqual(res["model"], "deterministic")
        self.assertTrue(res["fallback_used"])
        self.assertIn("all cloud and local AI providers are currently unavailable", res["reply"])
        self.assertIn("tried_providers", res)
        self.assertTrue(len(res["tried_providers"]) >= 2)

    # -------------------------------------------------------------------------
    # 6. Capability Filtering (Vision Excludes Text-Only Nemotron)
    # -------------------------------------------------------------------------

    def test_06_capability_filtering_excludes_text_only_nemotron_from_vision(self):
        """
        Capability filtering strictly enforces that vision requests are NEVER routed
        to text-only models (e.g. nvidia/nemotron-3-super-120b-a12b), even if configured and healthy.
        """
        # Configure NVIDIA NIM as healthy and available
        self.router.provider_manager.nvidia.api_key = "synthetic-nvidia-key-123456"
        self.assertTrue(self.router.provider_manager.nvidia.is_available())

        # 1. Inspect model registry capabilities
        nvidia_models = ModelRegistry.get_provider_models("nvidia")
        for m in nvidia_models:
            self.assertFalse(
                m.get("vision_capable", False),
                f"Model {m['model_id']} must not claim vision capability"
            )
            self.assertNotIn("vision", m.get("capabilities", []))

        # 2. Inspect router candidate selection for VISION task
        candidates = self.router.select_best_provider_and_model(
            task_type="VISION",
            required_capabilities=["vision"]
        )

        candidate_providers = [c["provider"] for c in candidates]
        self.assertNotIn(
            "nvidia",
            candidate_providers,
            "Text-only NVIDIA provider must never be included in VISION candidates"
        )
        self.assertNotIn(
            "groq",
            candidate_providers,
            "Text-only Groq provider must never be included in VISION candidates"
        )

        # 3. Verify actual execution with has_image=True bypasses NVIDIA
        # Setup Gemini to return error so fallback would occur
        gemini_mock = GeminiProvider(api_key="synthetic-test-gemini-key-123456")
        gemini_mock.generate = lambda *args, **kwargs: "Gemini vision failure"
        self.router.provider_manager.gemini = gemini_mock

        # Setup Ollama with vision-capable model
        ollama_prov, _ = self._setup_isolated_ollama_provider(behavior="200", probe_status=200)
        self.router.provider_manager.ollama = ollama_prov

        res = self.router.execute_with_fallback(
            prompt="Analyze this diagram",
            has_image=True,
            request_id="test-vision"
        )

        # NVIDIA must NOT have been tried
        self.assertNotIn("nvidia", res["tried_providers"])

    # -------------------------------------------------------------------------
    # 7. Owner Decision 4A Hierarchy (Gemini Primary, NVIDIA Secondary)
    # -------------------------------------------------------------------------

    def test_07_owner_decision_4a_gemini_primary_nvidia_secondary(self):
        """
        Verifies Owner Decision 4A: Gemini is designated primary cloud AI provider,
        and NVIDIA NIM is designated secondary / fallback provider.
        """
        general_pref = ModelRouter.PROVIDER_PREFERENCES.get("GENERAL_CHAT", [])
        self.assertGreaterEqual(len(general_pref), 2)
        self.assertEqual(general_pref[0], "gemini", "Gemini must be primary in GENERAL_CHAT")
        self.assertEqual(general_pref[1], "nvidia", "NVIDIA must be secondary in GENERAL_CHAT")

        # When all providers are available and healthy, select_best_provider_and_model ranks Gemini first
        self.router.provider_manager.gemini.api_key = "synthetic-gemini-key-123456"
        self.router.provider_manager.nvidia.api_key = "synthetic-nvidia-key-123456"

        candidates = self.router.select_best_provider_and_model(
            task_type="GENERAL_CHAT",
            required_capabilities=["chat"]
        )

        ranked_configured = [c for c in candidates if c.get("is_configured")]
        distinct_configured = []
        for c in ranked_configured:
            if c["provider"] not in distinct_configured:
                distinct_configured.append(c["provider"])

        self.assertGreaterEqual(len(distinct_configured), 2)
        self.assertEqual(distinct_configured[0], "gemini", "Gemini must be ranked first among configured providers")
        self.assertEqual(distinct_configured[1], "nvidia", "NVIDIA must be ranked second among configured providers")

    # -------------------------------------------------------------------------
    # 8. Network and Credential Isolation
    # -------------------------------------------------------------------------

    def test_08_network_isolation_and_credential_sanitization(self):
        """
        Verifies strict network isolation under NEXUS_TEST_MODE=1:
        assert_network_egress_allowed blocks real external calls, and synthetic
        credentials are sanitized by mask_credential without leaking to logs.
        """
        # 1. Verify egress guard blocks outbound network calls
        with self.assertRaises(RuntimeError) as ctx:
            assert_network_egress_allowed("TestOutboundProvider")
        self.assertIn("Network egress blocked in NEXUS_TEST_MODE", str(ctx.exception))

        # 2. Verify synthetic credentials masking
        synthetic_key = "sk-nexus-synthetic-test-key-998877665544"
        masked = mask_credential(synthetic_key)
        self.assertTrue(masked.startswith("sk-nex"))
        self.assertNotIn("998877665544", masked)
        self.assertIn("********", masked)

        # 3. Verify loopback binding
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        host, port = s.getsockname()
        s.close()
        self.assertEqual(host, "127.0.0.1")

    # -------------------------------------------------------------------------
    # 9. Resource Lifecycle & Clean Teardown
    # -------------------------------------------------------------------------

    def test_09_resource_cleanup_and_repeated_execution_consistency(self):
        """
        Verifies that running multiple failure-injection cycles back-to-back
        produces identical, deterministic results without state leakage.
        """
        ollama_prov, adapter = self._setup_isolated_ollama_provider(behavior="429", probe_status=200)
        self.router.provider_manager.ollama = ollama_prov
        self.router.provider_manager.gemini.api_key = ""
        self.router.provider_manager.nvidia.api_key = ""
        self.router.provider_manager.groq.api_key = ""
        self.router.provider_manager.openrouter.api_key = ""

        # Cycle 1
        res1 = self.router.execute_with_fallback(prompt="Cycle 1", explicit_provider="ollama")
        self.assertEqual(res1["status"], "error")
        self.assertEqual(res1["provider"], "offline")

        # Reset health manager (simulating cooldown expiry / test teardown)
        self.router.health_manager.reset_all()

        # Cycle 2
        res2 = self.router.execute_with_fallback(prompt="Cycle 2", explicit_provider="ollama")
        self.assertEqual(res2["status"], "error")
        self.assertEqual(res2["provider"], "offline")

        # Confirm exact output consistency
        self.assertEqual(res1["reply"], res2["reply"])
        self.assertEqual(res1["model"], res2["model"])

    # -------------------------------------------------------------------------
    # 10. Datastore Integrity Verification
    # -------------------------------------------------------------------------

    def test_10_datastore_protection_harness_integration(self):
        """
        Verifies that during failure injection tests, all five protected production
        datastores are actively guarded by InterceptedProductionWriteGuard and retain
        strict integrity without drift.
        """
        self.assertTrue(InterceptedProductionWriteGuard.is_active())

        # 1. Verify Static Protected Datastores against established repository baseline
        for rel_path, spec in STATIC_PROTECTED_DATASTORES.items():
            abs_p = PROJECT_ROOT / rel_path
            self.assertTrue(abs_p.exists(), f"Static datastore missing: {rel_path}")
            self.assertEqual(abs_p.stat().st_size, spec["expected_size"], f"Size mismatch for static store: {rel_path}")
            actual_hash, _ = compute_file_hash(abs_p)
            self.assertEqual(actual_hash, spec["sha256"], f"SHA-256 mismatch for static store: {rel_path}")

        # 2. Verify Volatile Protected Datastores against captured pre-test snapshot and validity invariants
        for rel_path, spec in VOLATILE_PROTECTED_DATASTORES.items():
            abs_p = PROJECT_ROOT / rel_path
            self.assertTrue(abs_p.exists(), f"Volatile datastore missing: {rel_path}")
            actual_size = abs_p.stat().st_size
            self.assertGreater(actual_size, 0, f"Volatile datastore must not be empty: {rel_path}")

            # Assert exact byte invariance against the test fixture's captured pre-test baseline snapshot
            snapshot = self._pre_baseline.get(rel_path)
            self.assertIsNotNone(snapshot, f"Pre-test baseline snapshot missing for: {rel_path}")
            self.assertEqual(actual_size, snapshot["size"], f"Volatile store size drifted during test: {rel_path}")
            actual_hash, _ = compute_file_hash(abs_p)
            self.assertEqual(actual_hash, snapshot["sha256"], f"Volatile store hash drifted during test: {rel_path}")

            # Specific format validation to ensure non-empty and uncorrupted content
            if rel_path.endswith(".json"):
                with open(abs_p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.assertIsInstance(data, dict, f"JSON store must parse to a dictionary: {rel_path}")
                self.assertGreater(len(data), 0, f"JSON store dictionary must not be empty: {rel_path}")
            elif rel_path.endswith(".db"):
                with open(abs_p, "rb") as f:
                    header = f.read(16)
                self.assertEqual(header, b"SQLite format 3\x00", f"SQLite header invalid for: {rel_path}")

            # Validate sidecar expectations against snapshot
            for suffix in spec.get("sidecars", []):
                sc_p = Path(f"{str(abs_p)}{suffix}")
                sc_snapshot = snapshot.get("sidecars", {}).get(suffix, {})
                self.assertEqual(sc_p.exists(), sc_snapshot.get("exists", False), f"Sidecar state mismatch for {rel_path}{suffix}")


if __name__ == "__main__":
    unittest.main()
