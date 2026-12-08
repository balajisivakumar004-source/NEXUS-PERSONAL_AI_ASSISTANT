import os
import json
import math
import time
import tempfile
import threading
from typing import Dict, Any, Optional

_DEFAULT_LOCATION_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'location_state.json'))
LOCATION_FILE = _DEFAULT_LOCATION_FILE
_TEST_TEMP_LOCATION_FILE: Optional[str] = None

VALID_LOCATION_SOURCES = {
    "browser-geolocation",
    "saved-location",
    "manual-location"
}


def get_location_file() -> str:
    """Resolves the active location state file path with strict test-mode isolation."""
    from core.config.test_isolation import resolve_path_for_mode
    return str(
        resolve_path_for_mode(
            LOCATION_FILE,
            "location.json",
            "NEXUS_LOCATION_FILE",
            auxiliary_suffixes=(".tmp",),
        )
    )


def validate_coordinates(latitude: Any, longitude: Any) -> tuple[float, float]:
    """Validates that latitude/longitude are finite non-boolean numbers within geographic bounds."""
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValueError("Invalid coordinates: boolean values are not permitted.")
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (ValueError, TypeError):
        raise ValueError(f"Invalid coordinates: lat={latitude}, lon={longitude}")
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Invalid coordinates: latitude and longitude must be finite numbers.")
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Invalid latitude {lat}: must be between -90 and 90.")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Invalid longitude {lon}: must be between -180 and 180.")
    return lat, lon


