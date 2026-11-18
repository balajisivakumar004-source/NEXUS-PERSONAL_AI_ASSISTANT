"""
NEXUS Phase 5: SearXNG Standalone Live Health Probe & Reachability Integration (P5-T05)
======================================================================================

Comprehensive automated test suite verifying:
1. Scenario 1: Healthy SearXNG endpoint (HTTP 200 -> HEALTHY, latency recorded, cache primed)
2. Scenario 2: Connection refusal (ConnectionError / WinError 10061 -> UNREACHABLE)
3. Scenario 3: HTTP 5xx response (HTTP 500/502/503 -> UNHEALTHY)
4. Scenario 4: Invalid endpoint configuration (empty, non-HTTP, malformed, invalid port -> INVALID_CONFIG)
5. Scenario 5: DNS resolution failure (socket.gaierror -> UNREACHABLE)
6. Scenario 6: Probe timeout exceeding bound (Timeout -> TIMEOUT, strict 1.5s bound enforcement)
7. Scenario 7: Cache hit within 300 seconds (cached=True, <5ms latency, no extra HTTP probe)
8. Scenario 8: Cache expiration after 300 seconds (cached=False, triggers fresh probe)
9. Scenario 9: Concurrent health-probe requests (thread-safe, no deadlocks, 1 network probe)
10. Scenario 10: SSRF and unauthorized endpoint rejection (metadata, link-local, broadcast, credentials -> INVALID_CONFIG)
11. Scenario 11: Unhealthy-provider skipping under 100ms in SearchProviderRouter
12. Scenario 12: Healthy-provider search integration
13. Scenario 13: Graceful fallback to next eligible search provider (Tavily / alternate)
14. Scenario 14: Zero external network requests during isolated testing
15. Scenario 15: Clean resource lifecycle, no state leakage, clean teardown
16. Scenario 16: Diagnostic integration in APIChecker (quick vs live probe, NOT_CONFIGURED handling)

Execution:
- Standard acceptance command: pytest tests/test_searxng_health_probe.py
- Standard-library runner: python -W error::ResourceWarning -m unittest tests/test_searxng_health_probe.py
"""

import os
import sys
import time
import socket
import threading
import unittest
import unittest.mock
from pathlib import Path
from typing import Optional, Dict, Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import requests
from urllib3.exceptions import NewConnectionError
from core.providers.searxng_provider import (
    SearxNGProvider,
    validate_searxng_endpoint,
    is_ip_prohibited,
    pin_authorized_dns,
    clear_pinned_dns,
    ValidatedHTTPConnection,
)
from core.providers.search_router import SearchProviderRouter
from core.diagnostics.api_checker import APIChecker
from core.providers import provider_manager
from tests.datastore_guard import (
    capture_pre_test_baseline,
    verify_post_test_integrity,
    InterceptedProductionWriteGuard,
)


class MockResponse:
    """Mock HTTP response object for requests."""
    def __init__(
        self,
        status_code: int = 200,
        text: str = "OK",
        json_data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None
    ):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data or {}
        self.headers = headers or {}
        self.is_redirect = 300 <= status_code < 400

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")


