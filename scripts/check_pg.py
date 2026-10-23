import os
import sys

sys.path.insert(0, os.path.abspath('server'))
from database import get_db_connection

def check():
    conn = get_db_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT current_database(), current_user, inet_server_addr(), inet_server_port();")
        info = cur.fetchone()
        print(f"Database: {info[0]}, User: {info[1]}, Port: {info[3]}")
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public';")
        tables = [r[0] for r in cur.fetchall()]
        print(f"Tables in public schema: {tables}")
        for t in tables:
            cur.execute(f'SELECT COUNT(*) FROM "{t}";')
            print(f"  Table '{t}': {cur.fetchone()[0]} rows")
    conn.close()

if __name__ == '__main__':
    check()
