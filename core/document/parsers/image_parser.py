"""
NEXUS Document Intelligence Pipeline: Image & Visual Content Parser
===================================================================
Handles PNG, JPG, JPEG, WEBP images.
Extracts dimensions, validates decode integrity, and uses vision analysis
for diagrams, screenshots, tables, and charts.
If the image contains a chart, routes to specialized chart understanding
(type, title, axes, legend, series, trend, exact vs approximate).
"""

import io
import time
import base64
import json
import urllib.request
from typing import Dict, Any, List, Optional, Tuple

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData
)


def _get_gemini_api_key() -> str:
    import os
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    if not key:
        from core.providers import provider_manager
        if hasattr(provider_manager, "gemini") and provider_manager.gemini:
            key = provider_manager.gemini.api_key
    return key


def parse_image(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1",
    user_question: Optional[str] = None
) -> ParsedDocument:
    """
    Validates and parses image bytes into a ParsedDocument.
    """
    width, height = 0, 0
    img_format = "JPEG"

    if PIL_AVAILABLE:
        try:
            with Image.open(io.BytesIO(file_bytes)) as img:
                width, height = img.size
                img_format = img.format or "JPEG"
        except Exception as e:
            raise ValueError(f"Corrupted or invalid image data: {e}")

    # Generate initial visual understanding / description
    desc = f"Image: {filename} ({width}x{height}, {img_format})"

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="image",
        mime_type=f"image/{img_format.lower()}",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=1,
        sections=["Visual Overview"],
        chunks=[],  # Populated with vision analysis
        tables=[],
        is_scanned=False,
        has_ocr_applied=False,
        page_texts={1: desc},
        image_bytes=file_bytes,
        metadata={"width": width, "height": height, "format": img_format}
    )


def analyze_image_vision(
    image_bytes: bytes,
    filename: str,
    user_question: Optional[str] = None,
    is_chart_query: bool = False
) -> Dict[str, Any]:
    """
    Dispatches targeted vision analysis via Gemini Vision API.
    Distinguishes chart understanding vs table vs general text.
    """
    api_key = _get_gemini_api_key()
    if not api_key:
        return {
            "success": False,
            "text": "Image understanding is unavailable (Gemini API key not configured).",
            "is_chart": False
        }

    b64_data = base64.b64encode(image_bytes).decode("utf-8")
    
    if is_chart_query:
        prompt = (
            "Analyze this chart/graph in detail:\n"
            "1. Chart Type (bar, line, scatter, pie, etc.)\n"
            "2. Title & Subject\n"
            "3. X-axis & Y-axis (labels, units, scales)\n"
            "4. Legend & Data Series\n"
            "5. Major Data Points & Values (Distinguish EXACT extracted values vs APPROXIMATE visual estimates)\n"
            "6. Overall Trends, Peaks, and Troughs\n"
            "7. Direct answer to the user's question if provided."
        )
    else:
        prompt = (
            "Analyze this image carefully. Transcribe any visible text, identify diagram components, "
            "tables, charts, or UI elements. Answer the user question accurately based only on what is visibly depicted."
        )

    if user_question:
        prompt += f"\n\nUser Question: {user_question}"

    mime_type = "image/png" if filename.lower().endswith(".png") else "image/jpeg"
    payload = {
        "contents": [{
            "parts": [
                {"inlineData": {"mimeType": mime_type, "data": b64_data}},
                {"text": prompt}
            ]
        }],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1000}
    }

    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-latest"]
    last_err = None

    for model_name in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=12) as res:
                    body = json.loads(res.read().decode("utf-8"))
                    candidates = body.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        text_out = "".join(p.get("text", "") for p in parts if "text" in p).strip()
                        if text_out:
                            return {"success": True, "text": text_out, "is_chart": is_chart_query}
            except Exception as ex:
                last_err = ex
                time.sleep(0.6)
                continue

    return {"success": False, "text": f"Vision analysis note: {last_err or 'No response'}", "is_chart": is_chart_query}
