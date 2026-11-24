"""
Unit and multi-process regression suite for Original Roadmap Phase 2, Step 2.3:
Circular Import Decoupling (Location, UltronCore).

Verifies:
1. Fresh-process multi-order import independence across both decoupled chains.
2. LocationService singleton identity, cache preservation, and maps service injection.
3. MapsPlacesService key resolution without importing core.providers.
4. QueryOptimizer weather query enrichment without importing core.location_service.
5. UltronCore conversation history restoration via injected history provider.
6. server.server engine getter/setter injection hooks.
"""

import os
import sys
import json
import unittest
import subprocess
from unittest.mock import MagicMock, patch

# Ensure repo root is on sys.path
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class TestMultiOrderImportIndependence(unittest.TestCase):
    """Verifies that modules across both circular chains can be imported in any order in fresh processes."""

    PERMUTATIONS = [
        # Chain A: Location / Maps / Providers / QueryOptimizer
        ["core.location_service", "core.maps_places_service"],
        ["core.maps_places_service", "core.location_service"],
        ["core.providers", "core.maps_places_service", "core.location_service"],
        ["core.location_service", "core.providers", "core.research.query_optimizer"],
        ["core.research.query_optimizer", "core.location_service"],
        ["core.providers.search_router", "core.location_service", "core.maps_places_service"],
        ["core.maps_places_service", "core.providers.search_router"],
        ["core.location_service", "core.providers.manager"],
        # Chain B: UltronCore / Server Monolith / SyncManager
        ["core.ultron_core"],
        ["core.ultron_core", "server.server"],
        ["server.server", "core.ultron_core"],
        ["server.sync_manager", "core.ultron_core"],
        ["core.ultron_core", "server.sync_manager"],
        ["server", "core.ultron_core"],
        ["core.ultron_core", "server"],
    ]

    def test_subprocess_import_permutations(self):
        """Run each import permutation in a totally isolated, fresh Python subprocess."""
        for seq in self.PERMUTATIONS:
            imports_code = "; ".join([f"import {mod}" for mod in seq])
            script = (
                f"import sys; sys.path.insert(0, r'{REPO_ROOT}'); "
                f"{imports_code}; "
                f"print('IMPORT_OK')"
            )
            proc = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True,
                text=True,
                timeout=15
            )
            self.assertEqual(
                proc.returncode, 0,
                f"Import sequence {seq} failed with returncode {proc.returncode}.\n"
                f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
            )
            self.assertIn("IMPORT_OK", proc.stdout)


class TestLocationMapsDecoupling(unittest.TestCase):
    """Verifies LocationService and MapsPlacesService decoupling and cache preservation."""

    def test_location_service_singleton_identity(self):
        """Verify the canonical location_service singleton exists and retains type identity."""
        from core.location_service import location_service, LocationService
        self.assertIsInstance(location_service, LocationService)

    def test_location_service_injected_maps_service(self):
        """Verify LocationService accepts an injected maps service and delegates to it."""
        from core.location_service import LocationService

        mock_maps = MagicMock()
        mock_maps.reverse_geocode.return_value = {
            "city": "InjectedCity",
            "state": "InjectedState",
            "country": "InjectedCountry"
        }
        mock_maps.geocode_city_or_address.return_value = {
            "lat": 12.34,
            "lon": 56.78,
            "city": "GeocodedCity",
            "state": "GeocodedState",
            "country": "GeocodedCountry",
            "display_name": "GeocodedCity, InjectedState"
        }

        loc_svc = LocationService(maps_service=mock_maps)
        # Test reverse geocoding via update_location
        res = loc_svc.update_location(12.34, 56.78, source="manual-location")
        self.assertEqual(res.get("city"), "InjectedCity")
        mock_maps.reverse_geocode.assert_called_once_with(12.34, 56.78)

        # Test geocoding via set_manual_location
        res_addr = loc_svc.set_manual_location("InjectedCity")
        self.assertEqual(res_addr.get("city"), "GeocodedCity")
        mock_maps.geocode_city_or_address.assert_called_once_with("InjectedCity")

    def test_maps_places_service_key_resolution_without_providers(self):
        """Verify MapsPlacesService resolves API keys from constructor and env without importing providers."""
        from core.maps_places_service import MapsPlacesService

        # 1. Injected keys
        svc_injected = MapsPlacesService(google_api_key="g_injected", serper_api_key="s_injected")
        self.assertEqual(svc_injected.get_google_api_key(), "g_injected")
        self.assertEqual(svc_injected.get_serper_api_key(), "s_injected")

        # 2. Environment keys
        with patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "g_env_test", "SERPER_API_KEY": "s_env_test"}):
            svc_env = MapsPlacesService()
            self.assertEqual(svc_env.get_google_api_key(), "g_env_test")
            self.assertEqual(svc_env.get_serper_api_key(), "s_env_test")

    def test_maps_places_cache_preservation(self):
        """Verify geocode cache hits on repeat calls without throwing away instance caches."""
        from core.maps_places_service import MapsPlacesService

        svc = MapsPlacesService()
        svc._geocode_cache["testcity"] = {"lat": 10.0, "lon": 20.0, "city": "TestCity"}
        res = svc.geocode_city_or_address("testcity")
        self.assertEqual(res["lat"], 10.0)
        self.assertEqual(res["city"], "TestCity")


