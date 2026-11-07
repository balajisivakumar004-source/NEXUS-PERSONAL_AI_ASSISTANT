"""
tests/test_concurrent_conversation_storage.py
Comprehensive concurrency and atomic storage test for server/sync_manager.py.
Verifies multi-threaded and multi-process write safety, file locking, atomic replacement,
and zero message loss under concurrent contention using isolated temporary test files.
"""

import unittest
import os
import sys
import tempfile
import shutil
import time
import json
import threading
import multiprocessing

# Add project root to sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from server import sync_manager


def _mp_worker(temp_file_path, session_id, worker_idx, num_messages, barrier):
    """Worker function executed in a separate operating system process."""
    # Point sync_manager to the isolated test file
    os.environ["NEXUS_CONVERSATIONS_FILE"] = temp_file_path
    sync_manager.CONVERSATIONS_FILE = temp_file_path
    
    # Wait for all processes to be ready before unleashing concurrent writes
    barrier.wait()
    
    for i in range(num_messages):
        msg_id = f"proc-msg-{worker_idx}-{i}-{time.time_ns()}"
        req_id = f"req-proc-{worker_idx}-{i}"
        content = f"Process {worker_idx} message {i}"
        success = sync_manager.append_message(
            role="user",
            content=content,
            message_id=msg_id,
            request_id=req_id,
            session_id=session_id
        )
        if not success:
            raise RuntimeError(f"Process {worker_idx} failed to append message {i}")


class TestConcurrentConversationStorage(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="nexus_sync_test_")
        self.test_conv_file = os.path.join(self.test_dir, "conversations.json")
        self.orig_file = sync_manager.CONVERSATIONS_FILE
        self.orig_env_conv = os.environ.get("NEXUS_CONVERSATIONS_FILE")
        os.environ["NEXUS_CONVERSATIONS_FILE"] = self.test_conv_file
        sync_manager.CONVERSATIONS_FILE = self.test_conv_file

    def tearDown(self):
        if self.orig_env_conv is not None:
            os.environ["NEXUS_CONVERSATIONS_FILE"] = self.orig_env_conv
        else:
            os.environ.pop("NEXUS_CONVERSATIONS_FILE", None)
        sync_manager.CONVERSATIONS_FILE = self.orig_file
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_multi_threaded_concurrent_writes(self):
        """Test simultaneous writes from 25 threads with zero message loss."""
        session_id = "test_thread_session"
        num_threads = 25
        messages_per_thread = 4
        expected_total = num_threads * messages_per_thread
        
        errors = []
        barrier = threading.Barrier(num_threads)

        def thread_worker(tid):
            try:
                barrier.wait()
                for i in range(messages_per_thread):
                    m_id = f"thread-msg-{tid}-{i}"
                    r_id = f"req-thread-{tid}-{i}"
                    ok = sync_manager.append_message(
                        role="user",
                        content=f"Thread {tid} message {i}",
                        message_id=m_id,
                        request_id=r_id,
                        session_id=session_id
                    )
                    if not ok:
                        errors.append(f"Thread {tid} failed to append message {i}")
            except Exception as e:
                errors.append(f"Thread {tid} exception: {e}")

        threads = [threading.Thread(target=thread_worker, args=(t,)) for t in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Thread errors occurred: {errors}")

        # Verify JSON file integrity
        self.assertTrue(os.path.exists(self.test_conv_file))
        with open(self.test_conv_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        self.assertIn(session_id, data)
        saved_messages = data[session_id].get("messages", [])
        self.assertEqual(len(saved_messages), expected_total,
                         f"Expected {expected_total} messages, found {len(saved_messages)}")

        # Verify message IDs are all distinct
        saved_ids = {m["message_id"] for m in saved_messages}
        self.assertEqual(len(saved_ids), expected_total)

    def test_separate_process_write_safety(self):
        """Test separate operating system processes appending concurrently using OS file locking."""
        session_id = "test_proc_session"
        num_procs = 4
        messages_per_proc = 5
        expected_total = num_procs * messages_per_proc

        barrier = multiprocessing.Barrier(num_procs)
        procs = []

        for p_idx in range(num_procs):
            p = multiprocessing.Process(
                target=_mp_worker,
                args=(self.test_conv_file, session_id, p_idx, messages_per_proc, barrier)
            )
            procs.append(p)

        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=30)
            self.assertEqual(p.exitcode, 0, f"Process {p} failed or timed out with exitcode {p.exitcode}")

        # Verify JSON file is valid JSON and all messages saved
        self.assertTrue(os.path.exists(self.test_conv_file))
        with open(self.test_conv_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        self.assertIn(session_id, data)
        saved_messages = data[session_id].get("messages", [])
        self.assertEqual(len(saved_messages), expected_total,
                         f"Expected {expected_total} messages from processes, got {len(saved_messages)}")

    def test_no_temporary_file_collisions_and_cleanup(self):
        """Verify temporary files use unique descriptors and no leftover .tmp files remain."""
        session_id = "test_cleanup_session"
        for i in range(20):
            sync_manager.append_message(
                role="assistant",
                content=f"Cleanup check {i}",
                request_id=f"req-clean-{i}",
                session_id=session_id
            )

        # Ensure no leftover .tmp files exist in test directory
        files_in_dir = os.listdir(self.test_dir)
        tmp_files = [f for f in files_in_dir if ".tmp." in f]
        self.assertEqual(len(tmp_files), 0, f"Leftover temporary files found: {tmp_files}")

    def test_concurrent_reads_and_writes_no_partial_json(self):
        """Verify concurrent readers never encounter truncated or invalid JSON while writers are active."""
        session_id = "test_read_write_session"
        stop_event = threading.Event()
        read_errors = []

        def reader_loop():
            while not stop_event.is_set():
                try:
                    data = sync_manager.load_conversations()
                    self.assertIsInstance(data, dict)
                    history = sync_manager.get_session_history(session_id)
                    self.assertIsInstance(history, list)
                except Exception as e:
                    read_errors.append(f"Reader encountered error: {e}")
                time.sleep(0.005)

        readers = [threading.Thread(target=reader_loop) for _ in range(5)]
        for r in readers:
            r.start()

        # Perform 30 rapid writes
        for i in range(30):
            sync_manager.append_message(
                role="user",
                content=f"Rapid write {i}",
                request_id=f"req-rw-{i}",
                session_id=session_id
            )
            time.sleep(0.002)

        stop_event.set()
        for r in readers:
            r.join()

        self.assertEqual(len(read_errors), 0, f"Readers saw invalid/partial JSON: {read_errors}")


if __name__ == "__main__":
    unittest.main()
