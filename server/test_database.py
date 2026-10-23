from database import get_db_connection

try:
    conn = get_db_connection()

    print("✅ PostgreSQL connected successfully!")

    conn.close()

except Exception as e:
    print("❌ PostgreSQL connection failed:")
    print(e)