class TestQueryOptimizerLocationDecoupling(unittest.TestCase):
    """Verifies QueryOptimizer location resolution without inline module imports."""

    def test_weather_query_enrichment_with_injected_resolver(self):
        """Verify weather query is enriched using an injected location resolver."""
        from core.research.query_optimizer import QueryOptimizer

        def mock_resolver():
            return {"city": "Coimbatore", "state": "Tamil Nadu"}

        query, intent, _ = QueryOptimizer.optimize_query(
            "what is the weather today",
            location_resolver=mock_resolver
        )
        self.assertIn("in coimbatore", query.lower())

    def test_weather_query_enrichment_with_direct_location_dict(self):
        """Verify weather query is enriched using a direct current_location dict."""
        from core.research.query_optimizer import QueryOptimizer

        query, intent, _ = QueryOptimizer.optimize_query(
            "temperature forecast",
            current_location={"city": "Salem", "country": "India"}
        )
        self.assertIn("in salem", query.lower())

    def test_weather_query_retains_explicit_city(self):
        """Verify weather query that already names a city is not overwritten."""
        from core.research.query_optimizer import QueryOptimizer

        query, intent, _ = QueryOptimizer.optimize_query(
            "weather in Mumbai today",
            current_location={"city": "Salem"}
        )
        self.assertIn("mumbai", query.lower())
        self.assertNotIn("salem", query.lower())


class TestUltronCoreDependencyInjection(unittest.TestCase):
    """Verifies UltronCore history restoration via dependency injection."""

    def test_ultron_core_injected_history_provider(self):
        """Verify UltronCore restores history from an injected history provider."""
        from core.ultron_core import UltronCore
        from ai.conversation_memory import conversation_memory

        mock_sync = MagicMock()
        mock_sync.get_session_history.return_value = [
            {"role": "user", "content": "Previous question"},
            {"role": "assistant", "content": "Previous answer"}
        ]

        engine = UltronCore(history_provider=mock_sync)

        # Clear memory for a unique test session to force history restoration
        test_session = "test_di_session_12345"
        conversation_memory.clear(test_session)

        # Process a simple math query to exercise history restoration without model API calls
        res = engine.process_message(
            "2 + 2",
            conversation_id=test_session
        )
        self.assertIn("4", res.get("reply", ""))

        mock_sync.get_session_history.assert_called_with(test_session)
        # Verify history was restored into conversation memory
        history = conversation_memory.get_history(test_session)
        self.assertTrue(any(m.get("content") == "Previous question" for m in history))

        # Cleanup memory
        conversation_memory.clear(test_session)

    def test_server_engine_getter_and_setter(self):
        """Verify server.py get_ultron_core_engine and set_ultron_core_engine hooks."""
        import server.server as srv

        orig_engine = srv._engine_instance
        try:
            mock_engine = MagicMock()
            srv.set_ultron_core_engine(mock_engine)
            self.assertIs(srv.get_ultron_core_engine(), mock_engine)
        finally:
            srv.set_ultron_core_engine(orig_engine)


if __name__ == "__main__":
    unittest.main()
