import os
import sys
import glob
import json
import time
import shutil
import sqlite3
import hashlib
import tempfile

def compute_sha256(filepath):
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def create_secure_backup(project_root=None, backup_dir_name=None):
    if not project_root:
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    
    timestamp_str = time.strftime("%Y%m%d_%H%M%S")
    backup_base = os.path.join(project_root, "backups")
    dest_dir = os.path.join(backup_base, backup_dir_name or f"subphase_1_6_baseline_{timestamp_str}")
    os.makedirs(dest_dir, exist_ok=True)

    manifest = {
        "timestamp": timestamp_str,
        "backup_destination": os.path.abspath(dest_dir),
        "files": {}
    }

    data_dir = os.path.join(project_root, "data")
    if not os.path.exists(data_dir):
        raise FileNotFoundError(f"Data directory not found at {data_dir}")

    print(f"[BACKUP] Starting secure ACID backup of NEXUS data store to: {dest_dir}")

    # 1. SQLite databases using the sqlite3 backup API
    sqlite_files = glob.glob(os.path.join(data_dir, "**", "*.db"), recursive=True)
    for db_path in sqlite_files:
        rel_path = os.path.relpath(db_path, data_dir)
        target_path = os.path.join(dest_dir, "data", rel_path)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        
        # Safe live snapshot via SQLite online backup API
        try:
            src_conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            dst_conn = sqlite3.connect(target_path)
            with dst_conn:
                src_conn.backup(dst_conn, pages=100)
            src_conn.close()
            dst_conn.close()
            
            sha256 = compute_sha256(target_path)
            manifest["files"][f"data/{rel_path.replace(chr(92), '/')}"] = {
                "type": "sqlite",
                "size_bytes": os.path.getsize(target_path),
                "sha256": sha256
            }
            print(f"  [SQLITE OK] Backed up {rel_path} ({os.path.getsize(target_path)} bytes)")
        except Exception as e:
            print(f"  [SQLITE ERROR] Failed to backup {rel_path}: {e}")
            raise

    # 2. JSON files, documents, and vault artifacts
    non_sqlite_patterns = ["**/*.json", "**/*.txt", "**/*.docx", "**/*.pdf", "**/*.jpg", "**/*.jpeg", "**/*.png"]
    copied_files = set()
    for pat in non_sqlite_patterns:
        for fpath in glob.glob(os.path.join(data_dir, pat), recursive=True):
            if os.path.isfile(fpath) and fpath not in copied_files:
                rel_path = os.path.relpath(fpath, data_dir)
                target_path = os.path.join(dest_dir, "data", rel_path)
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                shutil.copy2(fpath, target_path)
                copied_files.add(fpath)
                
                sha256 = compute_sha256(target_path)
                manifest["files"][f"data/{rel_path.replace(chr(92), '/')}"] = {
                    "type": "file",
                    "size_bytes": os.path.getsize(target_path),
                    "sha256": sha256
                }

    print(f"  [FILES OK] Backed up {len(copied_files)} document and JSON stores.")

    # 3. PostgreSQL backup
    pg_dump_path = None
    try:
        sys.path.insert(0, os.path.dirname(__file__))
        from secure_postgres_backup import backup_postgres, verify_postgres_restore
        pg_dest = os.path.join(dest_dir, "postgres")
        pg_res = backup_postgres(dest_dir=pg_dest)
        pg_dump_path = pg_res["dump_path"]
        manifest["postgres"] = pg_res["manifest"]
        print(f"  [POSTGRES OK] Backed up PostgreSQL conversation tables: {pg_res['manifest']['table_counts']}")
    except Exception as e:
        print(f"  [POSTGRES NOTE] PostgreSQL backup skipped or unconfigured: {e}")

    # 4. Write manifest
    manifest_path = os.path.join(dest_dir, "backup_manifest.json")
    with open(manifest_path, 'w', encoding='utf-8') as mf:
        json.dump(manifest, mf, indent=2)

    # 5. Verify restore into temporary sandbox
    print("[BACKUP] Verifying restoration procedures in isolated temporary sandbox...")
    with tempfile.TemporaryDirectory() as temp_verify_dir:
        for rel_name, meta in manifest["files"].items():
            src_file = os.path.join(dest_dir, rel_name)
            restore_target = os.path.join(temp_verify_dir, rel_name)
            os.makedirs(os.path.dirname(restore_target), exist_ok=True)
            shutil.copy2(src_file, restore_target)
            
            # Verify SHA256
            verified_hash = compute_sha256(restore_target)
            if verified_hash != meta["sha256"]:
                raise ValueError(f"Integrity check failed for restored file: {rel_name}")
            
            # Verify SQLite readability
            if meta["type"] == "sqlite":
                v_conn = sqlite3.connect(restore_target)
                v_cur = v_conn.cursor()
                v_cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
                tables = v_cur.fetchall()
                for (tbl,) in tables:
                    v_cur.execute(f"SELECT COUNT(*) FROM [{tbl}]")
                    v_cur.fetchone()
                v_conn.close()

            # Verify JSON readability
            if rel_name.endswith(".json"):
                with open(restore_target, 'r', encoding='utf-8') as jf:
                    json.load(jf)

    # Verify PostgreSQL isolated restore
    if pg_dump_path and os.path.exists(pg_dump_path):
        verify_postgres_restore(pg_dump_path)

    print("[BACKUP] Integrity verification PASSED! All 100% restored files validated.")
    print(f"[BACKUP] Backup completed successfully at: {dest_dir}")
    return dest_dir, manifest


