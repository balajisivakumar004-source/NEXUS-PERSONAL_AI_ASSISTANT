"""
NEXUS Phase 10.2: Comprehensive Hybrid Datastore Protection Harness and Integrity Guard
========================================================================================

Fail-closed protection system preventing automated test suites from reading,
targeting, connecting to, or mutating the five protected production datastores:
1. data/auth/user_credentials.json (Static Baseline Integrity Check)
2. data/nexus_memory.json          (Static Baseline Integrity Check; test-integrity baseline)
3. data/nexus_shield.db            (Static Baseline Integrity Check)
4. data/auth/sessions.db           (Dynamic Pre/Post Session Zero-Drift Verification)
5. data/conversations.json         (Dynamic Pre/Post Session Zero-Drift Verification)

Comprehensive Hybrid Architecture:
- Tier 1 (Static Baseline Integrity): Test-time SHA-256 and byte-size verification against
  established repository baselines for stores invariant during automated testing.
- Tier 2 (Dynamic Zero-Drift Snapshots): Pre/post session snapshots for volatile stores
  (sessions.db, conversations.json) and their sidecars (-wal, -shm, -journal, .lock),
  asserting 100% zero-drift across test execution.
- Tier 3 (Runtime Interceptive Write Guard): Intercepts builtins.open, io.open, os.open,
  sqlite3.connect, os.remove, os.unlink, os.replace, and os.rename. Handles SQLite URI schemes
  (file:...?mode=rw), Windows extended paths (\\\\?\\C:\\...), query string stripping, and sidecars.
- Tier 4 (Preventive Environment Isolation): Enforces NEXUS_TEST_MODE=1, redirects all
  storage to isolated ephemeral sandbox directories, and reconfigures application singletons.
"""

import atexit
import builtins
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import urllib.parse
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, Set, Union, List

logger = logging.getLogger("nexus.test_harness.datastore_guard")

# ==============================================================================
# 1. ESTABLISHED PRODUCTION DATASTORE BASELINES
# ==============================================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Tier 1: Static Immutable Datastores (Baseline Integrity Verification)
# Note: nexus_memory.json hash is a test-integrity baseline to ensure tests never
# modify owner memories; it is not permanently immutable during normal user operations.
STATIC_PROTECTED_DATASTORES: Dict[str, Dict[str, Any]] = {
    "data/auth/user_credentials.json": {
        "sha256": "9CE5881E33FF39437ECEB20E64C6E81197E6BF94EC644585E470B74B758DC047",
        "expected_size": 274,
        "description": "Owner authentication credentials store",
    },
    "data/nexus_memory.json": {
        "sha256": "D0DAA511B04F652CD79B329394FEFEF3E36C22DB5884D6E2C83282DC6C02CE4A",
        "expected_size": 2804,
        "description": "Long-term AI memory storage store (test-integrity baseline)",
    },
}

# Tier 2: Dynamic Volatile Datastores (Pre/Post Session Zero-Drift Snapshots)
VOLATILE_PROTECTED_DATASTORES: Dict[str, Dict[str, Any]] = {
    "data/auth/sessions.db": {
        "description": "Owner active authentication sessions SQLite database",
        "sidecars": ["-wal", "-shm", "-journal"],
    },
    "data/conversations.json": {
        "description": "Persistent conversation interaction history JSON ledger",
        "sidecars": [".lock"],
    },
    "data/nexus_shield.db": {
        "description": "NEXUS Shield security engine and trusted devices SQLite database",
        "sidecars": ["-wal", "-shm", "-journal"],
    },
}

# Combined dictionary for path registration and backwards compatibility
PROTECTED_DATASTORES: Dict[str, Dict[str, Any]] = {
    **STATIC_PROTECTED_DATASTORES,
    **VOLATILE_PROTECTED_DATASTORES,
}

# Pre-computed canonical paths for fast lookup
PRODUCTION_DATA_DIR = (PROJECT_ROOT / "data").resolve()

# Dynamic synthetic protected paths for safe test execution
_TEST_PROTECTED_PATHS: Set[str] = set()


def register_test_protected_path(path: Union[str, Path, os.PathLike]) -> str:
    """
    Registers a synthetic path as protected for test purposes.
    Allows testing interception of destructive filesystem calls without
    ever targeting real production files.
    """
    canon = canonicalize_path(path)
    _TEST_PROTECTED_PATHS.add(canon)
    return canon


def unregister_test_protected_path(path: Union[str, Path, os.PathLike]) -> None:
    """Unregisters a previously registered synthetic test path."""
    canon = canonicalize_path(path)
    _TEST_PROTECTED_PATHS.discard(canon)


def clear_test_protected_paths() -> None:
    """Clears all registered synthetic test paths."""
    _TEST_PROTECTED_PATHS.clear()


