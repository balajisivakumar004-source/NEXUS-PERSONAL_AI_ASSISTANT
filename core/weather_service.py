import os
import time
import json
import urllib.request
import urllib.parse
from datetime import datetime, date
from typing import Dict, Any, List, Optional

from core.location_service import location_service, VALID_LOCATION_SOURCES

WMO_WEATHER_CODES = {
    0: ("Clear", "fa-sun"),
    1: ("Mainly Clear", "fa-cloud-sun"),
    2: ("Partly Cloudy", "fa-cloud-sun"),
    3: ("Overcast", "fa-cloud"),
    45: ("Foggy", "fa-smog"),
    48: ("Depositing Rime Fog", "fa-smog"),
    51: ("Light Drizzle", "fa-cloud-rain"),
    53: ("Moderate Drizzle", "fa-cloud-rain"),
    55: ("Dense Drizzle", "fa-cloud-showers-heavy"),
    56: ("Freezing Drizzle", "fa-snowflake"),
    57: ("Dense Freezing Drizzle", "fa-snowflake"),
    61: ("Slight Rain", "fa-cloud-rain"),
    63: ("Moderate Rain", "fa-cloud-rain"),
    65: ("Heavy Rain", "fa-cloud-showers-heavy"),
    66: ("Light Freezing Rain", "fa-snowflake"),
    67: ("Heavy Freezing Rain", "fa-snowflake"),
    71: ("Slight Snow", "fa-snowflake"),
    73: ("Moderate Snow", "fa-snowflake"),
    75: ("Heavy Snow", "fa-snowflake"),
    77: ("Snow Grains", "fa-snowflake"),
    80: ("Slight Rain Showers", "fa-cloud-sun-rain"),
    81: ("Moderate Rain Showers", "fa-cloud-showers-heavy"),
    82: ("Violent Rain Showers", "fa-cloud-showers-water"),
    85: ("Slight Snow Showers", "fa-snowflake"),
    86: ("Heavy Snow Showers", "fa-snowflake"),
    95: ("Thunderstorm", "fa-bolt"),
    96: ("Thunderstorm with Slight Hail", "fa-cloud-bolt"),
    99: ("Thunderstorm with Heavy Hail", "fa-cloud-bolt")
}