class LocationService:
    """
    Unified NEXUS Location Service.
    Single source of truth for user location across Chat, Weather, Maps, and Home.
    Strictly enforces verified location sources and rejects guesses, search inferences, or unknown origins.
    """

    def __init__(self, maps_service: Optional[Any] = None):
        self._lock = threading.Lock()
        self._current_location: Optional[Dict[str, Any]] = None
        self._maps_service = maps_service
        self._load_saved_location()

    def _get_maps_service(self) -> Optional[Any]:
        """Resolves maps and places service instance (injected or canonical singleton)."""
        if self._maps_service is not None:
            return self._maps_service
        try:
            from core.maps_places_service import maps_places_service
            return maps_places_service
        except Exception:
            return None

    def _normalize_source(self, source: Optional[str]) -> str:
        if not source:
            return "unknown"
        s = source.strip().lower()
        if s in ["browser-geolocation", "browser_gps", "gps", "browser", "geolocation"]:
            return "browser-geolocation"
        if s in ["saved-location", "saved", "cache", "localstorage"]:
            return "saved-location"
        if s in ["manual-location", "manual", "user"]:
            return "manual-location"
        return "unknown"

    def is_verified_source(self, source: Optional[str]) -> bool:
        norm = self._normalize_source(source)
        return norm in VALID_LOCATION_SOURCES

    def _load_saved_location(self):
        loc_file = get_location_file()
        try:
            if os.path.exists(loc_file):
                with open(loc_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if (
                        isinstance(data, dict)
                        and data.get("latitude") is not None
                        and data.get("longitude") is not None
                        and self.is_verified_source(data.get("source"))
                    ):
                        lat, lon = validate_coordinates(data.get("latitude"), data.get("longitude"))
                        data["latitude"] = lat
                        data["longitude"] = lon
                        data["source"] = self._normalize_source(data.get("source"))
                        self._current_location = data
                    else:
                        self._current_location = None
        except Exception as e:
            print(f"[LocationService] Error loading saved location: {e}")
            self._current_location = None

    def _save_to_disk(self):
        loc_file = get_location_file()
        try:
            os.makedirs(os.path.dirname(loc_file), exist_ok=True)
            if self._current_location is not None:
                with open(loc_file, 'w', encoding='utf-8') as f:
                    json.dump(self._current_location, f, indent=2)
            elif os.path.exists(loc_file):
                try:
                    os.remove(loc_file)
                except Exception:
                    pass
        except Exception as e:
            print(f"[LocationService] Error persisting location state: {e}")

    def get_current_location(self) -> Optional[Dict[str, Any]]:
        """
        Returns the verified shared NEXUS location object or None if unavailable / unverified.
        """
        with self._lock:
            if not self._current_location:
                return None
            src = self._normalize_source(self._current_location.get("source"))
            if src not in VALID_LOCATION_SOURCES:
                return None
            return dict(self._current_location)

    def has_valid_location(self) -> bool:
        """
        Checks if a verified, non-invented location is available.
        """
        with self._lock:
            if not self._current_location:
                return False
            lat = self._current_location.get("latitude")
            lon = self._current_location.get("longitude")
            src = self._normalize_source(self._current_location.get("source"))
            return lat is not None and lon is not None and src in VALID_LOCATION_SOURCES

    def update_location(
        self,
        latitude: float,
        longitude: float,
        source: str = "browser-geolocation",
        name: Optional[str] = None,
        city: Optional[str] = None,
        region: Optional[str] = None,
        country: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Updates the shared location with real coordinates from a verified source.
        Rejects unverified or inferred sources.
        """
        norm_source = self._normalize_source(source)
        if norm_source not in VALID_LOCATION_SOURCES:
            raise ValueError(f"Invalid location source '{source}'. Allowed: {VALID_LOCATION_SOURCES}")

        lat, lon = validate_coordinates(latitude, longitude)

        # Reverse geocode if city/region/name not provided
        if not city or not region or not name:
            geo_city = ""
            geo_state = ""
            geo_country = ""
            geo = None
            try:
                maps_svc = self._get_maps_service()
                if maps_svc:
                    geo = maps_svc.reverse_geocode(lat, lon)
                    if geo:
                        geo_city = geo.get("city") or geo.get("district") or ""
                        geo_state = geo.get("state") or geo.get("region") or ""
                        geo_country = geo.get("country") or ""

                if not city:
                    city = geo_city or "Current Area"
                if not region:
                    region = geo_state
                if not country:
                    country = geo_country
                if not name:
                    parts = [p for p in [city, region, country] if p and p not in ("Local Area", "Current Area")]
                    formatted = geo.get("formatted_address") if isinstance(geo, dict) else ""
                    name = ", ".join(parts) if parts else (formatted or "Current Area")
            except Exception as e:
                print(f"[LocationService] Reverse geocode note: {e}")
                if not name:
                    name = "Current Area"
                if not city:
                    city = "Current Area"
                if not region:
                    region = ""
                if not country:
                    country = ""

        location_obj = {
            "latitude": lat,
            "longitude": lon,
            "city": city or "Current Area",
            "region": region or "",
            "country": country or "",
            "name": name or "Current Area",
            "source": norm_source,
            "timestamp": int(time.time() * 1000)
        }

        with self._lock:
            self._current_location = location_obj
            self._save_to_disk()

        print(f"[NEXUS WEATHER] location source={norm_source}")
        print(f"[NEXUS WEATHER] resolved={location_obj['city']}")
        return dict(location_obj)

    def set_manual_location(self, query: str) -> Optional[Dict[str, Any]]:
        """
        Geocodes a manual user location query (e.g. 'Coimbatore' or 'Chennai') and updates state as manual-location.
        """
        clean_query = (query or "").strip()
        if not clean_query:
            return None

        maps_svc = self._get_maps_service()
        if maps_svc:
            try:
                geo = maps_svc.geocode_city_or_address(clean_query)
                if geo and "lat" in geo and "lon" in geo:
                    return self.update_location(
                        latitude=geo["lat"],
                        longitude=geo["lon"],
                        source="manual-location",
                        name=geo.get("display_name", clean_query),
                        city=geo.get("city") or clean_query,
                        region=geo.get("state") or "",
                        country=geo.get("country") or ""
                    )
            except Exception as e:
                print(f"[LocationService] Geocoding manual location error: {e}")

        return None

    def clear_location(self):
        """
        Clears location state (for permission denial / resets).
        """
        loc_file = get_location_file()
        with self._lock:
            self._current_location = None
            if os.path.exists(loc_file):
                try:
                    os.remove(loc_file)
                except Exception:
                    pass
        print("[NEXUS WEATHER] location unavailable — aborting local weather request")


location_service = LocationService()
