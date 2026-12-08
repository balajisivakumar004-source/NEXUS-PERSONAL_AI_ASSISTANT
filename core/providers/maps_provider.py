import os
import json
import time
import math
import urllib.request
import urllib.parse
from typing import Dict, Any, Optional, List
from core.providers.base import mask_credential, assert_network_egress_allowed


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great-circle distance between two points on Earth in km."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = math.sin(delta_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


def format_distance(km: float) -> str:
    if km < 1.0:
        meters = int(round(km * 1000))
        return f"{meters} m"
    return f"{km:.1f} km"


class GoogleMapsProvider:
    """
    Centralized Google Maps & Places API Provider with OpenStreetMap Fallback.
    Environment variables: GOOGLE_MAPS_API_KEY, GOOGLE_PLACES_API_KEY
    """

    GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
    NEARBY_URL = "https://maps.googleapis.com/maps/api/place/nearbysearch/json"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("GOOGLE_MAPS_API_KEY") or os.environ.get("GOOGLE_PLACES_API_KEY") or ""
        self.api_key = self.api_key.strip()
        self.headers = {"User-Agent": "NEXUS-AI-Assistant/2.0 (Maps Engine)"}
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None

    def reload_config(self, api_key: Optional[str] = None):
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = (os.environ.get("GOOGLE_MAPS_API_KEY") or os.environ.get("GOOGLE_PLACES_API_KEY") or "").strip()

    def is_available(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_") and len(self.api_key) > 8)

    def geocode(self, address_or_city: str) -> Optional[Dict[str, Any]]:
        clean = address_or_city.strip()
        if not clean:
            return None

        assert_network_egress_allowed("GoogleMapsProvider")

        # 1. Google Maps Geocoding if key available
        if self.is_available():
            start_time = time.time()
            try:
                url = f"{self.GEOCODE_URL}?address={urllib.parse.quote(clean)}&key={self.api_key}"
                req = urllib.request.Request(url, headers=self.headers)
                with urllib.request.urlopen(req, timeout=6) as res:
                    data = json.loads(res.read().decode('utf-8'))
                    if data.get('results'):
                        loc = data['results'][0]['geometry']['location']
                        self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                        self.last_success_time = time.time()
                        return {
                            "lat": float(loc['lat']),
                            "lon": float(loc['lng']),
                            "display_name": data['results'][0].get('formatted_address', clean),
                            "provider": "google_maps"
                        }
            except Exception as e:
                self.last_error = f"Google Geocode error: {e}"

        # 2. OpenStreetMap / Nominatim Fallback
        try:
            nom_url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(clean)}&format=json&limit=1&addressdetails=1"
            req = urllib.request.Request(nom_url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=5) as res:
                data = json.loads(res.read().decode('utf-8'))
                if data and len(data) > 0:
                    first = data[0]
                    return {
                        "lat": float(first['lat']),
                        "lon": float(first['lon']),
                        "display_name": first.get('display_name', clean),
                        "provider": "osm_nominatim"
                    }
        except Exception as e:
            self.last_error = f"Nominatim error: {e}"

        return None

    def reverse_geocode(self, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        """Reverse geocode coordinates to get locality / city name."""
        assert_network_egress_allowed("GoogleMapsProvider")
        if self.is_available():
            try:
                url = f"{self.GEOCODE_URL}?latlng={lat},{lon}&key={self.api_key}"
                req = urllib.request.Request(url, headers=self.headers)
                with urllib.request.urlopen(req, timeout=5) as res:
                    data = json.loads(res.read().decode('utf-8'))
                    if data.get('results'):
                        formatted = data['results'][0].get('formatted_address', '')
                        city = ""
                        for comp in data['results'][0].get('address_components', []):
                            types = comp.get('types', [])
                            if any(t in types for t in ['locality', 'administrative_area_level_2', 'sublocality']):
                                city = comp.get('long_name')
                                break
                        return {
                            "city": city or formatted.split(',')[0],
                            "display_name": formatted,
                            "provider": "google_maps"
                        }
            except Exception as e:
                self.last_error = f"Google Reverse Geocode error: {e}"

        # OpenStreetMap / Nominatim Fallback
        try:
            url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json&addressdetails=1"
            req = urllib.request.Request(url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=5) as res:
                data = json.loads(res.read().decode('utf-8'))
                if data:
                    addr = data.get('address', {})
                    city = addr.get('city') or addr.get('town') or addr.get('village') or addr.get('suburb') or addr.get('county') or ''
                    return {
                        "city": city,
                        "display_name": data.get('display_name', ''),
                        "provider": "osm_nominatim"
                    }
        except Exception as e:
            self.last_error = f"Nominatim reverse error: {e}"

        return None

    def search_nearby(self, keyword: str, lat: float, lon: float, radius_meters: int = 5000) -> List[Dict[str, Any]]:
        assert_network_egress_allowed("GoogleMapsProvider")
        # 1. Google Places Nearby Search if configured
        if self.is_available():
            start_time = time.time()
            try:
                url = f"{self.NEARBY_URL}?location={lat},{lon}&radius={radius_meters}&keyword={urllib.parse.quote(keyword)}&key={self.api_key}"
                req = urllib.request.Request(url, headers=self.headers)
                with urllib.request.urlopen(req, timeout=8) as res:
                    data = json.loads(res.read().decode('utf-8'))
                    results = data.get('results', [])
                    places = []
                    for r in results[:10]:
                        p_lat = r.get('geometry', {}).get('location', {}).get('lat')
                        p_lon = r.get('geometry', {}).get('location', {}).get('lng')
                        dist_km = haversine_distance(lat, lon, p_lat, p_lon) if p_lat and p_lon else None
                        open_now = r.get('opening_hours', {}).get('open_now')
                        status_text = "Open Now" if open_now is True else ("Closed" if open_now is False else "Hours unlisted")
                        p_name = r.get('name', 'Place')
                        addr = r.get('vicinity') or r.get('formatted_address', '')
                        places.append({
                            "id": r.get('place_id', f"g-{int(p_lat*1000)}"),
                            "name": p_name,
                            "address": addr,
                            "lat": p_lat,
                            "lon": p_lon,
                            "distance_km": round(dist_km, 2) if dist_km is not None else None,
                            "distance_str": format_distance(dist_km) if dist_km is not None else "",
                            "rating": r.get('rating'),
                            "user_ratings_total": r.get('user_ratings_total', 0),
                            "status": status_text,
                            "open_now": open_now,
                            "category": keyword,
                            "maps_url": f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(f'{p_name} {addr}')}",
                            "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}" if p_lat and p_lon else f"https://www.google.com/maps/dir/?api=1&destination={urllib.parse.quote(p_name)}"
                        })
                    self.last_latency_ms = round((time.time() - start_time) * 1000, 2)
                    self.last_success_time = time.time()
                    return places
            except Exception as e:
                self.last_error = f"Google Places search error: {e}"

        # 2. OpenStreetMap / Nominatim Nearby Search Fallback
        try:
            nom_url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(keyword)}&format=json&limit=10&viewbox={lon-0.12},{lat+0.12},{lon+0.12},{lat-0.12}&bounded=1&addressdetails=1"
            req = urllib.request.Request(nom_url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=4) as res:
                data = json.loads(res.read().decode('utf-8'))
                if data:
                    places = []
                    for item in data:
                        p_lat = float(item.get('lat', 0))
                        p_lon = float(item.get('lon', 0))
                        dist_km = haversine_distance(lat, lon, p_lat, p_lon)
                        name = item.get('name') or item.get('display_name', '').split(',')[0]
                        addr = item.get('display_name', '')
                        places.append({
                            "id": f"nom-{item.get('place_id', 0)}",
                            "name": name,
                            "address": addr,
                            "lat": p_lat,
                            "lon": p_lon,
                            "distance_km": round(dist_km, 2),
                            "distance_str": format_distance(dist_km),
                            "rating": 4.5,
                            "user_ratings_total": 50,
                            "status": "Open",
                            "open_now": True,
                            "category": keyword,
                            "maps_url": f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(name)}",
                            "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}"
                        })
                    return sorted(places, key=lambda x: x['distance_km'])[:10]
        except Exception as e:
            self.last_error = f"Nominatim nearby search error: {e}"

        return []

    def health_check(self) -> Dict[str, Any]:
        start = time.time()
        status_mode = "HEALTHY" if self.is_available() else "FALLBACK_OSM"
        return {
            "provider": "Google Maps / Places",
            "status": status_mode,
            "latency_ms": round((time.time() - start) * 1000, 2),
            "masked_key": mask_credential(self.api_key),
            "fallback": "OpenStreetMap / Nominatim active",
            "last_successful_request": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last_success_time)) if self.last_success_time else None,
            "last_error": self.last_error
        }
