"""
services.chat_orchestrator
--------------------------
Chat Orchestrator Service for NEXUS (Phase 2, Step 2.6).
Separates business orchestration, intent routing, AI engine execution,
cancellation lifecycle, idempotency caching, and message persistence from
HTTP route controllers.
"""

import os
import sys
import time
import uuid
import threading
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Callable, List, Tuple

try:
    from server import sync_manager
except (ImportError, ModuleNotFoundError):
    import sync_manager


@dataclass
class ChatRequest:
    """Normalized input payload for chat orchestration."""
    message: str
    conversation_id: Optional[str] = None
    request_id: Optional[str] = None
    user_message_id: Optional[str] = None
    assistant_message_id: Optional[str] = None
    stream: bool = False
    page: str = "home"
    provider: Optional[str] = None
    intent: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_source: Optional[str] = None
    image_data: Optional[str] = None
    file_data: Optional[str] = None
    file_name: Optional[str] = None
    file_type: Optional[str] = None
    file_id: Optional[str] = None
    workspace: Optional[str] = None
    selected_place: Optional[dict] = None


@dataclass
class OrchestrationResult:
    """Structured result returned by ChatOrchestratorService."""
    payload: dict
    status_code: int = 200
    is_canceled: bool = False
    is_cached: bool = False
    is_guard_blocked: bool = False
    reply_text: str = ""
    req_id: str = ""
    assistant_msg_id: str = ""


