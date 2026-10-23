import os
import glob
import json
import sqlite3
import hashlib

def inspect():
    results = {}
    # SQLite
    for db_path in glob.glob("data/**/*.db", recursive=True):
        norm = os.path.normpath(db_path)
        try:
            conn = sqlite3.connect(norm)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [r[0] for r in cur.fetchall()]
            counts = {}
            for t in tables:
                try:
                    cur.execute(f"SELECT COUNT(*) FROM [{t}]")
                    counts[t] = cur.fetchone()[0]
                except Exception as ex:
                    counts[t] = str(ex)
            conn.close()
            results[norm] = {"type": "sqlite", "tables": tables, "row_counts": counts, "size": os.path.getsize(norm)}
        except Exception as e:
            results[norm] = {"type": "sqlite", "error": str(e)}

    # JSON files
    for j_path in glob.glob("data/**/*.json", recursive=True):
        norm = os.path.normpath(j_path)
        try:
            size = os.path.getsize(norm)
            with open(norm, 'r', encoding='utf-8') as f:
                content = json.load(f)
            item_count = len(content) if isinstance(content, (dict, list)) else 1
            results[norm] = {"type": "json", "size": size, "top_level_keys": list(content.keys())[:10] if isinstance(content, dict) else len(content)}
        except Exception as e:
            results[norm] = {"type": "json", "size": os.path.getsize(norm), "error": str(e)}

    print(json.dumps(results, indent=2))

def inspect_postgres():
    try:
        import sys
        sys.path.insert(0, os.path.abspath('server'))
        from database import get_db_connection
        conn = get_db_connection()
        res = {}
        with conn.cursor() as cur:
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public';")
            tables = [r[0] for r in cur.fetchall()]
            for t in tables:
                cur.execute(f'SELECT COUNT(*) FROM "{t}";')
                res[t] = cur.fetchone()[0]
        conn.close()
        return {"status": "connected", "tables": res}
    except Exception as e:
        return {"status": "unavailable_or_unconfigured", "error": str(e)}

if __name__ == '__main__':
    inspect()
    print("PostgreSQL:", json.dumps(inspect_postgres(), indent=2))