class WeatherService:
    """
    NEXUS Real-Time Weather & Live Location Forecast Service.
    Queries real Open-Meteo meteorological provider using verified coordinates.
    Strictly forbids guessing or inferring user locations from search engine results.
    """

    def __init__(self):
        self.headers = {
            'User-Agent': 'NEXUS-Personal-AI-Assistant/2.0 (Windows NT 10.0; Win64; x64)'
        }
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._cache_ttl = 15 * 60  # 15 minutes cache TTL

    def _get_condition(self, code: int) -> tuple:
        return WMO_WEATHER_CODES.get(code, ("Partly Cloudy", "fa-cloud-sun"))

    def get_weather_for_current_location(self) -> Dict[str, Any]:
        """
        Fetches live weather using the verified shared LocationService.
        If no verified location is available, aborts immediately.
        """
        loc = location_service.get_current_location()
        if not loc or loc.get("latitude") is None or loc.get("longitude") is None:
            print("[NEXUS WEATHER] location unavailable — aborting local weather request")
            return {
                "success": False,
                "error": "LOCATION_UNAVAILABLE",
                "reply": "Location access is unavailable. Please enable location or choose a location."
            }

        src = loc.get("source", "browser-geolocation")
        if not location_service.is_verified_source(src):
            print("[NEXUS WEATHER] location unavailable — aborting local weather request")
            return {
                "success": False,
                "error": "LOCATION_UNAVAILABLE",
                "reply": "Location access is unavailable. Please enable location or choose a location."
            }

        return self.get_weather_by_coords(
            latitude=loc["latitude"],
            longitude=loc["longitude"],
            location_label=loc.get("name"),
            city=loc.get("city"),
            region=loc.get("region"),
            country=loc.get("country"),
            source=src,
            is_fallback=(src in ["saved-location", "manual-location"])
        )

    def get_weather_by_coords(
        self,
        latitude: float,
        longitude: float,
        location_label: Optional[str] = None,
        city: Optional[str] = None,
        region: Optional[str] = None,
        country: Optional[str] = None,
        source: Optional[str] = None,
        is_fallback: bool = False
    ) -> Dict[str, Any]:
        """
        Fetches live weather and 7-day forecast from Open-Meteo using real verified coordinates.
        """
        try:
            lat = float(latitude)
            lon = float(longitude)
        except (ValueError, TypeError):
            return {"success": False, "error": "Invalid latitude/longitude coordinates provided."}

        # Cache key rounded to 2 decimals (~1.1 km grid)
        cache_key = f"{lat:.2f},{lon:.2f}"
        now_ts = time.time()

        if cache_key in self._cache:
            cached_entry = self._cache[cache_key]
            if now_ts - cached_entry["cached_at"] < self._cache_ttl:
                data = dict(cached_entry["data"])
                data["cached"] = True
                return data

        # Reverse geocode if readable location name is missing
        resolved_name = location_label
        resolved_city = city or "Current Area"
        resolved_state = region or ""
        resolved_country = country or ""

        if not resolved_name or resolved_name.replace(".", "").replace(",", "").replace(" ", "").replace("-", "").isdigit():
            try:
                from core.maps_places_service import MapsPlacesService
                maps_svc = MapsPlacesService()
                geo = maps_svc.reverse_geocode(lat, lon)
                if geo:
                    resolved_city = geo.get("city") or geo.get("district") or resolved_city
                    resolved_state = geo.get("state") or geo.get("region") or resolved_state
                    resolved_country = geo.get("country") or resolved_country
                    parts = [p for p in [resolved_city, resolved_state, resolved_country] if p and p != "Local Area"]
                    resolved_name = ", ".join(parts) if parts else (geo.get("formatted_address") or f"{lat:.4f}, {lon:.4f}")
            except Exception as e:
                print(f"[NEXUS WeatherService] Reverse geocode note: {e}")
                if not resolved_name:
                    resolved_name = f"{lat:.4f}, {lon:.4f}"

        # Update shared location state with verified source
        verified_source = source or ("saved-location" if is_fallback else "browser-geolocation")
        if location_service.is_verified_source(verified_source):
            try:
                location_service.update_location(
                    latitude=lat,
                    longitude=lon,
                    source=verified_source,
                    name=resolved_name,
                    city=resolved_city,
                    region=resolved_state,
                    country=resolved_country
                )
            except Exception:
                pass

        print(f"[NEXUS WEATHER] location source={verified_source}")
        print(f"[NEXUS WEATHER] lat={lat}")
        print(f"[NEXUS WEATHER] lon={lon}")
        print(f"[NEXUS WEATHER] resolved={resolved_name}")

        # Query Open-Meteo API for real current & 7-day forecast
        api_url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}&"
            f"current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m&"
            f"daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&"
            f"timezone=auto&forecast_days=7"
        )

        try:
            req = urllib.request.Request(api_url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                raw_json = json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            print(f"[NEXUS WeatherService] Provider error: {e}")
            if cache_key in self._cache:
                old_data = dict(self._cache[cache_key]["data"])
                old_data["cached"] = True
                old_data["stale"] = True
                return old_data
            return {
                "success": False,
                "error": f"Failed to retrieve meteorological data: {str(e)}"
            }

        current_raw = raw_json.get("current", {})
        daily_raw = raw_json.get("daily", {})

        current_code = int(current_raw.get("weather_code", 0))
        condition_text, condition_icon = self._get_condition(current_code)

        current_temp = float(current_raw.get("temperature_2m", 0.0))
        feels_like = float(current_raw.get("apparent_temperature", current_temp))
        humidity = int(current_raw.get("relative_humidity_2m", 0))
        wind_speed = float(current_raw.get("wind_speed_10m", 0.0))
        precipitation = float(current_raw.get("precipitation", 0.0))

        # Build Daily Forecasts
        forecast_list = []
        daily_times = daily_raw.get("time", [])
        daily_codes = daily_raw.get("weather_code", [])
        daily_maxs = daily_raw.get("temperature_2m_max", [])
        daily_mins = daily_raw.get("temperature_2m_min", [])
        daily_precip = daily_raw.get("precipitation_probability_max", [])

        today_iso = date.today().isoformat()

        for i in range(len(daily_times)):
            d_str = daily_times[i]
            d_code = int(daily_codes[i]) if i < len(daily_codes) else 0
            d_cond, d_icon = self._get_condition(d_code)
            d_max = float(daily_maxs[i]) if i < len(daily_maxs) else current_temp
            d_min = float(daily_mins[i]) if i < len(daily_mins) else current_temp
            d_prob = int(daily_precip[i]) if (i < len(daily_precip) and daily_precip[i] is not None) else 0

            if d_str == today_iso:
                day_name = "Today"
            else:
                try:
                    dt = datetime.strptime(d_str, "%Y-%m-%d")
                    day_name = dt.strftime("%a")
                except Exception:
                    day_name = d_str

            forecast_list.append({
                "date": d_str,
                "day_name": day_name,
                "temp_max": round(d_max, 1),
                "temp_min": round(d_min, 1),
                "condition": d_cond,
                "condition_code": d_code,
                "icon": d_icon,
                "precip_prob": d_prob
            })

        result = {
            "success": True,
            "location": {
                "name": resolved_name or f"{lat:.4f}, {lon:.4f}",
                "city": resolved_city,
                "state": resolved_state,
                "region": resolved_state,
                "country": resolved_country,
                "latitude": lat,
                "longitude": lon,
                "source": verified_source,
                "is_fallback": bool(is_fallback)
            },
            "current": {
                "temperature": round(current_temp, 1),
                "feels_like": round(feels_like, 1),
                "condition": condition_text,
                "condition_code": current_code,
                "icon": condition_icon,
                "humidity": humidity,
                "wind_speed": round(wind_speed, 1),
                "precipitation": round(precipitation, 1),
                "updated_at": datetime.now().isoformat()
            },
            "forecast": forecast_list,
            "cached": False
        }

        # Store in cache
        self._cache[cache_key] = {
            "cached_at": now_ts,
            "data": result
        }

        return result

    def get_weather_by_city(self, city_name: str) -> Dict[str, Any]:
        """
        Geocodes city name and retrieves live weather data without inventing coordinates.
        """
        clean_city = (city_name or "").strip()
        ignore_relative = {'me', 'here', 'my location', 'current location', 'us', 'my area', 'town', 'my city', 'my place', 'nearby', 'near me', 'this location', 'our location', 'our area'}
        if not clean_city or clean_city.lower() in ignore_relative:
            return self.get_weather_for_current_location()

        try:
            from core.maps_places_service import MapsPlacesService
            maps_svc = MapsPlacesService()
            geo = maps_svc.geocode_city_or_address(clean_city)
            if geo and "lat" in geo and "lon" in geo:
                return self.get_weather_by_coords(
                    latitude=geo["lat"],
                    longitude=geo["lon"],
                    location_label=geo.get("display_name", clean_city),
                    city=geo.get("city") or clean_city,
                    region=geo.get("state") or "",
                    country=geo.get("country") or "",
                    source="manual-location",
                    is_fallback=True
                )
        except Exception as e:
            print(f"[NEXUS WeatherService] Geocode error for '{clean_city}': {e}")

        return {
            "success": False,
            "error": "LOCATION_NOT_FOUND",
            "reply": f"Could not locate weather data for '{clean_city}'. Please check the spelling or provide your current location."
        }

    def format_weather_summary(self, weather_data: Dict[str, Any]) -> str:
        """
        Formats structured weather data into clean assistant prose without internal reasoning leakage.
        """
        if not weather_data or not weather_data.get("success"):
            err_reply = weather_data.get("reply") if isinstance(weather_data, dict) else None
            return err_reply or "Location access is unavailable. Please enable location or choose a location."

        loc = weather_data.get("location", {})
        curr = weather_data.get("current", {})
        forecast = weather_data.get("forecast", [])

        loc_name = loc.get("name", "your area")
        source = loc.get("source", "browser-geolocation")
        is_fallback = loc.get("is_fallback", False)
        
        fallback_note = ""
        if is_fallback or source in ["saved-location", "manual-location"]:
            fallback_note = " (using saved/configured location)"

        temp = curr.get("temperature", "--")
        feels = curr.get("feels_like", "--")
        cond = curr.get("condition", "Clear")
        hum = curr.get("humidity", "--")
        wind = curr.get("wind_speed", "--")
        precip = curr.get("precipitation", 0)

        summary = f"🌤️ **Current Weather for {loc_name}**{fallback_note}:\n\n"
        summary += f"• **Temperature:** {temp}°C, {cond}\n"
        summary += f"• **Feels like:** {feels}°C\n"
        summary += f"• **Humidity:** {hum}%\n"
        summary += f"• **Wind:** {wind} km/h\n"
        if precip > 0:
            summary += f"• **Precipitation:** {precip} mm\n"

        if forecast and len(forecast) > 1:
            summary += "\n📅 **Upcoming Forecast:**\n"
            for f in forecast[:4]:
                day = f.get("day_name", "Day")
                max_t = f.get("temp_max", "--")
                min_t = f.get("temp_min", "--")
                f_cond = f.get("condition", "")
                f_rain = f.get("precip_prob", 0)
                rain_text = f" ({f_rain}% rain)" if f_rain > 0 else ""
                summary += f"• **{day}:** {max_t}°C / {min_t}°C • {f_cond}{rain_text}\n"

        return summary.strip()


weather_service = WeatherService()