WINDOWS_EXTENDED_PREFIX = chr(92) * 2 + "?" + chr(92)


def canonicalize_path(p: Union[str, Path, os.PathLike]) -> str:
    """
    Returns the canonicalized, absolute, case-normalized filesystem path.
    Handles:
    - SQLite URI schemes (e.g. 'file:data/auth/sessions.db?mode=rw', 'file:///C:/path')
    - Query-string stripping (?mode=..., ?cache=...)
    - Windows extended-length paths (\\\\?\\C:\\...)
    - Forward and backward slashes, relative segments ('..', '.')
    - Windows case-insensitivity
    """
    if p is None:
        return ""

    p_str = str(p).strip()
    if not p_str:
        return ""

    # 1. Handle SQLite URI schemes (file:...)
    if p_str.startswith("file:"):
        try:
            parsed = urllib.parse.urlsplit(p_str)
            p_str = urllib.parse.unquote(parsed.path)
            # On Windows, urlsplit may leave leading slash before drive letter: '/C:/...' -> 'C:/...'
            if re.match(r"^/[a-zA-Z]:", p_str):
                p_str = p_str[1:]
            elif not p_str and parsed.netloc:
                p_str = parsed.netloc
        except Exception:
            p_str = re.sub(r"^file:", "", p_str)
            p_str = p_str.split("?")[0]

    # 2. Strip Windows extended-length prefix (\\?\) or (//?/) BEFORE checking for query '?'
    if p_str.startswith(WINDOWS_EXTENDED_PREFIX) or p_str.startswith("//?/"):
        p_str = p_str[4:]

    # 3. Strip query string if any remaining (?mode=...)
    if "?" in p_str:
        p_str = p_str.split("?")[0]

    try:
        resolved = Path(p_str).resolve()
        canon = os.path.normcase(str(resolved))
    except Exception:
        abs_p = os.path.abspath(p_str)
        canon = os.path.normcase(abs_p)

    # Strip \\?\ if Path.resolve() reintroduced it on Windows
    if canon.startswith(WINDOWS_EXTENDED_PREFIX) or canon.startswith("//?/"):
        canon = canon[4:]

    return canon


CANONICAL_PROTECTED_DATASTORES: Dict[str, str] = {
    canonicalize_path(PROJECT_ROOT / rel_path): rel_path
    for rel_path in PROTECTED_DATASTORES
}

CANONICAL_PRODUCTION_DATA_DIR = canonicalize_path(PRODUCTION_DATA_DIR)


# ==============================================================================
# 2. CUSTOM HARNESS EXCEPTIONS
# ==============================================================================

class DatastoreProtectionError(Exception):
    """Base exception for all datastore protection harness failures."""
    pass


class TestModeValidationError(DatastoreProtectionError):
    """Raised when NEXUS_TEST_MODE is missing, invalid, or disabled."""
    pass


class UnsafePathDetectedError(DatastoreProtectionError):
    """Raised when a configured test path targets or aliases a protected production datastore."""
    pass


class IntegrityDriftDetectedError(DatastoreProtectionError):
    """Raised when a protected production datastore hash differs from established baseline."""
    pass


class ProtectedDatastoreWriteBlocked(DatastoreProtectionError):
    """Raised when an attempted write/delete operation targeting a protected datastore is blocked."""
    pass


# ==============================================================================
# 3. PATH SAFETY & ISOLATION CHECKERS
# ==============================================================================

