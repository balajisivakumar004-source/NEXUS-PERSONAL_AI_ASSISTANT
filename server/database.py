import os
import psycopg
from dotenv import load_dotenv

load_dotenv()


def get_db_connection():
    if os.getenv("NEXUS_TEST_MODE") == "1" and os.getenv("NEXUS_ALLOW_PROD_DB") != "1":
        raise RuntimeError(
            "Production database connection blocked in NEXUS_TEST_MODE. "
            "Automated tests must not connect to production PostgreSQL."
        )
    return psycopg.connect(
        host=os.getenv("DATABASE_HOST"),
        port=os.getenv("DATABASE_PORT"),
        dbname=os.getenv("DATABASE_NAME"),
        user=os.getenv("DATABASE_USER"),
        password=os.getenv("DATABASE_PASSWORD")
    )
