import os
import re
import json
import base64
import urllib.request
import urllib.parse
import urllib.error
from io import BytesIO
from typing import Dict, Any, Optional, Tuple, List

try:
    from PIL import Image, ImageEnhance, ImageOps, ImageFilter
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


class OCRService:
    """
    Production-Hardened OCR Engine for NEXUS.
    Supports printed text, multi-line documents, multilingual Unicode transcription,
    low-quality enhancement, bounded rotation checks, and explicit confidence classification.
    """

    MAX_IMAGE_DIM = 2048
    MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20MB limit

    def __init__(self):
        self.headers = {
            'User-Agent': 'NEXUS-AI-Assistant/2.0 (OCR Engine)'
        }

    def get_gemini_api_key(self) -> str:
        from core.providers import provider_manager
        return provider_manager.gemini.api_key

    def sanitize_image_bytes(self, image_data: Any) -> Tuple[bytes, str]:
        """
        Accepts raw base64 string, data URL, or bytes.
        Validates structure and returns (sanitized_jpeg_bytes, mime_type).
        Raises ValueError on corrupted, zero-byte, or oversized input.
        """
        if image_data is None:
            raise ValueError("No image data provided.")

        img_bytes = None
        mime_type = "image/jpeg"

        if isinstance(image_data, bytes):
            img_bytes = image_data
        elif isinstance(image_data, str):
            clean_str = image_data.strip()
            if not clean_str:
                raise ValueError("Empty image data string.")
            
            if clean_str.startswith("data:"):
                match = re.match(r'data:([^;]+);base64,(.*)', clean_str, re.DOTALL)
                if match:
                    mime_type = match.group(1)
                    clean_str = match.group(2)

            clean_str = re.sub(r'\s+', '', clean_str)
            try:
                img_bytes = base64.b64decode(clean_str)
            except Exception as ex:
                raise ValueError(f"Base64 decoding failed: {ex}")
        else:
            raise ValueError(f"Unsupported image data type: {type(image_data)}")

        if not img_bytes or len(img_bytes) == 0:
            raise ValueError("Zero-byte image received.")

        if len(img_bytes) > self.MAX_FILE_SIZE_BYTES:
            raise ValueError(f"Image exceeds maximum allowable size of {self.MAX_FILE_SIZE_BYTES // (1024*1024)}MB.")

        # PIL validation and bounded preprocessing
        if PIL_AVAILABLE:
            try:
                img = Image.open(BytesIO(img_bytes))
                img.verify()  # Validate image integrity
                
                # Reopen for transformation after verify()
                img = Image.open(BytesIO(img_bytes))
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                elif img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")

                # Bounded resize if excessively large
                if max(img.size) > self.MAX_IMAGE_DIM:
                    img.thumbnail((self.MAX_IMAGE_DIM, self.MAX_IMAGE_DIM), Image.Resampling.LANCZOS)

                buf = BytesIO()
                img.save(buf, format="JPEG", quality=90)
                return buf.getvalue(), "image/jpeg"
            except Exception as e:
                if isinstance(e, ValueError):
                    raise
                raise ValueError(f"Invalid or corrupted image format: {e}")

        return img_bytes, mime_type

    def preprocess_low_quality(self, image_bytes: bytes) -> bytes:
        """
        Applies bounded contrast enhancement, grayscale, and sharpening
        for low-contrast or blurred documents without infinite loops.
        """
        if not PIL_AVAILABLE:
            return image_bytes

        try:
            img = Image.open(BytesIO(image_bytes))
            if img.mode != "RGB":
                img = img.convert("RGB")

            # 1. Grayscale conversion for text contrast
            gray = ImageOps.grayscale(img)
            
            # 2. Bounded Autocontrast
            enhanced = ImageOps.autocontrast(gray, cutoff=2)

            # 3. Bounded Sharpness enhancement
            sharpener = ImageEnhance.Sharpness(enhanced)
            sharpened = sharpener.enhance(1.5)

            buf = BytesIO()
            sharpened.convert("RGB").save(buf, format="JPEG", quality=92)
            return buf.getvalue()
        except Exception:
            return image_bytes

    def rotate_image(self, image_bytes: bytes, degrees: int) -> bytes:
        """Rotates an image by 90, 180, or 270 degrees clockwise."""
        if not PIL_AVAILABLE or degrees % 360 == 0:
            return image_bytes

        try:
            img = Image.open(BytesIO(image_bytes))
            # PIL rotate is counter-clockwise; negative for clockwise
            rotated = img.rotate(-degrees, expand=True)
            buf = BytesIO()
            rotated.save(buf, format="JPEG", quality=90)
            return buf.getvalue()
        except Exception:
            return image_bytes

    def evaluate_confidence(self, text: Optional[str]) -> Tuple[str, float]:
        """
        Evaluates extraction confidence:
        HIGH (score >= 0.85)
        MEDIUM (0.50 <= score < 0.85)
        LOW (0.0 < score < 0.50)
        FAILED (score == 0.0)
        """
        if not text or not text.strip() or text.strip() == "[NO_TEXT_FOUND]":
            return "FAILED", 0.0

        clean = text.strip()
        words = clean.split()
        if not words:
            return "FAILED", 0.0

        # Heuristic quality signals: length, word count, valid characters, alphanumeric ratio
        alphanumeric_count = sum(1 for c in clean if c.isalnum() or c in " \n\t.,;:!?-()'\"")
        ratio = alphanumeric_count / max(1, len(clean))

        score = 0.5
        if len(words) >= 3:
            score += 0.2
        if ratio >= 0.85:
            score += 0.25
        if "\n" in clean:
            score += 0.05

        final_score = round(min(1.0, max(0.0, score)), 2)

        if final_score >= 0.85:
            return "HIGH", final_score
        elif final_score >= 0.50:
            return "MEDIUM", final_score
        else:
            return "LOW", final_score

    def extract_text_gemini_vision(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
        """
        Transcribes literal text verbatim from the image using Gemini Vision API.
        """
        from core.providers import provider_manager
        if not provider_manager.gemini.is_available():
            return None

        ocr_system_prompt = (
            "You are a dedicated high-precision Optical Character Recognition (OCR) engine. "
            "Your ONLY task is to extract and transcribe all text, words, numbers, labels, signs, or codes from the image EXACTLY as written. "
            "Preserve original line breaks, paragraph structure, headings, punctuation, and Unicode characters. "
            "Do NOT add conversational greetings, commentary, markdown headings, or explanations. "
            "If the image contains NO readable text or is blank, return exactly '[NO_TEXT_FOUND]'."
        )

        try:
            return provider_manager.gemini.generate_vision(
                image_bytes=image_bytes,
                mime_type=mime_type,
                prompt="Extract all text present in this image verbatim. If no text exists, return [NO_TEXT_FOUND].",
                system_instruction=ocr_system_prompt,
                max_tokens=2048,
                temperature=0.0
            )
        except Exception:
            return None

    def extract_text_ocr_space(self, image_bytes: bytes) -> Optional[str]:
        """Fallback OCR engine using OCR.space API."""
        try:
            b64_img = base64.b64encode(image_bytes).decode('utf-8')
            payload = urllib.parse.urlencode({
                'base64Image': 'data:image/jpeg;base64,' + b64_img,
                'apikey': 'helloworld',
                'language': 'eng',
                'isOverlayRequired': False
            }).encode('utf-8')
            req = urllib.request.Request(
                'https://api.ocr.space/parse/image',
                data=payload,
                headers={'Content-Type': 'application/x-www-form-urlencoded'}
            )
            with urllib.request.urlopen(req, timeout=8) as res:
                data = json.loads(res.read().decode('utf-8'))
                parsed_results = data.get('ParsedResults', [])
                if parsed_results:
                    txt = parsed_results[0].get('ParsedText', '').strip()
                    if txt:
                        return txt
        except Exception as e:
            print(f"[ocr_service] OCR Space fallback notice: {e}")
        return None

    def extract_text(self, image_data: Any, rotation_degrees: int = 0) -> Dict[str, Any]:
        """
        Master extraction entry point.
        Returns structured OCR payload with explicit confidence classification.
        """
        try:
            img_bytes, mime = self.sanitize_image_bytes(image_data)
        except ValueError as ve:
            return {
                "success": False,
                "error": str(ve),
                "extracted_text": "",
                "has_text": False,
                "confidence": "FAILED",
                "confidence_score": 0.0,
                "reply": f"Invalid image: {ve}"
            }
        except Exception as ex:
            return {
                "success": False,
                "error": f"Image processing failed: {ex}",
                "extracted_text": "",
                "has_text": False,
                "confidence": "FAILED",
                "confidence_score": 0.0,
                "reply": f"Unable to process image: {ex}"
            }

        # Apply rotation if specified
        if rotation_degrees % 360 != 0:
            img_bytes = self.rotate_image(img_bytes, rotation_degrees)

        # Primary extraction via Vision
        extracted_text = self.extract_text_gemini_vision(img_bytes, mime)
        if not extracted_text:
            extracted_text = self.extract_text_ocr_space(img_bytes)

        if extracted_text is None:
            return {
                "success": False,
                "error": "OCR engine service unavailable or API key not set.",
                "extracted_text": "",
                "has_text": False,
                "confidence": "FAILED",
                "confidence_score": 0.0,
                "reply": "OCR engine service is temporarily unavailable."
            }

        clean_text = extracted_text.strip()
        if not clean_text or clean_text == "[NO_TEXT_FOUND]" or "no text found" in clean_text.lower():
            return {
                "success": True,
                "extracted_text": "",
                "has_text": False,
                "confidence": "FAILED",
                "confidence_score": 0.0,
                "reply": "No readable text was detected."
            }

        conf_label, conf_score = self.evaluate_confidence(clean_text)

        return {
            "success": True,
            "extracted_text": clean_text,
            "has_text": True,
            "confidence": conf_label,
            "confidence_score": conf_score,
            "orientation": rotation_degrees % 360
        }

    def process_image_query(
        self,
        image_data: Any,
        user_question: Optional[str] = None,
        rotation_degrees: int = 0
    ) -> Dict[str, Any]:
        """
        Extracts OCR text and answers user questions strictly grounded in the extracted text.
        If OCR fails or is empty, Gemini is NOT prompted to fabricate contents.
        """
        ocr_res = self.extract_text(image_data, rotation_degrees=rotation_degrees)
        if not ocr_res.get("success"):
            return {
                "success": False,
                "reply": ocr_res.get("reply", "Sorry, I had trouble reading that image."),
                "extracted_text": "",
                "confidence": "FAILED"
            }

        if not ocr_res.get("has_text"):
            return {
                "success": True,
                "reply": "No readable text was detected.",
                "extracted_text": "",
                "confidence": "FAILED"
            }

        extracted_text = ocr_res.get("extracted_text", "")
        question = (user_question or "").strip()
        lower_q = question.lower()

        # 1. Direct reading / transcription request
        is_read_request = (
            not question or
            any(phrase in lower_q for phrase in [
                "read this", "what does this say", "what does this image say",
                "what does this picture say", "extract text", "read the text",
                "can you read this", "what is written", "transcribe", "show text"
            ])
        )

        if is_read_request:
            if len(extracted_text.splitlines()) <= 2 and len(extracted_text) < 120:
                reply = f"The image says: {extracted_text}"
            else:
                reply = f"Sure. The text says:\n\n{extracted_text}"
            
            return {
                "success": True,
                "reply": reply,
                "extracted_text": extracted_text,
                "confidence": ocr_res.get("confidence", "HIGH"),
                "confidence_score": ocr_res.get("confidence_score", 1.0)
            }

        # 2. Targeted question grounded strictly in OCR extracted text
        api_key = self.get_gemini_api_key()
        if api_key:
            q_system_prompt = (
                "You are NEXUS, an AI assistant. "
                "The user provided an image with the following verified OCR text:\n\n"
                f"--- EXTRACTED OCR TEXT ---\n{extracted_text}\n--------------------------\n\n"
                "Answer the user's specific question directly based STRICTLY on the extracted text above. "
                "If the information is not in the text, state clearly that it is not mentioned. "
                "Do NOT invent or hallucinate facts not present in the text."
            )

            from core.routing import model_router
            router_res = model_router.execute_with_fallback(
                prompt=question,
                system_instruction=q_system_prompt,
                max_tokens=250,
                temperature=0.1
            )
            answer = router_res.get("reply", "")
            if answer:
                return {
                    "success": True,
                    "reply": answer,
                    "extracted_text": extracted_text,
                    "confidence": ocr_res.get("confidence", "HIGH"),
                    "confidence_score": ocr_res.get("confidence_score", 1.0)
                }

        return {
            "success": True,
            "reply": f"The image says: {extracted_text}",
            "extracted_text": extracted_text,
            "confidence": ocr_res.get("confidence", "HIGH")
        }


# Global singleton
ocr_service = OCRService()
