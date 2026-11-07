#!/usr/bin/env python3
"""
NEXUS Release Manifest Validator
Phase 3.3 — Controlled Deployment Remediation & Packaging Hardening

Validates release manifests and candidate distribution directories against
the NEXUS release specification rules (DEP-M03).
Strictly relies on the Python standard library.
"""

import os
import sys
import json
import fnmatch
import argparse
import pathlib
from typing import Dict, List, Tuple, Any, Optional


def load_manifest(manifest_path: str) -> Dict[str, Any]:
    """Load and parse JSON release manifest."""
    p = pathlib.Path(manifest_path)
    if not p.is_file():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def is_traversal(path_str: str) -> bool:
    """Check if path string attempts directory traversal (e.g. ..)."""
    norm = os.path.normpath(path_str)
    parts = norm.replace("\\", "/").split("/")
    return ".." in parts or path_str.startswith("../") or path_str.startswith("..\\")


def is_absolute_path(path_str: str) -> bool:
    """Check if path is an absolute path (Windows drive letter or POSIX root)."""
    p = str(path_str).strip()
    if p.startswith("/") or p.startswith("\\"):
        return True
    if len(p) >= 2 and p[1] == ":" and p[0].isalpha():
        return True
    return pathlib.PurePath(p).is_absolute()


def normalize_rel_path(path_str: str) -> str:
    """Normalize relative path to use forward slashes."""
    return os.path.normpath(path_str).replace("\\", "/")


def matches_pattern(path_str: str, pattern: str) -> bool:
    """
    Test if a relative path matches a forbidden pattern.
    Handles filename patterns, folder prefixes, and wildcard patterns.
    """
    norm_path = normalize_rel_path(path_str)
    norm_pattern = normalize_rel_path(pattern)
    basename = os.path.basename(norm_path)

    # Exact match
    if norm_path == norm_pattern or basename == norm_pattern:
        return True

    # Pattern with directory path (e.g. data/auth/*, audit_reports/*)
    if "/" in norm_pattern:
        if fnmatch.fnmatch(norm_path, norm_pattern):
            return True
        if norm_pattern.endswith("/*") and norm_path.startswith(norm_pattern[:-1]):
            return True
        if norm_path.startswith(norm_pattern + "/"):
            return True
        return False

    # Filename-only pattern (e.g. *.apk, *.zip, .env, test_*.py)
    # If pattern is a root-test pattern like test_*.py, check if file is at root
    if norm_pattern in ("test_*.py", "temp_*.py", "verify_*.py", "check_*.py", "investigate_*.py", "reproduce_*.py"):
        if "/" not in norm_path:  # root level
            return fnmatch.fnmatch(basename, norm_pattern)
        return False

    return fnmatch.fnmatch(basename, norm_pattern)


