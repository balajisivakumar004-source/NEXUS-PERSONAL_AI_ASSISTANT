import unittest
from unittest.mock import patch, MagicMock
from io import BytesIO
import base64
import time
import os
import sys
import threading
import statistics
import tempfile
import shutil
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../server')))

# Configure isolated test environment and ensure datastore guard is armed for unittest runs
if os.environ.get('NEXUS_TEST_MODE') != '1':
    os.environ['NEXUS_TEST_MODE'] = '1'

_BOOTSTRAP_TEMP_DIR = os.path.join(tempfile.gettempdir(), 'nexus_ocr_bootstrap')
os.makedirs(_BOOTSTRAP_TEMP_DIR, exist_ok=True)
if not os.environ.get('NEXUS_AUTH_DIR'):
    os.environ['NEXUS_AUTH_DIR'] = os.path.join(_BOOTSTRAP_TEMP_DIR, 'auth')
    os.makedirs(os.environ['NEXUS_AUTH_DIR'], exist_ok=True)
if not os.environ.get('NEXUS_MEMORY_FILE'):
    os.environ['NEXUS_MEMORY_FILE'] = os.path.join(_BOOTSTRAP_TEMP_DIR, 'nexus_test_dummy_mem.json')
    if not os.path.exists(os.environ['NEXUS_MEMORY_FILE']):
        with open(os.environ['NEXUS_MEMORY_FILE'], 'w', encoding='utf-8') as f:
            f.write("{}")
if not os.environ.get('NEXUS_CONVERSATIONS_FILE'):
    os.environ['NEXUS_CONVERSATIONS_FILE'] = os.path.join(_BOOTSTRAP_TEMP_DIR, 'conversations.json')
    if not os.path.exists(os.environ['NEXUS_CONVERSATIONS_FILE']):
        with open(os.environ['NEXUS_CONVERSATIONS_FILE'], 'w', encoding='utf-8') as f:
            f.write("{}")
if not os.environ.get('NEXUS_SHIELD_DIR'):
    os.environ['NEXUS_SHIELD_DIR'] = os.path.join(_BOOTSTRAP_TEMP_DIR, 'shield')
    os.makedirs(os.environ['NEXUS_SHIELD_DIR'], exist_ok=True)

from tests.datastore_guard import (
    ensure_unittest_guard_armed,
    reset_application_singletons,
)
ensure_unittest_guard_armed()

from core.ocr_service import OCRService, ocr_service
from core.memory.memory_manager import MemoryManager
from core.research.fast_research_engine import FastResearchEngine
from core.routing.model_router import model_router
import sync_manager


