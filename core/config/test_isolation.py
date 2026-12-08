"""
Shared Test-Mode Path Isolation & Security Validation Utility (Python >= 3.10).

Enforces strict disposable-root containment under NEXUS_TEST_MODE=1 for all
backend filesystem destinations, auxiliary lock/temp paths, and parent
directories, while preserving canonical production paths when test mode is off.
"""

import os
import stat
from pathlib import Path
from typing import Optional, Tuple, Union


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_DATA_DIR = PROJECT_ROOT / "data"
CANONICAL_LOGS_DIR = PROJECT_ROOT / "logs"


def is_test_mode() -> bool:
    """Return True iff NEXUS_TEST_MODE is explicitly set to '1'."""
    return os.environ.get("NEXUS_TEST_MODE") == "1"


def assert_no_live_provider_bypass() -> None:
    """
    Fail closed when NEXUS_TEST_MODE=1 and NEXUS_ALLOW_LIVE_PROVIDERS=1.

    NEXUS_ALLOW_LIVE_PROVIDERS is a security-relevant test-isolation bypass
    (not a filesystem path override) and must never enable .env reads or live
    provider HTTP egress during isolated test mode.
    """
    if is_test_mode() and os.environ.get("NEXUS_ALLOW_LIVE_PROVIDERS") == "1":
        raise RuntimeError(
            "NEXUS_ALLOW_LIVE_PROVIDERS=1 is prohibited while NEXUS_TEST_MODE=1. "
            "Failing closed to prevent .env reads and live provider egress."
        )