def create_pre_migration_snapshot(db_paths, snapshot_dir=None):
    """Create and verify WAL-consistent online pre-migration SQLite snapshots (DB-01 Decision B)."""
    resolved_paths = [os.path.abspath(str(p)) for p in db_paths]
    if not resolved_paths:
        raise ValueError("create_pre_migration_snapshot requires at least one database path")

    in_test = os.environ.get("NEXUS_TEST_MODE", "").strip() == "1"
    timestamp_str = time.strftime("%Y%m%d_%H%M%S")

    if snapshot_dir is None:
        if in_test:
            test_root = os.environ.get("NEXUS_TEST_DATA_DIR", "").strip()
            if not test_root:
                raise RuntimeError("NEXUS_TEST_MODE=1 requires NEXUS_TEST_DATA_DIR for pre-migration snapshots.")
            base_dir = os.path.abspath(test_root)
        else:
            base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        snapshot_dir = os.path.join(base_dir, "backups", f"pre_migration_{timestamp_str}")
    else:
        snapshot_dir = os.path.abspath(str(snapshot_dir))

    if in_test:
        test_root = os.path.abspath(os.environ.get("NEXUS_TEST_DATA_DIR", "").strip() or "")
        if not test_root:
            raise RuntimeError("NEXUS_TEST_MODE=1 requires NEXUS_TEST_DATA_DIR for pre-migration snapshots.")
        if os.path.commonpath([test_root, snapshot_dir]) != test_root:
            raise RuntimeError(f"Snapshot directory {snapshot_dir} escapes NEXUS_TEST_DATA_DIR {test_root}")
        for p in resolved_paths:
            if os.path.commonpath([test_root, p]) != test_root:
                raise RuntimeError(f"Source DB {p} escapes NEXUS_TEST_DATA_DIR {test_root}")

    os.makedirs(snapshot_dir, exist_ok=True)
    manifest = {
        "timestamp": timestamp_str,
        "snapshot_dir": snapshot_dir,
        "files": {},
    }

    for idx, src_abs in enumerate(resolved_paths):
        if not os.path.isfile(src_abs):
            raise FileNotFoundError(f"Database file not found for snapshot: {src_abs}")

        base_name = os.path.basename(src_abs)
        dest_name = base_name if base_name not in manifest["files"] else f"{idx}_{base_name}"
        dest_path = os.path.join(snapshot_dir, dest_name)

        src_conn = None
        dst_conn = None
        try:
            src_conn = sqlite3.connect(f"file:{src_abs}?mode=ro", uri=True, timeout=10.0)
            dst_conn = sqlite3.connect(dest_path, timeout=10.0)
            with dst_conn:
                src_conn.backup(dst_conn, pages=100)
        finally:
            if src_conn is not None:
                try:
                    src_conn.close()
                except Exception:
                    pass
            if dst_conn is not None:
                try:
                    dst_conn.close()
                except Exception:
                    pass

        if not os.path.isfile(dest_path) or os.path.getsize(dest_path) <= 0:
            raise RuntimeError(f"Snapshot verification failed (missing or empty): {dest_path}")

        recorded_sha = compute_sha256(dest_path)
        manifest["files"][dest_name] = {
            "source_path": src_abs,
            "snapshot_path": dest_path,
            "size_bytes": os.path.getsize(dest_path),
            "sha256": recorded_sha,
        }

    manifest_path = os.path.join(snapshot_dir, "backup_manifest.json")
    with open(manifest_path, 'w', encoding='utf-8') as mf:
        json.dump(manifest, mf, indent=2)

    # Mandatory verification gate: recompute SHA-256 and run PRAGMA integrity_check read-only.
    for name, meta in manifest["files"].items():
        snap_path = meta["snapshot_path"]
        actual_sha = compute_sha256(snap_path)
        if actual_sha != meta["sha256"]:
            raise RuntimeError(f"Snapshot SHA-256 mismatch for {name}")
        ro_conn = None
        try:
            ro_conn = sqlite3.connect(f"file:{snap_path}?mode=ro", uri=True, timeout=10.0)
            rows = ro_conn.execute("PRAGMA integrity_check;").fetchall()
            if rows != [("ok",)]:
                raise RuntimeError(f"Snapshot PRAGMA integrity_check failed for {name}: {rows}")
        finally:
            if ro_conn is not None:
                try:
                    ro_conn.close()
                except Exception:
                    pass

    return {"snapshot_dir": snapshot_dir, "manifest_path": manifest_path, "files": manifest["files"]}


if __name__ == '__main__':
    if "--pre-migration-snapshot" in sys.argv[1:]:
        proj_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        db_candidates = [
            os.path.join(proj_root, "data", "auth", "sessions.db"),
            os.path.join(proj_root, "data", "shield_events.db"),
            os.path.join(proj_root, "data", "shield", "shield_actions.db"),
            os.path.join(proj_root, "data", "shield_threats.db"),
            os.path.join(proj_root, "data", "nexus_shield.db"),
        ]
        existing = [p for p in db_candidates if os.path.isfile(p)]
        res = create_pre_migration_snapshot(existing)
        print(json.dumps(res, indent=2))
    else:
        create_secure_backup()
