"""
News and Feeds Blueprint (Phase 2, Step 2.5B).
Encapsulates real-time news retrieval, categories, and refresh endpoints (4 URL rules).
"""

from flask import Blueprint, request, jsonify

news_bp = Blueprint('news', __name__)

__all__ = [
    'news_bp',
    'get_latest_news_api',
    'refresh_news_api',
    'get_news_categories',
]


@news_bp.route('/api/news', methods=['GET', 'POST'])
@news_bp.route('/api/news/latest', methods=['GET'])
def get_latest_news_api():

    try:

        from core.news_service import news_service

        if request.method == 'POST':

            data = request.json or {}

            category = data.get('category') or data.get('topic') or 'general'

            topic = data.get('topic')

            location_name = data.get('location') or data.get('location_name')

            use_location = data.get('use_location', False)

            bypass_cache = data.get('refresh', False) or data.get('bypass_cache', False)

        else:

            category = request.args.get('category') or request.args.get('topic') or 'general'

            topic = request.args.get('topic') or request.args.get('q')

            location_name = request.args.get('location') or request.args.get('city')

            use_location = request.args.get('use_location', '').lower() in ['true', '1', 'yes']

            bypass_cache = request.args.get('refresh', '').lower() in ['true', '1', 'yes'] or request.args.get('bypass_cache', '').lower() in ['true', '1', 'yes']



        res = news_service.get_latest_news(

            category=category,

            topic=topic,

            location_name=location_name,

            use_location=use_location,

            bypass_cache=bypass_cache

        )

        status_code = 200 if res.get("success") else (400 if res.get("status") != "LOCATION_UNAVAILABLE" else 200)

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "articles": []}), 500





@news_bp.route('/api/news/refresh', methods=['POST', 'GET'])

def refresh_news_api():

    try:

        from core.news_service import news_service

        category = request.args.get('category') or 'general'

        if request.is_json and request.json:

            category = request.json.get('category') or category

        res = news_service.get_latest_news(category=category, bypass_cache=True)

        status_code = 200 if res.get("success") else 400

        return jsonify(res), status_code

    except Exception as e:

        return jsonify({"success": False, "error": str(e), "articles": []}), 500





@news_bp.route('/api/news/categories', methods=['GET'])

def get_news_categories():

    categories = [

        {"id": "general", "label": "General News"},

        {"id": "technology", "label": "Technology"},

        {"id": "ai", "label": "Artificial Intelligence"},

        {"id": "business", "label": "Business & Finance"},

        {"id": "science", "label": "Science"},

        {"id": "india", "label": "India"},

        {"id": "tamil nadu", "label": "Tamil Nadu"},

        {"id": "world", "label": "World"}

    ]

    return jsonify({"success": True, "categories": categories}), 200
