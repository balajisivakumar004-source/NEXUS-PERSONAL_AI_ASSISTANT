"""
Location and Places Blueprint (Phase 2, Step 2.5B Remediation).
Encapsulates unified location resolution, places discovery, and weather endpoints (9 URL rules).
Restored verbatim from authoritative pre-stage baseline server.py.pre.
"""

from flask import Blueprint, request, jsonify

location_bp = Blueprint('location', __name__)

__all__ = [
    'location_bp',
    'get_current_location_endpoint',
    'update_location_endpoint',
    'manual_location_endpoint',
    'clear_location_endpoint',
    'get_weather',
    'get_maps_places',
]


@location_bp.route('/api/location/current', methods=['GET'])

def get_current_location_endpoint():

    try:

        from core.location_service import location_service

        loc = location_service.get_current_location()

        if not loc:

            return jsonify({

                "success": False,

                "location": None,

                "message": "Location access is unavailable. Please enable location or choose a location."

            }), 200

        return jsonify({

            "success": True,

            "location": loc

        }), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@location_bp.route('/api/location/update', methods=['POST'])

def update_location_endpoint():

    try:

        from core.location_service import location_service, validate_coordinates

        data = request.get_json(silent=True) or {}

        lat = data.get("latitude")
        if lat is None:
            lat = data.get("lat")

        lon = data.get("longitude")
        if lon is None:
            lon = data.get("lon")
        if lon is None:
            lon = data.get("lng")

        source = data.get("source", "browser-geolocation")

        name = data.get("name")

        city = data.get("city")

        region = data.get("region") or data.get("state")

        country = data.get("country")



        if lat is None or lon is None:

            return jsonify({"success": False, "error": "Missing latitude or longitude."}), 400

        try:
            lat_val, lon_val = validate_coordinates(lat, lon)
        except ValueError as ve:
            return jsonify({"success": False, "error": str(ve)}), 400

        try:
            loc = location_service.update_location(

                latitude=lat_val,

                longitude=lon_val,

                source=source,

                name=name,

                city=city,

                region=region,

                country=country

            )
        except ValueError as ve:
            return jsonify({"success": False, "error": str(ve)}), 400

        return jsonify({"success": True, "location": loc}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@location_bp.route('/api/location/manual', methods=['POST'])

def manual_location_endpoint():

    try:

        from core.location_service import location_service

        data = request.get_json(silent=True) or {}

        query = data.get("query") or data.get("city") or data.get("location")

        if not query:

            return jsonify({"success": False, "error": "Missing query parameter."}), 400



        loc = location_service.set_manual_location(query)

        if not loc:

            return jsonify({"success": False, "error": f"Could not resolve location for '{query}'."}), 400

        return jsonify({"success": True, "location": loc}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





@location_bp.route('/api/location/clear', methods=['POST'])

def clear_location_endpoint():

    try:

        from core.location_service import location_service

        location_service.clear_location()

        return jsonify({"success": True, "message": "Location cleared."}), 200

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500





# ---------------------------------------------------------

# NEXUS REAL-TIME WEATHER API

# ---------------------------------------------------------



@location_bp.route('/api/weather', methods=['GET'])

@location_bp.route('/api/weather/current', methods=['GET'])

def get_weather():

    try:

        from core.weather_service import weather_service

        from core.location_service import location_service

        lat_str = request.args.get('lat') or request.args.get('latitude')

        lon_str = request.args.get('lon') or request.args.get('lng') or request.args.get('longitude')

        city = request.args.get('city') or request.args.get('q') or request.args.get('location')



        if lat_str is not None and lon_str is not None:

            try:

                lat = float(lat_str)

                lon = float(lon_str)

                res = weather_service.get_weather_by_coords(latitude=lat, longitude=lon)

                return jsonify(res), 200

            except ValueError:

                return jsonify({"success": False, "error": "Invalid coordinates format."}), 400



        if city:

            res = weather_service.get_weather_by_city(city_name=city)

            status_code = 200 if res.get("success") else 400

            return jsonify(res), status_code



        # If neither provided, use the unified LocationService

        res = weather_service.get_weather_for_current_location()

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e)}), 500


@location_bp.route(

    '/api/places/nearby',

    methods=['GET', 'POST']

)

@location_bp.route(

    '/api/maps/places',

    methods=['GET', 'POST']

)

@location_bp.route(

    '/api/nearby',

    methods=['GET', 'POST']

)

def get_maps_places():



    try:



        from core.maps_places_service import (

            maps_places_service

        )





        data = (

            request.json or {}

            if request.method == 'POST'

            else {}

        )





        query = (

            data.get("query")

            or request.args.get("query")

            or "coffee shop"

        )





        category = (

            data.get("category")

            or request.args.get("category")

            or "place"

        )





        location_name = (

            data.get("location_name")

            or request.args.get("location_name")

        )





        from core.location_service import validate_coordinates

        raw_lat = data.get("latitude")
        if raw_lat is None:
            raw_lat = data.get("lat")
        if raw_lat is None:
            raw_lat = request.args.get("latitude") or request.args.get("lat")

        raw_lon = data.get("longitude")
        if raw_lon is None:
            raw_lon = data.get("lon")
        if raw_lon is None:
            raw_lon = data.get("lng")
        if raw_lon is None:
            raw_lon = request.args.get("longitude") or request.args.get("lon") or request.args.get("lng")

        lat = None
        lon = None
        if raw_lat is not None or raw_lon is not None:
            if raw_lat is None or raw_lon is None:
                return jsonify({"success": False, "error": "Both latitude and longitude must be provided together."}), 400
            try:
                lat, lon = validate_coordinates(raw_lat, raw_lon)
            except ValueError as ve:
                return jsonify({"success": False, "error": str(ve)}), 400





        is_nearest = (

            data.get(

                "is_nearest",

                False

            )

            or request.args.get(

                "is_nearest"

            ) == "true"

        )





        is_directions = (

            data.get(

                "is_directions",

                False

            )

            or request.args.get(

                "is_directions"

            ) == "true"

        )



        location_source = (

            data.get("location_source")

            or request.args.get("location_source")

        )



        if lat is not None and lon is not None:

            print("----------------------------------------")

            print(f"[NEARBY REQUEST]\nquery = {query}\nlocation_source = {location_source}")

            print("----------------------------------------")



        result = maps_places_service.search_places(

            query=query,

            category=category,

            location_name=location_name,

            latitude=lat,

            longitude=lon,

            location_source=location_source,

            is_nearest=is_nearest,

            is_directions=is_directions

        )





        return jsonify(result)





    except Exception as e:



        print(

            f"[server.py] Maps/Places error: {e}"

        )





        return jsonify({



            "success":

                False,



            "error":

                str(e),



            "places":

                [],



            "reply":

                "Failed to search places."

        }), 500
