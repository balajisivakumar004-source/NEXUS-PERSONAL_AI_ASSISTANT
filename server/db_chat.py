try:
    from server.database import get_db_connection
except ModuleNotFoundError as exc:
    if exc.name not in ("server", "server.database"):
        raise
    from database import get_db_connection


def create_user(name, email, password_hash):
    """
    Create a user and return the user's UUID.
    """
    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (name, email, password_hash)
                VALUES (%s, %s, %s)
                ON CONFLICT (email)
                DO UPDATE SET name = EXCLUDED.name
                RETURNING id;
                """,
                (name, email, password_hash)
            )

            user_id = cur.fetchone()[0]
            conn.commit()

            return str(user_id)

    finally:
        conn.close()


def create_conversation(user_id, title="New Conversation"):
    """
    Create a conversation for a user.
    """
    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversations (user_id, title)
                VALUES (%s, %s)
                RETURNING id;
                """,
                (user_id, title)
            )

            conversation_id = cur.fetchone()[0]
            conn.commit()

            return str(conversation_id)

    finally:
        conn.close()


def save_message(conversation_id, role, content):
    """
    Save a user or assistant message.
    """
    if role not in ("user", "assistant"):
        raise ValueError("Invalid message role")

    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO messages (conversation_id, role, content)
                VALUES (%s, %s, %s)
                RETURNING id;
                """,
                (conversation_id, role, content)
            )

            message_id = cur.fetchone()[0]
            conn.commit()

            return str(message_id)

    finally:
        conn.close()


def get_conversation_messages(conversation_id):
    """
    Get all messages from a conversation.
    """
    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, role, content, created_at
                FROM messages
                WHERE conversation_id = %s
                ORDER BY created_at ASC;
                """,
                (conversation_id,)
            )

            rows = cur.fetchall()

            return [
                {
                    "id": str(row[0]),
                    "role": row[1],
                    "content": row[2],
                    "created_at": row[3].isoformat()
                }
                for row in rows
            ]

    finally:
        conn.close()