#!/usr/bin/env python3
"""
NEXUS Release Manifest Validator (Phase 10 Desktop-Local v1.0 ARC-01)

Validates release manifests, candidate distribution directories, and generated
ZIP archives against the deterministic NEXUS release specification rules.
Strictly relies on the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import stat
import sys
import zipfile
from typing import Any, Dict, List, Optional, Set, Tuple

FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def load_manifest(manifest_path: str) -> Dict[str, Any]:
    """Load and parse JSON release manifest."""
    p = pathlib.Path(manifest_path)
    if not p.is_file():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def is_absolute_path(path_str: str) -> bool:
    """Reject Unix roots, Windows drive-qualified paths, and UNC/extended-length prefixes."""
    p = str(path_str).strip()
    if not p:
        return False
    if p.startswith(("/", "\\", "//", "\\\\")):
        return True
    if len(p) >= 2 and p[1] == ":" and p[0].isalpha():
        return True
    return pathlib.PurePath(p).is_absolute()


def is_traversal(path_str: str) -> bool:
    """Reject '..' traversal segments before normalization collapses them."""
    raw = str(path_str).strip().replace("\\", "/")
    parts = [seg for seg in raw.split("/") if seg != ""]
    return ".." in parts


def normalize_rel_path(path_str: str) -> str:
    """
    Normalize a relative path deterministically using forward slashes.
    Fails closed on empty, absolute, UNC, drive-qualified, or '..' traversal paths.
    """
    raw = str(path_str).strip()
    if not raw or "\x00" in raw:
        raise ValueError(f"Empty or null-byte path rejected: {path_str!r}")
    if is_absolute_path(raw):
        raise ValueError(f"Absolute/UNC/drive-qualified path rejected: {path_str!r}")
    if is_traversal(raw):
        raise ValueError(f"Path traversal '..' rejected: {path_str!r}")

    fwd = raw.replace("\\", "/")
    while fwd.startswith("./"):
        fwd = fwd[2:]
    parts = [seg for seg in fwd.split("/") if seg not in ("", ".")]
    if not parts or any(seg == ".." for seg in parts):
        raise ValueError(f"Invalid normalized relative path: {path_str!r}")
    return "/".join(parts)


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """
    Compile a manifest pattern supporting '*', '?', and '**' into a full-match regex.
    - '**/' matches zero or more directory segments.
    - '**' matches any characters across segments.
    - '*' matches zero or more non-'/' characters within a single segment.
    - '?' matches a single non-'/' character.
    """
    norm_pat = pattern.strip().replace("\\", "/")
    while norm_pat.startswith("./"):
        norm_pat = norm_pat[2:]

    i = 0
    n = len(norm_pat)
    out = ["^"]
    while i < n:
        if norm_pat[i:i + 2] == "**":
            if i + 2 < n and norm_pat[i + 2] == "/":
                out.append("(?:.+/)?")
                i += 3
            else:
                out.append(".*")
                i += 2
        elif norm_pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif norm_pat[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(norm_pat[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out), flags=re.IGNORECASE)


def matches_pattern(path_str: str, pattern: str) -> bool:
    """
    Match a normalized relative path against a forbidden pattern.
    Explicitly exempts root '.env.example' from '.env.*'.
    """
    norm_path = normalize_rel_path(path_str)
    norm_pat = pattern.strip().replace("\\", "/")
    while norm_pat.startswith("./"):
        norm_pat = norm_pat[2:]

    if norm_path.lower() == ".env.example" and norm_pat in (".env", ".env.*", ".env.local"):
        return False

    basename = norm_path.rsplit("/", 1)[-1]
    if "/" not in norm_pat:
        # Match single-segment wildcard/literal against both root path and basename
        rx = _glob_to_regex(norm_pat)
        return bool(rx.match(norm_path) or rx.match(basename))

    rx = _glob_to_regex(norm_pat)
    return bool(rx.match(norm_path))


def _is_reparse_or_symlink(path_obj: pathlib.Path) -> bool:
    """Return True if path_obj is a symlink, Windows junction, or reparse point."""
    try:
        st = os.lstat(path_obj)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode) or path_obj.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if callable(is_junction):
        try:
            if is_junction(path_obj):
                return True
        except OSError:
            return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    return False


def _assert_safe_tree_path(root_dir: pathlib.Path, rel_norm: str) -> None:
    """Verify no component is a symlink/junction/reparse point and realpath stays inside root_dir."""
    root_real = os.path.realpath(root_dir)
    cur = root_dir
    for part in rel_norm.split("/"):
        cur = cur / part
        if _is_reparse_or_symlink(cur):
            raise ValueError(f"Symlink, junction, or reparse point forbidden: '{rel_norm}'")
    target_real = os.path.realpath(cur)
    if os.path.commonpath([root_real, target_real]) != root_real:
        raise ValueError(f"Path resolves outside release root: '{rel_norm}'")


def validate_manifest_syntax_and_rules(manifest: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate manifest JSON structure, paths, and rule integrity."""
    errors: List[str] = []
    required_fields = [
        "manifest_version", "package_name", "version",
        "allowed_directories", "allowed_root_files", "forbidden_patterns", "rules",
    ]
    for field in required_fields:
        if field not in manifest:
            errors.append(f"Missing required manifest field: '{field}'")
    if errors:
        return False, errors

    allowed_dirs = manifest.get("allowed_directories", [])
    allowed_files = manifest.get("allowed_root_files", [])
    forbidden = manifest.get("forbidden_patterns", [])

    seen_dirs: Set[str] = set()
    for d in allowed_dirs:
        if not isinstance(d, str) or not d.strip():
            errors.append(f"Invalid directory entry: '{d}'")
            continue
        if "*" in d or "?" in d:
            errors.append(f"Wildcards not allowed in allowed_directories: '{d}'")
            continue
        try:
            nd = normalize_rel_path(d)
            if "/" in nd:
                errors.append(f"Nested path not allowed in allowed_directories: '{d}'")
            if nd.lower() in seen_dirs:
                errors.append(f"Case-insensitive duplicate in allowed_directories: '{d}'")
            seen_dirs.add(nd.lower())
        except ValueError as exc:
            errors.append(str(exc))

    seen_files: Set[str] = set()
    for f in allowed_files:
        if not isinstance(f, str) or not f.strip():
            errors.append(f"Invalid file entry: '{f}'")
            continue
        try:
            nf = normalize_rel_path(f)
            if "/" in nf:
                errors.append(f"Nested path not allowed in allowed_root_files: '{f}'")
            if nf.lower() in seen_files:
                errors.append(f"Case-insensitive duplicate in allowed_root_files: '{f}'")
            seen_files.add(nf.lower())
            for pat in forbidden:
                if matches_pattern(nf, pat):
                    errors.append(f"Allowed file '{nf}' violates forbidden pattern '{pat}'")
        except ValueError as exc:
            errors.append(str(exc))

    for pat in forbidden:
        if not isinstance(pat, str) or not pat.strip():
            errors.append(f"Invalid forbidden pattern entry: '{pat}'")
            continue
        if is_absolute_path(pat) or is_traversal(pat):
            errors.append(f"Unsafe forbidden pattern: '{pat}'")

    return len(errors) == 0, errors


