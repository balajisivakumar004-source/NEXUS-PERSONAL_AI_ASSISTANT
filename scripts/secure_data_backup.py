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

if __name__ == '__main__':
    create_secure_backup()
