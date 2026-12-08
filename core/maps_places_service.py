import os
import sys
import re
import math
import json
import urllib.request
import urllib.parse
from typing import List, Dict, Any, Optional, Tuple

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great-circle distance between two points on the Earth in kilometers."""
    r = 6371.0  # Earth radius in kilometers
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c

def format_distance(km: float) -> str:
    if km < 1.0:
        meters = int(round(km * 1000))
        return f"{meters} m"
    return f"{km:.1f} km"

CATEGORY_SEARCH_SYNONYMS = {
    "supermarket": ["supermarket", "super market", "supermarkets", "grocery stores", "provision stores", "departmental stores", "maligai store"],
    "cafe": ["tea stall", "coffee shop", "cafe", "coffee", "cafeteria", "bakery"],
    "hospital": ["hospital", "clinic", "health centre", "nursing home", "medical centre"],
    "temple": ["temple", "kovil", "mandir", "place of worship", "church", "mosque", "shrine"],
    "restaurant": ["restaurant", "hotel", "food court", "mess", "dining", "eatery", "biryani"],
    "pharmacy": ["pharmacy", "medical shop", "chemist", "drug store", "medicines"],
    "petrol pump": ["petrol pump", "fuel station", "gas station", "petrol bunk"],
    "ATM": ["ATM", "cash machine", "bank ATM"],
    "bank": ["bank", "ATM"],
    "hotel": ["hotel", "resort", "lodge", "guest house", "stay"],
    "mall": ["shopping mall", "mall", "shopping center"],
    "bakery": ["bakery", "cake shop", "pastry shop", "sweets"],
    "shop": ["shop", "store", "market"],
    "place": ["tourist attraction", "point of interest", "places to visit", "park", "temple"]
}

INVALID_EXPLICIT_LOCATIONS = {
    "by", "near by", "nearby", "me", "near me", "here", "us", "around us",
    "close by", "around here", "around", "close", "my area", "town",
    "neighborhood", "my place", "my city", "this location", "our location", "our area",
    "current area", "local area"
}

_FOREIGN_COUNTRY_RE = re.compile(
    r"\b(?:mexico|m[eé]xico|sonora|cajeme|obreg[oó]n|united states|usa|canada|spain|espa[nñ]a|verapaz|cemetery|uk|united kingdom|australia|philippines|germany|france)\b",
    re.IGNORECASE,
)

_INDIAN_CONTEXT_RE = re.compile(
    r"\b(?:india|tamil\s+nadu|vandavasi|chennai|tiruvannamalai|karnataka|bengaluru|bangalore|salem|coimbatore|delhi|mumbai|attur|kerala|telangana|hyderabad|andhra\s+pradesh|maharashtra|pune|gujarat|rajasthan|west\s+bengal|kolkata|uttar\s+pradesh|madhya\s+pradesh|bihar|odisha|punjab|haryana|assam|goa|jharkhand|chhattisgarh|uttarakhand|himachal\s+pradesh|chandigarh|puducherry|thoothukudi|pudukkottai)\b",
    re.IGNORECASE,
)

_EXPLICIT_FOREIGN_QUERY_RE = re.compile(
    r"\b(?:usa|united states|uk|united kingdom|england|oregon|indiana|california|texas|new york|canada|ontario|australia|sydney|melbourne|london|paris|france|germany|berlin|spain|japan|tokyo|singapore|uae|dubai)\b",
    re.IGNORECASE,
)


def _rank_nominatim_candidates(candidates: List[Dict[str, Any]], query: str) -> Dict[str, Any]:
    """Deterministically rank Nominatim candidates, preferring Indian viewbox city/town matches unless foreign."""
    if len(candidates) == 1:
        return candidates[0]

    explicit_foreign = bool(_EXPLICIT_FOREIGN_QUERY_RE.search(query))
    preferred_types = {"city", "town", "municipality", "administrative", "suburb", "village", "county", "state_district"}

    def _score(idx_item: tuple[int, Dict[str, Any]]) -> tuple[int, int, float, int]:
        idx, item = idx_item
        addr = item.get("address") or {}
        country_code = str(addr.get("country_code", "")).strip().lower()
        display = str(item.get("display_name", ""))
        if country_code:
            in_india = (country_code == "in")
        else:
            in_india = bool(re.search(r"\bindia\b", display, re.IGNORECASE))
        try:
            lat_v = float(item.get("lat", 0.0))
            lon_v = float(item.get("lon", 0.0))
            in_viewbox = (6.5 <= lat_v <= 35.5) and (68.1 <= lon_v <= 97.4)
        except (ValueError, TypeError):
            in_viewbox = False

        addresstype = str(item.get("addresstype", "")).lower()
        osm_type = str(item.get("type", "")).lower()
        is_settlement = 1 if (addresstype in preferred_types or osm_type in preferred_types) else 0
        india_bonus = 0 if explicit_foreign else (1 if (in_india or in_viewbox) else 0)
        try:
            importance = float(item.get("importance", 0.0))
        except (ValueError, TypeError):
            importance = 0.0
        return (india_bonus, is_settlement, importance, -idx)

    best = max(enumerate(candidates), key=_score)
    return best[1]

class MapsPlacesService:
    def __init__(self, google_api_key: Optional[str] = None, serper_api_key: Optional[str] = None):
        self.headers = {
            'User-Agent': 'NEXUS-AI-Assistant/2.0 (Windows NT 10.0; Win64; x64)'
        }
        self._geocode_cache = {}
        self._reverse_cache = {}
        self._google_api_key = google_api_key
        self._serper_api_key = serper_api_key

    def get_google_api_key(self) -> str:
        if self._google_api_key:
            return self._google_api_key
        key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
        if key:
            return key
        # Safe fallback: check sys.modules for loaded provider_manager without triggering circular import
        prov_mod = sys.modules.get("core.providers") or sys.modules.get("core.providers.manager")
        if prov_mod:
            pm = getattr(prov_mod, "provider_manager", None)
            if pm and hasattr(pm, "maps") and pm.maps.api_key:
                return pm.maps.api_key
        return ""

    def get_serper_api_key(self) -> str:
        if self._serper_api_key:
            return self._serper_api_key
        key = os.environ.get("SERPER_API_KEY", "")
        if key:
            return key
        # Safe fallback: check sys.modules for loaded provider_manager without triggering circular import
        prov_mod = sys.modules.get("core.providers") or sys.modules.get("core.providers.manager")
        if prov_mod:
            pm = getattr(prov_mod, "provider_manager", None)
            if pm and hasattr(pm, "serper") and pm.serper.api_key:
                return pm.serper.api_key
        return ""

    def geocode_city_or_address(self, query: str) -> Optional[Dict[str, Any]]:
        """Geocode a city or address name to latitude and longitude using Google, Serper, or Nominatim."""
        clean_query = query.strip()
        if not clean_query or clean_query.lower() in INVALID_EXPLICIT_LOCATIONS:
            return None

        cache_key = clean_query.lower()
        if cache_key in self._geocode_cache:
            return self._geocode_cache[cache_key]

        # 1. Try Google Geocoding if API key available
        g_key = self.get_google_api_key()
        if g_key:
            try:
                import requests
                url = f"https://maps.googleapis.com/maps/api/geocode/json?address={urllib.parse.quote(clean_query)}&key={g_key}"
                res = requests.get(url, headers=self.headers, timeout=2.5)
                if res.status_code == 200:
                    data = res.json()
                    if data.get('results'):
                        loc = data['results'][0]['geometry']['location']
                        formatted = data['results'][0].get('formatted_address', clean_query)
                        res_obj = {
                            "lat": float(loc['lat']),
                            "lon": float(loc['lng']),
                            "display_name": formatted
                        }
                        self._geocode_cache[cache_key] = res_obj
                        return res_obj
            except Exception:
                pass

        # 2. Nominatim OpenStreetMap Geocoding
        try:
            import requests
            url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(clean_query)}&format=json&limit=3&addressdetails=1&viewbox=68.1,35.5,97.4,6.5&bounded=0"
            res = requests.get(url, headers=self.headers, timeout=2.0)
            if res.status_code == 200:
                data = res.json()
                if data and len(data) > 0:
                    first = _rank_nominatim_candidates(data, clean_query)
                    addresstype = str(first.get('addresstype', '')).lower()
                    osm_type = str(first.get('type', '')).lower()
                    osm_class = str(first.get('class', '')).lower()
                    is_country = (
                        addresstype == 'country'
                        or osm_type == 'country'
                        or (osm_class == 'boundary' and addresstype == 'country')
                        or (len(clean_query) == 2 and addresstype == 'country')
                    )
                    res_obj = {
                        "lat": float(first['lat']),
                        "lon": float(first['lon']),
                        "display_name": first.get('display_name', clean_query),
                        "addresstype": addresstype,
                        "is_country": is_country
                    }
                    self._geocode_cache[cache_key] = res_obj
                    return res_obj
        except Exception:
            pass

        return None

    def reverse_geocode(self, lat: float, lon: float) -> Dict[str, Any]:
        """
        Reverse geocode coordinates to obtain:
        latitude, longitude, city, district, state, country, formatted_address
        """
        cache_key = f"{lat:.3f},{lon:.3f}"
        if cache_key in self._reverse_cache:
            return dict(self._reverse_cache[cache_key])

        result = {
            "latitude": float(lat),
            "longitude": float(lon),
            "city": "Local Area",
            "district": "",
            "state": "",
            "country": "India",
            "formatted_address": f"{lat:.4f}, {lon:.4f}"
        }

        # 1. Try Google Reverse Geocoding if API key available
        g_key = self.get_google_api_key()
        if g_key:
            try:
                import requests
                url = f"https://maps.googleapis.com/maps/api/geocode/json?latlng={lat},{lon}&key={g_key}"
                res = requests.get(url, headers=self.headers, timeout=2.5)
                if res.status_code == 200:
                    data = res.json()
                    if data.get('results'):
                        formatted = data['results'][0].get('formatted_address', '')
                        result["formatted_address"] = formatted
                        for comp in data['results'][0].get('address_components', []):
                            types = comp.get('types', [])
                            if any(t in types for t in ['locality', 'sublocality', 'administrative_area_level_2']):
                                if not result["city"] or result["city"] == "Local Area":
                                    result["city"] = comp.get('long_name')
                            if 'administrative_area_level_2' in types:
                                result["district"] = comp.get('long_name')
                            if 'administrative_area_level_1' in types:
                                result["state"] = comp.get('long_name')
                            if 'country' in types:
                                result["country"] = comp.get('long_name')
                        self._reverse_cache[cache_key] = result
                        return result
            except Exception:
                pass

        # 2. Nominatim OpenStreetMap Reverse Geocoding
        try:
            import requests
            url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json&addressdetails=1"
            res = requests.get(url, headers=self.headers, timeout=2.0)
            if res.status_code == 200:
                data = res.json()
                if data:
                    addr = data.get('address', {})
                    city = (addr.get('town') or addr.get('city') or addr.get('village') or 
                            addr.get('suburb') or addr.get('municipality') or addr.get('county') or 'Local Area')
                    district = addr.get('state_district') or addr.get('district') or addr.get('county') or ''
                    state = addr.get('state') or addr.get('region') or ''
                    country = addr.get('country') or 'India'
                    formatted = data.get('display_name', f"{lat:.4f}, {lon:.4f}")

                    result["city"] = city
                    result["district"] = district
                    result["state"] = state
                    result["country"] = country
                    result["formatted_address"] = formatted
                    self._reverse_cache[cache_key] = result
                    return result
        except Exception:
            pass

        self._reverse_cache[cache_key] = result
        return result

    def search_places_serper(self, query_term: str, lat: float, lon: float, location_str: Optional[str] = None) -> List[Dict[str, Any]]:
        """Search nearby places using Serper Places API."""
        serper_key = self.get_serper_api_key()
        if not serper_key:
            return []

        try:
            import requests
            url = "https://google.serper.dev/places"
            headers = {
                'X-API-KEY': serper_key,
                'Content-Type': 'application/json'
            }
            payload = {
                "gl": "in",
                "hl": "en"
            }
            if location_str:
                payload["q"] = f"{query_term} in {location_str}"
                payload["location"] = f"{location_str}, India" if "india" not in location_str.lower() else location_str
            else:
                payload["q"] = f"{query_term} near {lat},{lon}"

            res = requests.post(url, headers=headers, json=payload, timeout=3.5)
            if res.status_code != 200:
                return []
            data = res.json()
            raw_places = data.get("places", [])
            places = []
            for p in raw_places:
                p_title = p.get('title')
                if not p_title:
                    continue
                p_lat = p.get('latitude')
                p_lon = p.get('longitude')
                dist_km = haversine_distance(lat, lon, float(p_lat), float(p_lon)) if (p_lat is not None and p_lon is not None) else None
                addr = p.get('address') or ''
                
                places.append({
                    "id": f"serper-{p.get('cid', abs(hash(p_title)) % 1000000)}",
                    "name": p_title,
                    "address": addr,
                    "lat": float(p_lat) if p_lat is not None else None,
                    "lon": float(p_lon) if p_lon is not None else None,
                    "distance_km": round(dist_km, 2) if dist_km is not None else None,
                    "distance_str": format_distance(dist_km) if dist_km is not None else "",
                    "rating": float(p.get('rating', 4.5)),
                    "user_ratings_total": int(p.get('ratingCount', 20)),
                    "status": "Open",
                    "open_now": True,
                    "category": query_term,
                    "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(p_title)}",
                    "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/dir/?api=1&destination={urllib.parse.quote(p_title)}"
                })
            return places
        except Exception:
            return []

    def search_places_google(self, keyword: str, lat: float, lon: float, radius_meters: int = 5000) -> List[Dict[str, Any]]:
        """Search nearby places using Google Places Nearby Search API."""
        g_key = self.get_google_api_key()
        if not g_key:
            return []

        try:
            url = (
                f"https://maps.googleapis.com/maps/api/place/nearbysearch/json"
                f"?location={lat},{lon}&radius={radius_meters}&keyword={urllib.parse.quote(keyword)}&key={g_key}"
            )
            req = urllib.request.Request(url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=3.5) as res:
                data = json.loads(res.read().decode('utf-8'))
                results = data.get('results', [])
                places = []
                for r in results[:10]:
                    p_lat = r.get('geometry', {}).get('location', {}).get('lat')
                    p_lon = r.get('geometry', {}).get('location', {}).get('lng')
                    dist_km = haversine_distance(lat, lon, p_lat, p_lon) if (p_lat is not None and p_lon is not None) else None
                    
                    open_now = r.get('opening_hours', {}).get('open_now')
                    status_text = "Open Now" if open_now is True else ("Closed" if open_now is False else "Hours unlisted")

                    place_name = r.get('name', 'Place')
                    addr = r.get('vicinity') or r.get('formatted_address', '')
                    
                    places.append({
                        "id": r.get('place_id', f"g-{int(p_lat*1000) if p_lat is not None else 0}"),
                        "name": place_name,
                        "address": addr,
                        "lat": p_lat,
                        "lon": p_lon,
                        "distance_km": round(dist_km, 2) if dist_km is not None else None,
                        "distance_str": format_distance(dist_km) if dist_km is not None else "",
                        "rating": float(r.get('rating', 4.5)),
                        "user_ratings_total": int(r.get('user_ratings_total', 20)),
                        "status": status_text,
                        "open_now": open_now,
                        "category": keyword,
                        "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(place_name)}",
                        "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/dir/?api=1&destination={urllib.parse.quote(place_name)}"
                    })
                return places
        except Exception:
            return []

    def search_places_osm(self, query: str, lat: float, lon: float, radius_km: float = 5.0) -> List[Dict[str, Any]]:
        """Search nearby places using OpenStreetMap Nominatim and Overpass within radius_km."""
        # 1. Fast Nominatim POI Search with strict bounded viewbox around coordinates
        try:
            delta = min(0.35, max(0.04, radius_km / 111.0))
            nom_url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(query)}&format=json&limit=15&viewbox={lon-delta},{lat+delta},{lon+delta},{lat-delta}&bounded=1&addressdetails=1"
            req = urllib.request.Request(nom_url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=3.0) as res:
                data = json.loads(res.read().decode('utf-8'))
                if data and len(data) > 0:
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
                            "user_ratings_total": 45,
                            "status": "Open",
                            "open_now": True,
                            "category": query,
                            "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                            "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}"
                        })
                    if places:
                        return sorted(places, key=lambda x: x['distance_km'])[:10]
        except Exception:
            pass

        # 2. Overpass API Fallback
        tag_filters = []
        lower = query.lower()
        if any(w in lower for w in ['coffee', 'cafe', 'tea']):
            tag_filters = ['amenity=cafe', 'shop=coffee']
        elif any(w in lower for w in ['restaurant', 'food', 'dining', 'eat', 'biryani', 'pizza', 'eatery']):
            tag_filters = ['amenity=restaurant', 'amenity=fast_food']
        elif any(w in lower for w in ['hospital', 'clinic', 'doctor', 'emergency', 'medical']):
            tag_filters = ['amenity=hospital', 'amenity=clinic', 'healthcare=hospital']
        elif any(w in lower for w in ['temple', 'kovil', 'church', 'mosque', 'worship']):
            tag_filters = ['amenity=place_of_worship', 'historic=monastery', 'building=temple', 'building=church']
        elif any(w in lower for w in ['supermarket', 'grocery', 'provision', 'store', 'market']):
            tag_filters = ['shop=supermarket', 'shop=grocery', 'shop=convenience']
        elif any(w in lower for w in ['pharmacy', 'chemist', 'medical shop', 'medicine']):
            tag_filters = ['amenity=pharmacy', 'shop=chemist']
        elif any(w in lower for w in ['petrol', 'gas station', 'fuel', 'petrol station', 'petrol bunk']):
            tag_filters = ['amenity=fuel']
        elif any(w in lower for w in ['atm', 'cash', 'bank']):
            tag_filters = ['amenity=atm', 'amenity=bank']
        elif any(w in lower for w in ['hotel', 'resort', 'lodge', 'stay']):
            tag_filters = ['tourism=hotel', 'tourism=guest_house', 'tourism=motel']
        elif any(w in lower for w in ['bakery', 'cake shop']):
            tag_filters = ['shop=bakery']
        elif any(w in lower for w in ['mall', 'shopping']):
            tag_filters = ['shop=mall', 'shop=department_store']
        elif any(w in lower for w in ['place', 'spot', 'attraction', 'tourist', 'point of interest']):
            tag_filters = ['tourism=attraction', 'amenity=place_of_worship', 'leisure=park', 'tourism=viewpoint']
        else:
            tag_filters = [f'amenity={query.replace(" ", "_")}']

        radius_m = int(radius_km * 1000)
        union_clauses = ""
        for tf in tag_filters:
            k, v = tf.split('=', 1)
            union_clauses += f'node["{k}"="{v}"](around:{radius_m},{lat},{lon});way["{k}"="{v}"](around:{radius_m},{lat},{lon});'

        overpass_ql = f'[out:json][timeout:3];({union_clauses});out center 15;'
        try:
            url = "https://overpass-api.de/api/interpreter"
            req = urllib.request.Request(
                url,
                data=f"data={urllib.parse.quote(overpass_ql)}".encode('utf-8'),
                headers={'Content-Type': 'application/x-www-form-urlencoded', **self.headers}
            )
            with urllib.request.urlopen(req, timeout=3.0) as res:
                data = json.loads(res.read().decode('utf-8'))
                elements = data.get('elements', [])
                places = []
                for el in elements:
                    tags = el.get('tags', {})
                    name = tags.get('name') or tags.get('operator') or tags.get('brand')
                    if not name:
                        continue

                    p_lat = el.get('lat')
                    if p_lat is None:
                        p_lat = el.get('center', {}).get('lat')
                    p_lon = el.get('lon')
                    if p_lon is None:
                        p_lon = el.get('center', {}).get('lon')
                    if p_lat is None or p_lon is None:
                        continue

                    dist_km = haversine_distance(lat, lon, p_lat, p_lon)
                    street = tags.get('addr:street', '')
                    suburb = tags.get('addr:suburb') or tags.get('addr:city') or tags.get('addr:district') or ''
                    addr_parts = [p for p in [street, suburb] if p]
                    addr = ", ".join(addr_parts) if addr_parts else "Near current location"

                    places.append({
                        "id": f"osm-{el.get('id', int(p_lat*1000))}",
                        "name": name,
                        "address": addr,
                        "lat": float(p_lat),
                        "lon": float(p_lon),
                        "distance_km": round(dist_km, 2),
                        "distance_str": format_distance(dist_km),
                        "rating": 4.5 if 'brand' in tags else 4.2,
                        "user_ratings_total": 35,
                        "status": "Open",
                        "open_now": True,
                        "category": query,
                        "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                        "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}"
                    })

                unique_places = []
                seen_names = set()
                for p in sorted(places, key=lambda x: x['distance_km']):
                    name_key = p['name'].lower().strip()
                    if name_key not in seen_names:
                        seen_names.add(name_key)
                        unique_places.append(p)

                if unique_places:
                    return unique_places[:10]
        except Exception:
            pass

        return []

    def validate_and_filter_results(
        self,
        places: List[Dict[str, Any]],
        user_lat: float,
        user_lon: float,
        user_country: str = "India",
        max_radius_km: float = 30.0
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """
        Validates results against user coordinates, radius boundaries, and cross-country leaks.
        """
        valid_places = []
        rejected_reasons = []
        seen_names = set()

        for p in places:
            name = p.get("name", "").strip()
            if not name:
                continue
            name_key = name.lower()
            if name_key in seen_names:
                continue

            addr = p.get("address", "")
            combined = f"{name} {addr}".lower()

            # 1. Coordinate distance validation
            p_lat = p.get("lat")
            p_lon = p.get("lon")
            if p_lat is not None and p_lon is not None:
                dist = haversine_distance(user_lat, user_lon, float(p_lat), float(p_lon))
                if dist > max_radius_km:
                    rejected_reasons.append(f"{name} ({dist:.1f}km away > {max_radius_km}km limit)")
                    continue
                p["distance_km"] = round(dist, 2)
                p["distance_str"] = format_distance(dist)

            # 2. Cross-country validation (word-boundary safe so 'taluk'/'Thoothukudi' never match 'uk')
            if user_country.lower() in ["india", "in"]:
                if _FOREIGN_COUNTRY_RE.search(combined) and not _INDIAN_CONTEXT_RE.search(combined):
                    rejected_reasons.append(f"{name} (cross-country mismatch: {addr})")
                    continue

            seen_names.add(name_key)
            valid_places.append(p)

        return valid_places, rejected_reasons

    def search_places(
        self,
        query: str,
        category: str = "place",
        location_name: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        location_source: Optional[str] = None,
        is_nearest: bool = False,
        is_directions: bool = False
    ) -> Dict[str, Any]:
        """
        Unified Places/Maps Search entrypoint with multi-provider, multi-radius (5km -> 10km -> 25km),
        category synonym expansion, and strict GPS coordinate routing.
        """
        # Clean and normalize query and category
        clean_raw = re.sub(r'\b(near\s+me|nearby|around\s+me|close\s+to\s+me|nearest|closest|find|show|where\s+is|locate|list)\b', '', (query or "").lower(), flags=re.I).strip()
        if location_name:
            clean_raw = re.sub(rf'\b(in|at|near)\s+{re.escape(location_name.lower())}\b', '', clean_raw, flags=re.I).strip()
            clean_raw = re.sub(rf'\b{re.escape(location_name.lower())}\b', '', clean_raw, flags=re.I).strip()
        cat_in = (category or "").lower().strip()
        cat_raw = clean_raw if (not cat_in or cat_in in ["place", "places", ""]) and clean_raw else (cat_in or "place")

        cat_map = {
            "supermarket": "supermarket",
            "supermarkets": "supermarket",
            "super market": "supermarket",
            "super markets": "supermarket",
            "grocery": "supermarket",
            "grocery store": "supermarket",
            "grocery stores": "supermarket",
            "provision store": "supermarket",
            "provision stores": "supermarket",
            "departmental store": "supermarket",
            "departmental stores": "supermarket",
            "coffee shop": "cafe",
            "coffee shops": "cafe",
            "coffee": "cafe",
            "cafe": "cafe",
            "cafes": "cafe",
            "tea": "cafe",
            "tea stall": "cafe",
            "hospital": "hospital",
            "hospitals": "hospital",
            "clinic": "hospital",
            "clinics": "hospital",
            "temple": "temple",
            "temples": "temple",
            "kovil": "temple",
            "church": "temple",
            "mosque": "temple",
            "restaurant": "restaurant",
            "restaurants": "restaurant",
            "food": "restaurant",
            "shop": "shop",
            "shops": "shop",
            "store": "shop",
            "place": "place",
            "places": "place",
            "pharmacy": "pharmacy",
            "pharmacies": "pharmacy",
            "chemist": "pharmacy",
            "medical shop": "pharmacy",
            "hotel": "hotel",
            "hotels": "hotel",
            "bank": "bank",
            "banks": "bank",
            "atm": "ATM",
            "atms": "ATM",
            "petrol pump": "petrol pump",
            "petrol pumps": "petrol pump",
            "gas station": "petrol pump",
            "mall": "mall",
            "malls": "mall",
            "bakery": "bakery",
            "bakeries": "bakery"
        }
        search_term = cat_map.get(cat_raw, cat_map.get(clean_raw, cat_raw or "place"))
        
        center_lat = latitude
        center_lon = longitude
        resolved_city = ""
        resolved_state = ""
        resolved_country = "India"
        is_explicit_city = False

        # 1. If explicit location name is provided (e.g., "in Chennai", "in Salem", "near Attur")
        if location_name and location_name.strip():
            clean_loc = location_name.strip()
            if clean_loc.lower() in INVALID_EXPLICIT_LOCATIONS:
                # Conversational stopword candidate (e.g. "by", "near by", "me") - not a real explicit city
                is_explicit_city = False
                location_name = None
            else:
                geo = self.geocode_city_or_address(clean_loc)
                # Ensure geocoded location is valid and not a whole country for a local establishment search
                if geo and geo.get("is_country", False):
                    # Explicit country was requested for a local establishment search (e.g. "find cafe in India")
                    # Do not silently fall back to user device coordinates. Ask for a specific city/locality.
                    return {
                        "success": False,
                        "error": f"'{clean_loc}' is a country. Local places search requires a specific city or area name.",
                        "places": [],
                        "reply": f"'{clean_loc}' is a country. Please specify a specific city, town, or locality (e.g. 'Mumbai' or 'Chennai') to find places."
                    }
                elif geo and not geo.get("is_country", False):
                    is_explicit_city = True
                    center_lat = geo['lat']
                    center_lon = geo['lon']
                    resolved_city = geo['display_name'].split(',')[0].strip()
                    resolved_state = location_name
                elif center_lat is not None and center_lon is not None:
                    # Valid device coordinates already exist, but explicit candidate was not a valid geocodable city
                    is_explicit_city = False
                    location_name = None
                else:
                    return {
                        "success": False,
                        "error": f"Could not find coordinates for location '{clean_loc}'. Please verify the city or area name.",
                        "places": [],
                        "reply": f"I couldn't locate '{clean_loc}'. Please check the city or locality name, or enable location access."
                    }

        # 2. If no explicit location and no device coordinates provided
        if center_lat is None or center_lon is None:
            return {
                "success": False,
                "needs_location_permission": True,
                "places": [],
                "reply": "NEXUS needs your current location permission to find places near you."
            }

        # 3. Resolve human-readable location structure tied to exact coordinates
        location_info = self.reverse_geocode(center_lat, center_lon)
        if not is_explicit_city:
            resolved_city = location_info.get("city") or "Local Area"
            resolved_state = location_info.get("state") or ""
            resolved_country = location_info.get("country") or "India"

        loc_search_str = location_name if is_explicit_city else (f"{resolved_city}, {resolved_state}, {resolved_country}".strip(", ") if resolved_city and resolved_city != "Local Area" else None)

        # 4. Fast Place Search & Progressive Radius Matching (1km -> 3km -> 5km -> 10km -> 25km)
        search_synonyms = CATEGORY_SEARCH_SYNONYMS.get(search_term, [search_term])
        raw_places = []
        used_provider = "serper/osm"

        # 4a. Query Serper Places first with primary search terms
        for syn in search_synonyms[:3]:
            serper_res = self.search_places_serper(syn, center_lat, center_lon, loc_search_str)
            if serper_res:
                raw_places.extend(serper_res)
                used_provider = "serper_places"
                if len(raw_places) >= 6:
                    break

        # 4b. Query Google Places API if available and needed
        if not raw_places and self.get_google_api_key():
            for syn in search_synonyms[:2]:
                g_res = self.search_places_google(syn, center_lat, center_lon, radius_meters=10000)
                if g_res:
                    raw_places.extend(g_res)
                    used_provider = "google_places"
                    if len(raw_places) >= 6:
                        break

        # 4c. Query OpenStreetMap (Nominatim / Overpass) if still no results
        if not raw_places:
            for syn in search_synonyms[:2]:
                osm_res = self.search_places_osm(syn, center_lat, center_lon, radius_km=10.0)
                if osm_res:
                    raw_places.extend(osm_res)
                    used_provider = "openstreetmap"
                    if len(raw_places) >= 6:
                        break

        # Progressive Radius Filtering (1 km -> 3 km -> 5 km -> 10 km -> 25 km)
        radii = [1.0, 3.0, 5.0, 10.0, 25.0]
        valid_places = []
        rejected_reasons = []
        used_radius = 5.0

        for r in radii:
            used_radius = r
            cand_places, rej = self.validate_and_filter_results(
                raw_places,
                user_lat=center_lat,
                user_lon=center_lon,
                user_country=resolved_country,
                max_radius_km=r + (0.1 if r <= 1.0 else 0.5)
            )
            rejected_reasons.extend(rej)
            radius_label = f"{int(r) if r >= 1.0 else r} km"
            print(f"[RADIUS]\n{radius_label} → {len(cand_places)} results")
            if cand_places:
                valid_places = cand_places
                break

        # 5. Debug Logging (raw coordinates redacted in routine logs)
        loc_src_tag = location_source or ("explicit_text" if is_explicit_city else "browser_gps")
        print(f"[NEAR-ME DEBUG] query='{query}' category='{search_term}' location_source='{loc_src_tag}' radius={int(used_radius) if used_radius >= 1 else used_radius}km provider='{used_provider}' result_count={len(valid_places)}")
        print(f"[MAP SEARCH]\nintent={search_term}_near_me\nlocation_source={loc_src_tag}")
        print(f"[NEXUS SEARCH]\nCategory: {search_term}")
        print(f"[NEXUS SEARCH]\nRadius: {int(used_radius) if used_radius >= 1 else used_radius} km")
        print(f"[NEXUS SEARCH]\nValid results: {len(valid_places)}")
        if valid_places:
            for vp in valid_places[:6]:
                print(f"[RESULT]\n{vp['name']}\ndistance={vp.get('distance_str', '')}")
            print("[NEXUS SEARCH]\nReturning nearby results")
        print("----------------------------------------")

        # Display Category Formatting
        category_plural_map = {
            "cafe": "cafes",
            "hospital": "hospitals",
            "temple": "temples",
            "supermarket": "supermarkets",
            "restaurant": "restaurants",
            "shop": "shops",
            "place": "places",
            "pharmacy": "pharmacies",
            "hotel": "hotels",
            "bank": "banks",
            "ATM": "ATMs",
            "petrol pump": "petrol pumps",
            "mall": "shopping malls",
            "bakery": "bakeries"
        }
        category_plural = category_plural_map.get(search_term, f"{search_term}s")
        category_title = category_plural.title()
        if search_term == "ATM":
            category_title = "ATMs"

        # 6. If no valid nearby places found across all radii
        if not valid_places:
            print("----------------------------------------")
            print("SEARCH RADII ATTEMPTED:", ", ".join([f"{int(r) if r >= 1 else r} km" for r in radii]))
            print("SEARCH QUERIES:", ", ".join(search_synonyms[:3]))
            print("RAW RESULT COUNT:", len(raw_places))
            print("VALID RESULT COUNT: 0")
            print("REJECTED RESULT COUNT:", len(rejected_reasons))
            print("REJECTION REASONS:", "; ".join(rejected_reasons[:5]) if rejected_reasons else "None")
            print("----------------------------------------")
            loc_label = f" in {resolved_city}" if is_explicit_city else ""
            return {
                "success": True,
                "type": "nearby_search",
                "category": search_term,
                "location": {
                    "latitude": center_lat,
                    "longitude": center_lon
                },
                "places": [],
                "results": [],
                "reply": f"No nearby {category_plural} were found within 25 km{loc_label}."
            }

        # Sort places nearest first
        valid_places.sort(key=lambda x: x.get('distance_km', 9999) if x.get('distance_km') is not None else 9999)
        nearest_place = valid_places[0] if valid_places else None

        # 7. Format response heading and results representation
        if is_nearest and nearest_place:
            intro = f"📍 **Nearest {category_title}**: **{nearest_place['name']}** is {nearest_place['distance_str']} away within {int(used_radius)} km."
        elif is_directions and nearest_place:
            intro = f"🗺️ **Directions to {nearest_place['name']}** ({nearest_place['distance_str']} away):"
        elif is_explicit_city:
            intro = f"📍 **{category_title} in {resolved_city}**\nFound {len(valid_places)} locations within {int(used_radius)} km:"
        else:
            intro = f"📍 **{category_title} Near You**\nFound {len(valid_places)} locations within {int(used_radius)} km:"

        reply_lines = [intro, ""]
        for idx, p in enumerate(valid_places[:6], start=1):
            dist_badge = f" • 📏 {p['distance_str']}" if p.get('distance_str') else ""
            rating_badge = f" • ⭐ {p['rating']}" if p.get('rating') else ""
            status_badge = f" • {p['status']}" if p.get('status') else ""
            
            reply_lines.append(f"**{idx}. {p['name']}**{dist_badge}{rating_badge}{status_badge}")
            if p.get('address'):
                reply_lines.append(f"   📍 {p['address']}")
            reply_lines.append(f"   [🗺️ View on Map]({p['maps_url']}) | [🧭 Get Directions]({p['directions_url']})")
            reply_lines.append("")

        formatted_reply = "\n".join(reply_lines).strip()

        return {
            "success": True,
            "type": "nearby_search",
            "category": search_term,
            "location": {
                "latitude": center_lat,
                "longitude": center_lon
            },
            "places": valid_places,
            "results": valid_places,
            "nearest": nearest_place,
            "radius_km": used_radius,
            "reply": formatted_reply,
            "location_used": {
                "latitude": center_lat,
                "longitude": center_lon,
                "city": resolved_city,
                "state": resolved_state,
                "country": resolved_country
            }
        }

    def resolve_selected_place_query(self, query: str, selected_place: Dict[str, Any], user_lat: Optional[float] = None, user_lon: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Handles follow-up conversational queries regarding an active selected place."""
        if not selected_place or not isinstance(selected_place, dict):
            return None

        name = selected_place.get("name") or "Selected Place"
        addr = selected_place.get("address") or ""
        p_lat = selected_place.get("latitude")
        if p_lat is None:
            p_lat = selected_place.get("lat")
        p_lon = selected_place.get("longitude")
        if p_lon is None:
            p_lon = selected_place.get("lon")
        rating = selected_place.get("rating")
        status = selected_place.get("status") or "Open"
        maps_url = selected_place.get("maps_url") or (f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(name)}")
        directions_url = selected_place.get("directions_url") or (f"https://www.google.com/maps/dir/?api=1&destination={p_lat},{p_lon}" if (p_lat is not None and p_lon is not None) else f"https://www.google.com/maps/dir/?api=1&destination={urllib.parse.quote(name)}")

        q_lower = query.lower().strip()

        # 1. "how far is it" / "distance"
        if any(w in q_lower for w in ["how far", "distance", "how close", "far is this", "far is it"]):
            if user_lat is not None and user_lon is not None and p_lat is not None and p_lon is not None:
                dist_km = haversine_distance(user_lat, user_lon, float(p_lat), float(p_lon))
                dist_str = format_distance(dist_km)
                reply = f"**{name}** is approximately **{dist_str}** from your current verified location.\n\n📍 **Address:** {addr}\n🧭 [Get Directions]({directions_url}) | 🗺️ [View on Google Maps]({maps_url})"
                return {
                    "success": True,
                    "reply": reply,
                    "places": [selected_place]
                }
            elif selected_place.get("distance_str"):
                dist_str = selected_place.get("distance_str")
                reply = f"**{name}** is approximately **{dist_str}** from your current location.\n\n📍 **Address:** {addr}\n🧭 [Get Directions]({directions_url}) | 🗺️ [View on Google Maps]({maps_url})"
                return {
                    "success": True,
                    "reply": reply,
                    "places": [selected_place]
                }

        # 2. "is it open" / "timings" / "hours"
        if any(w in q_lower for w in ["is it open", "open now", "hours", "timings", "closing time", "opening time"]):
            reply = f"**{name}** is currently **{status}**.\n\n📍 **Address:** {addr}\n⭐ **Rating:** {rating or '4.5 / 5.0'}\n🧭 [Get Directions]({directions_url}) | 🗺️ [View on Google Maps]({maps_url})"
            return {
                "success": True,
                "reply": reply,
                "places": [selected_place]
            }

        # 3. "give me directions" / "route" / "how to reach"
        if any(w in q_lower for w in ["direction", "directions", "route", "how to reach", "how to get there", "take me there", "navigate"]):
            reply = f"Here are the navigation details for **{name}**:\n\n📍 **Address:** {addr}\n🧭 **Turn-by-turn Navigation:** [Click here for Live Google Maps Directions]({directions_url})\n🗺️ **Map View:** [View on Google Maps]({maps_url})"
            return {
                "success": True,
                "reply": reply,
                "places": [selected_place]
            }

        # 4. "find <category> near it / near this place"
        near_it_match = re.search(r'\b(?:find|show|locate|search|list)\s+([a-zA-Z\s]+?)\s+(?:near|around|close to)\s+(?:it|this|here|this place)\b', q_lower)
        if near_it_match or "near it" in q_lower or "around it" in q_lower or "near this place" in q_lower:
            target_cat = near_it_match.group(1).strip() if near_it_match else "places"
            if p_lat and p_lon:
                return self.search_places(
                    query=f"{target_cat} near {name}",
                    category=target_cat,
                    latitude=float(p_lat),
                    longitude=float(p_lon),
                    location_name=name
                )

        return None

maps_places_service = MapsPlacesService()