def validate_manifest_syntax_and_rules(manifest: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    Validate manifest JSON structure, paths, and rule integrity.
    Returns (is_valid, list_of_errors).
    """
    errors: List[str] = []

    required_fields = ["manifest_version", "package_name", "version", "allowed_directories", "allowed_root_files", "forbidden_patterns", "rules"]
    for field in required_fields:
        if field not in manifest:
            errors.append(f"Missing required manifest field: '{field}'")

    if errors:
        return False, errors

    allowed_dirs = manifest.get("allowed_directories", [])
    allowed_files = manifest.get("allowed_root_files", [])
    forbidden = manifest.get("forbidden_patterns", [])
    rules = manifest.get("rules", {})

    disallow_traversal = rules.get("disallow_path_traversal", True)
    disallow_absolute = rules.get("disallow_absolute_paths", True)

    # Validate allowed directories
    for d in allowed_dirs:
        if not isinstance(d, str) or not d.strip():
            errors.append(f"Invalid directory entry: '{d}'")
            continue
        if disallow_traversal and is_traversal(d):
            errors.append(f"Directory traversal detected in allowed_directories: '{d}'")
        if disallow_absolute and is_absolute_path(d):
            errors.append(f"Absolute path prohibited in allowed_directories: '{d}'")
        if "*" in d or "?" in d:
            errors.append(f"Wildcards not allowed in allowed_directories: '{d}'")

    # Validate allowed files
    for f in allowed_files:
        if not isinstance(f, str) or not f.strip():
            errors.append(f"Invalid file entry: '{f}'")
            continue
        if disallow_traversal and is_traversal(f):
            errors.append(f"Directory traversal detected in allowed_root_files: '{f}'")
        if disallow_absolute and is_absolute_path(f):
            errors.append(f"Absolute path prohibited in allowed_root_files: '{f}'")

        # Check if allowed file conflicts with forbidden patterns
        for pat in forbidden:
            # Special exemption: .env.example is allowed even if .env* is forbidden
            if f == ".env.example" and pat in (".env", ".env.*", ".env.local"):
                continue
            if matches_pattern(f, pat):
                errors.append(f"Allowed file '{f}' violates forbidden pattern '{pat}'")

    # Validate forbidden patterns
    for pat in forbidden:
        if not isinstance(pat, str) or not pat.strip():
            errors.append(f"Invalid forbidden pattern entry: '{pat}'")
            continue
        if disallow_traversal and is_traversal(pat):
            errors.append(f"Directory traversal in forbidden pattern: '{pat}'")
        if disallow_absolute and is_absolute_path(pat):
            errors.append(f"Absolute path in forbidden pattern: '{pat}'")

    return len(errors) == 0, errors


def validate_target_directory(manifest: Dict[str, Any], target_dir: str) -> Tuple[bool, List[str]]:
    """
    Validate a directory tree against the manifest allowlist and forbidden patterns.
    Returns (is_valid, list_of_violations).
    """
    target = pathlib.Path(target_dir)
    if not target.is_dir():
        return False, [f"Target directory does not exist: {target_dir}"]

    allowed_dirs = set(manifest.get("allowed_directories", []))
    allowed_files = set(manifest.get("allowed_root_files", []))
    forbidden_patterns = manifest.get("forbidden_patterns", [])
    rules = manifest.get("rules", {})
    enforce_allowlist = rules.get("enforce_allowlist", True)
    disallow_symlinks = rules.get("disallow_symlinks", True)

    violations: List[str] = []

    for root, dirs, files in os.walk(target):
        rel_root = os.path.relpath(root, target)
        rel_root_norm = "" if rel_root == "." else normalize_rel_path(rel_root)

        for filename in files:
            rel_file = os.path.join(rel_root_norm, filename) if rel_root_norm else filename
            rel_file_norm = normalize_rel_path(rel_file)
            full_path = os.path.join(root, filename)

            # Check symlink
            if disallow_symlinks and os.path.islink(full_path):
                violations.append(f"Symlink forbidden: '{rel_file_norm}'")

            # Check forbidden patterns
            for pat in forbidden_patterns:
                if matches_pattern(rel_file_norm, pat):
                    violations.append(f"File matches forbidden pattern '{pat}': '{rel_file_norm}'")
                    break

            # Check allowlist
            if enforce_allowlist:
                # Is it an allowed root file?
                if "/" not in rel_file_norm:
                    if rel_file_norm not in allowed_files:
                        violations.append(f"Root file not in allowed_root_files allowlist: '{rel_file_norm}'")
                else:
                    # Check top-level directory
                    top_dir = rel_file_norm.split("/")[0]
                    if top_dir not in allowed_dirs:
                        violations.append(f"Directory '{top_dir}' not in allowed_directories allowlist: '{rel_file_norm}'")

    return len(violations) == 0, violations


def main() -> int:
    parser = argparse.ArgumentParser(description="NEXUS Release Manifest Validator (DEP-M03)")
    parser.add_argument("manifest", nargs="?", default="packaging/release_manifest.json", help="Path to release_manifest.json")
    parser.add_argument("--target-dir", default=None, help="Optional target directory to validate against manifest")
    parser.add_argument("--strict", action="store_true", help="Fail on any warnings")
    parser.add_argument("--json-output", action="store_true", help="Output results in JSON format")

    args = parser.parse_args()

    results = {
        "manifest_path": args.manifest,
        "manifest_valid": False,
        "syntax_errors": [],
        "target_dir": args.target_dir,
        "target_valid": None,
        "target_violations": [],
        "overall_status": "FAILED"
    }

    try:
        manifest = load_manifest(args.manifest)
    except Exception as e:
        results["syntax_errors"].append(str(e))
        if args.json_output:
            print(json.dumps(results, indent=2))
        else:
            print(f"[NEXUS ERROR] Failed to load manifest: {e}", file=sys.stderr)
        return 1

    valid_syntax, syntax_errors = validate_manifest_syntax_and_rules(manifest)
    results["manifest_valid"] = valid_syntax
    results["syntax_errors"] = syntax_errors

    if not valid_syntax:
        if args.json_output:
            print(json.dumps(results, indent=2))
        else:
            print("[NEXUS ERROR] Manifest validation failed with errors:", file=sys.stderr)
            for err in syntax_errors:
                print(f"  - {err}", file=sys.stderr)
        return 1

    if args.target_dir:
        valid_target, target_violations = validate_target_directory(manifest, args.target_dir)
        results["target_valid"] = valid_target
        results["target_violations"] = target_violations

        if not valid_target:
            if args.json_output:
                print(json.dumps(results, indent=2))
            else:
                print(f"[NEXUS ERROR] Target directory '{args.target_dir}' failed validation:", file=sys.stderr)
                for viol in target_violations:
                    print(f"  - {viol}", file=sys.stderr)
            return 1

    results["overall_status"] = "PASSED"

    if args.json_output:
        print(json.dumps(results, indent=2))
    else:
        print(f"[NEXUS INFO] Manifest validation PASSED: '{args.manifest}'")
        print(f"  - Package: {manifest.get('package_name')} v{manifest.get('version')}")
        print(f"  - Allowed directories: {len(manifest.get('allowed_directories', []))}")
        print(f"  - Allowed root files: {len(manifest.get('allowed_root_files', []))}")
        print(f"  - Forbidden patterns: {len(manifest.get('forbidden_patterns', []))}")
        if args.target_dir:
            print(f"[NEXUS INFO] Target directory validation PASSED: '{args.target_dir}'")

    return 0


if __name__ == "__main__":
    sys.exit(main())
