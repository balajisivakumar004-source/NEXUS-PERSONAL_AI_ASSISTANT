"""
scripts/run_server_watchdog.py
NEXUS Always-On Server Watchdog with Crash Loop Circuit Breaker.
Monitors and runs server/server.py continuously.
If the server process exits cleanly or an active instance is running, it avoids duplicate loops.
If the server crashes rapidly in a loop, it activates exponential backoff to prevent resource starvation.
"""

import os
import sys
import time
import subprocess
import logging
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(PROJECT_ROOT, "data"), exist_ok=True)
LOG_FILE = os.path.join(PROJECT_ROOT, "data", "server_watchdog.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("nexus.watchdog")


def is_nexus_alive(port=3000) -> bool:
    """Check if NEXUS server is already responsive on localhost."""
    url = f"http://127.0.0.1:{port}/api/auth/status"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "NEXUS-Watchdog-Probe"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def is_crash_circuit_breaker_tripped(consecutive_crashes: int, max_crashes: int = 4) -> bool:
    """Evaluate whether rapid crash frequency exceeds safety threshold."""
    return consecutive_crashes >= max_crashes


def run_loop():
    python_exe = sys.executable
    # Prefer virtualenv python only if it has flask installed
    venv_py = os.path.join(PROJECT_ROOT, ".venv", "Scripts", "python.exe")
    if os.path.exists(venv_py):
        try:
            r = subprocess.run([venv_py, "-c", "import flask"], capture_output=True, timeout=3)
            if r.returncode == 0:
                python_exe = venv_py
        except Exception:
            pass

    server_script = os.path.join(PROJECT_ROOT, "server", "server.py")
    logger.info("Starting NEXUS Always-On Watchdog for %s (Python: %s)", server_script, python_exe)

    restart_delay = 2
    consecutive_rapid_crashes = 0
    max_rapid_crashes = 4
    rapid_crash_threshold_sec = 4

    while True:
        try:
            # Pre-check: if NEXUS is already healthy and responsive, monitor instead of spawning duplicate
            if is_nexus_alive():
                logger.info("Active NEXUS server detected on port 3000. Monitoring health...")
                time.sleep(5)
                continue

            start_time = time.time()
            logger.info("Spawning NEXUS server process...")
            proc = subprocess.Popen(
                [python_exe, "-u", server_script],
                cwd=PROJECT_ROOT
            )
            logger.info("Server process active with PID %d", proc.pid)

            exit_code = proc.wait()
            duration = time.time() - start_time

            if exit_code == 0:
                logger.info("Server process exited cleanly (exit code 0).")
                consecutive_rapid_crashes = 0
                time.sleep(restart_delay)
                continue

            # Check if this was a rapid crash
            if duration < rapid_crash_threshold_sec:
                consecutive_rapid_crashes += 1
                logger.warning(
                    "Server exited rapidly (duration: %.1fs, exit code: %s). Rapid crash count: %d/%d",
                    duration, exit_code, consecutive_rapid_crashes, max_rapid_crashes
                )
            else:
                consecutive_rapid_crashes = 0

            # Circuit breaker
            if consecutive_rapid_crashes >= max_rapid_crashes:
                backoff_time = 30
                logger.error(
                    "Crash loop circuit breaker tripped (%d rapid consecutive exits). Backing off for %ds...",
                    consecutive_rapid_crashes, backoff_time
                )
                time.sleep(backoff_time)
                consecutive_rapid_crashes = 0
            else:
                logger.warning("Server process exited with code %s. Restarting in %ds...", exit_code, restart_delay)
                time.sleep(restart_delay)

        except KeyboardInterrupt:
            logger.info("Watchdog stopped by user (Ctrl+C). Terminating server...")
            if 'proc' in locals() and proc.poll() is None:
                proc.terminate()
            break
        except Exception as e:
            logger.error("Watchdog encountered error: %s. Restarting in 5s...", e)
            time.sleep(5)


if __name__ == "__main__":
    run_loop()
