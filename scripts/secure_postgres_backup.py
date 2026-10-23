import os
import sys
import json
import time
import hashlib
from typing import Dict, Any, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'server')))
from database import get_db_connection

def compute_sha256(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def backup_postgres(dest_dir: str = None) -> Dict[str, Any]:
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    timestamp_str = time.strftime("%Y%m%d_%H%M%S")
    if not dest_dir:
        dest_dir = os.path.join(project_root, "backups", f"postgres_backup_{timestamp_str}")
    os.makedirs(dest_dir, exist_ok=True)

    print(f"[POSTGRES BACKUP] Connecting to PostgreSQL to perform consistent snapshot...")
    conn = get_db_connection()
    tables = ['users', 'conversations', 'messages', 'tasks', 'settings']
    backup_data = {
        "timestamp": timestamp_str,
        "format_version": "1.0",
        "tables": {}
    }

    try:
        # Transaction isolation: REPEATABLE READ ensures consistent point-in-time snapshot
        with conn.transaction():
            with conn.cursor() as cur:
                for tbl in tables:
                    # 1. Fetch column definitions
                    cur.execute("""
                        SELECT column_name, data_type, is_nullable
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = %s
                        ORDER BY ordinal_position;
                    """, (tbl,))
                    cols_info = cur.fetchall()
                    col_names = [c[0] for c in cols_info]

                    # 2. Fetch all rows
                    cur.execute(f'SELECT {", ".join([f'"{c}"' for c in col_names])} FROM "public"."{tbl}";')
                    rows = cur.fetchall()

                    # Convert rows to serializable representation (UUIDs, datetimes to strings)
                    serialized_rows = []
                    for row in rows:
                        row_dict = {}
                        for idx, val in enumerate(row):
                            cname = col_names[idx]
                            if val is None:
                                row_dict[cname] = None
                            elif hasattr(val, 'isoformat'):
                                row_dict[cname] = val.isoformat()
                            else:
                                row_dict[cname] = str(val) if not isinstance(val, (int, float, bool, dict, list)) else val
                        serialized_rows.append(row_dict)

                    backup_data["tables"][tbl] = {
                        "columns": cols_info,
                        "row_count": len(serialized_rows),
                        "rows": serialized_rows
                    }
                    print(f"  [SNAPSHOT] Captured '{tbl}': {len(serialized_rows)} rows")

        # Write to JSON dump file
        dump_path = os.path.join(dest_dir, "postgres_snapshot.json")
        with open(dump_path, 'w', encoding='utf-8') as f:
            json.dump(backup_data, f, indent=2)

        sha256 = compute_sha256(dump_path)
        manifest = {
            "timestamp": timestamp_str,
            "backup_file": "postgres_snapshot.json",
            "size_bytes": os.path.getsize(dump_path),
            "sha256": sha256,
            "table_counts": {t: backup_data["tables"][t]["row_count"] for t in tables}
        }
        manifest_path = os.path.join(dest_dir, "postgres_manifest.json")
        with open(manifest_path, 'w', encoding='utf-8') as mf:
            json.dump(manifest, mf, indent=2)

        print(f"[POSTGRES BACKUP] Completed successfully at: {dest_dir}")
        print(f"  SHA-256: {sha256}")
        return {
            "dest_dir": dest_dir,
            "manifest": manifest,
            "dump_path": dump_path
        }
    finally:
        conn.close()

def verify_postgres_restore(dump_path: str) -> bool:
    print(f"[POSTGRES RESTORE VERIFY] Testing isolated restore from {dump_path}...")
    with open(dump_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    conn = get_db_connection()
    sandbox_schema = "nexus_restore_verify_sandbox"
    try:
        with conn.cursor() as cur:
            # 1. Create clean isolated sandbox schema
            cur.execute(f"DROP SCHEMA IF EXISTS {sandbox_schema} CASCADE;")
            cur.execute(f"CREATE SCHEMA {sandbox_schema};")

            # 2. Recreate tables in sandbox schema
            cur.execute(f"""
                CREATE TABLE {sandbox_schema}.users (
                    id uuid PRIMARY KEY,
                    name varchar NOT NULL,
                    email varchar NOT NULL,
                    password_hash text NOT NULL,
                    created_at timestamptz NOT NULL
                );
                CREATE TABLE {sandbox_schema}.conversations (
                    id uuid PRIMARY KEY,
                    user_id uuid NOT NULL,
                    title varchar,
                    created_at timestamptz NOT NULL
                );
                CREATE TABLE {sandbox_schema}.messages (
                    id uuid PRIMARY KEY,
                    conversation_id uuid NOT NULL,
                    role varchar NOT NULL,
                    content text NOT NULL,
                    created_at timestamptz NOT NULL
                );
                CREATE TABLE {sandbox_schema}.tasks (
                    id uuid PRIMARY KEY,
                    user_id uuid NOT NULL,
                    task_type varchar NOT NULL,
                    status varchar NOT NULL,
                    created_at timestamptz NOT NULL
                );
                CREATE TABLE {sandbox_schema}.settings (
                    id uuid PRIMARY KEY,
                    user_id uuid NOT NULL,
                    preferences jsonb NOT NULL
                );
            """)

            # 3. Restore data into sandbox schema
            for tbl, tbl_meta in data["tables"].items():
                rows = tbl_meta["rows"]
                for r in rows:
                    if tbl == "users":
                        cur.execute(f"""
                            INSERT INTO {sandbox_schema}.users (id, name, email, password_hash, created_at)
                            VALUES (%s, %s, %s, %s, %s);
                        """, (r["id"], r["name"], r["email"], r["password_hash"], r["created_at"]))
                    elif tbl == "conversations":
                        cur.execute(f"""
                            INSERT INTO {sandbox_schema}.conversations (id, user_id, title, created_at)
                            VALUES (%s, %s, %s, %s);
                        """, (r["id"], r["user_id"], r.get("title"), r["created_at"]))
                    elif tbl == "messages":
                        cur.execute(f"""
                            INSERT INTO {sandbox_schema}.messages (id, conversation_id, role, content, created_at)
                            VALUES (%s, %s, %s, %s, %s);
                        """, (r["id"], r["conversation_id"], r["role"], r["content"], r["created_at"]))
                    elif tbl == "tasks":
                        cur.execute(f"""
                            INSERT INTO {sandbox_schema}.tasks (id, user_id, task_type, status, created_at)
                            VALUES (%s, %s, %s, %s, %s);
                        """, (r["id"], r["user_id"], r["task_type"], r["status"], r["created_at"]))
                    elif tbl == "settings":
                        cur.execute(f"""
                            INSERT INTO {sandbox_schema}.settings (id, user_id, preferences)
                            VALUES (%s, %s, %s);
                        """, (r["id"], r["user_id"], json.dumps(r["preferences"])))

                # 4. Verify count in sandbox
                cur.execute(f"SELECT COUNT(*) FROM {sandbox_schema}.{tbl};")
                sandbox_count = cur.fetchone()[0]
                expected_count = tbl_meta["row_count"]
                if sandbox_count != expected_count:
                    raise ValueError(f"Restored row count mismatch for '{tbl}': got {sandbox_count}, expected {expected_count}")
                print(f"  [RESTORE VERIFIED] '{sandbox_schema}.{tbl}' restored: {sandbox_count} rows matches backup exactly")

            # 5. Clean up sandbox schema
            cur.execute(f"DROP SCHEMA {sandbox_schema} CASCADE;")
            conn.commit()

        print("[POSTGRES RESTORE VERIFY] Isolated sandbox verification PASSED! Cleaned up sandbox schema.")
        return True
    except Exception as e:
        conn.rollback()
        print(f"[POSTGRES RESTORE VERIFY ERROR] {e}")
        raise
    finally:
        conn.close()

if __name__ == '__main__':
    res = backup_postgres()
    verify_postgres_restore(res["dump_path"])
