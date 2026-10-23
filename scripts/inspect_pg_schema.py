import os
import sys

sys.path.insert(0, os.path.abspath('server'))
from database import get_db_connection

def inspect_schema():
    conn = get_db_connection()
    with conn.cursor() as cur:
        for tbl in ['users', 'conversations', 'messages', 'tasks', 'settings']:
            cur.execute("""
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position;
            """, (tbl,))
            cols = cur.fetchall()
            print(f"Table '{tbl}':")
            for c in cols:
                print(f"  {c[0]}: {c[1]} (nullable: {c[2]})")
    conn.close()

if __name__ == '__main__':
    inspect_schema()
