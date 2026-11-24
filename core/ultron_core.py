import os
import sys
import time
from core.logger.logger import logger
from core.memory.memory_manager import MemoryManager
from ai.brain_manager import brain_manager
from ai.conversation_memory import conversation_memory
from core.intent.intent_router import intent_router
from task_router.device_router import device_router
from core.math_evaluator import math_evaluator

class UltronCore:
    def __init__(self, history_provider=None):
        logger.info('ENGINE', 'Ultron Core Python AI Engine initialized.')
        self.memory = MemoryManager()
        self._history_provider = history_provider

    @staticmethod
    def _resolve_history_provider():
        """Resolves conversation history provider without importing server/__init__.py / Flask application."""
        sm = sys.modules.get("server.sync_manager") or sys.modules.get("sync_manager")
        if sm and hasattr(sm, "get_session_history"):
            return sm
        try:
            import server.sync_manager as sync_manager_mod
            return sync_manager_mod
        except Exception:
            try:
                import sync_manager as sync_manager_mod
                return sync_manager_mod
            except Exception:
                return None

    def process_message(self, user_message, confidence="0.95", on_chunk=None, on_thought=None, page='home', provider=None, latitude=None, longitude=None, location_source=None, image_data=None, file_data=None, file_name=None, file_type=None, conversation_id=None, intent=None, file_id=None, workspace=None, selected_place=None, request_id=None, history_provider=None):
        if (not user_message or not user_message.strip()) and not image_data and not file_data and not file_id and not selected_place:
            raise ValueError("Empty message received.")

        effective_msg = user_message.strip() if user_message else ("Understand this file." if (file_data or image_data or file_id) else "Locate place.")
        from core.concurrency import cancellation_registry
        if request_id and cancellation_registry.is_canceled(request_id):
            return {
                "reply": "Operation halted by operator. Standing by.",
                "action": {"intent": "stop_or_cancel"},
                "status": "canceled",
                "routingResult": {"intent": "stop_or_cancel", "deterministic": True, "confidence": 1.0}
            }
        logger.info('ENGINE', f'Processing user input ({workspace or page}): "{effective_msg}" (File attached: {bool(file_data or image_data or file_id)}, Selected Place: {bool(selected_place)})')

        session_id = str(conversation_id or "default_session")
        conversation_memory.set_session(session_id)

        # Restore history from persistent history provider if conversation memory is empty for this session
        if not conversation_memory.get_history(session_id):
            try:
                hp = history_provider or self._history_provider
                if hp is None:
                    hp = self._resolve_history_provider()
                stored_msgs = hp.get_session_history(session_id) if (hp and hasattr(hp, "get_session_history")) else None
                # [Sub-Phase 3.2 Dynamic Context] Budgeted session history restoration
                if stored_msgs:
                    from core.context import context_budget_manager
                    assembled = context_budget_manager.assemble_context(
                        messages=stored_msgs,
                        provider=provider
                    )
                    for m in assembled.get("messages", []):
                        r = m.get("role")
                        c = m.get("content")
                        if r and c:
                            if r == "user" and c == effective_msg and m == stored_msgs[-1]:
                                continue
                            conversation_memory.add_message(r, c, session_id=session_id)
            except Exception as e:
                logger.error('ENGINE', f'History restoration note: {e}')

        # 0. Selected Place Follow-up Resolution (Maps & Places Workspace)
        if selected_place:
            try:
                from core.maps_places_service import maps_places_service
                place_res = maps_places_service.resolve_selected_place_query(
                    query=effective_msg,
                    selected_place=selected_place,
                    user_lat=latitude,
                    user_lon=longitude
                )
                if place_res and place_res.get("reply"):
                    reply = place_res["reply"]
                    conversation_memory.add_message("user", effective_msg, session_id=session_id)
                    conversation_memory.add_message("assistant", reply, session_id=session_id)
                    return {
                        "reply": reply,
                        "action": {
                            "intent": "maps_places",
                            "target": "selected_place_query",
                            "selected_place": selected_place,
                            "places": place_res.get("places", [selected_place])
                        },
                        "places": place_res.get("places", [selected_place]),
                        "status": "success",
                        "routingResult": {
                            "isDeviceAction": False,
                            "intent": "maps_places",
                            "deterministic": True,
                            "confidence": 1.0,
                            "intentObj": {"intent": "maps_places", "target": "selected_place"}
                        }
                    }
            except Exception as e:
                logger.error('ENGINE', f'Selected place resolution note: {e}')

        # 1. Universal Document & File Understanding (PDF, Word DOCX, Images, Text, Code, Vault Files)
        from core.document_service import document_service
        has_file_context = bool(file_data or image_data or file_id)
        has_active_doc = bool(conversation_id and document_service.has_active_document(conversation_id))
        is_file_target = (workspace == "files" and has_file_context) or has_file_context or (has_active_doc and document_service.is_file_related_query(effective_msg, conversation_id))

        if is_file_target:
            target_data = file_data or image_data
            doc_res = document_service.process_file_query(
                file_id=file_id,
                file_data=target_data,
                file_name=file_name,
                file_type=file_type,
                user_question=effective_msg,
                conversation_id=conversation_id
            )
            if doc_res.get("success") and doc_res.get("reply"):
                reply = doc_res["reply"]
                conversation_memory.add_message("user", effective_msg, session_id=session_id)
                conversation_memory.add_message("assistant", reply, session_id=session_id)
                return {
                    "reply": reply,
                    "citations": doc_res.get("citations", []),
                    "sources": doc_res.get("sources", []),
                    "timings_ms": doc_res.get("timings_ms", {}),
                    "metadata": doc_res.get("metadata", {}),
                    "action": {
                        "intent": "document_understanding",
                        "target": "understand_file",
                        "file_name": doc_res.get("file_name", file_name or "file"),
                        "file_type": doc_res.get("file_type", file_type or "document"),
                        "file_id": doc_res.get("file_id", file_id)
                    },
                    "status": "success",
                    "routingResult": {
                        "isDeviceAction": False,
                        "intent": "document_understanding",
                        "deterministic": True,
                        "confidence": 1.0,
                        "intentObj": {"intent": "document_understanding", "target": "understand_file"}
                    }
                }

        # Deterministic Factual Intercept (STATIC, TIME-INDEPENDENT FACTS ONLY)
        from core.research.query_optimizer import QueryOptimizer
        if workspace != "research" and not QueryOptimizer.is_freshness_required(effective_msg, history=conversation_memory.get_history(session_id=session_id)):
            factual_reply = brain_manager.get_instant_factual_reply(effective_msg, messages=conversation_memory.get_history(session_id=session_id))
            if factual_reply:
                logger.info('ENGINE', f'Instant factual reply resolved: {factual_reply}')
                conversation_memory.add_message("user", effective_msg, session_id=session_id)
                conversation_memory.add_message("assistant", factual_reply, session_id=session_id)
                return {
                    "reply": factual_reply,
                    "action": {"intent": "factual_lookup", "target": "instant_facts"},
                    "status": "success",
                    "routingResult": {
                        "isDeviceAction": False,
                        "intent": "factual_lookup",
                        "deterministic": True,
                        "confidence": 1.0,
                        "intentObj": {"intent": "factual_lookup"}
                    }
                }

        # Deterministic Math Calculation Intercept
        math_reply = math_evaluator.evaluate(effective_msg)
        if math_reply:
            logger.info('ENGINE', f'Math calculation detected and resolved: {math_reply}')
            conversation_memory.add_message("user", effective_msg, session_id=session_id)
            conversation_memory.add_message("assistant", math_reply, session_id=session_id)
            return {
                "reply": math_reply,
                "action": {"intent": "calculation", "target": "math_evaluator"},
                "status": "success",
                "routingResult": {
                    "isDeviceAction": False,
                    "intent": "calculation",
                    "deterministic": True,
                    "confidence": 1.0,
                    "intentObj": {"intent": "calculation"}
                }
            }

        # Route intent
        route_res = intent_router.route(effective_msg, conversation_memory.get_history(session_id=session_id), workspace=workspace)
        intent_obj = route_res.get("intentObj", {})
        deterministic = route_res.get("deterministic", False)
        if intent in ["web_search", "current_information", "search"]:
            intent_obj["intent"] = "web_search"
            intent_obj["target"] = "live_search"
        current_intent = intent_obj.get("intent")

        print("----------------------------------------")
        print(f"[NEXUS ROUTER]\nQuery: {effective_msg}")

        if current_intent == "maps_places":
            print("[NEXUS ROUTER]\nIntent: NEARBY_SEARCH")
            if latitude is not None and longitude is not None:
                print(f"[NEXUS LOCATION]\nLatitude: {latitude}\nLongitude: {longitude}")
        elif current_intent in ["web_search", "current_information", "web_searches"]:
            print("[NEXUS ROUTER]\nIntent: WEB_SEARCH")
            print("[NEXUS AI]\nUsing Multi-Search Router (Tavily / Serper / Fallback)")
            print("----------------------------------------")
        elif current_intent == "scheduling":
            print("[NEXUS ROUTER]\nIntent: SCHEDULING")
            print("[NEXUS SCHEDULER]\nUsing Schedule Intelligence System")
            print("----------------------------------------")
        else:
            print("[NEXUS ROUTER]\nIntent: GENERAL_AI")
            print("[NEXUS AI]\nUsing NVIDIA")
            print("----------------------------------------")

        if deterministic:
            if "parameters" not in intent_obj:
                intent_obj["parameters"] = {}
            if session_id:
                intent_obj["parameters"]["session_id"] = session_id
            if latitude is not None:
                intent_obj["parameters"]["latitude"] = latitude
            if longitude is not None:
                intent_obj["parameters"]["longitude"] = longitude
            if location_source is not None:
                intent_obj["parameters"]["location_source"] = location_source
            if image_data is not None:
                intent_obj["parameters"]["image_data"] = image_data

            res = device_router.execute_action(effective_msg, intent_obj)
            reply = res.get("reply", f"Action {intent_obj.get('intent')} executed.")
            conversation_memory.add_message("user", effective_msg, session_id=session_id)
            conversation_memory.add_message("assistant", reply, session_id=session_id)
            return {
                "reply": reply,
                "action": res.get("action", intent_obj),
                "status": "success",
                "places": res.get("result", {}).get("places", []) if isinstance(res.get("result"), dict) else [],
                "results": res.get("result", {}).get("results", []) if isinstance(res.get("result"), dict) else [],
                "routingResult": route_res
            }


        # Active Session Document Question Answering
        from core.document_service import document_service
        if document_service.has_active_document(conversation_id):
            doc_res = document_service.process_file_query(
                user_question=effective_msg,
                conversation_id=conversation_id
            )
            if doc_res.get("success") and doc_res.get("reply"):
                reply = doc_res["reply"]
                conversation_memory.add_message("user", effective_msg, session_id=session_id)
                conversation_memory.add_message("assistant", reply, session_id=session_id)
                return {
                    "reply": reply,
                    "citations": doc_res.get("citations", []),
                    "sources": doc_res.get("sources", []),
                    "timings_ms": doc_res.get("timings_ms", {}),
                    "metadata": doc_res.get("metadata", {}),
                    "action": {
                        "intent": "document_understanding",
                        "target": "understand_file",
                        "file_name": doc_res.get("file_name", "file"),
                        "file_type": doc_res.get("file_type", "document")
                    },
                    "status": "success",
                    "routingResult": route_res
                }

        # Live Search / Current Information Routing
        from core.research import fast_research_engine, QueryOptimizer
        is_fresh = QueryOptimizer.is_freshness_required(effective_msg, history=conversation_memory.get_history(session_id=session_id))
        is_research = (workspace == "research")

        if is_fresh or is_research or intent_obj.get("intent") in ["current_information", "web_search", "web_searches"]:
            if intent_obj.get("intent") not in ["current_information", "web_search"]:
                intent_obj["intent"] = "current_information"
                intent_obj["target"] = "live_search"
                intent_obj["reasoning"] = "Detected real-time / current information query."

            messages = conversation_memory.get_history(session_id=session_id) + [{"role": "user", "content": user_message}]
            research_result = fast_research_engine.research_and_synthesize(
                effective_msg,
                conversation_history=messages,
                on_chunk=on_chunk
            )
            raw_reply = research_result.get("reply", "").strip()
            res_stat = research_result.get("status", "success")
            from core.verification.response_validator import ResponseValidator
            val_out = ResponseValidator.validate_and_sanitize(
                raw_reply,
                user_query=effective_msg,
                verified_sources=research_result.get("sources", []),
                has_live_evidence=True
            )
            reply = val_out["sanitized_reply"]

            if not reply or res_stat in ["quota_exceeded", "search_failed", "error", "SEARCH_EMPTY"] or "Live web search is temporarily unavailable" in reply:
                if is_fresh or is_research or intent_obj.get("intent") in ["current_information", "web_search", "web_searches"]:
                    verification_date = time.strftime('%B %d, %Y')
                    reply = (
                        f"Live web search is temporarily unavailable. Real-time web verification is currently unavailable (network or search offline as of {verification_date}). "
                        f"Unable to independently verify current officeholders or real-time information with authoritative primary sources. "
                        f"Please consult official government records or authoritative news sources directly."
                    )
                    op_status = "uncertainty_disclosed"
                else:
                    reply = brain_manager.generate_chat_response(messages, on_chunk=on_chunk, on_thought=on_thought, page=page, provider=provider, allow_search=False, session_id=session_id, request_id=request_id)
                    op_status = "success"
            else:
                op_status = "success"

            conversation_memory.add_message("user", user_message)
            conversation_memory.add_message("assistant", reply, session_id=session_id)

            return {
                "reply": reply,
                "action": intent_obj,
                "status": op_status,
                "routingResult": route_res
            }

        # Otherwise LLM response with strict page routing
        messages = conversation_memory.get_history(session_id=session_id) + [{"role": "user", "content": user_message}]
        reply = brain_manager.generate_chat_response(messages, on_chunk=on_chunk, on_thought=on_thought, page=page, provider=provider, session_id=session_id, request_id=request_id)
        if (request_id and cancellation_registry.is_canceled(request_id)) or reply == "Operation halted by operator. Standing by.":
            return {
                "reply": "Operation halted by operator. Standing by.",
                "action": {"intent": "stop_or_cancel"},
                "status": "canceled",
                "routingResult": route_res
            }

        conversation_memory.add_message("user", user_message, session_id=session_id)
        conversation_memory.add_message("assistant", reply, session_id=session_id)

        return {
            "reply": reply,
            "action": intent_obj,
            "status": "success",
            "routingResult": route_res
        }

NexusEngine = UltronCore