class ChatOrchestratorService:
    """Domain service orchestrating chat business logic, AI engine dispatch, and persistence."""

    def __init__(
        self,
        engine_resolver: Optional[Callable[[], Any]] = None,
        processed_requests: Optional[dict] = None,
        processed_requests_lock: Optional[threading.Lock] = None,
        canceled_chat_requests: Optional[set] = None,
        canceled_chat_requests_lock: Optional[threading.Lock] = None,
        clean_expired_requests_fn: Optional[Callable[[], None]] = None,
        save_chat_postgres_fn: Optional[Callable[..., Any]] = None,
        save_assistant_postgres_fn: Optional[Callable[..., Any]] = None,
    ):
        self._engine_resolver = engine_resolver
        self._processed_requests = processed_requests
        self._processed_requests_lock = processed_requests_lock
        self._canceled_chat_requests = canceled_chat_requests
        self._canceled_chat_requests_lock = canceled_chat_requests_lock
        self._clean_expired_requests_fn = clean_expired_requests_fn
        self._save_chat_postgres_fn = save_chat_postgres_fn
        self._save_assistant_postgres_fn = save_assistant_postgres_fn

    def _get_engine(self) -> Any:
        """Dynamically resolves the UltronCore engine instance for each request."""
        if self._engine_resolver is not None:
            return self._engine_resolver()
        try:
            from server.blueprints.chat import get_ultron_core_engine
            return get_ultron_core_engine()
        except (ImportError, ModuleNotFoundError):
            from core.ultron_core import UltronCore
            return UltronCore(history_provider=sync_manager)

    def _get_processed_cache(self) -> Tuple[dict, threading.Lock]:
        """Resolves the shared idempotency cache and lock."""
        if self._processed_requests is not None and self._processed_requests_lock is not None:
            return self._processed_requests, self._processed_requests_lock
        try:
            from server.blueprints.chat import _processed_requests, _processed_requests_lock
            return _processed_requests, _processed_requests_lock
        except (ImportError, ModuleNotFoundError):
            return {}, threading.Lock()

    def _get_cancellation_registry(self) -> Tuple[set, threading.Lock]:
        """Resolves the shared cancellation set and lock."""
        if self._canceled_chat_requests is not None and self._canceled_chat_requests_lock is not None:
            return self._canceled_chat_requests, self._canceled_chat_requests_lock
        try:
            from server.blueprints.chat import _canceled_chat_requests, _canceled_chat_requests_lock
            return _canceled_chat_requests, _canceled_chat_requests_lock
        except (ImportError, ModuleNotFoundError):
            return set(), threading.Lock()

    def _clean_expired(self) -> None:
        """Invokes the expired requests cleaner."""
        if self._clean_expired_requests_fn is not None:
            self._clean_expired_requests_fn()
            return
        try:
            from server.blueprints.chat import _clean_expired_requests
            _clean_expired_requests()
        except (ImportError, ModuleNotFoundError):
            pass

    def _save_chat_pg(self, message: str, conv_id: Optional[str]) -> Any:
        if self._save_chat_postgres_fn is not None:
            return self._save_chat_postgres_fn(message, conversation_id=conv_id)
        try:
            from server.blueprints.chat import save_chat_to_postgres
            return save_chat_to_postgres(message, conversation_id=conv_id)
        except (ImportError, ModuleNotFoundError):
            return None

    def _save_assistant_pg(self, conv_id: Optional[str], reply: str) -> Any:
        if self._save_assistant_postgres_fn is not None:
            return self._save_assistant_postgres_fn(conv_id, reply)
        try:
            from server.blueprints.chat import save_assistant_to_postgres
            return save_assistant_to_postgres(conv_id, reply)
        except (ImportError, ModuleNotFoundError):
            return None

    def orchestrate(self, chat_req: ChatRequest) -> OrchestrationResult:
        """Executes full business orchestration for a chat request."""
        message = chat_req.message or ""
        conversation_id = chat_req.conversation_id
        req_id = chat_req.request_id or f"req-{uuid.uuid4().hex[:12]}"
        user_msg_id = chat_req.user_message_id or f"msg-user-{req_id}"
        assistant_msg_id = chat_req.assistant_message_id or f"msg-assistant-{req_id}"

        # 1. Location context enrichment
        lat_val = chat_req.latitude
        lon_val = chat_req.longitude
        location_source = chat_req.location_source

        if lat_val is not None and lon_val is not None:
            try:
                from core.location_service import location_service
                location_service.update_location(lat_val, lon_val, source=location_source or "browser-geolocation")
            except Exception as e:
                print(f"[server.py] Location sync note: {e}")
            print("----------------------------------------")
            print(f"[LOCATION-AWARE REQUEST]\nquery = {message}\nlatitude = {lat_val}\nlongitude = {lon_val}\nlocation_source = {location_source}")
            print("----------------------------------------")
        else:
            try:
                from core.location_service import location_service
                shared_loc = location_service.get_current_location()
                if shared_loc and shared_loc.get("latitude") is not None and shared_loc.get("longitude") is not None:
                    lat_val = shared_loc["latitude"]
                    lon_val = shared_loc["longitude"]
                    if not location_source:
                        location_source = shared_loc.get("source", "saved-location")
            except Exception:
                pass

        # 2. Cancellation and Idempotency pre-checks
        self._clean_expired()
        from core.concurrency import cancellation_registry
        cancellation_registry.register_request(req_id, session_id=conversation_id)

        canceled_set, canceled_lock = self._get_cancellation_registry()
        with canceled_lock:
            if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                print(f'[CHAT CANCEL] requestId={req_id} was pre-canceled by operator. Aborting execution.')
                canceled_payload = {
                    'status': 'canceled',
                    'reply': 'Operation halted by operator. Standing by.',
                    'requestId': req_id,
                    'userMessageId': user_msg_id,
                    'assistantMessageId': assistant_msg_id
                }
                return OrchestrationResult(
                    payload=canceled_payload,
                    status_code=200,
                    is_canceled=True,
                    reply_text='Operation halted by operator. Standing by.',
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

        processed_cache, processed_lock = self._get_processed_cache()
        with processed_lock:
            if req_id in processed_cache:
                cached_data = processed_cache[req_id].get("response")
                if cached_data:
                    print(f"[CHAT DEBUG] requestId={req_id} messageId={assistant_msg_id} role=assistant source=server-idempotency action=RETURN_CACHED")
                    return OrchestrationResult(
                        payload=cached_data,
                        status_code=200,
                        is_cached=True,
                        reply_text=cached_data.get("reply", ""),
                        req_id=req_id,
                        assistant_msg_id=assistant_msg_id
                    )

        # 3. Security Guard: Prevent accidental credentials/usernames from being forwarded
        clean_text_check = message.strip()
        lower_text_check = clean_text_check.lower()
        if lower_text_check in ["nexus_admin", "admin"] or (len(clean_text_check) == 64 and all(c in "0123456789abcdefABCDEF" for c in clean_text_check)):
            print(f"[CHAT SECURITY] Blocked accidental submission of authentication credential/username: {req_id}")
            guard_payload = {
                "reply": "Operator session verified. What would you like NEXUS to do?",
                "action": None,
                "places": None,
                "status": "success",
                "actionId": None,
                "routingResult": {"route": "system_guard"},
                "conversationId": conversation_id,
                "requestId": req_id,
                "userMessageId": user_msg_id,
                "assistantMessageId": assistant_msg_id
            }
            return OrchestrationResult(
                payload=guard_payload,
                status_code=200,
                is_guard_blocked=True,
                reply_text=guard_payload["reply"],
                req_id=req_id,
                assistant_msg_id=assistant_msg_id
            )

        display_msg = message
        if not display_msg and chat_req.file_name:
            display_msg = f"[Uploaded Document: {chat_req.file_name}]"

        # 4. Persistence - User Message
        sync_manager.append_message(
            "user",
            display_msg,
            user_msg_id,
            int(time.time() * 1000),
            "pc",
            request_id=req_id
        )

        db_conversation_id = self._save_chat_pg(display_msg, conversation_id)
        if db_conversation_id and not conversation_id:
            conversation_id = db_conversation_id

        # 5. Routing: Shield Intelligence vs UltronCore AI Engine
        reply_text = ""
        action = None
        routing_result = None
        result = None

        try:
            handled_by_shield = False
            if message:
                try:
                    from core.system_protection.intelligence import security_intent_classifier, shield_intelligence_service
                    if security_intent_classifier.is_security_query(message):
                        explanation = shield_intelligence_service.ask(
                            message,
                            conversation_id=conversation_id,
                            request_id=req_id
                        )
                        reply_text = explanation
                        action = None
                        routing_result = {
                            "route": "shield_intelligence",
                            "confidence": 1.0,
                            "classification": "SECURITY_EXPLANATION"
                        }
                        result = {
                            "reply": reply_text,
                            "action": None,
                            "status": "success",
                            "routingResult": routing_result
                        }
                        handled_by_shield = True
                except Exception as sec_e:
                    print(f"[server.py] Security routing note: {sec_e}")

            if not handled_by_shield:
                engine = self._get_engine()
                result = engine.process_message(
                    message,
                    page=chat_req.page,
                    provider=chat_req.provider,
                    latitude=lat_val,
                    longitude=lon_val,
                    location_source=location_source,
                    image_data=chat_req.image_data,
                    file_data=chat_req.file_data,
                    file_name=chat_req.file_name,
                    file_type=chat_req.file_type,
                    conversation_id=db_conversation_id,
                    intent=chat_req.intent,
                    file_id=chat_req.file_id,
                    workspace=chat_req.workspace,
                    selected_place=chat_req.selected_place,
                    request_id=req_id
                )
                reply_text = result.get(
                    "reply",
                    "Standing by. Operations halted. How can NEXUS assist you?"
                )
                action = result.get("action")
                routing_result = result.get("routingResult")

        except Exception as e:
            print(f"[server.py] Engine process error: {e}")
            from ai.brain_manager import brain_manager
            reply_text = brain_manager.generate_chat_response(
                [{"role": "user", "content": message}],
                page=chat_req.page,
                provider=chat_req.provider,
                allow_search=False
            )
            action = None
            routing_result = None
            result = {"reply": reply_text, "status": "success"}

        # 6. Post-processing cancellation check
        from core.concurrency import cancellation_registry
        with canceled_lock:
            if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                print(f'[CHAT CANCEL] Post-check caught cancellation for requestId: {req_id}')
                canceled_post_payload = {
                    'status': 'canceled',
                    'reply': 'Operation halted by operator. Standing by.',
                    'requestId': req_id,
                    'userMessageId': user_msg_id,
                    'assistantMessageId': assistant_msg_id
                }
                return OrchestrationResult(
                    payload=canceled_post_payload,
                    status_code=200,
                    is_canceled=True,
                    reply_text='Operation halted by operator. Standing by.',
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

        # 7. Persistence - Assistant Message
        sync_manager.append_message(
            "assistant",
            reply_text,
            assistant_msg_id,
            int(time.time() * 1000),
            "pc",
            request_id=req_id
        )

        self._save_assistant_pg(conversation_id, reply_text)

        # 8. Build final response payload
        response_payload = {
            "reply": reply_text,
            "action": action,
            "places": (result.get("places") if result else None),
            "status": "success",
            "actionId": (result.get("actionId") if result else None),
            "routingResult": routing_result,
            "conversationId": conversation_id,
            "requestId": req_id,
            "userMessageId": user_msg_id,
            "assistantMessageId": assistant_msg_id
        }

        # 9. Cache completed response in idempotency registry
        with processed_lock:
            processed_cache[req_id] = {
                "timestamp": time.time(),
                "response": response_payload
            }

        return OrchestrationResult(
            payload=response_payload,
            status_code=200,
            reply_text=reply_text,
            req_id=req_id,
            assistant_msg_id=assistant_msg_id
        )


# Default singleton instance
chat_orchestrator = ChatOrchestratorService()

__all__ = [
    "ChatRequest",
    "OrchestrationResult",
    "ChatOrchestratorService",
    "chat_orchestrator",
]
