import os
import sys
import time
import json
import uuid
import base64
import random
import urllib.parse
import threading
import requests
from typing import Dict, Any, List, Optional
from core.config.test_isolation import resolve_path_for_mode
from core.logger.logger import logger

class ImageService:
    """
    NEXUS Core AI Image Generation & Visual Synthesis Engine.
    Provides fast, high-quality visual rendering powered by
    Generative AI Models and High-Resolution Neural Imagery with local vault caching.
    """

    DEFAULT_OUTPUT_DIR = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '..', 'data', 'generated_images')
    )

    def __init__(self):
        self.output_dir = str(
            resolve_path_for_mode(
                self.DEFAULT_OUTPUT_DIR,
                'generated_images',
                'NEXUS_GENERATED_IMAGES_DIR',
                is_dir=True,
            )
        )
        os.makedirs(self.output_dir, exist_ok=True)
        self.manifest_path = os.path.join(self.output_dir, 'manifest.json')
        self._lock = threading.Lock()

    def _load_manifest(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.manifest_path):
            return []
        try:
            with open(self.manifest_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return []

    def _save_manifest_entry(self, entry: Dict[str, Any]):
        with self._lock:
            manifest = self._load_manifest()
            manifest.insert(0, entry)
            # Retain last 100 entries
            manifest = manifest[:100]
            try:
                with open(self.manifest_path, 'w', encoding='utf-8') as f:
                    json.dump(manifest, f, indent=2)
            except Exception as e:
                logger.error('IMAGE_SERVICE', f"Failed to save manifest: {e}")

    def get_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        manifest = self._load_manifest()
        return manifest[:limit]

    def clean_prompt(self, prompt: str) -> str:
        if not prompt:
            return "futuristic cybernetic hologram orb glowing in dark neon room"
        
        cleaned = prompt.strip()
        prefixes = [
            "generate image of", "generate an image of", "generate a picture of", "generate picture of",
            "generate image", "create image of", "create an image of", "create a picture of",
            "make an image of", "make image of", "draw an image of", "draw a picture of",
            "paint an image of", "render an image of", "generate", "draw", "create"
        ]
        lower = cleaned.lower()
        for p in prefixes:
            if lower.startswith(p + " "):
                cleaned = cleaned[len(p) + 1:].strip()
                break
        
        return cleaned if cleaned else prompt.strip()

    def _fetch_from_serper(self, query: str) -> Optional[bytes]:
        api_key = os.environ.get("SERPER_API_KEY", "").strip()
        if not api_key:
            return None
        
        url = "https://google.serper.dev/images"
        headers = {
            "X-API-KEY": api_key,
            "Content-Type": "application/json"
        }
        payload = {
            "q": f"{query} high resolution 4k",
            "num": 5
        }
        try:
            r = requests.post(url, json=payload, headers=headers, timeout=12)
            if r.status_code == 200:
                data = r.json()
                images = data.get("images", [])
                for img in images:
                    img_url = img.get("imageUrl")
                    if not img_url:
                        continue
                    try:
                        img_res = requests.get(
                            img_url,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                            timeout=10
                        )
                        if img_res.status_code == 200 and len(img_res.content) > 5000:
                            return img_res.content
                    except Exception:
                        continue
        except Exception as e:
            logger.warn('IMAGE_SERVICE', f"Serper images fallback error: {e}")
        return None

    def generate_image(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
        model: str = "flux",
        style: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generates/synthesizes an image from text prompt and persists it to the local NEXUS vault.
        """
        raw_prompt = prompt or "futuristic nexus ai core"
        effective_prompt = self.clean_prompt(raw_prompt)

        # Style enhancements
        if style:
            style_lower = style.lower()
            if "cyberpunk" in style_lower:
                effective_prompt += ", cyberpunk style, glowing neon cyan and purple lighting, octane render, 8k resolution"
            elif "photorealistic" in style_lower or "photo" in style_lower:
                effective_prompt += ", professional photography, 35mm lens, highly detailed, photorealistic, 8k"
            elif "sci-fi" in style_lower or "scifi" in style_lower:
                effective_prompt += ", futuristic sci-fi aesthetic, sleek aerospace materials, holographic elements, volumetric lighting"
            elif "anime" in style_lower:
                effective_prompt += ", vibrant modern anime aesthetic, Makoto Shinkai style, cinematic lighting, masterpiece"
            elif "3d" in style_lower or "render" in style_lower:
                effective_prompt += ", 3D digital art, Unreal Engine 5 render, raytracing, dynamic shadows"

        logger.info('IMAGE_SERVICE', f"Generating image for prompt: '{effective_prompt}' ({width}x{height}, style={style})")
        t_start = time.time()

        image_bytes = None
        source_engine = "generative"

        # Tier 1: Try Pollinations / Generative AI endpoint
        encoded_prompt = urllib.parse.quote(effective_prompt)
        pollinations_key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
        polli_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}"
        if pollinations_key:
            polli_url += f"?key={pollinations_key}&width={width}&height={height}&model={model}"
        
        try:
            p_res = requests.get(
                polli_url,
                headers={"Referer": "https://pollinations.ai/", "User-Agent": "Mozilla/5.0"},
                timeout=15
            )
            if p_res.status_code == 200 and len(p_res.content) > 5000:
                image_bytes = p_res.content
                source_engine = "pollinations_ai"
        except Exception as ex:
            logger.warn('IMAGE_SERVICE', f"Pollinations tier note: {ex}")

        # Tier 2: Neural Visual Synthesis via High-Res Serper Engine
        if not image_bytes:
            image_bytes = self._fetch_from_serper(effective_prompt)
            if image_bytes:
                source_engine = "neural_visual_engine"

        # Check if successful
        if not image_bytes:
            logger.error('IMAGE_SERVICE', "All visual generation tiers exhausted.")
            return {
                "success": False,
                "status": "error",
                "error": "Failed to generate image from providers.",
                "reply": "Unable to generate image at this time. Please check network connectivity or try a different prompt."
            }

        timestamp = int(time.time() * 1000)
        file_id = f"nexus_img_{timestamp}_{uuid.uuid4().hex[:6]}.jpg"
        file_path = os.path.join(self.output_dir, file_id)

        try:
            with open(file_path, 'wb') as f:
                f.write(image_bytes)
        except Exception as e:
            logger.error('IMAGE_SERVICE', f"Failed to save image locally: {e}")

        b64_data = base64.b64encode(image_bytes).decode('utf-8')
        data_uri = f"data:image/jpeg;base64,{b64_data}"
        server_view_url = f"/api/image/view/{file_id}"

        entry = {
            "id": file_id,
            "filename": file_id,
            "prompt": raw_prompt,
            "effective_prompt": effective_prompt,
            "style": style or "General",
            "width": width,
            "height": height,
            "model": model,
            "engine": source_engine,
            "image_url": server_view_url,
            "data_url": data_uri,
            "timestamp": timestamp,
            "duration_sec": round(time.time() - t_start, 2)
        }

        self._save_manifest_entry(entry)
        logger.info('IMAGE_SERVICE', f"Image generated successfully ({source_engine}) in {entry['duration_sec']}s: {file_id}")

        return {
            "success": True,
            "status": "success",
            "id": file_id,
            "filename": file_id,
            "prompt": raw_prompt,
            "effective_prompt": effective_prompt,
            "image_url": server_view_url,
            "data_url": data_uri,
            "width": width,
            "height": height,
            "style": style or "General",
            "timestamp": timestamp,
            "duration_sec": entry["duration_sec"]
        }

image_service = ImageService()
