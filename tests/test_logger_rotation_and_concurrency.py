import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.logger.logger import Logger


class TestLoggerRotationAndConcurrency(unittest.TestCase):
    """Focused MAINT-D-01 tests for thread-safe, bounded, isolated Logger rotation."""

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="nexus_logger_maint_d01_")
        self.tmp_root = Path(self._tmp_dir.name)
        self.log_dir = self.tmp_root / "logs"
        self.env_patcher = mock.patch.dict(
            os.environ,
            {
                "NEXUS_TEST_MODE": "1",
                "NEXUS_TEST_DATA_DIR": str(self.tmp_root),
                "NEXUS_LOG_DIR": str(self.log_dir),
            },
            clear=False,
        )
        self.env_patcher.start()

    def tearDown(self):
        self.env_patcher.stop()
        self._tmp_dir.cleanup()

    def _collect_stream_files(self, base_path: Path):
        files = []
        idx = 1
        while True:
            rotated = Path(f"{base_path}.{idx}")
            if not rotated.exists():
                break
            files.append(rotated)
            idx += 1
        if base_path.exists():
            files.append(base_path)
        return files

    def test_rotation_threshold_and_retention_both_streams(self):
        lgr = Logger(max_bytes=512, backup_count=3)
        for i in range(40):
            lgr.info("ROTATE", f"plain-log-entry-{i:03d}-padding-to-exceed-threshold")
            lgr.log_structured(f"req-{i:03d}", "stage", "openai", float(i), "ok", details={"i": i})

        log_base = Path(lgr.log_file)
        struct_base = Path(lgr.structured_log_file)
        self.assertTrue(log_base.exists())
        self.assertTrue(struct_base.exists())

        log_backups = [p for p in self._collect_stream_files(log_base) if p != log_base]
        struct_backups = [p for p in self._collect_stream_files(struct_base) if p != struct_base]
        self.assertEqual(len(log_backups), 3)
        self.assertEqual(len(struct_backups), 3)
        self.assertFalse(Path(f"{log_base}.4").exists())
        self.assertFalse(Path(f"{struct_base}.4").exists())
        self.assertLessEqual(log_base.stat().st_size, 512)
        self.assertLessEqual(struct_base.stat().st_size, 512)

    def test_excess_rotated_files_cleaned_and_zero_backup_count(self):
        self.log_dir.mkdir(parents=True, exist_ok=True)
        lgr = Logger(max_bytes=200, backup_count=2)
        lgr.reconfigure()
        struct_base = Path(lgr.structured_log_file)

        # Pre-seed an excess .3 backup file alongside an active oversized file
        struct_base.write_text("x" * 250 + "\n", encoding="utf-8")
        Path(f"{struct_base}.1").write_text("b1\n", encoding="utf-8")
        Path(f"{struct_base}.2").write_text("b2\n", encoding="utf-8")
        Path(f"{struct_base}.3").write_text("excess-b3\n", encoding="utf-8")

        lgr.log_structured("req-clean", "stage", "prov", 1.2, "ok")
        self.assertTrue(Path(f"{struct_base}.1").exists())
        self.assertTrue(Path(f"{struct_base}.2").exists())
        self.assertFalse(Path(f"{struct_base}.3").exists())

        # backup_count=0 truncates/replaces without creating .1 backups
        lgr_zero = Logger(max_bytes=120, backup_count=0)
        for i in range(10):
            lgr_zero.info("ZERO", f"entry-{i}-" + ("z" * 40))
        self.assertFalse(Path(f"{lgr_zero.log_file}.1").exists())

    def test_concurrent_multithreaded_writes_and_jsonl_integrity(self):
        lgr = Logger(max_bytes=2048, backup_count=4)
        num_threads = 10
        msgs_per_thread = 30
        errors = []
        barrier = threading.Barrier(num_threads)

        def worker(tid: int):
            try:
                barrier.wait(timeout=5.0)
                for j in range(msgs_per_thread):
                    lgr.info("CONC", f"thread={tid} seq={j}")
                    lgr.log_structured(
                        request_id=f"t{tid}-r{j}",
                        stage="concurrent_test",
                        provider="TEST_PROV",
                        latency_ms=1.25 + j,
                        status="ok",
                        attempt=1,
                        details={"tid": tid, "seq": j},
                    )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)

        self.assertEqual(errors, [])

        # Every line in active + rotated plain logs must be complete and non-interleaved.
        log_files = self._collect_stream_files(Path(lgr.log_file))
        self.assertGreaterEqual(len(log_files), 2)
        plain_lines = []
        for lf in log_files:
            for line in lf.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.assertIn("[INFO] [CONC] thread=", line)
                    plain_lines.append(line)
        self.assertGreater(len(plain_lines), msgs_per_thread)

        # Every non-empty line in active + rotated JSONL files must parse as a valid JSON object.
        struct_files = self._collect_stream_files(Path(lgr.structured_log_file))
        self.assertGreaterEqual(len(struct_files), 2)
        self.assertLessEqual(len(struct_files) - 1, 4)
        parsed_records = []
        for sf in struct_files:
            for line in sf.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    obj = json.loads(line)
                    self.assertIsInstance(obj, dict)
                    for key in ("timestamp", "request_id", "stage", "provider", "latency_ms", "status", "attempt", "details"):
                        self.assertIn(key, obj)
                    self.assertEqual(obj["provider"], "test_prov")
                    parsed_records.append(obj)
        self.assertGreater(len(parsed_records), msgs_per_thread)

    def test_path_isolation_and_freeze_protection(self):
        lgr = Logger()
        self.assertIsNone(lgr.log_dir)
        lgr.info("ISO", "hello")
        self.assertTrue(Path(lgr.log_file).is_relative_to(self.tmp_root))
        self.assertTrue(Path(lgr.structured_log_file).is_relative_to(self.tmp_root))

        with mock.patch.dict(os.environ, {"NEXUS_TEST_MODE": "0"}, clear=False):
            with self.assertRaises(RuntimeError):
                lgr.info("ISO", "must-fail")
            with self.assertRaises(RuntimeError):
                lgr.log_structured("r", "s", "p", 1.0, "ok")

    def test_sanitizer_and_api_compatibility(self):
        lgr = Logger()
        lgr.warn("SEC", "Bearer secret.jwt.token tvly-12345678901234567890 api_key=sk-1234567890abcdefghij12345")
        lgr.success("SEC", "sess_0123456789abcdef0123")
        lgr.error("SEC", "boom", RuntimeError("password=mysecret"))

        content = Path(lgr.log_file).read_text(encoding="utf-8")
        self.assertIn("[REDACTED_TOKEN]", content)
        self.assertIn("[REDACTED_API_KEY]", content)
        self.assertIn('api_key: "[REDACTED]"', content)
        self.assertIn("[REDACTED_SESSION_ID]", content)
        self.assertNotIn("secret.jwt.token", content)
        self.assertNotIn("tvly-12345678901234567890", content)
        self.assertNotIn("sk-1234567890abcdefghij12345", content)
        self.assertNotIn("mysecret", content)

        lgr.log_structured(
            "req-san",
            "auth",
            "TestProvider",
            2.345,
            "ok",
            details={"authorization": "Bearer abc", "nested": "tvly-12345678901234567890"},
        )
        rec = json.loads(Path(lgr.structured_log_file).read_text(encoding="utf-8").strip())
        self.assertEqual(rec["provider"], "testprovider")
        self.assertEqual(rec["latency_ms"], 2.35)
        self.assertEqual(rec["details"]["authorization"], "[REDACTED]")
        self.assertEqual(rec["details"]["nested"], "[REDACTED_API_KEY]")


if __name__ == "__main__":
    unittest.main()
