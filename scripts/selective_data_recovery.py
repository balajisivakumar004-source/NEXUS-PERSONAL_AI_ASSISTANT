"""
scripts/selective_data_recovery.py
Enterprise Selective and Safe Data Recovery Utility for NEXUS.
Allows granular restoration of specific data subsystems without blanket-overwriting
production user data, conversations, memories, or credentials.
Includes mandatory pre-restoration safety snapshots and non-destructive dry-run previews.
"""

import os
import sys
import argparse
import json
import shutil
import time
import hashlib
import sqlite3

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def calculate_sha256(filepath):
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def find_latest_backup(backups_dir):
    if not os.path.exists(backups_dir):
        return None
    candidates = []
    for name in os.listdir(backups_dir):
        full = os.path.join(backups_dir, name)
        if os.path.isdir(full) and os.path.exists(os.path.join(full, "backup_manifest.json")):
            candidates.append(full)
    if not candidates:
        return None
    candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return candidates[0]


SUBSYSTEM_MAP = {
    "conversations": ["data/conversations.json"],
    "vault": ["data/vault"],
    "schedule": ["data/schedule.json"],
    "shield": ["data/nexus_shield.db", "data/nexus_shield_phases.json"],
    "auth": ["data/users.db"],
    "all_data": ["data"]
}


def perform_selective_recovery(
    backup_dir,
    target_subsystem,
    destination_root=PROJECT_ROOT,
    dry_run=False,
    create_safety_snapshot=True
):
    print("=" * 68)
    print(" NEXUS SELECTIVE & SAFE DATA RECOVERY UTILITY")
    print("=" * 68)
    print(f"Source Backup:     {backup_dir}")
    print(f"Destination Root:  {destination_root}")
    print(f"Target Subsystem:  {target_subsystem}")
    print(f"Mode:              {'DRY RUN (Preview Only)' if dry_run else 'ACTIVE RESTORATION'}")
    print("=" * 68)

    if not os.path.exists(backup_dir):
        raise FileNotFoundError(f"Backup directory not found: {backup_dir}")

    manifest_path = os.path.join(backup_dir, "backup_manifest.json")
    if not os.path.exists(manifest_path):
        raise ValueError(f"No backup_manifest.json found in {backup_dir}")

    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    # Determine files to restore
    if target_subsystem not in SUBSYSTEM_MAP and target_subsystem != "postgres":
        valid = ", ".join(list(SUBSYSTEM_MAP.keys()) + ["postgres"])
        raise ValueError(f"Invalid target '{target_subsystem}'. Must be one of: {valid}")

    # Safety Snapshot before modifying anything
    safety_snapshot_dir = None
    if not dry_run and create_safety_snapshot and target_subsystem != "postgres":
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safety_snapshot_dir = os.path.join(PROJECT_ROOT, "backups", f"pre_recovery_safety_{timestamp}")
        print(f"\n[SAFETY] Creating mandatory pre-restoration snapshot in: {safety_snapshot_dir}")
        os.makedirs(safety_snapshot_dir, exist_ok=True)

    restored_items = []

    if target_subsystem == "postgres":
        pg_dump_path = os.path.join(backup_dir, "postgres_dump.json")
        if not os.path.exists(pg_dump_path):
            print("[WARN] postgres_dump.json not found in backup directory.")
            return {"status": "FAILED", "reason": "postgres_dump.json missing"}
        print(f"\n[POSTGRES] Backup snapshot exists: {pg_dump_path}")
        with open(pg_dump_path, 'r', encoding='utf-8') as f:
            pg_data = json.load(f)
        for tbl, rows in pg_data.get("tables", {}).items():
            print(f"  - Table '{tbl}': {len(rows)} records available for selective restoration")
        if dry_run:
            print("[DRY-RUN] Verified PostgreSQL dump integrity. No production tables modified.")
            return {"status": "DRY_RUN_PASS", "records": {tbl: len(rows) for tbl, rows in pg_data.get("tables", {}).items()}}
        else:
            print("[NOTICE] For PostgreSQL restore, use scripts/secure_postgres_backup.py --restore-to-schema <schema>")
            return {"status": "POSTGRES_VERIFIED"}

    paths_to_handle = SUBSYSTEM_MAP[target_subsystem]

    for rel_path in paths_to_handle:
        src_path = os.path.join(backup_dir, rel_path)
        dest_path = os.path.join(destination_root, rel_path)

        if not os.path.exists(src_path):
            print(f"[SKIP] Source does not exist in backup: {src_path}")
            continue

        if os.path.isfile(src_path):
            # Backup safety copy
            if safety_snapshot_dir and os.path.exists(dest_path):
                safe_dest = os.path.join(safety_snapshot_dir, rel_path)
                os.makedirs(os.path.dirname(safe_dest), exist_ok=True)
                shutil.copy2(dest_path, safe_dest)

            src_hash = calculate_sha256(src_path)
            dest_hash = calculate_sha256(dest_path) if os.path.exists(dest_path) else "NONE"
            print(f"\nTarget File: {rel_path}")
            print(f"  Backup SHA-256:  {src_hash}")
            print(f"  Current SHA-256: {dest_hash}")

            is_conv = (rel_path == "data/conversations.json" or rel_path.endswith("conversations.json"))
            if is_conv:
                # D7 & Safeguard 4: Tombstone preservation under shared cross-process lock
                from server.sync_manager import _conversations_lock
                with _conversations_lock:
                    live_tombstones = {}
                    if os.path.exists(dest_path):
                        try:
                            with open(dest_path, "r", encoding="utf-8") as lf:
                                live_data = json.load(lf)
                                if isinstance(live_data, dict):
                                    live_tombstones = live_data.get("__tombstones__", {})
                        except Exception as e:
                            print(f"  [WARN] Could not parse live tombstones: {e}")
                            corrupt_backup = f"{dest_path}.corrupt.{int(time.time()*1000)}"
                            try:
                                shutil.copy2(dest_path, corrupt_backup)
                                print(f"  [NOTICE] Preserved corrupt datastore to {corrupt_backup}")
                            except Exception:
                                pass

                    with open(src_path, "r", encoding="utf-8") as sf:
                        backup_data = json.load(sf)

                    if not isinstance(backup_data, dict):
                        raise ValueError("Invalid backup conversation datastore schema")

                    # Strip restored backup sessions whose IDs are present in live tombstones
                    stripped_count = 0
                    restored_tombstones = backup_data.get("__tombstones__", {})
                    merged_tombstones = {**restored_tombstones, **live_tombstones}
                    backup_data["__tombstones__"] = merged_tombstones

                    for tomb_id in list(merged_tombstones.keys()):
                        if tomb_id in backup_data and tomb_id != "__tombstones__":
                            del backup_data[tomb_id]
                            stripped_count += 1

                    if stripped_count > 0:
                        print(f"  [TOMBSTONE] Pruned {stripped_count} deleted session(s) from restored backup payload.")

                    if dry_run:
                        print(f"  [DRY-RUN] Would atomically restore {dest_path} preserving {len(merged_tombstones)} tombstone(s)")
                    else:
                        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                        temp_dest = f"{dest_path}.tmp_restore_{int(time.time()*1000)}"
                        with open(temp_dest, "w", encoding="utf-8") as tf:
                            json.dump(backup_data, tf, indent=4)
                            tf.flush()
                            os.fsync(tf.fileno())
                        os.replace(temp_dest, dest_path)
                        print(f"  [RESTORED] Successfully updated {dest_path} with live tombstones preserved.")
            else:
                if dry_run:
                    print(f"  [DRY-RUN] Would overwrite {dest_path} with {src_path}")
                else:
                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    # Atomic copy
                    temp_dest = f"{dest_path}.tmp_restore_{int(time.time()*1000)}"
                    shutil.copy2(src_path, temp_dest)
                    os.replace(temp_dest, dest_path)
                    print(f"  [RESTORED] Successfully updated {dest_path}")
            restored_items.append(rel_path)

        elif os.path.isdir(src_path):
            # Directory target (e.g. vault)
            if safety_snapshot_dir and os.path.exists(dest_path):
                safe_dest = os.path.join(safety_snapshot_dir, rel_path)
                shutil.copytree(dest_path, safe_dest, dirs_exist_ok=True)

            print(f"\nTarget Directory: {rel_path}")
            for root, _, files in os.walk(src_path):
                for f in files:
                    file_src = os.path.join(root, f)
                    rel_sub = os.path.relpath(file_src, backup_dir)
                    file_dest = os.path.join(destination_root, rel_sub)

                    if dry_run:
                        print(f"  [DRY-RUN] Would restore file: {rel_sub}")
                    else:
                        os.makedirs(os.path.dirname(file_dest), exist_ok=True)
                        shutil.copy2(file_src, file_dest)
                        print(f"  [RESTORED] {rel_sub}")
                    restored_items.append(rel_sub)

    print("\n" + "=" * 68)
    print(f" RECOVERY SUMMARY: {len(restored_items)} item(s) processed.")
    if safety_snapshot_dir:
        print(f" Pre-restore safety copy preserved at: {safety_snapshot_dir}")
    print("=" * 68)

    return {
        "status": "SUCCESS",
        "dry_run": dry_run,
        "restored_items": restored_items,
        "safety_snapshot": safety_snapshot_dir
    }


