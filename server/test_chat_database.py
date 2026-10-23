from db_chat import (
    create_user,
    create_conversation,
    save_message,
    get_conversation_messages
)


try:
    # Test user
    user_id = create_user(
        "NEXUS Test User",
        "nexus_test@example.com",
        "TEST_HASH_ONLY"
    )

    print("✅ User created:", user_id)

    # Test conversation
    conversation_id = create_conversation(
        user_id,
        "NEXUS Database Test"
    )

    print("✅ Conversation created:", conversation_id)

    # Test messages
    save_message(
        conversation_id,
        "user",
        "Hello NEXUS"
    )

    save_message(
        conversation_id,
        "assistant",
        "Hello! Database connection is working."
    )

    print("✅ Messages saved")

    # Read messages back
    messages = get_conversation_messages(conversation_id)

    print("\n📋 Messages from PostgreSQL:")

    for message in messages:
        print(
            f"{message['role']}: {message['content']}"
        )

    print("\n🎉 NEXUS PostgreSQL chat test successful!")

except Exception as e:
    print("\n❌ Database chat test failed:")
    print(e)