def check_entry_against_manifest(manifest: Dict[str, Any], rel_path: str) -> Tuple[bool, Optional[str]]:
    """
    Evaluate a single relative path against denylist (precedence) then allowlist.
    Returns (is_permitted, violation_reason_or_None).
    """
    try:
        rel_norm = normalize_rel_path(rel_path)
    except ValueError as exc:
        return False, str(exc)

    for pat in manifest.get("forbidden_patterns", []):
        if matches_pattern(rel_norm, pat):
            return False, f"Matches forbidden pattern '{pat}': '{rel_norm}'"

    if manifest.get("rules", {}).get("enforce_allowlist", True):
        allowed_dirs = {normalize_rel_path(d).lower() for d in manifest.get("allowed_directories", [])}
        allowed_files = {normalize_rel_path(f).lower() for f in manifest.get("allowed_root_files", [])}
        if "/" not in rel_norm:
            if rel_norm.lower() not in allowed_files:
                return False, f"Root file not in allowed_root_files allowlist: '{rel_norm}'"
        else:
            top_dir = rel_norm.split("/", 1)[0].lower()
            if top_dir not in allowed_dirs:
                return False, f"Directory '{top_dir}' not in allowed_directories allowlist: '{rel_norm}'"

    return True, None


def collect_manifest_files(
    manifest: Dict[str, Any],
    source_root: str,
    exclude_forbidden: bool = False,
) -> Tuple[bool, List[Tuple[pathlib.Path, str]], List[str]]:
    """
    Deterministically collect all permitted files from source_root using manifest rules.
    Skips non-selected top-level directories cleanly when enforce_allowlist=True,
    and fails closed on symlinks/collisions/unsafe paths. When exclude_forbidden=True,
    entries rejected solely by manifest denylist/allowlist rules are excluded from
    selection rather than treated as collection violations.
    """
    root = pathlib.Path(source_root)
    if not root.is_dir():
        return False, [], [f"Source directory does not exist: {source_root}"]

    allowed_dirs = {normalize_rel_path(d).lower() for d in manifest.get("allowed_directories", [])}
    allowed_files = {normalize_rel_path(f).lower() for f in manifest.get("allowed_root_files", [])}
    disallow_symlinks = manifest.get("rules", {}).get("disallow_symlinks", True)

    collected: List[Tuple[pathlib.Path, str]] = []
    seen_lower: Dict[str, str] = {}
    violations: List[str] = []

    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        name = entry.name
        if entry.is_dir():
            if name.lower() not in allowed_dirs:
                continue
            if disallow_symlinks and _is_reparse_or_symlink(entry):
                violations.append(f"Symlink/junction directory forbidden: '{name}'")
                continue
            for cur_root, dirs, files in os.walk(entry, followlinks=False):
                dirs.sort(key=str.lower)
                files.sort(key=str.lower)
                rel_dir = normalize_rel_path(os.path.relpath(cur_root, root))
                for d in list(dirs):
                    d_rel = f"{rel_dir}/{d}"
                    if disallow_symlinks and _is_reparse_or_symlink(pathlib.Path(cur_root) / d):
                        violations.append(f"Symlink/junction directory forbidden: '{d_rel}'")
                        dirs.remove(d)
                for fn in files:
                    rel_norm = normalize_rel_path(f"{rel_dir}/{fn}")
                    if disallow_symlinks:
                        try:
                            _assert_safe_tree_path(root, rel_norm)
                        except ValueError as exc:
                            violations.append(str(exc))
                            continue
                    if rel_norm.lower() in seen_lower:
                        violations.append(f"Case-insensitive collision: '{seen_lower[rel_norm.lower()]}' vs '{rel_norm}'")
                        continue
                    seen_lower[rel_norm.lower()] = rel_norm
                    ok, reason = check_entry_against_manifest(manifest, rel_norm)
                    if not ok:
                        if exclude_forbidden:
                            continue
                        violations.append(reason or f"Rejected: '{rel_norm}'")
                        continue
                    collected.append((pathlib.Path(cur_root) / fn, rel_norm))
        elif entry.is_file():
            if name.lower() not in allowed_files:
                continue
            rel_norm = normalize_rel_path(name)
            if disallow_symlinks:
                try:
                    _assert_safe_tree_path(root, rel_norm)
                except ValueError as exc:
                    violations.append(str(exc))
                    continue
            if rel_norm.lower() in seen_lower:
                violations.append(f"Case-insensitive collision: '{seen_lower[rel_norm.lower()]}' vs '{rel_norm}'")
                continue
            seen_lower[rel_norm.lower()] = rel_norm
            ok, reason = check_entry_against_manifest(manifest, rel_norm)
            if not ok:
                if exclude_forbidden:
                    continue
                violations.append(reason or f"Rejected: '{rel_norm}'")
                continue
            collected.append((entry, rel_norm))

    collected.sort(key=lambda item: item[1])
    return len(violations) == 0, collected, violations


