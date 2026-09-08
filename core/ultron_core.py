import os
import sys
from core.logger.logger import logger
from core.memory.memory_manager import MemoryManager
from ai.brain_manager import brain_manager
from ai.conversation_memory import conversation_memory
from core.intent.intent_router import intent_router
from task_router.device_router import device_router

class UltronCore:
    def __init__(self):
        logger.info('ENGINE', 'Ultron Core Python AI Engine initialized.')
        self.memory = MemoryManager()

    def process_message(self, user_message, confidence="0.95", on_chunk=None, on_thought=None):
        if not user_message or not user_message.strip():
            raise ValueError("Empty message received.")

        logger.info('ENGINE', f'Processing user input: "{user_message}"')
        
        # Route intent
        route_res = intent_router.route(user_message, conversation_memory.get_history())
        intent_obj = route_res.get("intentObj", {})
        deterministic = route_res.get("deterministic", False)

        if deterministic:
            res = device_router.execute_action(user_message, intent_obj)
            reply = res.get("reply", f"Action {intent_obj.get('intent')} executed.")
            conversation_memory.add_message("user", user_message)
            conversation_memory.add_message("assistant", reply)
            return {
                "reply": reply,
                "action": intent_obj,
                "status": "success",
                "routingResult": route_res
            }

        # Otherwise LLM response
        messages = conversation_memory.get_history() + [{"role": "user", "content": user_message}]
        reply = brain_manager.generate_chat_response(messages, on_chunk=on_chunk, on_thought=on_thought)
        conversation_memory.add_message("user", user_message)
        conversation_memory.add_message("assistant", reply)

        return {
            "reply": reply,
            "action": intent_obj,
            "status": "success",
            "routingResult": route_res
        }

NexusEngine = UltronCore
