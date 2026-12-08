import os
try:
    from server.database import get_db_connection
except ModuleNotFoundError as exc:
    if exc.name not in ("server", "server.database"):
        raise
    from database import get_db_connection


def get_or_create_user(email: str = None, name: str = None, principal_name: str = None):
    """
    Resolve or create a user for NEXUS database persistence.
    If principal_name is provided, resolves or creates the user record for that principal.
    """
    if principal_name:
        resolved_name = name or principal_name
        resolved_email = email or f"{principal_name}@nexus.local"
    else:
        resolved_email = email or os.environ.get(
            "NEXUS_DEFAULT_USER_EMAIL",
            "nexus_local@example.com"
        )
        resolved_name = name or os.environ.get(
            "NEXUS_DEFAULT_USER_NAME",
            "NEXUS User"
        )

    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM users
                WHERE email = %s OR name = %s
                """,
                (resolved_email, resolved_name)
            )

            row = cur.fetchone()

            if row:
                return str(row[0])

            # Development value / authenticated principal record
            cur.execute(
                """
                INSERT INTO users
                    (name, email, password_hash)
                VALUES
                    (%s, %s, %s)
                RETURNING id
                """,
                (resolved_name, resolved_email, "LOCAL_DEVELOPMENT_USER")
            )

            user_id = cur.fetchone()[0]
            conn.commit()

            return str(user_id)

    finally:
        conn.close()


def get_or_create_conversation(user_id, conversation_id=None):
    """
    Get an existing conversation or create a new one.
    """

    conn = get_db_connection()

    try:
        with conn.cursor() as cur:

            if conversation_id:
                cur.execute(
                    """
                    SELECT id
                    FROM conversations
                    WHERE id = %s
                      AND user_id = %s
                    """,
                    (conversation_id, user_id)
                )

                row = cur.fetchone()

                if row:
                    return str(row[0])

            cur.execute(
                """
                INSERT INTO conversations
                    (user_id, title)
                VALUES
                    (%s, %s)
                RETURNING id
                """,
                (user_id, "NEXUS Conversation")
            )

            new_id = cur.fetchone()[0]
            conn.commit()

            return str(new_id)

    finally:
        conn.close()