def validate_target_directory(manifest: Dict[str, Any], target_dir: str) -> Tuple[bool, List[str]]:
    """Validate every file in an extracted/staged directory tree against manifest."""
    target = pathlib.Path(target_dir)
    if not target.is_dir():
        return False, [f"Target directory does not exist: {target_dir}"]

    disallow_symlinks = manifest.get("rules", {}).get("disallow_symlinks", True)
    seen_lower: Dict[str, str] = {}
    violations: List[str] = []

    for cur_root, dirs, files in os.walk(target, followlinks=False):
        dirs.sort(key=str.lower)
        files.sort(key=str.lower)
        rel_root = os.path.relpath(cur_root, target)
        rel_prefix = "" if rel_root == "." else normalize_rel_path(rel_root)

        for d in dirs:
            d_rel = f"{rel_prefix}/{d}" if rel_prefix else d
            if disallow_symlinks and _is_reparse_or_symlink(pathlib.Path(cur_root) / d):
                violations.append(f"Symlink/junction directory forbidden: '{d_rel}'")

        for fn in files:
            raw_rel = f"{rel_prefix}/{fn}" if rel_prefix else fn
            try:
                rel_norm = normalize_rel_path(raw_rel)
                if disallow_symlinks:
                    _assert_safe_tree_path(target, rel_norm)
            except ValueError as exc:
                violations.append(str(exc))
                continue

            if rel_norm.lower() in seen_lower:
                violations.append(f"Case-insensitive collision: '{seen_lower[rel_norm.lower()]}' vs '{rel_norm}'")
                continue
            seen_lower[rel_norm.lower()] = rel_norm

            ok, reason = check_entry_against_manifest(manifest, rel_norm)
            if not ok and reason:
                violations.append(reason)

    return len(violations) == 0, violations


