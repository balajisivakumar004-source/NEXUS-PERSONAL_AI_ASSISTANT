"""
server/database.py
PostgreSQL Database Connection Manager with Strict Test-Mode Isolation & Destination Validation.
"""

import os
import re
import logging
import psycopg
if os.environ.get("NEXUS_TEST_MODE") != "1":
    from dotenv import load_dotenv
    load_dotenv()

logger = logging.getLogger("NEXUS_DATABASE")

FORBIDDEN_PROD_DBS = {
    "nexus_db",
    "nexus_prod",
    "nexus_production",
    "postgres",
    "template1",
}


def _validate_test_database_target(target_dbname, dsn_or_host=""):
    """
    Enforce destination validation for test-mode database connections.
    Rejects production database names, known production endpoints, and invalid targets.
    """
    if not target_dbname:
        raise RuntimeError(
            "Security Violation: In NEXUS_TEST_MODE, a dedicated isolated test database "
            "name must be explicitly provided. Automated tests must never connect to unconfigured databases."
        )

    norm_db = target_dbname.strip().lower()

    # Reject known production database names
    if norm_db in FORBIDDEN_PROD_DBS:
        raise RuntimeError(
            f"Security Violation: Target test database '{target_dbname}' matches a forbidden "
            f"production database name. Automated tests are strictly prohibited from connecting to production storage."
        )

    # Check configured production database name
    prod_env_db = (os.getenv("DATABASE_NAME") or "").strip().lower()
    if prod_env_db and norm_db == prod_env_db:
        raise RuntimeError(
            f"Security Violation: Target test database '{target_dbname}' matches configured "
            f"production DATABASE_NAME '{prod_env_db}'. Automated tests are strictly prohibited from connecting to production storage."
        )

    # Check DSN string for production database names if provided
    if dsn_or_host:
        dsn_lower = dsn_or_host.lower()
        for forbidden in FORBIDDEN_PROD_DBS:
            if f"/{forbidden}" in dsn_lower or f"dbname={forbidden}" in dsn_lower:
                raise RuntimeError(
                    f"Security Violation: Connection string target contains forbidden production database '{forbidden}'."
                )


def get_db_connection(dsn=None, **kwargs):
    """
    Acquire a PostgreSQL database connection with strict test-mode isolation.

    In NEXUS_TEST_MODE:
    - Fails closed if no isolated test database is configured.
    - Legacy NEXUS_ALLOW_PROD_DB override is strictly rejected.
    - Validates target database to ensure it cannot match production storage.
    - Uses synthetic/isolated test credentials.

    Outside NEXUS_TEST_MODE:
    - Connects to the authorized production database using environment configuration.
    - Credentials are never logged.
    """
    is_test_mode = os.getenv("NEXUS_TEST_MODE") == "1"

    if is_test_mode:
        # 1. Reject legacy bypass attempt
        if os.getenv("NEXUS_ALLOW_PROD_DB") == "1":
            raise RuntimeError(
                "Security Violation: Legacy NEXUS_ALLOW_PROD_DB override is rejected. "
                "Automated tests must never bypass database isolation to access production PostgreSQL."
            )

        # 2. Check for explicit isolated test database configuration
        test_dsn = dsn or os.getenv("NEXUS_TEST_DATABASE_URL")
        test_dbname = kwargs.get("dbname") or os.getenv("NEXUS_TEST_DB_NAME") or os.getenv("NEXUS_TEST_DATABASE")

        # If DSN is provided, extract and validate target
        if test_dsn:
            match = re.search(r"/([a-zA-Z0-9_\-]+)(?:\?|$)", test_dsn)
            target_db = match.group(1) if match else "unknown_test_db"
            _validate_test_database_target(target_db, dsn_or_host=test_dsn)
            return psycopg.connect(test_dsn)

        # If individual test parameters are provided
        if test_dbname:
            _validate_test_database_target(test_dbname)
            return psycopg.connect(
                host=kwargs.get("host") or os.getenv("NEXUS_TEST_DB_HOST", "localhost"),
                port=kwargs.get("port") or os.getenv("NEXUS_TEST_DB_PORT", "5432"),
                dbname=test_dbname,
                user=kwargs.get("user") or os.getenv("NEXUS_TEST_DB_USER", "nexus_test_user"),
                password=kwargs.get("password") or os.getenv("NEXUS_TEST_DB_PASSWORD", "nexus_test_password"),
            )

        # 3. Fail closed if no isolated test database is specified
        raise RuntimeError(
            "Production database connection blocked in NEXUS_TEST_MODE. "
            "Automated tests must not connect to production PostgreSQL. "
            "To test database operations, configure an isolated test database "
            "(NEXUS_TEST_DB_NAME or NEXUS_TEST_DATABASE_URL)."
        )

    # Production Mode (outside test mode)
    if dsn:
        return psycopg.connect(dsn)

    return psycopg.connect(
        host=kwargs.get("host") or os.getenv("DATABASE_HOST"),
        port=kwargs.get("port") or os.getenv("DATABASE_PORT"),
        dbname=kwargs.get("dbname") or os.getenv("DATABASE_NAME"),
        user=kwargs.get("user") or os.getenv("DATABASE_USER"),
        password=kwargs.get("password") or os.getenv("DATABASE_PASSWORD"),
    )
