import os
import time
import uuid
import queue
import threading
from typing import Dict, Any, Optional, Tuple, Callable, Generator
from dataclasses import dataclass

try:
    from server import sync_manager
except (ImportError, ModuleNotFoundError):
    import sync_manager

from core.concurrency.cancellation_registry import cancellation_registry, RequestState
from ai.conversation_memory import conversation_memory

# Bounded inference worker admission semaphore (default maximum: 16)
_DEFAULT_MAX_WORKERS = int(os.environ.get("NEXUS_MAX_INFERENCE_WORKERS", "16"))
_INFERENCE_ADMISSION_SEMAPHORE = threading.BoundedSemaphore(value=_DEFAULT_MAX_WORKERS)

# Sentinel object for queue termination
_TERMINAL_SENTINEL = object()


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
    owner: Optional[str] = None
    device: Optional[str] = "pc"
    is_admin: bool = False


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
        """Executes full business orchestration for a synchronous non-streaming chat request."""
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

        # 2. Check durable conversation storage FIRST before in-memory registration
        cached_msg = sync_manager.get_assistant_reply_by_request_id(
            conversation_id or "default_session",
            req_id,
            principal=chat_req.owner,
            is_admin=chat_req.is_admin
        )
        if cached_msg:
            if isinstance(cached_msg, dict) and cached_msg.get("status") == "forbidden":
                return OrchestrationResult(
                    payload={"success": False, "error": "Forbidden: Access denied to request turn.", "code": 403},
                    status_code=403,
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )
            print(f"[CHAT DEBUG] requestId={req_id} messageId={assistant_msg_id} role=assistant source=durable-storage action=RETURN_CACHED")
            cached_text = cached_msg.get("message_content", cached_msg.get("content", ""))
            durable_payload = {
                "reply": cached_text,
                "action": None,
                "places": None,
                "status": "success",
                "actionId": None,
                "routingResult": None,
                "conversationId": conversation_id,
                "requestId": req_id,
                "userMessageId": user_msg_id,
                "assistantMessageId": assistant_msg_id,
                "cached": True
            }
            return OrchestrationResult(
                payload=durable_payload,
                status_code=200,
                is_cached=True,
                reply_text=cached_text,
                req_id=req_id,
                assistant_msg_id=assistant_msg_id
            )

        # 3. Check memory LRU cache
        processed_cache, processed_lock = self._get_processed_cache()
        with processed_lock:
            if req_id in processed_cache:
                entry = processed_cache[req_id]
                cached_owner = entry.get("owner")
                if not chat_req.is_admin:
                    if not chat_req.owner or not cached_owner or cached_owner != chat_req.owner:
                        return OrchestrationResult(
                            payload={"success": False, "error": "Forbidden: Access denied to cached turn.", "code": 403},
                            status_code=403,
                            req_id=req_id,
                            assistant_msg_id=assistant_msg_id
                        )
                cached_data = entry.get("response")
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

        # 4. Atomic register-or-join mechanism
        self._clean_expired()
        action, req_entry = cancellation_registry.register_or_join(
            req_id,
            session_id=conversation_id,
            principal=chat_req.owner
        )

        if action in ("cross_tenant_rejected", "cross_session_rejected"):
            return OrchestrationResult(
                payload={"success": False, "error": "Forbidden: Cross-tenant or cross-session request collision.", "code": 403},
                status_code=403,
                req_id=req_id,
                assistant_msg_id=assistant_msg_id
            )

        if action == "canceled":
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

        if action == "committed":
            resp = req_entry.get("response")
            if resp:
                return OrchestrationResult(
                    payload=resp,
                    status_code=200,
                    is_cached=True,
                    reply_text=resp.get("reply", ""),
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

        if action == "joined":
            signalled, final_req = cancellation_registry.wait_for_request(req_id, timeout=30.0)
            if not signalled:
                return OrchestrationResult(
                    payload={"success": False, "error": "Gateway Timeout: Duplicate in-flight request did not complete in 30s.", "code": 504},
                    status_code=504,
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )
            if final_req:
                state = final_req.get("state")
                if state == "COMMITTED" and final_req.get("response"):
                    return OrchestrationResult(
                        payload=final_req["response"],
                        status_code=200,
                        is_cached=True,
                        reply_text=final_req["response"].get("reply", ""),
                        req_id=req_id,
                        assistant_msg_id=assistant_msg_id
                    )
                if state == "CANCELED":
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
                return OrchestrationResult(
                    payload={"success": False, "error": final_req.get("error", "Inference request failed"), "code": 500},
                    status_code=500,
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

        # Action == 'owner': execute inference pipeline under bounded admission semaphore
        sem_acquired = False
        try:
            sem_acquired = _INFERENCE_ADMISSION_SEMAPHORE.acquire(blocking=False)
            if not sem_acquired:
                cancellation_registry.mark_failed(req_id, error_message="Inference worker pool capacity reached (16 max concurrent).")
                return OrchestrationResult(
                    payload={"success": False, "error": "Server Busy: Max concurrent inference capacity reached.", "code": 503},
                    status_code=503,
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

            # Bind thread-local context for this execution
            conversation_memory.set_session(conversation_id, request_id=req_id)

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
                    cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                    return OrchestrationResult(
                        payload=canceled_payload,
                        status_code=200,
                        is_canceled=True,
                        reply_text='Operation halted by operator. Standing by.',
                        req_id=req_id,
                        assistant_msg_id=assistant_msg_id
                    )

            # Security Guard: Block accidental submission of credentials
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
                cancellation_registry.mark_committed(req_id, response_payload=guard_payload)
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

            db_conversation_id = conversation_id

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

                # CORRECT FINDING-3.3-03: Pre-commit cancellation check MUST precede fallback memory admission
                with canceled_lock:
                    if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                        print(f'[CHAT CANCEL] Catching cancellation in fallback path for requestId: {req_id}')
                        conversation_memory.rollback_request(req_id, session_id=conversation_id)
                        canceled_post_payload = {
                            'status': 'canceled',
                            'reply': 'Operation halted by operator. Standing by.',
                            'requestId': req_id,
                            'userMessageId': user_msg_id,
                            'assistantMessageId': assistant_msg_id
                        }
                        cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                        return OrchestrationResult(
                            payload=canceled_post_payload,
                            status_code=200,
                            is_canceled=True,
                            reply_text='Operation halted by operator. Standing by.',
                            req_id=req_id,
                            assistant_msg_id=assistant_msg_id
                        )

                # Fallback memory consistency (strictly after cancellation verification)
                try:
                    conv_id = conversation_id or "default_session"
                    conversation_memory.add_message("user", display_msg, session_id=conv_id, request_id=req_id)
                    conversation_memory.add_message("assistant", reply_text, session_id=conv_id, request_id=req_id)
                except Exception as mem_err:
                    print(f"[chat_orchestrator] Fallback memory recording note: {mem_err}")

            # Pre-commit cancellation check
            with canceled_lock:
                if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                    print(f'[CHAT CANCEL] Post-check caught cancellation for requestId: {req_id}')
                    conversation_memory.rollback_request(req_id, session_id=conversation_id)
                    canceled_post_payload = {
                        'status': 'canceled',
                        'reply': 'Operation halted by operator. Standing by.',
                        'requestId': req_id,
                        'userMessageId': user_msg_id,
                        'assistantMessageId': assistant_msg_id
                    }
                    cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                    return OrchestrationResult(
                        payload=canceled_post_payload,
                        status_code=200,
                        is_canceled=True,
                        reply_text='Operation halted by operator. Standing by.',
                        req_id=req_id,
                        assistant_msg_id=assistant_msg_id
                    )

            # Atomically claim commit point
            claimed = cancellation_registry.claim_for_commit(req_id)
            if not claimed:
                conversation_memory.rollback_request(req_id, session_id=conversation_id)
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

            # Truthful Staged Turn Commit
            committed = sync_manager.commit_staged_turn(
                session_id=conversation_id or "default_session",
                user_content=display_msg,
                assistant_content=reply_text,
                owner=chat_req.owner,
                request_id=req_id,
                device=chat_req.device or "pc",
                is_admin=chat_req.is_admin
            )
            if not committed:
                print(f"[chat_orchestrator] commit_staged_turn failed for requestId: {req_id}")
                conversation_memory.rollback_request(req_id, session_id=conversation_id)
                cancellation_registry.mark_failed(req_id, error_message="Durable conversation persistence failed")
                return OrchestrationResult(
                    payload={"success": False, "error": "Durable conversation persistence failed.", "code": 500},
                    status_code=500,
                    req_id=req_id,
                    assistant_msg_id=assistant_msg_id
                )

            pg_conv_id = self._save_chat_pg(display_msg, conversation_id)
            if pg_conv_id and not conversation_id:
                conversation_id = pg_conv_id
            self._save_assistant_pg(conversation_id, reply_text)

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

            cancellation_registry.mark_committed(req_id, response_payload=response_payload)

            with processed_lock:
                processed_cache[req_id] = {
                    "timestamp": time.time(),
                    "response": response_payload,
                    "owner": chat_req.owner,
                    "conversation_id": conversation_id
                }

            return OrchestrationResult(
                payload=response_payload,
                status_code=200,
                reply_text=reply_text,
                req_id=req_id,
                assistant_msg_id=assistant_msg_id
            )

        finally:
            conversation_memory.clear_thread_local()
            if sem_acquired:
                try:
                    _INFERENCE_ADMISSION_SEMAPHORE.release()
                except ValueError:
                    pass
            cancellation_registry.ensure_signalled(req_id)

    def orchestrate_stream(self, chat_req: ChatRequest) -> Generator[Dict[str, Any], None, None]:
        """
        True SSE/NDJSON Streaming Orchestration.
        Executes inference worker on background thread with bounded queue, nonblocking chunk eviction,
        terminal state rejection, atomic commit linearization, and request-scoped memory rollback.
        """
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

        # 2. Check durable conversation storage first
        cached_msg = sync_manager.get_assistant_reply_by_request_id(
            conversation_id or "default_session",
            req_id,
            principal=chat_req.owner,
            is_admin=chat_req.is_admin
        )
        if cached_msg:
            if isinstance(cached_msg, dict) and cached_msg.get("status") == "forbidden":
                yield {
                    "type": "error",
                    "error": "Forbidden: Access denied to request turn.",
                    "code": 403,
                    "requestId": req_id
                }
                return
            cached_text = cached_msg.get("message_content", cached_msg.get("content", ""))
            yield {
                "type": "chunk",
                "text": cached_text,
                "requestId": req_id,
                "messageId": assistant_msg_id
            }
            durable_payload = {
                "type": "final",
                "reply": cached_text,
                "action": None,
                "places": None,
                "status": "success",
                "actionId": None,
                "routingResult": None,
                "conversationId": conversation_id,
                "requestId": req_id,
                "userMessageId": user_msg_id,
                "assistantMessageId": assistant_msg_id,
                "cached": True
            }
            yield durable_payload
            return

        # 3. Check memory LRU cache
        processed_cache, processed_lock = self._get_processed_cache()
        with processed_lock:
            if req_id in processed_cache:
                entry = processed_cache[req_id]
                cached_owner = entry.get("owner")
                if not chat_req.is_admin:
                    if not chat_req.owner or not cached_owner or cached_owner != chat_req.owner:
                        yield {
                            "type": "error",
                            "error": "Forbidden: Access denied to cached turn.",
                            "code": 403,
                            "requestId": req_id
                        }
                        return
                cached_data = entry.get("response")
                if cached_data:
                    cached_reply = cached_data.get("reply", "")
                    yield {
                        "type": "chunk",
                        "text": cached_reply,
                        "requestId": req_id,
                        "messageId": assistant_msg_id
                    }
                    final_payload = dict(cached_data)
                    final_payload["type"] = "final"
                    yield final_payload
                    return

        # 4. Atomic register-or-join
        self._clean_expired()
        action, req_entry = cancellation_registry.register_or_join(
            req_id,
            session_id=conversation_id,
            principal=chat_req.owner
        )

        if action in ("cross_tenant_rejected", "cross_session_rejected"):
            yield {
                "type": "error",
                "error": "Forbidden: Cross-tenant or cross-session request collision.",
                "code": 403,
                "requestId": req_id
            }
            return

        if action == "canceled":
            yield {
                "type": "final",
                "status": "canceled",
                "reply": "Operation halted by operator. Standing by.",
                "requestId": req_id,
                "userMessageId": user_msg_id,
                "assistantMessageId": assistant_msg_id
            }
            return

        if action == "committed":
            resp = req_entry.get("response") or {}
            cached_reply = resp.get("reply", "")
            yield {
                "type": "chunk",
                "text": cached_reply,
                "requestId": req_id,
                "messageId": assistant_msg_id
            }
            final_payload = dict(resp)
            final_payload["type"] = "final"
            yield final_payload
            return

        if action == "joined":
            signalled, final_req = cancellation_registry.wait_for_request(req_id, timeout=30.0)
            if not signalled:
                yield {
                    "type": "error",
                    "error": "Gateway Timeout: Duplicate in-flight request did not complete in 30s.",
                    "code": 504,
                    "requestId": req_id
                }
                return
            if final_req:
                state = final_req.get("state")
                if state == "COMMITTED" and final_req.get("response"):
                    resp = final_req["response"]
                    yield {
                        "type": "chunk",
                        "text": resp.get("reply", ""),
                        "requestId": req_id,
                        "messageId": assistant_msg_id
                    }
                    final_payload = dict(resp)
                    final_payload["type"] = "final"
                    yield final_payload
                    return
                if state == "CANCELED":
                    yield {
                        "type": "final",
                        "status": "canceled",
                        "reply": "Operation halted by operator. Standing by.",
                        "requestId": req_id,
                        "userMessageId": user_msg_id,
                        "assistantMessageId": assistant_msg_id
                    }
                    return
                yield {
                    "type": "error",
                    "error": final_req.get("error", "Inference request failed"),
                    "code": 500,
                    "requestId": req_id
                }
                return

        # Action == 'owner': Bounded Queue setup for streaming
        chunk_queue = queue.Queue(maxsize=100)

        # Non-blocking helper to guarantee terminal sentinel delivery
        def _safe_put_sentinel():
            while True:
                try:
                    chunk_queue.put_nowait(_TERMINAL_SENTINEL)
                    break
                except queue.Full:
                    try:
                        chunk_queue.get_nowait()
                    except queue.Empty:
                        pass

        # Thread-safe chunk callback with terminal-state rejection
        def _streaming_chunk_callback(chunk_text: str):
            if not chunk_text:
                return
            if cancellation_registry.is_canceled(req_id):
                return
            entry = cancellation_registry.get_request(req_id)
            if not entry or entry.get("state") in RequestState.TERMINAL_STATES:
                return
            try:
                chunk_queue.put_nowait({
                    "type": "chunk",
                    "text": chunk_text,
                    "requestId": req_id,
                    "messageId": assistant_msg_id
                })
            except queue.Full:
                try:
                    chunk_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    chunk_queue.put_nowait({
                        "type": "chunk",
                        "text": chunk_text,
                        "requestId": req_id,
                        "messageId": assistant_msg_id
                    })
                except queue.Full:
                    pass

        # Worker thread implementation
        def _worker_task():
            sem_acquired = False
            try:
                sem_acquired = _INFERENCE_ADMISSION_SEMAPHORE.acquire(blocking=False)
                if not sem_acquired:
                    cancellation_registry.mark_failed(req_id, error_message="Inference worker pool capacity reached (16 max concurrent).")
                    chunk_queue.put_nowait({
                        "type": "error",
                        "error": "Server Busy: Max concurrent inference capacity reached.",
                        "code": 503,
                        "requestId": req_id
                    })
                    return

                conversation_memory.set_session(conversation_id, request_id=req_id)

                canceled_set, canceled_lock = self._get_cancellation_registry()
                with canceled_lock:
                    if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                        canceled_payload = {
                            "type": "final",
                            "status": "canceled",
                            "reply": "Operation halted by operator. Standing by.",
                            "requestId": req_id,
                            "userMessageId": user_msg_id,
                            "assistantMessageId": assistant_msg_id
                        }
                        cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                        chunk_queue.put_nowait(canceled_payload)
                        return

                clean_text_check = message.strip()
                lower_text_check = clean_text_check.lower()
                if lower_text_check in ["nexus_admin", "admin"] or (len(clean_text_check) == 64 and all(c in "0123456789abcdefABCDEF" for c in clean_text_check)):
                    guard_payload = {
                        "type": "final",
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
                    cancellation_registry.mark_committed(req_id, response_payload=guard_payload)
                    chunk_queue.put_nowait(guard_payload)
                    return

                display_msg = message
                if not display_msg and chat_req.file_name:
                    display_msg = f"[Uploaded Document: {chat_req.file_name}]"

                db_conversation_id = conversation_id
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
                                _streaming_chunk_callback(reply_text)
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
                            request_id=req_id,
                            on_chunk=_streaming_chunk_callback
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
                    _streaming_chunk_callback(reply_text)

                    # FINDING-3.3-03: Pre-commit cancellation check precedes fallback memory admission
                    with canceled_lock:
                        if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                            conversation_memory.rollback_request(req_id, session_id=conversation_id)
                            canceled_payload = {
                                "type": "final",
                                "status": "canceled",
                                "reply": "Operation halted by operator. Standing by.",
                                "requestId": req_id,
                                "userMessageId": user_msg_id,
                                "assistantMessageId": assistant_msg_id
                            }
                            cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                            chunk_queue.put_nowait(canceled_payload)
                            return

                    try:
                        conv_id = conversation_id or "default_session"
                        conversation_memory.add_message("user", display_msg, session_id=conv_id, request_id=req_id)
                        conversation_memory.add_message("assistant", reply_text, session_id=conv_id, request_id=req_id)
                    except Exception as mem_err:
                        print(f"[chat_orchestrator] Fallback memory recording note: {mem_err}")

                # Pre-commit cancellation check
                with canceled_lock:
                    if req_id in canceled_set or cancellation_registry.is_canceled(req_id):
                        conversation_memory.rollback_request(req_id, session_id=conversation_id)
                        canceled_payload = {
                            "type": "final",
                            "status": "canceled",
                            "reply": "Operation halted by operator. Standing by.",
                            "requestId": req_id,
                            "userMessageId": user_msg_id,
                            "assistantMessageId": assistant_msg_id
                        }
                        cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
                        chunk_queue.put_nowait(canceled_payload)
                        return

                # Atomically claim commit point
                claimed = cancellation_registry.claim_for_commit(req_id)
                if not claimed:
                    conversation_memory.rollback_request(req_id, session_id=conversation_id)
                    canceled_payload = {
                        "type": "final",
                        "status": "canceled",
                        "reply": "Operation halted by operator. Standing by.",
                        "requestId": req_id,
                        "userMessageId": user_msg_id,
                        "assistantMessageId": assistant_msg_id
                    }
                    chunk_queue.put_nowait(canceled_payload)
                    return

                # Durable commit
                committed = sync_manager.commit_staged_turn(
                    session_id=conversation_id or "default_session",
                    user_content=display_msg,
                    assistant_content=reply_text,
                    owner=chat_req.owner,
                    request_id=req_id,
                    device=chat_req.device or "pc",
                    is_admin=chat_req.is_admin
                )
                if not committed:
                    conversation_memory.rollback_request(req_id, session_id=conversation_id)
                    cancellation_registry.mark_failed(req_id, error_message="Durable conversation persistence failed")
                    chunk_queue.put_nowait({
                        "type": "error",
                        "error": "Durable conversation persistence failed.",
                        "code": 500,
                        "requestId": req_id
                    })
                    return

                pg_conv_id = self._save_chat_pg(display_msg, conversation_id)
                if pg_conv_id and not conversation_id:
                    conversation_id = pg_conv_id
                self._save_assistant_pg(conversation_id, reply_text)

                response_payload = {
                    "type": "final",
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

                cancellation_registry.mark_committed(req_id, response_payload=response_payload)

                with processed_lock:
                    processed_cache[req_id] = {
                        "timestamp": time.time(),
                        "response": response_payload,
                        "owner": chat_req.owner,
                        "conversation_id": conversation_id
                    }

                chunk_queue.put_nowait(response_payload)

            except Exception as worker_err:
                print(f"[chat_orchestrator] Streaming worker exception: {worker_err}")
                conversation_memory.rollback_request(req_id, session_id=conversation_id)
                cancellation_registry.mark_failed(req_id, error_message=str(worker_err))
                try:
                    chunk_queue.put_nowait({
                        "type": "error",
                        "error": str(worker_err),
                        "code": 500,
                        "requestId": req_id
                    })
                except Exception:
                    pass
            finally:
                conversation_memory.clear_thread_local()
                if sem_acquired:
                    try:
                        _INFERENCE_ADMISSION_SEMAPHORE.release()
                    except ValueError:
                        pass
                _safe_put_sentinel()
                cancellation_registry.ensure_signalled(req_id)

        # Launch background worker
        worker_thread = threading.Thread(
            target=_worker_task,
            name=f"InferenceWorker-{req_id}",
            daemon=True
        )

        try:
            worker_thread.start()
        except Exception as start_err:
            print(f"[chat_orchestrator] Worker thread start failed: {start_err}")
            cancellation_registry.mark_failed(req_id, error_message=f"Worker startup failed: {start_err}")
            yield {
                "type": "error",
                "error": f"Failed to start inference worker: {start_err}",
                "code": 500,
                "requestId": req_id
            }
            return

        # Consumer generator loop
        consumer_start = time.time()
        timeout_budget = 30.0

        try:
            while True:
                time_elapsed = time.time() - consumer_start
                remaining_time = max(0.1, timeout_budget - time_elapsed)

                try:
                    item = chunk_queue.get(timeout=remaining_time)
                except queue.Empty:
                    # Timeout reached without terminal signal
                    cancellation_registry.mark_failed(req_id, error_message="Inference streaming queue timeout (30s).")
                    conversation_memory.rollback_request(req_id, session_id=conversation_id)
                    yield {
                        "type": "error",
                        "error": "Gateway Timeout: Inference streaming exceeded 30s.",
                        "code": 504,
                        "requestId": req_id
                    }
                    break

                if item is _TERMINAL_SENTINEL:
                    break

                yield item

                # If final or error item yielded, we can stop iterating
                if isinstance(item, dict) and item.get("type") in ("final", "error"):
                    break

        except GeneratorExit:
            # Client disconnected early
            print(f"[chat_orchestrator] Client disconnected from stream: {req_id}")
            cancellation_registry.cancel_request(req_id, session_id=conversation_id, principal=chat_req.owner)
            conversation_memory.rollback_request(req_id, session_id=conversation_id)
            raise
        finally:
            cancellation_registry.ensure_signalled(req_id)


# Default singleton instance
chat_orchestrator = ChatOrchestratorService()

__all__ = [
    "ChatRequest",
    "OrchestrationResult",
    "ChatOrchestratorService",
    "chat_orchestrator",
]