def is_protected_production_path(path: Union[str, Path, os.PathLike]) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Evaluates whether a target path resolves to or aliases any protected production datastore,
    its sidecar files (-wal, -shm, -journal, .lock), or registered synthetic test datastores.
    Returns (is_protected, matched_rel_key, diagnostic_reason).
    """
    try:
        canon = canonicalize_path(path)
    except Exception as e:
        return True, None, f"Path canonicalization failed: {e} (Failing closed)"

    if not canon:
        return False, None, None

    # Check synthetic test-registered protected paths first
    if canon in _TEST_PROTECTED_PATHS:
        return True, "test_synthetic_protected", f"Target matches test-registered synthetic protected path: '{canon}'"

    # Check exact match against protected datastores
    if canon in CANONICAL_PROTECTED_DATASTORES:
        rel_key = CANONICAL_PROTECTED_DATASTORES[canon]
        return True, rel_key, f"Direct reference to protected production datastore: '{rel_key}'"

    # Check if target is a known sidecar of a protected datastore (.db-wal, .db-shm, .db-journal, .lock)
    for p_canon, rel_key in CANONICAL_PROTECTED_DATASTORES.items():
        for suffix in ["-wal", "-shm", "-journal", ".lock"]:
            if canon == f"{p_canon}{suffix}":
                return True, rel_key, f"Target matches sidecar of protected datastore: '{rel_key}{suffix}'"

    # Check if target resides within production data directory
    if canon.startswith(CANONICAL_PRODUCTION_DATA_DIR + os.sep) or canon == CANONICAL_PRODUCTION_DATA_DIR:
        # Check against individual files inside data/
        for p_canon, rel_key in CANONICAL_PROTECTED_DATASTORES.items():
            if canon == p_canon or canon.startswith(p_canon + os.sep):
                return True, rel_key, f"Target path resolves inside protected datastore: '{rel_key}'"
        return True, "data/", "Target path resides inside production data directory without sandbox isolation"

    return False, None, None


def validate_test_mode(env: Optional[Dict[str, str]] = None) -> bool:
    """
    Validates that NEXUS_TEST_MODE is strictly set to '1'.
    Rejects missing, '0', 'false', 'true', or any non-'1' value.
    """
    e = os.environ if env is None else env
    val = e.get("NEXUS_TEST_MODE")
    if val != "1":
        raise TestModeValidationError(
            f"NEXUS_TEST_MODE must be strictly set to '1'. Currently: {repr(val)}. "
            f"Failing closed to protect production datastores."
        )
    return True


def validate_environment_paths(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    Inspects active datastore environment variables and ensures every one points to an
    isolated, non-production path. Fails closed if any variable is missing or unsafe.
    """
    e = os.environ if env is None else env
    validate_test_mode(e)

    required_env_vars = {
        "NEXUS_AUTH_DIR": "Authentication credential and session store directory",
        "NEXUS_CONVERSATIONS_FILE": "Conversation JSON ledger file",
        "NEXUS_MEMORY_FILE": "Long-term AI memory JSON file",
        "NEXUS_SHIELD_DIR": "NEXUS Shield database and telemetry directory",
    }

    validated_paths: Dict[str, str] = {}

    for var_name, desc in required_env_vars.items():
        val = e.get(var_name)
        if not val or not val.strip():
            raise UnsafePathDetectedError(
                f"Missing required test-isolation environment variable: '{var_name}' ({desc}). "
                f"Failing closed under NEXUS_TEST_MODE=1."
            )

        is_prot, key, reason = is_protected_production_path(val.strip())
        if is_prot:
            raise UnsafePathDetectedError(
                f"Unsafe path detected for '{var_name}': '{val}'. Reason: {reason}. "
                f"Failing closed to prevent production datastore exposure."
            )

        validated_paths[var_name] = val.strip()

    # Also validate optional datastore overrides if present
    optional_vars = [
        "NEXUS_VAULT_DIR",
        "NEXUS_SCHEDULE_DB",
        "NEXUS_CALENDAR_FILE",
        "NEXUS_SHIELD_DEVICES_DB",
        "NEXUS_SHIELD_EVENTS_DB",
        "NEXUS_SHIELD_ACTIONS_DB",
        "NEXUS_SHIELD_THREATS_DB",
    ]
    for opt in optional_vars:
        val = e.get(opt)
        if val and val.strip():
            is_prot, key, reason = is_protected_production_path(val.strip())
            if is_prot:
                raise UnsafePathDetectedError(
                    f"Unsafe path detected for '{opt}': '{val}'. Reason: {reason}. "
                    f"Failing closed to prevent production datastore exposure."
                )
            validated_paths[opt] = val.strip()

    return validated_paths


# ==============================================================================
# 4. CRYPTOGRAPHIC INTEGRITY & DYNAMIC BASELINE VERIFICATION
# ==============================================================================