def _validate_raw_path_string(raw: str, label: str) -> Path:
    """Validate raw path input before filesystem resolution."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise RuntimeError(
            f"NEXUS_TEST_MODE=1 requires {label} to be a non-empty absolute path."
        )
    if (
        cleaned.startswith("\\\\")
        or cleaned.startswith("//")
        or "\\\\?\\" in cleaned
        or "\\\\.\\" in cleaned
    ):
        raise RuntimeError(
            f"Refusing UNC or extended-length path prefix in {label}: {raw!r}"
        )
    candidate = Path(cleaned)
    if ".." in candidate.parts:
        raise RuntimeError(
            f"Refusing '..' traversal component in {label}: {raw!r}"
        )
    if not candidate.is_absolute():
        raise RuntimeError(
            f"Refusing relative path in {label}: {raw!r}"
        )
    return candidate


def _assert_no_reparse_or_symlink(path: Path, label: str) -> None:
    """
    Walk every component from filesystem root to target (stopping cleanly at
    the first non-existent descendant) and reject symlinks, Windows junctions,
    and Windows reparse points. Compatible with Python >= 3.10.
    """
    is_junction_fn = getattr(os.path, "isjunction", None)
    parts = path.parts
    if not parts:
        raise RuntimeError(f"Empty path parts for {label}.")

    current = Path(parts[0])
    # Skip bare drive/root anchor for attribute checks if it's a root like 'C:\\' or '/'
    start_idx = 1 if len(parts) > 1 else 0
    for idx in range(start_idx, len(parts)):
        if idx > 0:
            current = current / parts[idx]
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            # Deepest existing ancestor has already been validated; remaining
            # not-yet-created descendants cannot be symlinks/junctions on disk.
            break
        except OSError as exc:
            raise RuntimeError(
                f"Unable to lstat path component '{current}' for {label}: {exc}"
            ) from exc

        if stat.S_ISLNK(st.st_mode) or current.is_symlink():
            raise RuntimeError(
                f"Refusing symlink component '{current}' in {label}."
            )
        if callable(is_junction_fn) and is_junction_fn(str(current)):
            raise RuntimeError(
                f"Refusing junction component '{current}' in {label}."
            )
        if os.name == "nt":
            file_attrs = getattr(st, "st_file_attributes", 0)
            if (file_attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)) != 0:
                raise RuntimeError(
                    f"Refusing Windows reparse-point component '{current}' in {label}."
                )


def _assert_not_canonical(resolved: Path, label: str) -> None:
    """Reject PROJECT_ROOT and canonical data/ or logs/ directories or descendants."""
    if (
        resolved == PROJECT_ROOT
        or resolved == CANONICAL_DATA_DIR
        or resolved.is_relative_to(CANONICAL_DATA_DIR)
        or resolved == CANONICAL_LOGS_DIR
        or resolved.is_relative_to(CANONICAL_LOGS_DIR)
    ):
        raise RuntimeError(
            f"Refusing canonical production path '{resolved}' for {label} in NEXUS_TEST_MODE=1."
        )


def resolve_test_root() -> Path:
    """
    Validate and return the canonical Path for NEXUS_TEST_DATA_DIR.
    Fails closed (RuntimeError) if test mode is inactive, root is unset,
    relative, contains traversal/UNC, uses symlinks/junctions/reparse points,
    or resolves inside canonical production directories.
    """
    if not is_test_mode():
        raise RuntimeError("resolve_test_root() called outside NEXUS_TEST_MODE=1.")
    raw_root = os.environ.get("NEXUS_TEST_DATA_DIR", "")
    root_candidate = _validate_raw_path_string(raw_root, "NEXUS_TEST_DATA_DIR")
    _assert_no_reparse_or_symlink(root_candidate, "NEXUS_TEST_DATA_DIR")
    resolved_root = root_candidate.resolve(strict=False)
    _assert_not_canonical(resolved_root, "NEXUS_TEST_DATA_DIR")
    return resolved_root


def resolve_test_contained_path(
    default_relative: Union[str, Path],
    override_env_var: Optional[str] = None,
    *,
    is_dir: bool = False,
    auxiliary_suffixes: Tuple[str, ...] = (),
    explicit_path: Optional[Union[str, Path]] = None,
) -> Path:
    """
    Resolve a test-mode file or directory path strictly contained beneath
    NEXUS_TEST_DATA_DIR, validating parent directories and any auxiliary paths
    (such as '.lock' or '.tmp.<pid>') before filesystem creation.
    """
    if not is_test_mode():
        raise RuntimeError(
            "resolve_test_contained_path() called outside NEXUS_TEST_MODE=1."
        )

    root = resolve_test_root()
    label = override_env_var or str(default_relative)

    if explicit_path is not None:
        candidate = _validate_raw_path_string(str(explicit_path), f"{label}(explicit)")
    else:
        raw_override = (
            os.environ.get(override_env_var, "").strip()
            if override_env_var
            else ""
        )
        if raw_override:
            candidate = _validate_raw_path_string(raw_override, override_env_var or label)
        else:
            rel = Path(default_relative)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(
                    f"Invalid relative default path for {label}: {default_relative!r}"
                )
            candidate = root / rel

    _assert_no_reparse_or_symlink(candidate, label)
    resolved = candidate.resolve(strict=False)
    _assert_not_canonical(resolved, label)

    if not resolved.is_relative_to(root):
        raise RuntimeError(
            f"Refusing test-mode path '{resolved}' outside NEXUS_TEST_DATA_DIR '{root}'."
        )
    if not is_dir and resolved == root:
        raise RuntimeError(
            f"File target for {label} cannot equal NEXUS_TEST_DATA_DIR root '{root}'."
        )

    # Validate parent directory explicitly
    parent_resolved = resolved.parent
    if not parent_resolved.is_relative_to(root):
        raise RuntimeError(
            f"Refusing parent directory '{parent_resolved}' outside NEXUS_TEST_DATA_DIR '{root}'."
        )
    _assert_no_reparse_or_symlink(parent_resolved, f"{label}.parent")

    # Validate auxiliary paths (lock files, temp files) before creation
    for suffix in auxiliary_suffixes:
        aux_candidate = Path(f"{resolved}{suffix}")
        _assert_no_reparse_or_symlink(aux_candidate, f"{label}{suffix}")
        aux_resolved = aux_candidate.resolve(strict=False)
        _assert_not_canonical(aux_resolved, f"{label}{suffix}")
        if not aux_resolved.is_relative_to(root):
            raise RuntimeError(
                f"Refusing auxiliary path '{aux_resolved}' outside NEXUS_TEST_DATA_DIR '{root}'."
            )

    return resolved


def resolve_path_for_mode(
    prod_path: Union[str, Path],
    default_relative: Union[str, Path],
    override_env_var: Optional[str] = None,
    *,
    is_dir: bool = False,
    auxiliary_suffixes: Tuple[str, ...] = (),
) -> Path:
    """
    Resolve a path for the active mode:
    - Under NEXUS_TEST_MODE=1: strictly contained under NEXUS_TEST_DATA_DIR.
    - Outside test mode: honor override_env_var if set, else prod_path.
    """
    if is_test_mode():
        return resolve_test_contained_path(
            default_relative=default_relative,
            override_env_var=override_env_var,
            is_dir=is_dir,
            auxiliary_suffixes=auxiliary_suffixes,
        )
    if override_env_var:
        override_val = os.environ.get(override_env_var, "").strip()
        if override_val:
            return Path(override_val)
    return Path(prod_path)