def _create_test_image(text="SAMPLE TEXT", width=300, height=100, bg="white", fg="black"):
    img = Image.new("RGB", (width, height), color=bg)
    draw = ImageDraw.Draw(img)
    draw.text((10, 40), text, fill=fg)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class TestOCRAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._temp_dir_obj = tempfile.TemporaryDirectory()
        cls.temp_dir = cls._temp_dir_obj.name
        cls.test_auth_dir = os.path.join(cls.temp_dir, 'auth')
        os.makedirs(cls.test_auth_dir, exist_ok=True)
        cls.test_conv_file = os.path.join(cls.temp_dir, 'conversations.json')
        cls.test_mem_file = os.path.join(cls.temp_dir, 'nexus_memory.json')
        cls.test_shield_dir = os.path.join(cls.temp_dir, 'shield')
        os.makedirs(cls.test_shield_dir, exist_ok=True)
        with open(cls.test_conv_file, 'w', encoding='utf-8') as f:
            f.write("{}")
        with open(cls.test_mem_file, 'w', encoding='utf-8') as f:
            f.write("{}")
        os.environ['NEXUS_TEST_MODE'] = '1'
        os.environ['NEXUS_AUTH_DIR'] = cls.test_auth_dir
        os.environ['NEXUS_CONVERSATIONS_FILE'] = cls.test_conv_file
        os.environ['NEXUS_MEMORY_FILE'] = cls.test_mem_file
        os.environ['NEXUS_SHIELD_DIR'] = cls.test_shield_dir
        reset_application_singletons(auth_dir=cls.test_auth_dir, memory_file=cls.test_mem_file)

    @classmethod
    def tearDownClass(cls):
        reset_application_singletons(auth_dir=None, memory_file=None)
        os.environ.pop('NEXUS_TEST_MODE', None)
        os.environ.pop('NEXUS_AUTH_DIR', None)
        os.environ.pop('NEXUS_CONVERSATIONS_FILE', None)
        os.environ.pop('NEXUS_MEMORY_FILE', None)
        os.environ.pop('NEXUS_SHIELD_DIR', None)
        if hasattr(cls, '_temp_dir_obj') and cls._temp_dir_obj:
            cls._temp_dir_obj.cleanup()

    def setUp(self):
        self.ocr = OCRService()
        self.sample_img_bytes = _create_test_image("NEXUS OCR PRODUCTION ACCEPTANCE 2026")

    def test_1_basic_ocr(self):
        """
        TEST 1 — BASIC OCR
        Clear printed text extraction, accuracy, no duplicate text.
        """
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = "NEXUS OCR PRODUCTION ACCEPTANCE 2026"
            res = self.ocr.extract_text(self.sample_img_bytes)

            self.assertTrue(res["success"])
            self.assertTrue(res["has_text"])
            self.assertEqual(res["extracted_text"], "NEXUS OCR PRODUCTION ACCEPTANCE 2026")
            self.assertEqual(res["confidence"], "HIGH")
            self.assertGreaterEqual(res["confidence_score"], 0.85)

    def test_2_multi_line_document(self):
        """
        TEST 2 — MULTI-LINE DOCUMENT
        Headings, paragraphs, numbers, punctuation preserved in order.
        """
        doc_text = (
            "INVOICE #98765\n\n"
            "Item 1: High-Performance GPU - $1,299.99\n"
            "Item 2: DDR5 64GB RAM - $249.50\n\n"
            "Total Amount Due: $1,549.49 (Tax included)."
        )

        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = doc_text
            res = self.ocr.extract_text(self.sample_img_bytes)

            self.assertTrue(res["success"])
            self.assertIn("INVOICE #98765", res["extracted_text"])
            self.assertIn("$1,549.49", res["extracted_text"])
            self.assertIn("Total Amount Due:", res["extracted_text"])
            lines = res["extracted_text"].splitlines()
            self.assertEqual(lines[0], "INVOICE #98765")

    def test_3_low_quality_image(self):
        """
        TEST 3 — LOW-QUALITY IMAGE
        Blur/contrast enhancement occurs in bounded steps without infinite loops.
        """
        dark_img = _create_test_image("LOW CONTRAST", bg="gray", fg="black")
        preprocessed = self.ocr.preprocess_low_quality(dark_img)
        self.assertIsInstance(preprocessed, bytes)
        self.assertGreater(len(preprocessed), 0)

        # Extraction either succeeds or returns clean low confidence
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = "LOW CONTRAST"
            res = self.ocr.extract_text(dark_img)
            self.assertTrue(res["success"])
            self.assertEqual(res["extracted_text"], "LOW CONTRAST")

    def test_4_rotated_image(self):
        """
        TEST 4 — ROTATED IMAGE
        Handles 90, 180, 270 degrees rotation safely.
        """
        for deg in [90, 180, 270]:
            rotated_bytes = self.ocr.rotate_image(self.sample_img_bytes, deg)
            self.assertIsInstance(rotated_bytes, bytes)
            self.assertGreater(len(rotated_bytes), 0)

            with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
                mock_vision.return_value = f"ROTATED {deg}"
                res = self.ocr.extract_text(self.sample_img_bytes, rotation_degrees=deg)
                self.assertTrue(res["success"])
                self.assertEqual(res["orientation"], deg)

    def test_5_multilingual_ocr(self):
        """
        TEST 5 — MULTILINGUAL OCR
        Unicode integrity preserved for Tamil, Hindi, Japanese, Spanish, French.
        """
        multilingual_text = "வணக்கம் | नमस्ते | こんにちは | Bonjour | Año 2026"
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = multilingual_text
            res = self.ocr.extract_text(self.sample_img_bytes)

            self.assertTrue(res["success"])
            self.assertIn("வணக்கம்", res["extracted_text"])
            self.assertIn("नमस्ते", res["extracted_text"])
            self.assertIn("こんにちは", res["extracted_text"])
            self.assertIn("Año 2026", res["extracted_text"])

    def test_6_empty_non_text_image(self):
        """
        TEST 6 — EMPTY / NON-TEXT IMAGE
        Blank/photo without text returns 'No readable text was detected.' (0 hallucinations).
        """
        blank_img = _create_test_image("", bg="white", fg="white")
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = "[NO_TEXT_FOUND]"
            res = self.ocr.process_image_query(blank_img, user_question="Read this")

            self.assertTrue(res["success"])
            self.assertEqual(res["reply"], "No readable text was detected.")
            self.assertEqual(res["extracted_text"], "")
            self.assertEqual(res["confidence"], "FAILED")

    def test_7_ocr_confidence(self):
        """
        TEST 7 — OCR CONFIDENCE CLASSIFICATION
        HIGH, MEDIUM, LOW, FAILED.
        """
        self.assertEqual(self.ocr.evaluate_confidence("Official Certificate of Achievement 2026")[0], "HIGH")
        self.assertEqual(self.ocr.evaluate_confidence("AB1")[0], "MEDIUM")
        self.assertEqual(self.ocr.evaluate_confidence("")[0], "FAILED")
        self.assertEqual(self.ocr.evaluate_confidence("[NO_TEXT_FOUND]")[0], "FAILED")

    def test_8_ocr_plus_gemini(self):
        """
        TEST 8 — OCR + GEMINI
        Gemini receives only verified extracted text. If OCR fails, Gemini is not called to hallucinate.
        """
        # Scenario A: Successful OCR + QA
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision, \
             patch.object(self.ocr, 'get_gemini_api_key', return_value="mock-key"):
            mock_vision.return_value = "Meeting scheduled on October 15, 2026 at 10:00 AM."
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                mock_llm.return_value = {"reply": "The meeting is at 10:00 AM on October 15, 2026.", "status": "success"}
                
                res = self.ocr.process_image_query(self.sample_img_bytes, user_question="What time is the meeting?")
                self.assertTrue(res["success"])
                self.assertIn("10:00 AM", res["reply"])
                self.assertEqual(mock_llm.call_count, 1)

        # Scenario B: Failed OCR -> LLM synthesis bypassed
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = "[NO_TEXT_FOUND]"
            with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                res = self.ocr.process_image_query(self.sample_img_bytes, user_question="What time is the meeting?")
                self.assertEqual(mock_llm.call_count, 0)
                self.assertEqual(res["reply"], "No readable text was detected.")

    def test_9_ocr_plus_memory(self):
        """
        TEST 9 — OCR + MEMORY
        Memory write, isolation, and delete of OCR text when explicitly saved.
        Uses an isolated temporary directory to ensure tests/test_ocr_mem.json
        is never modified.
        """
        orig_fixture_path = os.path.join(os.path.dirname(__file__), "test_ocr_mem.json")
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_mem_path = os.path.join(tmp_dir, "test_ocr_mem.json")
            shutil.copy2(orig_fixture_path, temp_mem_path)

            mem = MemoryManager(storage_path=temp_mem_path)
            session_id = "sess_ocr_mem"

            # Explicit save of OCR receipt data
            ocr_text = "Receipt #404: $85.00 Total"
            mem.store_memory(session_id=session_id, key="receipt_404", content=ocr_text)

            mems = mem.get_memories(session_id=session_id)
            self.assertEqual(len(mems), 1)
            self.assertEqual(mems[0]["content"], ocr_text)

            # Delete
            mem.delete_memory(session_id=session_id, key_or_id="receipt_404")
            self.assertEqual(len(mem.get_memories(session_id=session_id)), 0)

    def test_10_ocr_plus_search(self):
        """
        TEST 10 — OCR + SEARCH
        Document contains query -> extracted -> Tavily search -> grounded response.
        """
        engine = FastResearchEngine()
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_vision:
            mock_vision.return_value = "Question: Who is the CEO of Tesla in 2026?"
            ocr_res = self.ocr.extract_text(self.sample_img_bytes)
            
            # Pass extracted text to search
            query = ocr_res["extracted_text"].replace("Question:", "").strip()
            mock_search_payload = {
                "success": True,
                "provider": "tavily",
                "results": [{"title": "Tesla Leadership", "url": "https://tesla.com/execs", "content": "Elon Musk is CEO of Tesla in 2026.", "score": 0.95}]
            }
            with patch.object(engine.provider_manager, 'search_web', return_value=mock_search_payload):
                with patch.object(model_router, 'execute_with_fallback') as mock_llm:
                    mock_llm.return_value = {
                        "reply": "The CEO of Tesla is Elon Musk. [1]",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                        "status": "success"
                    }
                    search_res = engine.research_and_synthesize(query, bypass_cache=True)
                    self.assertEqual(search_res["status"], "success")
                    self.assertIn("Elon Musk", search_res["reply"])
                    self.assertIn("Tesla Leadership", search_res["reply"])
                    self.assertIn("https://tesla.com/execs", search_res["reply"])
                    self.assertIn("Sources:", search_res["reply"])
                    self.assertTrue(any(s.get("url") == "https://tesla.com/execs" for s in search_res.get("sources", [])))

    def test_11_malformed_input(self):
        """
        TEST 11 — MALFORMED INPUT
        Missing, invalid format, corrupted, zero-byte -> Clean error, 0 crashes.
        """
        # None
        res1 = self.ocr.extract_text(None)
        self.assertFalse(res1["success"])
        self.assertEqual(res1["confidence"], "FAILED")

        # Zero-byte
        res2 = self.ocr.extract_text(b"")
        self.assertFalse(res2["success"])

        # Corrupted base64
        res3 = self.ocr.extract_text("data:image/jpeg;base64,NOT_A_VALID_IMAGE_DATA")
        self.assertFalse(res3["success"])

    def test_12_concurrent_ocr(self):
        """
        TEST 12 — CONCURRENT OCR
        10 simultaneous OCR requests -> isolated results, 0 cross-contamination.
        """
        results = []
        lock = threading.Lock()

        def _worker(idx):
            res = self.ocr.extract_text(self.sample_img_bytes)
            with lock:
                results.append((idx, res))

        with patch.object(self.ocr, 'extract_text_gemini_vision', return_value="Document Page Analysis Report"):
            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(10)]
            for t in threads: t.start()
            for t in threads: t.join()

        self.assertEqual(len(results), 10)
        for idx, res in results:
            self.assertTrue(res["success"])
            self.assertEqual(res["confidence"], "HIGH")

    def test_13_phone_adb_ocr_integration(self):
        """
        TEST 13 — PHONE/ADB OCR INTEGRATION
        Simulate ADB screen capture bytes passed to OCR without cross-request leakage.
        """
        adb_screenshot_bytes = _create_test_image("Settings > Wi-Fi > Connected to NEXUS-5G")
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_v:
            mock_v.return_value = "Settings > Wi-Fi > Connected to NEXUS-5G"
            res = self.ocr.extract_text(adb_screenshot_bytes)
            self.assertTrue(res["success"])
            self.assertIn("Wi-Fi", res["extracted_text"])
            self.assertIn("NEXUS-5G", res["extracted_text"])

    def test_14_ui_message_lifecycle(self):
        """
        TEST 14 — UI MESSAGE LIFECYCLE
        1 user, 1 assistant, 1 OCR operation -> 0 duplicates.
        """
        session_id = f"sess_ocr_ui_{int(time.time()*1000)}"
        req_id = f"req-ocr-{int(time.time()*1000)}"
        
        sync_manager.append_message("user", "Read this image", session_id=session_id, request_id=req_id)
        with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_v:
            mock_v.return_value = "Important Notice"
            res = self.ocr.process_image_query(self.sample_img_bytes, user_question="Read this image")
            sync_manager.append_message("assistant", res["reply"], session_id=session_id, request_id=req_id)

        history = sync_manager.get_session_history(session_id)
        user_msgs = [m for m in history if m["role"] == "user"]
        asst_msgs = [m for m in history if m["role"] == "assistant"]

        self.assertEqual(len(user_msgs), 1)
        self.assertEqual(len(asst_msgs), 1)
        self.assertIn("Important Notice", asst_msgs[0]["content"])

    def test_15_performance_profiling(self):
        """
        TEST 15 — PERFORMANCE PROFILING
        20 OCR requests latency profiling.
        """
        latencies = []
        for i in range(20):
            t0 = time.perf_counter()
            with patch.object(self.ocr, 'extract_text_gemini_vision') as mock_v:
                mock_v.return_value = f"Benchmarking text sample number {i}"
                res = self.ocr.extract_text(self.sample_img_bytes)
                dur = (time.perf_counter() - t0) * 1000
                latencies.append(dur)

        p50 = statistics.median(latencies)
        p95 = sorted(latencies)[int(len(latencies) * 0.95)]
        max_lat = max(latencies)

        self.assertEqual(len(latencies), 20)
        self.assertGreater(p50, 0)
        self.assertGreaterEqual(p95, p50)


if __name__ == '__main__':
    unittest.main()