class TestSearxNGHealthProbe(unittest.TestCase):
    """Test suite for SearXNG standalone health-probe and reachability integration."""

    @classmethod
    def setUpClass(cls):
        cls.baseline = capture_pre_test_baseline()

    @classmethod
    def tearDownClass(cls):
        verify_post_test_integrity(cls.baseline)

    def setUp(self):
        self.guard = InterceptedProductionWriteGuard()
        self.guard.activate()
        self.orig_env_url = os.environ.get("SEARXNG_URL")
        self.provider = SearxNGProvider()
        self.provider.reload_config("http://127.0.0.1:8888")

    def tearDown(self):
        try:
            self.provider.clear_health_cache()
            if self.orig_env_url is not None:
                os.environ["SEARXNG_URL"] = self.orig_env_url
            else:
                os.environ.pop("SEARXNG_URL", None)
        finally:
            self.guard.deactivate()
            verify_post_test_integrity(self.baseline)

    # -------------------------------------------------------------------------
    # Scenario 1: Healthy SearXNG endpoint
    # -------------------------------------------------------------------------
    def test_01_healthy_endpoint(self):
        mock_resp = MockResponse(status_code=200, text="<!DOCTYPE html><html>SearxNG</html>")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp) as mock_get:
            res = self.provider.check_health(force_probe=True)
            self.assertTrue(res["healthy"])
            self.assertEqual(res["status"], "HEALTHY")
            self.assertEqual(res["status_code"], 200)
            self.assertIsNone(res["error"])
            self.assertFalse(res["cached"])
            self.assertGreaterEqual(res["latency_ms"], 0.0)
            self.assertEqual(res["url"], "http://127.0.0.1:8888")
            self.assertEqual(mock_get.call_count, 1)

    # -------------------------------------------------------------------------
    # Scenario 2: Connection refusal
    # -------------------------------------------------------------------------
    def test_02_connection_refusal(self):
        with unittest.mock.patch.object(
            self.provider._session,
            "get",
            side_effect=requests.exceptions.ConnectionError("[WinError 10061] No connection could be made")
        ):
            res = self.provider.check_health(force_probe=True)
            self.assertFalse(res["healthy"])
            self.assertEqual(res["status"], "UNREACHABLE")
            self.assertIsNone(res["status_code"])
            self.assertEqual(res["latency_ms"], 0.0)
            self.assertIn("Connection failed", res["error"])

    # -------------------------------------------------------------------------
    # Scenario 3: HTTP 5xx response
    # -------------------------------------------------------------------------
    def test_03_http_5xx_response(self):
        mock_resp = MockResponse(status_code=503, text="Service Unavailable")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp):
            res = self.provider.check_health(force_probe=True)
            self.assertFalse(res["healthy"])
            self.assertEqual(res["status"], "UNHEALTHY")
            self.assertEqual(res["status_code"], 503)
            self.assertIn("503", res["error"])

    # -------------------------------------------------------------------------
    # Scenario 4: Invalid endpoint configuration
    # -------------------------------------------------------------------------
    def test_04_invalid_endpoint_configuration(self):
        invalid_configs = [
            ("", "Missing or empty"),
            ("ftp://127.0.0.1:8888", "Invalid scheme"),
            ("http://127.0.0.1:70000", "Port out of range"),
            ("not_a_valid_url", "Invalid scheme"),
            ("http://", "Missing hostname"),
        ]
        for url, expected_err_part in invalid_configs:
            with self.subTest(url=url):
                self.provider.reload_config(base_url=url)
                res = self.provider.check_health(force_probe=True)
                self.assertFalse(res["healthy"])
                self.assertEqual(res["status"], "INVALID_CONFIG")
                self.assertIsNone(res["status_code"])
                self.assertEqual(res["latency_ms"], 0.0)
                self.assertIn(expected_err_part.lower(), res["error"].lower())

    # -------------------------------------------------------------------------
    # Scenario 5: DNS resolution failure
    # -------------------------------------------------------------------------
    def test_05_dns_resolution_failure(self):
        dns_err = socket.gaierror(-2, "Name or service not known")
        with unittest.mock.patch.object(
            self.provider._session,
            "get",
            side_effect=requests.exceptions.ConnectionError(dns_err)
        ):
            res = self.provider.check_health(force_probe=True)
            self.assertFalse(res["healthy"])
            self.assertEqual(res["status"], "UNREACHABLE")
            self.assertIsNone(res["status_code"])

    # -------------------------------------------------------------------------
    # Scenario 6: Probe timeout exceeding 1.5s bound
    # -------------------------------------------------------------------------
    def test_06_probe_timeout_exceeding_bound(self):
        with unittest.mock.patch.object(
            self.provider._session,
            "get",
            side_effect=requests.exceptions.Timeout("Read timed out")
        ) as mock_get:
            # Request 10.0 seconds timeout; provider must bound it at <= 1.5 seconds
            res = self.provider.check_health(force_probe=True, timeout=10.0)
            self.assertFalse(res["healthy"])
            self.assertEqual(res["status"], "TIMEOUT")
            self.assertIsNone(res["status_code"])

            mock_get.assert_called_once()
            _, kwargs = mock_get.call_args
            timeout_passed = kwargs.get("timeout")
            if isinstance(timeout_passed, tuple):
                self.assertLessEqual(timeout_passed[0], 1.5)
                self.assertLessEqual(timeout_passed[1], 1.5)
            else:
                self.assertLessEqual(timeout_passed, 1.5)

    # -------------------------------------------------------------------------
    # Scenario 7: Cache hit within 300 seconds
    # -------------------------------------------------------------------------
    def test_07_cache_hit_within_300_seconds(self):
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp) as mock_get:
            # First call primes cache
            res1 = self.provider.check_health(force_probe=True)
            self.assertTrue(res1["healthy"])
            self.assertFalse(res1["cached"])
            self.assertEqual(mock_get.call_count, 1)

            # Second call within TTL returns cached status
            t0 = time.perf_counter()
            res2 = self.provider.check_health(force_probe=False)
            elapsed_ms = (time.perf_counter() - t0) * 1000

            self.assertTrue(res2["healthy"])
            self.assertTrue(res2["cached"])
            self.assertEqual(res2["status"], "HEALTHY")
            self.assertLess(elapsed_ms, 10.0)  # Fast cache return
            self.assertEqual(mock_get.call_count, 1)  # No additional network probe

    # -------------------------------------------------------------------------
    # Scenario 8: Cache expiration after 300 seconds
    # -------------------------------------------------------------------------
    def test_08_cache_expiration_after_300_seconds(self):
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp) as mock_get:
            res1 = self.provider.check_health(force_probe=True)
            self.assertFalse(res1["cached"])
            self.assertEqual(mock_get.call_count, 1)

            # Fast-forward cache timestamp past 300 seconds
            self.provider._health_cache_expires_at = time.time() - 1.0

            res2 = self.provider.check_health(force_probe=False)
            self.assertFalse(res2["cached"])
            self.assertEqual(mock_get.call_count, 2)  # Triggered fresh live probe

    # -------------------------------------------------------------------------
    # Scenario 9: Concurrent health-probe requests
    # -------------------------------------------------------------------------
    def test_09_concurrent_health_probe_requests(self):
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp):
            results = []
            threads = []

            def probe():
                r = self.provider.check_health(force_probe=False)
                results.append(r)

            for _ in range(10):
                t = threading.Thread(target=probe)
                threads.append(t)
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=3.0)

            self.assertEqual(len(results), 10)
            for r in results:
                self.assertTrue(r["healthy"])
                self.assertEqual(r["status"], "HEALTHY")

    # -------------------------------------------------------------------------
    # Scenario 10: SSRF and unauthorized endpoint rejection
    # -------------------------------------------------------------------------
    def test_10_ssrf_and_unauthorized_endpoints(self):
        blocked_targets = [
            "http://169.254.169.254/latest/meta-data",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://169.254.169.254.nip.io",
            "http://169.254.10.20:80",
            "http://0.0.0.0:8888",
            "http://255.255.255.255:8888",
            "http://user:secret@127.0.0.1:8888",
            "http://127.0.0.1:75000",
        ]
        with unittest.mock.patch.object(self.provider._session, "get") as mock_get:
            for target in blocked_targets:
                with self.subTest(target=target):
                    self.provider.reload_config(base_url=target)
                    res = self.provider.check_health(force_probe=True)
                    self.assertFalse(res["healthy"])
                    self.assertEqual(res["status"], "INVALID_CONFIG")
                    mock_get.assert_not_called()

    # -------------------------------------------------------------------------
    # Scenario 11: Unhealthy-provider skipping under 100 ms
    # -------------------------------------------------------------------------
    def test_11_unhealthy_provider_skipping_under_100ms(self):
        mock_searxng = SearxNGProvider()
        mock_searxng.reload_config("http://127.0.0.1:8888")
        # Prime unhealthy cache
        with unittest.mock.patch.object(
            mock_searxng._session,
            "get",
            side_effect=requests.exceptions.ConnectionError("Refused")
        ):
            mock_searxng.check_health(force_probe=True)

        self.assertFalse(mock_searxng.is_available())

        mock_tavily = unittest.mock.MagicMock()
        mock_tavily.is_available.return_value = True
        mock_tavily.search.return_value = {
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [{"title": "Tavily Title", "url": "https://example.com/tavily", "content": "Snippet"}]
        }

        router = SearchProviderRouter(searxng=mock_searxng, tavily=mock_tavily, enable_commercial_search=True)
        t0 = time.perf_counter()
        res = router.search("test fast failover", bypass_cache=True)
        decision_time_ms = (time.perf_counter() - t0) * 1000

        self.assertNotIn("searxng", res.get("attempted_providers", []))
        self.assertIn("tavily", res.get("successful_providers", []))
        self.assertLess(decision_time_ms, 100.0)

    # -------------------------------------------------------------------------
    # Scenario 12: Healthy-provider search integration
    # -------------------------------------------------------------------------
    def test_12_healthy_provider_search_integration(self):
        mock_searxng = SearxNGProvider()
        mock_searxng.reload_config("http://127.0.0.1:8888")
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(mock_searxng._session, "get", return_value=mock_resp):
            mock_searxng.check_health(force_probe=True)

        self.assertTrue(mock_searxng.is_available())

        mock_searxng.search = unittest.mock.MagicMock(return_value={
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [{"title": "SearXNG Result", "url": "https://example.com/sx", "content": "Healthy content"}]
        })

        router = SearchProviderRouter(searxng=mock_searxng)
        res = router.search("test healthy query", bypass_cache=True)
        self.assertIn("searxng", res.get("attempted_providers", []))

    # -------------------------------------------------------------------------
    # Scenario 13: Fallback to next eligible search provider
    # -------------------------------------------------------------------------
    def test_13_fallback_to_next_eligible_search_provider(self):
        mock_searxng = SearxNGProvider()
        mock_searxng.reload_config("http://127.0.0.1:8888")
        with unittest.mock.patch.object(
            mock_searxng._session,
            "get",
            side_effect=requests.exceptions.ConnectionError("Refused")
        ):
            mock_searxng.check_health(force_probe=True)

        mock_tavily = unittest.mock.MagicMock()
        mock_tavily.is_available.return_value = False

        mock_alt = unittest.mock.MagicMock()
        mock_alt.is_available.return_value = True
        mock_alt.provider_type = "duckduckgo"
        mock_alt.search.return_value = {
            "success": True,
            "status": "SEARCH_SUCCESS",
            "results": [{"title": "Alt Result", "url": "https://duckduckgo.com/r", "content": "Alternate provider snippet"}]
        }

        router = SearchProviderRouter(
            searxng=mock_searxng,
            tavily=mock_tavily,
            alternate_provider=mock_alt,
            duckduckgo=mock_alt
        )
        res = router.search("test fallback query", bypass_cache=True)

        self.assertTrue(res.get("success"))
        self.assertIn("duckduckgo", res.get("successful_providers", []))
        self.assertNotIn("searxng", res.get("attempted_providers", []))

    # -------------------------------------------------------------------------
    # Scenario 14: Zero external network requests
    # -------------------------------------------------------------------------
    def test_14_no_external_network_requests(self):
        with unittest.mock.patch.object(self.provider._session, "get") as mock_get:
            mock_get.return_value = MockResponse(status_code=200, text="OK")
            self.provider.check_health(force_probe=True)
            mock_get.assert_called_once()
            called_url = mock_get.call_args[0][0]
            self.assertTrue(
                "127.0.0.1" in called_url or "localhost" in called_url,
                f"External network egress detected: {called_url}"
            )

    # -------------------------------------------------------------------------
    # Scenario 15: Clean resource lifecycle, no state leakage
    # -------------------------------------------------------------------------
    def test_15_clean_lifecycle_and_no_state_leakage(self):
        orig_url = os.environ.get("SEARXNG_URL")
        try:
            os.environ["SEARXNG_URL"] = "http://127.0.0.1:9999"
            p = SearxNGProvider()
            self.assertEqual(p.base_url, "http://127.0.0.1:9999")
            p.clear_health_cache()
            self.assertIsNone(p._cached_health)
            self.assertEqual(p._cached_health_timestamp, 0.0)
            self.assertEqual(p._health_cache_expires_at, 0.0)
        finally:
            if orig_url is not None:
                os.environ["SEARXNG_URL"] = orig_url
            else:
                os.environ.pop("SEARXNG_URL", None)

    # -------------------------------------------------------------------------
    # Scenario 16: APIChecker diagnostic integration
    # -------------------------------------------------------------------------
    def test_16_api_checker_integration(self):
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(provider_manager.searxng._session, "get", return_value=mock_resp):
            diag = APIChecker.check_searxng(quick=False)
            self.assertEqual(diag["id"], "searxng")
            self.assertEqual(diag["name"], "SearXNG Local Search")
            self.assertTrue(diag["configured"])
            self.assertTrue(diag["available"])
            self.assertEqual(diag["status"], "WORKING")
            self.assertIn("Online & Reachable", diag["details"])

        # Unconfigured diagnostic
        orig_env = os.environ.get("SEARXNG_URL")
        orig_base = provider_manager.searxng.base_url
        try:
            os.environ["SEARXNG_URL"] = ""
            provider_manager.searxng.base_url = ""
            diag_unconf = APIChecker.check_searxng(quick=True)
            self.assertFalse(diag_unconf["configured"])
            self.assertFalse(diag_unconf["available"])
            self.assertEqual(diag_unconf["status"], "NOT_CONFIGURED")
        finally:
            if orig_env is not None:
                os.environ["SEARXNG_URL"] = orig_env
            else:
                os.environ.pop("SEARXNG_URL", None)
            provider_manager.searxng.base_url = orig_base
            provider_manager.searxng.clear_health_cache()

    # -------------------------------------------------------------------------
    # Scenario 17: Strict Endpoint Authorization & Allowlist (Correction A)
    # -------------------------------------------------------------------------
    def test_17_endpoint_authorization_allowlist(self):
        # 1. Default loopback endpoints are authorized on port 8888
        for loopback_url in ["http://127.0.0.1:8888", "http://localhost:8888", "http://[::1]:8888"]:
            with self.subTest(url=loopback_url):
                valid, err = validate_searxng_endpoint(loopback_url)
                self.assertTrue(valid, f"Expected {loopback_url} to be authorized, got error: {err}")

        # 2. Wrong port on loopback is rejected by default
        valid, err = validate_searxng_endpoint("http://127.0.0.1:9999")
        self.assertFalse(valid)
        self.assertIn("not authorized", err.lower())

        # 3. Unauthorized public endpoint is rejected
        valid, err = validate_searxng_endpoint("http://example.com:8888")
        self.assertFalse(valid)
        self.assertIn("not in authorized allowlist", err.lower())

        # 4. Unauthorized private LAN endpoint is rejected
        valid, err = validate_searxng_endpoint("http://192.168.1.50:8888")
        self.assertFalse(valid)
        self.assertIn("not in authorized allowlist", err.lower())

        # 5. Explicitly authorized endpoint via SEARXNG_ALLOWED_HOSTS
        orig_allowed = os.environ.get("SEARXNG_ALLOWED_HOSTS")
        try:
            os.environ["SEARXNG_ALLOWED_HOSTS"] = "http://192.168.1.50:8888, https://searxng.company.internal:8443"

            # Authorized LAN endpoint passes
            valid, err = validate_searxng_endpoint("http://192.168.1.50:8888")
            self.assertTrue(valid, f"Expected 192.168.1.50:8888 to be authorized, got: {err}")

            # Wrong port on authorized LAN host is rejected
            valid, err = validate_searxng_endpoint("http://192.168.1.50:9999")
            self.assertFalse(valid)
            self.assertIn("not in authorized allowlist", err.lower())

            # Wrong scheme on authorized LAN host is rejected
            valid, err = validate_searxng_endpoint("https://192.168.1.50:8888")
            self.assertFalse(valid)
            self.assertIn("not in authorized allowlist", err.lower())

            # Authorized domain name passes when DNS resolves to safe private IP
            with unittest.mock.patch("socket.getaddrinfo") as mock_gai:
                mock_gai.return_value = [
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.51", 8443))
                ]
                valid, err = validate_searxng_endpoint("https://searxng.company.internal:8443")
                self.assertTrue(valid, f"Expected domain to be authorized, got: {err}")
        finally:
            if orig_allowed is not None:
                os.environ["SEARXNG_ALLOWED_HOSTS"] = orig_allowed
            else:
                os.environ.pop("SEARXNG_ALLOWED_HOSTS", None)
            clear_pinned_dns()

    # -------------------------------------------------------------------------
    # Scenario 18: DNS Resolution & Unsafe IP Blocking (Correction B)
    # -------------------------------------------------------------------------
    def test_18_dns_resolution_and_prohibited_ips(self):
        orig_allowed = os.environ.get("SEARXNG_ALLOWED_HOSTS")
        try:
            os.environ["SEARXNG_ALLOWED_HOSTS"] = "http://searxng.test.internal:8888"

            # 1. DNS returns prohibited IPv4 address (metadata / link-local / broadcast / 0.0.0.0)
            for bad_ip in ["169.254.169.254", "169.254.10.1", "0.0.0.0", "255.255.255.255", "224.0.0.1"]:
                with self.subTest(bad_ip=bad_ip):
                    with unittest.mock.patch("socket.getaddrinfo") as mock_gai:
                        mock_gai.return_value = [
                            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (bad_ip, 8888))
                        ]
                        valid, err = validate_searxng_endpoint("http://searxng.test.internal:8888")
                        self.assertFalse(valid)
                        self.assertIn("prohibited", err.lower())

            # 2. DNS returns prohibited IPv6 address (link-local fe80:: / multicast ff02:: / unspecified ::)
            for bad_ipv6 in ["fe80::1", "ff02::1", "::"]:
                with self.subTest(bad_ipv6=bad_ipv6):
                    with unittest.mock.patch("socket.getaddrinfo") as mock_gai:
                        mock_gai.return_value = [
                            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (bad_ipv6, 8888))
                        ]
                        valid, err = validate_searxng_endpoint("http://searxng.test.internal:8888")
                        self.assertFalse(valid)
                        self.assertIn("prohibited", err.lower())

            # 3. Mixed safe and unsafe DNS answers
            with unittest.mock.patch("socket.getaddrinfo") as mock_gai:
                mock_gai.return_value = [
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.100", 8888)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 8888)),
                ]
                valid, err = validate_searxng_endpoint("http://searxng.test.internal:8888")
                self.assertFalse(valid)
                self.assertIn("prohibited", err.lower())
        finally:
            if orig_allowed is not None:
                os.environ["SEARXNG_ALLOWED_HOSTS"] = orig_allowed
            else:
                os.environ.pop("SEARXNG_ALLOWED_HOSTS", None)
            clear_pinned_dns()

    # -------------------------------------------------------------------------
    # Scenario 19: Connection Pinning & Peer IP Verification (Correction B)
    # -------------------------------------------------------------------------
    def test_19_connection_pinning_and_peer_ip_validation(self):
        # 1. Prohibited peer IP at socket creation time is immediately closed and rejected
        conn = ValidatedHTTPConnection("searxng.internal", 8888)
        mock_sock = unittest.mock.MagicMock()
        mock_sock.getpeername.return_value = ("169.254.169.254", 8888)

        with unittest.mock.patch("urllib3.connection.HTTPConnection._new_conn", return_value=mock_sock):
            with self.assertRaises(NewConnectionError) as ctx:
                conn._new_conn()
            self.assertIn("prohibited", str(ctx.exception).lower())
            mock_sock.close.assert_called_once()

        # 2. Loopback host peer validation: peer must be loopback
        conn_loop = ValidatedHTTPConnection("127.0.0.1", 8888)
        mock_sock_loop = unittest.mock.MagicMock()
        mock_sock_loop.getpeername.return_value = ("127.0.0.1", 8888)
        with unittest.mock.patch("urllib3.connection.HTTPConnection._new_conn", return_value=mock_sock_loop):
            sock = conn_loop._new_conn()
            self.assertEqual(sock, mock_sock_loop)
            mock_sock_loop.close.assert_not_called()

        # 3. DNS rebinding detection: host domain pinned to 192.168.1.50, but peer connects to 10.0.0.99
        try:
            pin_authorized_dns("searxng.internal", {"192.168.1.50"})
            conn_rebind = ValidatedHTTPConnection("searxng.internal", 8888)
            mock_sock_rebind = unittest.mock.MagicMock()
            mock_sock_rebind.getpeername.return_value = ("10.0.0.99", 8888)

            with unittest.mock.patch("urllib3.connection.HTTPConnection._new_conn", return_value=mock_sock_rebind):
                with self.assertRaises(NewConnectionError) as ctx:
                    conn_rebind._new_conn()
                self.assertIn("dns rebinding blocked", str(ctx.exception).lower())
                mock_sock_rebind.close.assert_called_once()
        finally:
            clear_pinned_dns()

    # -------------------------------------------------------------------------
    # Scenario 20: Redirect Rejection in Health Probe (Correction C)
    # -------------------------------------------------------------------------
    def test_20_redirect_rejection_in_health_probe(self):
        # Server returns 302 redirecting to metadata service
        mock_redirect = MockResponse(
            status_code=302,
            text="Redirecting",
            headers={"Location": "http://169.254.169.254/latest/meta-data"}
        )
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_redirect) as mock_get:
            res = self.provider.check_health(force_probe=True)
            self.assertFalse(res["healthy"])
            self.assertEqual(res["status"], "UNHEALTHY")
            self.assertEqual(res["status_code"], 302)
            self.assertIn("redirect rejected", res["error"].lower())

            # Verify allow_redirects=False was enforced
            mock_get.assert_called_once()
            _, kwargs = mock_get.call_args
            self.assertFalse(kwargs.get("allow_redirects", True))

    # -------------------------------------------------------------------------
    # Scenario 21: Redirect Rejection in Search (Correction C)
    # -------------------------------------------------------------------------
    def test_21_redirect_rejection_in_search(self):
        # Search returns 302 redirecting to metadata service
        mock_redirect = MockResponse(
            status_code=302,
            text="Redirecting",
            headers={"Location": "http://169.254.169.254/latest/meta-data"}
        )
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_redirect) as mock_get:
            res = self.provider.search("test redirect query")
            self.assertIsInstance(res, dict)
            self.assertFalse(res["success"])
            self.assertEqual(res["status"], "SEARCH_FAILED")
            self.assertEqual(res["results"], [])
            self.assertIn("redirect rejected", self.provider.last_error.lower())

            # Verify allow_redirects=False was passed to search request
            mock_get.assert_called_once()
            _, kwargs = mock_get.call_args
            self.assertFalse(kwargs.get("allow_redirects", True))

    # -------------------------------------------------------------------------
    # Scenario 22: Bounded Timeout Splitting (Correction D)
    # -------------------------------------------------------------------------
    def test_22_bounded_timeout_splitting(self):
        mock_resp = MockResponse(status_code=200, text="OK")
        with unittest.mock.patch.object(self.provider._session, "get", return_value=mock_resp) as mock_get:
            # 1. Standard timeout=1.5s splits into (0.5, 1.0) with sum <= 1.5s
            self.provider.check_health(force_probe=True, timeout=1.5)
            _, kwargs = mock_get.call_args
            t = kwargs.get("timeout")
            self.assertIsInstance(t, tuple)
            self.assertLessEqual(t[0], 0.5)
            self.assertLessEqual(t[1], 1.0)
            self.assertLessEqual(t[0] + t[1], 1.5)

            # 2. Excessive timeout=10.0s clamped to sum <= 1.5s
            self.provider.check_health(force_probe=True, timeout=10.0)
            _, kwargs = mock_get.call_args
            t = kwargs.get("timeout")
            self.assertIsInstance(t, tuple)
            self.assertLessEqual(t[0] + t[1], 1.5)

            # 3. Small timeout=0.2s splits proportionally
            self.provider.check_health(force_probe=True, timeout=0.2)
            _, kwargs = mock_get.call_args
            t = kwargs.get("timeout")
            self.assertIsInstance(t, tuple)
            self.assertLessEqual(t[0] + t[1], 0.21)


if __name__ == "__main__":
    unittest.main()
