import os
from database import get_db_connection


def get_or_create_user():
    """
    Development user for NEXUS local database persistence.

    Later this will be replaced by the real authenticated user.
    """
    email = os.environ.get(
        "NEXUS_DEFAULT_USER_EMAIL",
        "nexus_local@example.com"
    )

    name = os.environ.get(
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
                WHERE email = %s
                """,
                (email,)
            )

            row = cur.fetchone()

            if row:
                return str(row[0])

            # Temporary development value.
            # Real authentication will use a proper password hash.
            cur.execute(
                """
                INSERT INTO users
                    (name, email, password_hash)
                VALUES
                    (%s, %s, %s)
                RETURNING id
                """,
                (name, email, "LOCAL_DEVELOPMENT_USER")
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