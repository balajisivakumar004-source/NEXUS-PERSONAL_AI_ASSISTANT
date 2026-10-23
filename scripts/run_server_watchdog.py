"""
NEXUS Always-On Server Watchdog.
Monitors and runs server/server.py continuously.
If the server process exits or crashes for any reason, it automatically restarts it.
"""
import os
import sys
import time
import subprocess
import logging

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


def run_loop():
    python_exe = sys.executable
    server_script = os.path.join(PROJECT_ROOT, "server", "server.py")

    logger.info("Starting NEXUS Always-On Watchdog for %s", server_script)

    restart_delay = 2
    while True:
        try:
            logger.info("Spawning NEXUS server process...")
            proc = subprocess.Popen(
                [python_exe, "-u", server_script],
                cwd=PROJECT_ROOT
            )
            logger.info("Server process active with PID %d", proc.pid)

            exit_code = proc.wait()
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
