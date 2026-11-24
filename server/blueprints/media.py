"""
Media, Multimodal Vision, and Document Understanding Blueprint (Phase 2, Step 2.5B).
Encapsulates document query, OCR, image generation, history, and static view endpoints (6 URL rules).
"""

import os
from flask import Blueprint, request, jsonify, send_from_directory

media_bp = Blueprint('media', __name__)

__all__ = [
    'media_bp',
    'process_document_understanding',
    'process_ocr',
    'api_generate_image',
    'api_image_history',
    'api_image_view',
]


@media_bp.route('/api/document/understand', methods=['GET', 'POST'])
def process_document_understanding():
    try:
        from core.document_service import document_service

        data = (request.json or {}) if request.method == 'POST' else {}
        file_data = data.get("file_data") or data.get("file") or data.get("image_data") or data.get("image") or request.args.get("file_data")
        file_name = data.get("file_name") or data.get("name") or request.args.get("file_name")
        file_type = data.get("file_type") or data.get("type") or request.args.get("file_type")
        question = data.get("question") or data.get("message") or request.args.get("question") or request.args.get("message") or ""
        conversation_id = data.get("conversationId") or data.get("conversation_id") or request.args.get("conversationId")

        if not file_data and not question:
            return jsonify({
                "success": False,
                "error": "No file data or question provided in request.",
                "reply": "Please provide a document or image for me to understand."
            }), 400

        result = document_service.process_file_query(
            file_data=file_data,
            file_name=file_name,
            file_type=file_type,
            user_question=question,
            conversation_id=conversation_id
        )

        return jsonify(result)

    except Exception as e:
        print(f"[server.py] Document understanding endpoint error: {e}")
        return jsonify({
            "success": False,
            "error": str(e),
            "reply": f"Sorry, I had trouble processing that document: {e}"
        }), 500


@media_bp.route('/api/ocr', methods=['GET', 'POST'])
def process_ocr():
    try:
        from core.document_service import document_service

        data = request.json or {}
        image_data = (
            data.get("image_data")
            or data.get("image")
            or data.get("file_data")
            or data.get("file")
        )
        file_name = data.get("file_name") or data.get("name")
        question = (
            data.get("question")
            or data.get("message")
            or ""
        )
        conversation_id = data.get("conversationId") or data.get("conversation_id")

        if not image_data and not question:
            return jsonify({
                "success": False,
                "error": "No image or document data provided in request.",
                "reply": "Please provide an image or document."
            }), 400

        result = document_service.process_file_query(
            file_data=image_data,
            file_name=file_name,
            file_type="image",
            user_question=question,
            conversation_id=conversation_id
        )

        return jsonify(result)

    except Exception as e:
        print(f"[server.py] OCR endpoint error: {e}")
        return jsonify({
            "success": False,
            "error": str(e),
            "reply": f"OCR processing failed: {e}"
        }), 500


@media_bp.route('/api/image/generate', methods=['POST'])
@media_bp.route('/api/generate-image', methods=['POST'])
def api_generate_image():
    try:
        data = request.json or {}
        prompt = data.get("prompt") or data.get("query") or data.get("message") or ""
        width = int(data.get("width") or 1024)
        height = int(data.get("height") or 1024)
        model = data.get("model") or "flux"
        style = data.get("style") or None

        from core.image_service import image_service
        result = image_service.generate_image(
            prompt=prompt,
            width=width,
            height=height,
            model=model,
            style=style
        )
        status_code = 200 if result.get("success") else 500
        return jsonify(result), status_code
    except Exception as e:
        print(f"[server.py] Image generation endpoint error: {e}")
        return jsonify({
            "success": False,
            "status": "error",
            "error": str(e),
            "reply": f"Image generation error: {e}"
        }), 500


@media_bp.route('/api/image/history', methods=['GET'])
def api_image_history():
    try:
        limit = int(request.args.get("limit", 50))
        from core.image_service import image_service
        history = image_service.get_history(limit=limit)
        return jsonify({
            "success": True,
            "history": history
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "history": []
        }), 500


@media_bp.route('/api/image/view/<path:filename>', methods=['GET'])
def api_image_view(filename):
    try:
        images_dir = os.path.abspath(
            os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'generated_images')
        )
        return send_from_directory(images_dir, filename)
    except Exception as e:
        return jsonify({"error": f"Image not found: {e}"}), 404
