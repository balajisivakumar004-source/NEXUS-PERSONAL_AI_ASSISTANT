from core.logger.logger import logger

class ActionDispatcher:
    def __init__(self):
        self.executors = {}

    def register_executor(self, intent_name, callback):
        self.executors[intent_name] = callback
        logger.info('DISPATCHER', f'Registered execution hook for intent: "{intent_name}"')

    def dispatch(self, intent_obj, user_message=""):
        intent = intent_obj.get("intent", "general_conversation")
        target = intent_obj.get("target")
        parameters = intent_obj.get("parameters", {})

        action_object = {
            "intent": intent,
            "target": target,
            "parameters": parameters
        }
        logger.info('DISPATCHER', 'Formed structured action object.', action_object)

        if intent in self.executors:
            try:
                res = self.executors[intent](action_object, user_message)
                return {"actionObject": action_object, "executed": True, "result": res}
            except Exception as err:
                return {"actionObject": action_object, "executed": False, "error": str(err)}

        return {
            "actionObject": action_object,
            "executed": False,
            "message": "Action structured and queued for execution."
        }

action_dispatcher = ActionDispatcher()
