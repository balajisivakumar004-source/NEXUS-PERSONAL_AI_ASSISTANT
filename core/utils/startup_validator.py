"""
core/utils/startup_validator.py
Enterprise Startup & Lifecycle Validator for NEXUS.
Guarantees runtime version verification, safe port binding,
instance deduplication, PID file tracking, and graceful signal-based shutdown.
"""

import os
import sys
import socket
import atexit
import signal
import json
import urllib.request
import urllib.error

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PID_FILE = os.path.join(PROJECT_ROOT, "data", "nexus_server.pid")

MINIMUM_PYTHON_VERSION = (3, 10)


def verify_python_version() -> bool:
    """Ensure current Python interpreter meets minimum requirements."""
    current = sys.version_info[:2]
    if current < MINIMUM_PYTHON_VERSION:
        print(f"[FATAL] Unsupported Python version {sys.version}. NEXUS requires Python >= 3.10.")
        return False
    return True


def check_port_availability(host: str, port: int) -> str:
    """
    Test port binding to determine availability.
    Returns:
      'AVAILABLE': Port is free to bind.
      'NEXUS_RUNNING': Port is occupied and responding as an active NEXUS instance.
      'PORT_OCCUPIED_OTHER': Port is occupied by another process.
    """
    # 1. Attempt test bind
    test_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        test_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        test_sock.bind((host, port))
        test_sock.close()
        return "AVAILABLE"
    except OSError:
        pass
    finally:
        try:
            test_sock.close()
        except Exception:
            pass

    # 2. Port is bound. Probe if it's NEXUS
    probe_url = f"http://{host}:{port}/api/auth/status"
    try:
        req = urllib.request.Request(probe_url, headers={"User-Agent": "NEXUS-Instance-Probe"})
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if "authenticated" in data and ("success" in data or "configured" in data):
                return "NEXUS_RUNNING"
    except Exception:
        pass

    return "PORT_OCCUPIED_OTHER"


def acquire_pid_file() -> bool:
    """Write current process PID to data/nexus_server.pid with stale file detection."""
    os.makedirs(os.path.dirname(PID_FILE), exist_ok=True)
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, 'r') as f:
                old_pid = int(f.read().strip())
            
            # Check if old_pid is running
            import psutil
            if psutil.pid_exists(old_pid):
                try:
                    proc = psutil.Process(old_pid)
                    if "python" in proc.name().lower():
                        # A living python server process already holds this PID
                        return False
                except Exception:
                    pass
            # Stale PID file
            print(f"[NEXUS Startup] Reclaiming stale PID file (previous PID {old_pid} no longer active).")
        except Exception:
            pass

    try:
        with open(PID_FILE, 'w') as f:
            f.write(str(os.getpid()))
        return True
    except Exception as e:
        print(f"[WARN] Failed to write PID file: {e}")
        return True


def remove_pid_file():
    """Remove PID file on clean shutdown."""
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, 'r') as f:
                pid = int(f.read().strip())
            if pid == os.getpid():
                os.remove(PID_FILE)
        except Exception:
            pass


def register_shutdown_handlers():
    """Register graceful shutdown handlers for process signals and atexit."""
    atexit.register(remove_pid_file)

    def _signal_handler(signum, frame):
        print(f"\n[NEXUS Server] Received signal {signum}. Initiating graceful shutdown...")
        remove_pid_file()
        sys.exit(0)

    try:
        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)
    except Exception:
        pass


def execute_preflight_checks(host: str, port: int) -> bool:
    """
    Run complete pre-flight validation before starting the Flask server.
    Returns True if server should proceed with app.run(), False if it must halt.
    """
    if not verify_python_version():
        sys.exit(1)

    port_status = check_port_availability(host, port)
    if port_status == "NEXUS_RUNNING":
        print(f"[NEXUS Startup] Active NEXUS server is already running on http://{host}:{port}.")
        print("[NEXUS Startup] Duplicate instance spawn prevented.")
        sys.exit(0)
    elif port_status == "PORT_OCCUPIED_OTHER":
        print(f"[FATAL ERROR] Port {port} on {host} is occupied by another process.")
        print(f"[FATAL ERROR] Please terminate the conflicting process or change PORT in .env.")
        sys.exit(1)

    acquire_pid_file()
    register_shutdown_handlers()
    return True
