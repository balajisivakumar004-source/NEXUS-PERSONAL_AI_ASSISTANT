#!/usr/bin/env python3
"""
NEXUS Standalone Release Archive Builder (Phase 10 Desktop-Local v1.0 ARC-01)

Uses packaging/release_manifest.json and scripts/validate_release_manifest.py
as the single authoritative source of truth for deterministic selection,
denylist precedence, symlink/collision rejection, and archive validation.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
import zipfile
from typing import List, Optional

sys.dont_write_bytecode = True

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_release_manifest import (  # noqa: E402
    collect_manifest_files,
    load_manifest,
    validate_manifest_syntax_and_rules,
    validate_zip_archive,
)


def build_standalone_zip(
    source_root: Optional[pathlib.Path] = None,
    manifest_path: Optional[pathlib.Path] = None,
    output_dir: Optional[pathlib.Path] = None,
) -> int:
    root = pathlib.Path(source_root or PROJECT_ROOT).resolve()
    mpath = pathlib.Path(manifest_path or (root / "packaging" / "release_manifest.json")).resolve()
    out_dir = pathlib.Path(output_dir or root).resolve()

    manifest = load_manifest(str(mpath))
    valid_syntax, syntax_errors = validate_manifest_syntax_and_rules(manifest)
    if not valid_syntax:
        print("[NEXUS ERROR] Manifest syntax/rule check failed:", file=sys.stderr)
        for err in syntax_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    ok, files_to_pack, violations = collect_manifest_files(manifest, str(root), exclude_forbidden=True)
    if not ok:
        print("[NEXUS ERROR] Packaging aborted due to manifest/filesystem violations:", file=sys.stderr)
        for viol in violations:
            print(f"  - {viol}", file=sys.stderr)
        return 1

    if not files_to_pack:
        print("[NEXUS ERROR] Packaging aborted: zero files matched manifest.", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    target_zips: List[pathlib.Path] = [
        out_dir / "NEXUS_standalone.zip",
        out_dir / "NEXUS_app.zip",
    ]

    for target_zip in target_zips:
        tmp_zip = target_zip.with_suffix(".zip.tmp")
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for full_path, rel_path in files_to_pack:
                zf.write(full_path, arcname=rel_path)

        arc_ok, inventory, arc_violations = validate_zip_archive(manifest, str(tmp_zip))
        if not arc_ok:
            try:
                tmp_zip.unlink()
            except OSError:
                pass
            print(f"[NEXUS ERROR] Generated archive '{target_zip.name}' failed post-build validation:", file=sys.stderr)
            for viol in arc_violations:
                print(f"  - {viol}", file=sys.stderr)
            return 1

        os.replace(tmp_zip, target_zip)
        size_mb = target_zip.stat().st_size / (1024 * 1024)
        print(f"Generated {target_zip.name} -> {len(inventory)} files | {size_mb:.2f} MB (validated)")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build deterministic NEXUS standalone release archive.")
    parser.add_argument("--source-root", default=None, help="Clean-checkout source root (defaults to repo root)")
    parser.add_argument("--manifest", default=None, help="Path to release_manifest.json")
    parser.add_argument("--output-dir", default=None, help="Directory to write release ZIP archives")
    args = parser.parse_args()
    return build_standalone_zip(
        source_root=pathlib.Path(args.source_root) if args.source_root else None,
        manifest_path=pathlib.Path(args.manifest) if args.manifest else None,
        output_dir=pathlib.Path(args.output_dir) if args.output_dir else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