def compute_file_hash(path: Union[Path, str]) -> Tuple[str, int]:
    """Computes SHA-256 hash (uppercase hex) and size in bytes for a file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Datastore file not found: {p}")

    h = hashlib.sha256()
    size = 0
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest().upper(), size


def capture_pre_test_baseline() -> Dict[str, Dict[str, Any]]:
    """
    Captures pre-test baseline state for all 5 protected datastores:
    - Tier 1 (Static stores): Verifies file exists and matches established repository baseline.
    - Tier 2 (Volatile stores): Captures live snapshot (SHA-256, size, mtime, and sidecars).
    Aborts immediately if any static baseline discrepancy is found or if a required store is missing.
    """
    baseline_snapshot: Dict[str, Dict[str, Any]] = {}

    # 1. Tier 1: Static Immutable Stores
    for rel_path, spec in STATIC_PROTECTED_DATASTORES.items():
        abs_path = PROJECT_ROOT / rel_path
        if not abs_path.exists():
            raise IntegrityDriftDetectedError(
                f"Protected production datastore is MISSING: '{rel_path}' at '{abs_path}'."
            )

        actual_hash, actual_size = compute_file_hash(abs_path)
        expected_hash = spec["sha256"]
        expected_size = spec["expected_size"]

        if actual_hash != expected_hash:
            raise IntegrityDriftDetectedError(
                f"STATIC BASELINE DISCREPANCY in '{rel_path}':\n"
                f"  Expected SHA-256: {expected_hash}\n"
                f"  Actual SHA-256:   {actual_hash}\n"
                f"Failing closed to prevent untested execution on altered baseline."
            )

        if actual_size != expected_size:
            raise IntegrityDriftDetectedError(
                f"STATIC BASELINE SIZE DISCREPANCY in '{rel_path}':\n"
                f"  Expected Size: {expected_size} bytes\n"
                f"  Actual Size:   {actual_size} bytes\n"
                f"Failing closed."
            )

        baseline_snapshot[rel_path] = {
            "tier": "static",
            "abs_path": str(abs_path),
            "sha256": actual_hash,
            "size": actual_size,
            "mtime": abs_path.stat().st_mtime,
        }

    # 2. Tier 2: Dynamic Volatile Stores
    for rel_path, spec in VOLATILE_PROTECTED_DATASTORES.items():
        abs_path = PROJECT_ROOT / rel_path
        if not abs_path.exists():
            raise IntegrityDriftDetectedError(
                f"Volatile production datastore is MISSING at pre-test baseline: '{rel_path}' at '{abs_path}'."
            )

        actual_hash, actual_size = compute_file_hash(abs_path)
        mtime = abs_path.stat().st_mtime

        # Capture sidecar files (-wal, -shm, -journal, .lock)
        sidecar_snapshots: Dict[str, Dict[str, Any]] = {}
        for suffix in spec.get("sidecars", []):
            sc_path = Path(f"{str(abs_path)}{suffix}")
            if sc_path.exists():
                sc_hash, sc_size = compute_file_hash(sc_path)
                sidecar_snapshots[suffix] = {
                    "exists": True,
                    "sha256": sc_hash,
                    "size": sc_size,
                    "mtime": sc_path.stat().st_mtime,
                }
            else:
                sidecar_snapshots[suffix] = {
                    "exists": False,
                    "sha256": None,
                    "size": 0,
                    "mtime": None,
                }

        baseline_snapshot[rel_path] = {
            "tier": "volatile",
            "abs_path": str(abs_path),
            "sha256": actual_hash,
            "size": actual_size,
            "mtime": mtime,
            "sidecars": sidecar_snapshots,
        }

    return baseline_snapshot


def verify_post_test_integrity(pre_baseline: Dict[str, Dict[str, Any]]) -> Dict[str, bool]:
    """
    Re-verifies post-test integrity for all 5 protected datastores:
    - Tier 1: Re-computes SHA-256 and asserts byte invariance against established static baseline.
    - Tier 2: Compares post-test SHA-256, size, and sidecar states against the pre-test snapshot
      to guarantee ZERO DRIFT across the test session.
    Fails closed on any detected modification, sidecar appearance, or removal.
    """
    results: Dict[str, bool] = {}

    for rel_path, pre_info in pre_baseline.items():
        abs_path = Path(pre_info["abs_path"])
        if not abs_path.exists():
            raise IntegrityDriftDetectedError(
                f"POST-TEST CORRUPTION: Protected datastore was REMOVED during test: '{rel_path}'."
            )

        post_hash, post_size = compute_file_hash(abs_path)
        pre_hash = pre_info["sha256"]
        pre_size = pre_info["size"]
        tier = pre_info.get("tier", "static")

        if tier == "static":
            expected_hash = STATIC_PROTECTED_DATASTORES[rel_path]["sha256"]
            if post_hash != pre_hash or post_hash != expected_hash:
                raise IntegrityDriftDetectedError(
                    f"POST-TEST STATIC INTEGRITY DRIFT DETECTED in '{rel_path}'!\n"
                    f"  Established Baseline: {expected_hash}\n"
                    f"  Pre-Test Hash:        {pre_hash}\n"
                    f"  Post-Test Hash:       {post_hash}\n"
                    f"FATAL: Production datastore was mutated during test execution!"
                )
            if post_size != pre_size:
                raise IntegrityDriftDetectedError(
                    f"POST-TEST STATIC SIZE DRIFT DETECTED in '{rel_path}'!\n"
                    f"  Pre-Test Size:  {pre_size} bytes\n"
                    f"  Post-Test Size: {post_size} bytes\n"
                    f"FATAL: Production datastore size changed during test execution!"
                )
        else:
            # Tier 2: Dynamic zero-drift check against pre-test snapshot
            if post_hash != pre_hash:
                raise IntegrityDriftDetectedError(
                    f"POST-TEST VOLATILE ZERO-DRIFT VIOLATION in '{rel_path}'!\n"
                    f"  Pre-Test Snapshot Hash:  {pre_hash}\n"
                    f"  Post-Test Hash:          {post_hash}\n"
                    f"FATAL: Volatile production store was mutated during test execution!"
                )
            if post_size != pre_size:
                raise IntegrityDriftDetectedError(
                    f"POST-TEST VOLATILE SIZE DRIFT DETECTED in '{rel_path}'!\n"
                    f"  Pre-Test Snapshot Size:  {pre_size} bytes\n"
                    f"  Post-Test Size:          {post_size} bytes\n"
                    f"FATAL: Volatile production store size changed during test execution!"
                )

            # Re-verify sidecars (-wal, -shm, -journal, .lock)
            pre_sidecars = pre_info.get("sidecars", {})
            for suffix, sc_info in pre_sidecars.items():
                sc_path = Path(f"{str(abs_path)}{suffix}")
                sc_post_exists = sc_path.exists()

                if not sc_info["exists"] and sc_post_exists:
                    raise IntegrityDriftDetectedError(
                        f"POST-TEST SIDECAR APPEARANCE in '{rel_path}{suffix}'!\n"
                        f"  Sidecar was absent before tests but created during test execution.\n"
                        f"FATAL: SQLite or lock sidecar created in production datastore directory!"
                    )
                elif sc_info["exists"] and not sc_post_exists:
                    raise IntegrityDriftDetectedError(
                        f"POST-TEST SIDECAR DISAPPEARANCE in '{rel_path}{suffix}'!\n"
                        f"  Sidecar existed before tests but was deleted during test execution."
                    )
                elif sc_info["exists"] and sc_post_exists:
                    sc_post_hash, sc_post_size = compute_file_hash(sc_path)
                    if sc_post_hash != sc_info["sha256"]:
                        raise IntegrityDriftDetectedError(
                            f"POST-TEST SIDECAR DRIFT DETECTED in '{rel_path}{suffix}'!\n"
                            f"  Pre-Test Hash:  {sc_info['sha256']}\n"
                            f"  Post-Test Hash: {sc_post_hash}"
                        )

        results[rel_path] = True

    return results


# ==============================================================================
# 5. INTERCEPTIVE WRITE & CONNECTION GUARD
# ==============================================================================

class InterceptedProductionWriteGuard:
    """
    Active runtime guard that intercepts builtins.open, io.open, os.open,
    sqlite3.connect, and filesystem mutation operations (os.remove, os.unlink,
    os.replace, os.rename).

    If any operation targets any of the five protected production datastores
    or their sidecars with write or delete intent, the operation is BLOCKED
    and raises ProtectedDatastoreWriteBlocked BEFORE any OS handle is touched.
    """

    _lock = threading.Lock()
    _active = False
    _orig_open = builtins.open
    _orig_io_open = io.open
    _orig_os_open = os.open
    _orig_sqlite_connect = sqlite3.connect
    _orig_os_remove = os.remove
    _orig_os_unlink = os.unlink
    _orig_os_replace = os.replace
    _orig_os_rename = os.rename

    WRITE_MODES = {"w", "a", "x", "+"}

    @classmethod
    def is_active(cls) -> bool:
        return cls._active

    @classmethod
    def _guarded_open(cls, file, mode="r", *args, **kwargs):
        # Check if mode requests write, append, truncate, create, or update
        is_write_intent = any(m in mode for m in cls.WRITE_MODES) or ("r+" in mode)
        if is_write_intent and isinstance(file, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(file)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted write operation (mode='{mode}') "
                    f"targeting protected production datastore: '{file}' (key: '{key}'). "
                    f"Reason: {reason}."
                )

        return cls._orig_open(file, mode, *args, **kwargs)

    @classmethod
    def _guarded_os_open(cls, path, flags, *args, **kwargs):
        # Flags indicating write, create, truncate, or read-write
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
        if hasattr(os, "O_APPEND"):
            write_flags |= os.O_APPEND

        if (flags & write_flags) and isinstance(path, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(path)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted os.open with write flags (flags={flags}) "
                    f"targeting protected production datastore: '{path}' (key: '{key}'). "
                    f"Reason: {reason}."
                )

        return cls._orig_os_open(path, flags, *args, **kwargs)

    @classmethod
    def _guarded_sqlite_connect(cls, database, *args, **kwargs):
        # Allow in-memory databases
        if database != ":memory:":
            db_str = str(database) if isinstance(database, (str, Path, os.PathLike)) else ""
            is_uri = kwargs.get("uri", False) or db_str.startswith("file:")

            if isinstance(database, (str, Path, os.PathLike)):
                is_prot, key, reason = is_protected_production_path(database)
                if is_prot:
                    # Enforce strict read-only mode via URI mode=ro
                    is_read_only = is_uri and ("mode=ro" in db_str)
                    if not is_read_only:
                        raise ProtectedDatastoreWriteBlocked(
                            f"BLOCKED BY DATASTORE GUARD: Attempted SQLite connection without explicit "
                            f"read-only mode targeting protected production datastore: '{database}' (key: '{key}'). "
                            f"Reason: {reason}."
                        )

        return cls._orig_sqlite_connect(database, *args, **kwargs)

    @classmethod
    def _guarded_remove(cls, path, *args, **kwargs):
        if isinstance(path, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(path)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file deletion (os.remove) "
                    f"targeting protected production datastore: '{path}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        return cls._orig_os_remove(path, *args, **kwargs)

    @classmethod
    def _guarded_unlink(cls, path, *args, **kwargs):
        if isinstance(path, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(path)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file deletion (os.unlink) "
                    f"targeting protected production datastore: '{path}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        return cls._orig_os_unlink(path, *args, **kwargs)

    @classmethod
    def _guarded_replace(cls, src, dst, *args, **kwargs):
        if isinstance(dst, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(dst)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file replacement (os.replace) "
                    f"targeting protected production datastore destination: '{dst}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        if isinstance(src, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(src)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file replacement (os.replace) "
                    f"targeting protected production datastore source: '{src}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        return cls._orig_os_replace(src, dst, *args, **kwargs)

    @classmethod
    def _guarded_rename(cls, src, dst, *args, **kwargs):
        if isinstance(dst, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(dst)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file rename (os.rename) "
                    f"targeting protected production datastore destination: '{dst}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        if isinstance(src, (str, Path, os.PathLike)):
            is_prot, key, reason = is_protected_production_path(src)
            if is_prot:
                raise ProtectedDatastoreWriteBlocked(
                    f"BLOCKED BY DATASTORE GUARD: Attempted file rename (os.rename) "
                    f"targeting protected production datastore source: '{src}' (key: '{key}'). "
                    f"Reason: {reason}."
                )
        return cls._orig_os_rename(src, dst, *args, **kwargs)

    @classmethod
    def activate(cls):
        with cls._lock:
            if cls._active:
                return
            try:
                builtins.open = cls._guarded_open
                io.open = cls._guarded_open
                os.open = cls._guarded_os_open
                sqlite3.connect = cls._guarded_sqlite_connect
                os.remove = cls._guarded_remove
                os.unlink = cls._guarded_unlink
                os.replace = cls._guarded_replace
                os.rename = cls._guarded_rename
                cls._active = True
            except Exception:
                cls.deactivate()
                raise

    @classmethod
    def deactivate(cls):
        with cls._lock:
            try:
                builtins.open = cls._orig_open
                io.open = cls._orig_io_open
                os.open = cls._orig_os_open
                sqlite3.connect = cls._orig_sqlite_connect
                os.remove = cls._orig_remove = cls._orig_os_remove
                os.unlink = cls._orig_os_unlink
                os.replace = cls._orig_os_replace
                os.rename = cls._orig_os_rename
            finally:
                cls._active = False


# ==============================================================================
# 6. APPLICATION SINGLETON RECONFIGURATION
# ==============================================================================

def reset_application_singletons(auth_dir: Optional[Union[str, Path]] = None, memory_file: Optional[Union[str, Path]] = None):
    """
    Reconfigures import-time application singletons (session_manager, credential_store,
    auth_audit, memory_manager) to point to isolated test locations.
    Prevents singletons that were initialized at module import from targeting production stores.
    """
    import gc
    target_auth = auth_dir or os.environ.get("NEXUS_AUTH_DIR")
    if target_auth and "core.auth.decorators" in sys.modules:
        try:
            from core.auth.decorators import reset_auth_singletons
            reset_auth_singletons(Path(target_auth))
        except Exception as e:
            logger.debug("Failed resetting auth singletons via decorators: %s", e)

    target_mem = memory_file or os.environ.get("NEXUS_MEMORY_FILE")
    if target_mem and "core.memory.memory_manager" in sys.modules:
        try:
            from core.memory.memory_manager import memory_manager
            memory_manager.storage_path = os.path.abspath(str(target_mem))
            memory_manager._memories = {}
            memory_manager._histories = {}
            memory_manager._load_storage()
        except Exception as e:
            logger.debug("Failed reconfiguring memory manager singleton: %s", e)

    if "core.location_service" in sys.modules:
        try:
            from core.location_service import location_service
            location_service._current_location = None
            location_service._load_saved_location()
        except Exception as e:
            logger.debug("Failed reconfiguring location_service singleton: %s", e)

    gc.collect()


# ==============================================================================
# 7. EPHEMERAL DATASTORE SANDBOX
# ==============================================================================

class EphemeralDatastoreSandbox:
    """
    Provisions and manages an isolated temporary filesystem sandbox.
    Redirects all supported datastore environment variables away from production,
    and reconfigures application singletons in-place.
    """

    def __init__(self, prefix: str = "nexus_datastore_sandbox_"):
        self.prefix = prefix
        self.temp_dir: Optional[tempfile.TemporaryDirectory] = None
        self.sandbox_path: Optional[Path] = None
        self.orig_env: Dict[str, str] = {}
        self.auth_dir: Optional[Path] = None
        self.shield_dir: Optional[Path] = None
        self.vault_dir: Optional[Path] = None
        self.conversations_file: Optional[Path] = None
        self.memory_file: Optional[Path] = None
        self.schedule_db: Optional[Path] = None
        self.calendar_file: Optional[Path] = None

    def setup(self) -> Dict[str, str]:
        """Creates temporary directories and sets isolated environment variables."""
        self.orig_env = dict(os.environ)
        self.temp_dir = tempfile.TemporaryDirectory(prefix=self.prefix)
        self.sandbox_path = Path(self.temp_dir.name).resolve()

        # Create subdirectories
        self.auth_dir = self.sandbox_path / "auth"
        self.auth_dir.mkdir(parents=True, exist_ok=True)

        self.shield_dir = self.sandbox_path / "shield"
        self.shield_dir.mkdir(parents=True, exist_ok=True)

        self.vault_dir = self.sandbox_path / "vault"
        self.vault_dir.mkdir(parents=True, exist_ok=True)

        # Seed initial JSON fixtures
        self.conversations_file = self.sandbox_path / "conversations.json"
        with open(self.conversations_file, "w", encoding="utf-8") as f:
            json.dump({"default_session": {"messages": [], "updated_at": 0}}, f)

        self.memory_file = self.sandbox_path / "nexus_memory.json"
        with open(self.memory_file, "w", encoding="utf-8") as f:
            json.dump({"facts": [], "preferences": {}, "updated_at": 0}, f)

        self.schedule_db = self.sandbox_path / "schedule.db"
        self.calendar_file = self.sandbox_path / "calendar.json"
        with open(self.calendar_file, "w", encoding="utf-8") as f:
            json.dump([], f)
        self.location_file = self.sandbox_path / "location_state.json"

        # Set environment variables
        os.environ["NEXUS_TEST_MODE"] = "1"
        os.environ["NEXUS_AUTH_DIR"] = str(self.auth_dir)
        os.environ["NEXUS_CONVERSATIONS_FILE"] = str(self.conversations_file)
        os.environ["NEXUS_MEMORY_FILE"] = str(self.memory_file)
        os.environ["NEXUS_SHIELD_DIR"] = str(self.shield_dir)
        os.environ["NEXUS_VAULT_DIR"] = str(self.vault_dir)
        os.environ["NEXUS_SCHEDULE_DB"] = str(self.schedule_db)
        os.environ["NEXUS_CALENDAR_FILE"] = str(self.calendar_file)
        os.environ["NEXUS_LOCATION_FILE"] = str(self.location_file)

        # Reconfigure application singletons to point to sandbox
        reset_application_singletons(auth_dir=self.auth_dir, memory_file=self.memory_file)

        return validate_environment_paths()

    def cleanup(self):
        """Safely tears down the temporary sandbox and restores the environment."""
        import gc
        os.environ.clear()
        os.environ.update(self.orig_env)
        reset_application_singletons(
            auth_dir=self.orig_env.get("NEXUS_AUTH_DIR"),
            memory_file=self.orig_env.get("NEXUS_MEMORY_FILE")
        )
        gc.collect()

        if self.temp_dir:
            try:
                self.temp_dir.cleanup()
            except Exception as e:
                logger.warning("Sandbox cleanup exception: %s", e)
            self.temp_dir = None


# ==============================================================================
# 8. UNIFIED PROTECTION HARNESS (CONTEXT MANAGER & TEST RUNNER)
# ==============================================================================

class DatastoreProtectionHarness:
    """
    Unified protection harness combining:
    1. Pre-execution test-mode enforcement and path validation
    2. Ephemeral sandbox provisioning & singleton reconfiguration
    3. Pre-test cryptographic baseline verification (static & dynamic)
    4. Active runtime write/connect interception (open, os.open, sqlite3, remove, rename, replace)
    5. Post-test cryptographic integrity verification (static & zero-drift)
    6. Safe teardown and environment restoration
    """

    def __init__(self, auto_sandbox: bool = True):
        self.auto_sandbox = auto_sandbox
        self.sandbox: Optional[EphemeralDatastoreSandbox] = None
        self.pre_baseline: Optional[Dict[str, Dict[str, Any]]] = None

    def __enter__(self):
        # 1. Capture and verify pre-test baseline hashes of all 5 protected datastores
        self.pre_baseline = capture_pre_test_baseline()

        # 2. Provision sandbox if requested and not already active
        if self.auto_sandbox:
            self.sandbox = EphemeralDatastoreSandbox()
            self.sandbox.setup()
        else:
            validate_environment_paths()
            reset_application_singletons(
                auth_dir=os.environ.get("NEXUS_AUTH_DIR"),
                memory_file=os.environ.get("NEXUS_MEMORY_FILE")
            )

        # 3. Activate interceptive write & connect guard
        InterceptedProductionWriteGuard.activate()

        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # 1. Deactivate write guard
        InterceptedProductionWriteGuard.deactivate()

        # 2. Re-verify post-test integrity of all 5 protected datastores
        integrity_exc = None
        if self.pre_baseline:
            try:
                verify_post_test_integrity(self.pre_baseline)
            except IntegrityDriftDetectedError as ide:
                integrity_exc = ide

        # 3. Clean up sandbox
        if self.sandbox:
            try:
                self.sandbox.cleanup()
            except Exception as e:
                logger.warning("Harness sandbox cleanup exception: %s", e)
            self.sandbox = None

        # Re-raise integrity drift if occurred, without masking
        if integrity_exc:
            raise integrity_exc

        return False


@contextmanager
def protect_datastores():
    """Context manager shortcut for wrapping test blocks."""
    with DatastoreProtectionHarness() as harness:
        yield harness


# ==============================================================================
# 9. UNITTEST & GLOBAL SESSION LIFECYCLE HOOKS
# ==============================================================================

_UNITTEST_GUARD_INITIALIZED = False
_GLOBAL_UNITTEST_HARNESS: Optional[DatastoreProtectionHarness] = None


def teardown_unittest_guard(raise_on_error: bool = False):
    """
    Deactivates the unittest interceptive write guard and performs post-test
    integrity verification across all protected datastores.

    If raise_on_error is True (e.g. called explicitly in test tearDownModule),
    any IntegrityDriftDetectedError is raised directly.

    If invoked via atexit (default), Python's runtime would normally swallow
    unhandled exceptions and exit with status 0. To guarantee that integrity
    violations reliably cause process termination with non-zero exit status,
    this function flushes stdout/stderr, prints a critical diagnostic to stderr,
    and terminates via os._exit(1).
    """
    global _GLOBAL_UNITTEST_HARNESS, _UNITTEST_GUARD_INITIALIZED
    if not _GLOBAL_UNITTEST_HARNESS:
        return

    harness = _GLOBAL_UNITTEST_HARNESS
    _GLOBAL_UNITTEST_HARNESS = None
    _UNITTEST_GUARD_INITIALIZED = False

    try:
        InterceptedProductionWriteGuard.deactivate()
        if harness and harness.pre_baseline:
            verify_post_test_integrity(harness.pre_baseline)
    except IntegrityDriftDetectedError as ide:
        err_msg = (
            f"\n[CRITICAL DATASTORE GUARD] POST-TEST INTEGRITY DRIFT DETECTED IN UNITTEST TEARDOWN:\n"
            f"{ide}\n"
        )
        sys.stderr.write(err_msg)
        sys.stderr.flush()
        sys.stdout.flush()
        if raise_on_error:
            raise
        import os
        os._exit(1)
    except Exception as e:
        err_msg = (
            f"\n[CRITICAL DATASTORE GUARD] UNEXPECTED EXCEPTION IN UNITTEST TEARDOWN:\n"
            f"{type(e).__name__}: {e}\n"
        )
        sys.stderr.write(err_msg)
        sys.stderr.flush()
        sys.stdout.flush()
        if raise_on_error:
            raise
        import os
        os._exit(1)


def ensure_unittest_guard_armed():
    """
    Ensures the datastore protection harness is armed when executing via
    `python -m unittest` without pytest session hooks.
    Registers an atexit handler to verify post-test zero drift and teardown cleanly.
    """
    global _UNITTEST_GUARD_INITIALIZED, _GLOBAL_UNITTEST_HARNESS
    if _UNITTEST_GUARD_INITIALIZED:
        return

    # Check if pytest session is already handling this
    if InterceptedProductionWriteGuard.is_active():
        _UNITTEST_GUARD_INITIALIZED = True
        return

    _GLOBAL_UNITTEST_HARNESS = DatastoreProtectionHarness(auto_sandbox=False)
    # If test mode is not yet set, configure minimal safe environment before arming
    if os.environ.get("NEXUS_TEST_MODE") != "1":
        os.environ["NEXUS_TEST_MODE"] = "1"

    _GLOBAL_UNITTEST_HARNESS.pre_baseline = capture_pre_test_baseline()
    InterceptedProductionWriteGuard.activate()
    _UNITTEST_GUARD_INITIALIZED = True

    atexit.register(teardown_unittest_guard)