def main():
    parser = argparse.ArgumentParser(description="NEXUS Safe & Selective Data Recovery Utility")
    parser.add_argument("--backup-dir", help="Path to backup snapshot directory. Defaults to latest backup.")
    parser.add_argument("--target", default="conversations",
                        choices=["conversations", "vault", "schedule", "shield", "auth", "all_data", "postgres"],
                        help="Specific data subsystem to recover without touching other stores.")
    parser.add_argument("--destination", default=PROJECT_ROOT,
                        help="Root destination path (defaults to current project root). Use a temp dir for isolated testing.")
    parser.add_argument("--dry-run", action="store_true", help="Simulate recovery and check hashes without modifying any files.")
    parser.add_argument("--no-safety-snapshot", action="store_true", help="Skip creating a pre-restoration safety snapshot.")

    args = parser.parse_args()

    backups_dir = os.path.join(PROJECT_ROOT, "backups")
    backup_dir = args.backup_dir or find_latest_backup(backups_dir)

    if not backup_dir:
        print("[ERROR] No valid backup snapshot found in backups/ directory.")
        sys.exit(1)

    result = perform_selective_recovery(
        backup_dir=backup_dir,
        target_subsystem=args.target,
        destination_root=args.destination,
        dry_run=args.dry_run,
        create_safety_snapshot=not args.no_safety_snapshot
    )
    print(f"\nResult: {result['status']}")


if __name__ == "__main__":
    main()