def validate_zip_archive(manifest: Dict[str, Any], archive_path: str) -> Tuple[bool, List[str], List[str]]:
    """Validate a generated ZIP archive against manifest rules and return (valid, inventory, violations)."""
    ap = pathlib.Path(archive_path)
    if not ap.is_file():
        return False, [], [f"Archive does not exist: {archive_path}"]

    disallow_symlinks = manifest.get("rules", {}).get("disallow_symlinks", True)
    seen_lower: Dict[str, str] = {}
    inventory: List[str] = []
    violations: List[str] = []

    with zipfile.ZipFile(ap, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if disallow_symlinks and stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                violations.append(f"Symlink entry forbidden in archive: '{info.filename}'")
                continue
            try:
                rel_norm = normalize_rel_path(info.filename)
            except ValueError as exc:
                violations.append(str(exc))
                continue
            if rel_norm.lower() in seen_lower:
                violations.append(f"Case-insensitive collision in archive: '{seen_lower[rel_norm.lower()]}' vs '{rel_norm}'")
                continue
            seen_lower[rel_norm.lower()] = rel_norm
            ok, reason = check_entry_against_manifest(manifest, rel_norm)
            if not ok and reason:
                violations.append(reason)
            else:
                inventory.append(rel_norm)

    inventory.sort()
    return len(violations) == 0, inventory, violations


def main() -> int:
    parser = argparse.ArgumentParser(description="NEXUS Release Manifest Validator (ARC-01)")
    parser.add_argument("manifest", nargs="?", default="packaging/release_manifest.json", help="Path to release_manifest.json")
    parser.add_argument("--target-dir", default=None, help="Optional target directory to validate against manifest")
    parser.add_argument("--archive", default=None, help="Optional ZIP archive to validate against manifest")
    parser.add_argument("--strict", action="store_true", help="Fail on any warnings")
    parser.add_argument("--json-output", action="store_true", help="Output results in JSON format")
    args = parser.parse_args()

    results: Dict[str, Any] = {
        "manifest_path": args.manifest,
        "manifest_valid": False,
        "syntax_errors": [],
        "target_dir": args.target_dir,
        "target_valid": None,
        "target_violations": [],
        "archive": args.archive,
        "archive_valid": None,
        "archive_violations": [],
        "overall_status": "FAILED",
    }

    try:
        manifest = load_manifest(args.manifest)
    except Exception as exc:
        results["syntax_errors"].append(str(exc))
        print(json.dumps(results, indent=2) if args.json_output else f"[NEXUS ERROR] Failed to load manifest: {exc}", file=sys.stderr if not args.json_output else sys.stdout)
        return 1

    valid_syntax, syntax_errors = validate_manifest_syntax_and_rules(manifest)
    results["manifest_valid"] = valid_syntax
    results["syntax_errors"] = syntax_errors
    if not valid_syntax:
        print(json.dumps(results, indent=2) if args.json_output else "[NEXUS ERROR] Manifest validation failed:\n  - " + "\n  - ".join(syntax_errors), file=sys.stderr if not args.json_output else sys.stdout)
        return 1

    if args.target_dir:
        valid_target, target_violations = validate_target_directory(manifest, args.target_dir)
        results["target_valid"] = valid_target
        results["target_violations"] = target_violations
        if not valid_target:
            print(json.dumps(results, indent=2) if args.json_output else f"[NEXUS ERROR] Target directory '{args.target_dir}' failed:\n  - " + "\n  - ".join(target_violations), file=sys.stderr if not args.json_output else sys.stdout)
            return 1

    if args.archive:
        valid_arc, inventory, arc_violations = validate_zip_archive(manifest, args.archive)
        results["archive_valid"] = valid_arc
        results["archive_violations"] = arc_violations
        results["archive_file_count"] = len(inventory)
        if not valid_arc:
            print(json.dumps(results, indent=2) if args.json_output else f"[NEXUS ERROR] Archive '{args.archive}' failed:\n  - " + "\n  - ".join(arc_violations), file=sys.stderr if not args.json_output else sys.stdout)
            return 1

    results["overall_status"] = "PASSED"
    if args.json_output:
        print(json.dumps(results, indent=2))
    else:
        print(f"[NEXUS INFO] Manifest validation PASSED: '{args.manifest}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
