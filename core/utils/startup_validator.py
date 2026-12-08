"""
core/utils/startup_validator.py
Enterprise Startup & Lifecycle Validator for NEXUS.
Guarantees runtime version verification, safe port binding,
instance deduplication, PID file tracking, and graceful signal-based shutdown.
"""

import os
import sys
import math
import uuid
import socket
import atexit
import signal
import json
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from core.config.test_isolation import (
    is_test_mode,
    resolve_path_for_mode,
    resolve_test_contained_path,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PID_FILE = os.path.join(PROJECT_ROOT, "data", "nexus_server.pid")

MINIMUM_PYTHON_VERSION = (3, 10)

_PID_LOCK_FD: Optional[int] = None
_PID_LOCK_PATH: Optional[Path] = None
_PID_FILE_PATH: Optional[Path] = None
_PID_INSTANCE_ID: Optional[str] = None


def verify_python_version() -> bool:
    """Ensure current Python interpreter meets minimum requirements."""
    current = sys.version_info[:2]
    if current < MINIMUM_PYTHON_VERSION:
        print(f"[FATAL] Unsupported Python version {sys.version}. NEXUS requires Python >= 3.10.")
        return False
    return True


import http.client
import ipaddress
import ssl
import urllib.error
import urllib.request


def _resolve_probe_host(host: str) -> str:
    """Resolve the probe target host for HTTPS instance identification."""
    from core.config.tls_config import (
        _normalize_host_token,
        get_advertised_hosts,
        is_wildcard_host,
    )

    if is_wildcard_host(host):
        advertised = get_advertised_hosts(required=False)
        return advertised[0] if advertised else "127.0.0.1"
    cleaned = _normalize_host_token(host)
    return cleaned or "127.0.0.1"


def _format_url_host(host: str) -> str:
    """Bracket IPv6 literals for URL authority formatting."""
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def is_port_available(host: str, port: int) -> bool:
    """
    Advisory TCP port-occupancy check supporting IPv4, IPv6, concrete, and wildcard binds.

    Note: Because the temporary socket is closed before Werkzeug or Cheroot binds,
    this check is strictly advisory (TOCTOU) and does not reserve the port.
    Actual application listener binding remains authoritative.
    """
    from core.config.tls_config import _normalize_host_token

    cleaned = _normalize_host_token(host) or "127.0.0.1"
    family = socket.AF_INET
    bind_addr = cleaned
    try:
        ip_obj = ipaddress.ip_address(cleaned)
        if ip_obj.version == 6:
            family = socket.AF_INET6
    except ValueError:
        try:
            infos = socket.getaddrinfo(cleaned, port, type=socket.SOCK_STREAM)
            if infos:
                family = infos[0][0]
                bind_addr = infos[0][4][0]
        except OSError:
            pass

    test_sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        test_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        test_sock.bind((bind_addr, port))
        return True
    except OSError:
        return False
    finally:
        try:
            test_sock.close()
        except OSError:
            pass


def identify_running_nexus_https(host: str, port: int, timeout: float = 2.0) -> str:
    """
    Identify an existing NEXUS instance over strictly verified HTTPS (/api/auth/status).

    All TLS, certificate, redirect, network, timeout, DNS, and JSON errors are handled
    internally and return 'PORT_OCCUPIED_OTHER' without falling back to HTTP.
    JSON field checks validate response consistency, not independent cryptographic auth.
    """
    from core.config.tls_config import TlsConfigurationError, build_https_opener

    try:
        probe_host = _resolve_probe_host(host)
        url_host = _format_url_host(probe_host)
        probe_url = f"https://{url_host}:{port}/api/auth/status"
        opener = build_https_opener()
        req = urllib.request.Request(
            probe_url,
            headers={"User-Agent": "NEXUS-Instance-Probe"},
            method="GET",
        )
        with opener.open(req, timeout=timeout) as resp:
            if getattr(resp, "status", None) != 200:
                return "PORT_OCCUPIED_OTHER"
            data = json.loads(resp.read().decode("utf-8"))
    except (
        TlsConfigurationError,
        http.client.HTTPException,
        urllib.error.HTTPError,
        urllib.error.URLError,
        ssl.SSLError,
        ConnectionError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        ValueError,
    ):
        return "PORT_OCCUPIED_OTHER"

    if (
        isinstance(data, dict)
        and data.get("success") is True
        and isinstance(data.get("configured"), bool)
        and isinstance(data.get("authenticated"), bool)
        and isinstance(data.get("dev_bypass"), bool)
    ):
        return "NEXUS_RUNNING"
    return "PORT_OCCUPIED_OTHER"


def verify_https_readiness(host: str, port: int, timeout: float = 2.0) -> bool:
    """Optional post-bind readiness check over verified HTTPS (separate from preflight)."""
    return identify_running_nexus_https(host, port, timeout=timeout) == "NEXUS_RUNNING"


def check_port_availability(host: str, port: int) -> str:
    """
    Advisory port availability check separating socket occupancy from HTTPS identification.
    Returns 'AVAILABLE', 'NEXUS_RUNNING', or 'PORT_OCCUPIED_OTHER'.
    """
    if is_port_available(host, port):
        return "AVAILABLE"
    return identify_running_nexus_https(host, port)


def resolve_pid_file_path() -> Path:
    """Resolve PID file path, enforcing strict test-root containment under NEXUS_TEST_MODE=1."""
    return resolve_path_for_mode(
        PID_FILE,
        "nexus_server.pid",
        "NEXUS_PID_FILE",
        auxiliary_suffixes=(".lock", f".tmp.{os.getpid()}"),
    )


def validate_pid_record(data: Any) -> Dict[str, Any]:
    """
    Strictly validate a schema_version=1 JSON PID record.
    Raises ValueError on any missing, malformed, legacy, unsupported, or invalid field.
    """
    if not isinstance(data, dict):
        raise ValueError("PID record must be a JSON object.")

    sv = data.get("schema_version")
    if type(sv) is not int or sv != 1:
        raise ValueError(f"Invalid or unsupported schema_version: {sv!r}")

    pid_val = data.get("pid")
    if type(pid_val) is not int or pid_val <= 0:
        raise ValueError(f"Invalid pid: {pid_val!r}")

    ct = data.get("create_time")
    if not isinstance(ct, (int, float)) or isinstance(ct, bool) or not math.isfinite(ct) or ct <= 0:
        raise ValueError(f"Invalid create_time: {ct!r}")

    iid = data.get("instance_id")
    if not isinstance(iid, str) or not iid.strip():
        raise ValueError("Missing or non-string instance_id.")
    try:
        parsed_uuid = uuid.UUID(iid)
    except Exception as exc:
        raise ValueError(f"Invalid UUID instance_id: {iid!r}") from exc
    if parsed_uuid.version != 4 or str(parsed_uuid) != iid.lower():
        raise ValueError(f"instance_id must be a canonical UUID4: {iid!r}")

    ts = data.get("start_time_utc")
    if not isinstance(ts, str) or not ts.strip():
        raise ValueError("Missing or non-string start_time_utc.")
    if not (ts.endswith("Z") or ts.endswith("+00:00") or ts.endswith("-00:00")):
        raise ValueError(f"start_time_utc must include explicit UTC designation: {ts!r}")
    normalized_ts = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        dt = datetime.fromisoformat(normalized_ts)
    except Exception as exc:
        raise ValueError(f"Invalid ISO-8601 start_time_utc: {ts!r}") from exc
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError(f"start_time_utc must have zero UTC offset: {ts!r}")

    return data


def _assert_single_process_model() -> None:
    """Fail closed if reloader or multi-worker/forked ownership is active."""
    if os.environ.get("WERKZEUG_RUN_MAIN"):
        raise RuntimeError("Werkzeug reloader child detected; PID lock requires single-process mode.")
    if os.environ.get("NEXUS_WORKER_FORK") == "1":
        raise RuntimeError("Forked worker mode is unsupported for PID lock ownership.")
    try:
        web_concurrency = int(os.environ.get("WEB_CONCURRENCY", "1"))
    except ValueError as exc:
        raise RuntimeError("Invalid WEB_CONCURRENCY value.") from exc
    if web_concurrency > 1:
        raise RuntimeError("Multi-worker WEB_CONCURRENCY > 1 is unsupported for PID lock ownership.")


def _acquire_lock_fd(lock_path: Path) -> int:
    """Open lock_file without truncation and acquire non-blocking OS lock."""
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\x00")
                os.fsync(fd)
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _release_lock_fd(fd: int) -> None:
    """Unlock and close an open lock descriptor without unlinking the lock file."""
    try:
        if os.name == "nt":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def acquire_pid_file(pid_file_override: Optional[Path] = None) -> bool:
    """
    Acquire the server-lifetime exclusive PID lock and atomically write a
    schema_version=1 JSON PID record. Fails closed on lock contention,
    ambiguous process models, or invalid existing PID records.
    """
    global _PID_LOCK_FD, _PID_LOCK_PATH, _PID_FILE_PATH, _PID_INSTANCE_ID

    _assert_single_process_model()

    if _PID_LOCK_FD is not None:
        return True

    if pid_file_override is not None:
        if is_test_mode():
            pid_path = resolve_test_contained_path(
                "nexus_server.pid",
                explicit_path=pid_file_override,
                auxiliary_suffixes=(".lock", f".tmp.{os.getpid()}"),
            )
        else:
            pid_path = Path(pid_file_override)
    else:
        pid_path = resolve_pid_file_path()

    lock_path = Path(f"{pid_path}.lock")
    tmp_path = Path(f"{pid_path}.tmp.{os.getpid()}")

    os.makedirs(str(pid_path.parent), exist_ok=True)

    try:
        fd = _acquire_lock_fd(lock_path)
    except OSError:
        return False

    tmp_created = False
    try:
        if os.path.lexists(str(pid_path)):
            try:
                with open(str(pid_path), "r", encoding="utf-8") as f:
                    existing_data = json.load(f)
                validate_pid_record(existing_data)
            except Exception as exc:
                print(f"[NEXUS Startup] Existing PID record failed strict validation; failing closed: {exc}")
                _release_lock_fd(fd)
                return False

        import psutil
        instance_id = str(uuid.uuid4())
        create_time = float(psutil.Process(os.getpid()).create_time())
        start_time_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        record = {
            "schema_version": 1,
            "pid": os.getpid(),
            "create_time": create_time,
            "instance_id": instance_id,
            "start_time_utc": start_time_utc,
        }
        validate_pid_record(record)
        payload = (json.dumps(record, indent=2) + "\n").encode("utf-8")

        if os.path.lexists(str(tmp_path)):
            os.remove(str(tmp_path))
        tmp_fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        tmp_created = True
        try:
            os.write(tmp_fd, payload)
            os.fsync(tmp_fd)
        finally:
            os.close(tmp_fd)

        os.replace(str(tmp_path), str(pid_path))
        tmp_created = False

        with open(str(pid_path), "r", encoding="utf-8") as f:
            read_back = json.load(f)
        validate_pid_record(read_back)
        if read_back["pid"] != os.getpid() or read_back["instance_id"] != instance_id:
            raise ValueError("PID file read-back ownership mismatch.")

        _PID_LOCK_FD = fd
        _PID_LOCK_PATH = lock_path
        _PID_FILE_PATH = pid_path
        _PID_INSTANCE_ID = instance_id
        return True
    except Exception as exc:
        if tmp_created and os.path.lexists(str(tmp_path)):
            try:
                os.remove(str(tmp_path))
            except OSError:
                pass
        _release_lock_fd(fd)
        print(f"[NEXUS Startup] PID acquisition failed closed: {exc}")
        return False


def remove_pid_file():
    """Remove owned PID file under the held lock and release lock on clean shutdown."""
    global _PID_LOCK_FD, _PID_LOCK_PATH, _PID_FILE_PATH, _PID_INSTANCE_ID

    fd = _PID_LOCK_FD
    pid_path = _PID_FILE_PATH
    instance_id = _PID_INSTANCE_ID

    if fd is None:
        return

    try:
        if pid_path is not None and os.path.lexists(str(pid_path)):
            try:
                with open(str(pid_path), "r", encoding="utf-8") as f:
                    data = json.load(f)
                validate_pid_record(data)
                if data["pid"] == os.getpid() and data["instance_id"] == instance_id:
                    os.remove(str(pid_path))
            except Exception:
                pass
    finally:
        _release_lock_fd(fd)
        _PID_LOCK_FD = None
        _PID_LOCK_PATH = None
        _PID_FILE_PATH = None
        _PID_INSTANCE_ID = None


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
        print(f"[NEXUS Startup] Active verified NEXUS HTTPS server is already running on port {port}.")
        print("[NEXUS Startup] Duplicate instance spawn prevented.")
        sys.exit(0)
    elif port_status == "PORT_OCCUPIED_OTHER":
        print(f"[FATAL ERROR] Port {port} on {host} is occupied by another process.")
        print(f"[FATAL ERROR] Please terminate the conflicting process or change PORT in .env.")
        sys.exit(1)

    if not acquire_pid_file():
        print("[FATAL ERROR] Could not acquire exclusive NEXUS PID lock/file. Aborting startup.")
        sys.exit(1)
    register_shutdown_handlers()
    return True
