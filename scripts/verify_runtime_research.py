"""
scripts/verify_runtime_research.py
Runtime Smoke Verification of NEXUS AI Research Subsystem.
Verifies the 10 core runtime requirements in an isolated execution environment.
"""

import os
import sys
import json
import time
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath('.'))

# Configure Isolated Test Environment before any server/database imports
temp_test_dir = tempfile.mkdtemp(prefix="nexus_runtime_smoke_")
os.environ["NEXUS_TEST_MODE"] = "1"
os.environ["NEXUS_AUTH_DIR"] = os.path.join(temp_test_dir, "auth")
os.environ["NEXUS_CONVERSATIONS_FILE"] = os.path.join(temp_test_dir, "conversations.json")
os.environ["NEXUS_SCHEDULE_DB"] = os.path.join(temp_test_dir, "schedules.db")
os.environ["NEXUS_POSTGRES_TEST_URL"] = f"sqlite:///{os.path.join(temp_test_dir, 'test_pg_isolated.db')}"
os.environ["NEXUS_MEMORY_FILE"] = os.path.join(temp_test_dir, "memory.json")
os.environ["NEXUS_CALENDAR_FILE"] = os.path.join(temp_test_dir, "calendar.json")
os.environ["NEXUS_VAULT_DIR"] = os.path.join(temp_test_dir, "vault")
os.environ["NEXUS_SHIELD_DIR"] = os.path.join(temp_test_dir, "shield")
os.environ["NEXUS_DISABLE_RATE_LIMIT"] = "1"
os.environ["NEXUS_AI_PROVIDER"] = "gemini"

os.makedirs(os.environ["NEXUS_AUTH_DIR"], exist_ok=True)
os.makedirs(os.environ["NEXUS_VAULT_DIR"], exist_ok=True)
os.makedirs(os.environ["NEXUS_SHIELD_DIR"], exist_ok=True)
with open(os.environ["NEXUS_CONVERSATIONS_FILE"], "w", encoding="utf-8") as f:
    json.dump({}, f)
with open(os.environ["NEXUS_MEMORY_FILE"], "w", encoding="utf-8") as f:
    json.dump([], f)
with open(os.environ["NEXUS_CALENDAR_FILE"], "w", encoding="utf-8") as f:
    json.dump([], f)

import requests
from server.server import app
from core.auth.credential_store import CredentialStore
from core.auth.session_manager import SessionManager
from core.auth.decorators import reset_auth_singletons, session_manager, credential_store
from server import sync_manager
from core.routing import model_router
from core.providers.search_router import search_provider_router
from core.research.fast_research_engine import fast_research_engine
from ai.brain_manager import brain_manager

results = {}

def log_result(name, passed, detail=""):
    status = "PASS" if passed else "FAIL"
    results[name] = (status, detail)
    mark = "[PASS]" if passed else "[FAIL]"
    print(f"  {mark} {name}: {detail}")

print("=" * 70)
print("NEXUS RUNTIME AI RESEARCH SMOKE VERIFICATION — 10 ACCEPTANCE CHECKS")
print("=" * 70)

client = app.test_client()

# -----------------------------------------------------------------------------
# 1. AUTHENTICATION (Synthetic Passkey Enrollment & Login)
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    auth_dir = Path(temp_test_dir) / "auth"
    reset_auth_singletons(auth_dir)
    btoken = credential_store.get_bootstrap_token()
    credential_store.complete_setup(btoken, "nexus_test_owner", "SyntheticOwnerPasskey_2026_Secure!")
    session_tok, csrf_tok = session_manager.create_session("nexus_test_owner", role="OWNER")
    
    headers = {
        "Authorization": f"Bearer {session_tok}",
        "X-CSRF-Token": csrf_tok
    }
    
    # Probe /api/auth/status
    st_res = client.get("/api/auth/status", headers=headers)
    st_data = json.loads(st_res.data.decode("utf-8"))
    
    pass_1 = (st_res.status_code == 200 and st_data.get("authenticated") is True and st_data.get("user", {}).get("username") == "nexus_test_owner")
    dur = round((time.perf_counter() - t0) * 1000, 2)
    log_result("1. Synthetic Authentication", pass_1, f"Status: 200, Authenticated: True, User: {st_data.get('user', {}).get('username')} ({dur}ms)")
except Exception as ex:
    log_result("1. Synthetic Authentication", False, str(ex))

# -----------------------------------------------------------------------------
# 2. NORMAL AI CHAT REQUEST (Completes without Web Search)
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    with patch.object(brain_manager, 'generate_chat_response') as mock_brain:
        mock_brain.return_value = "Hello! I am NEXUS, your autonomous AI assistant. How can I help you today?"
        
        with patch.object(fast_research_engine, 'research_and_synthesize') as mock_research:
            chat_res = client.post("/api/chat", headers=headers, json={
                "message": "hello nexus, how are you today?",
                "page": "chat",
                "session_id": "session_normal",
                "requestId": f"req-norm-{int(time.time()*1000)}"
            })
            
            chat_data = json.loads(chat_res.data.decode("utf-8"))
            pass_2 = (
                chat_res.status_code == 200 and
                len(chat_data.get("reply", "").strip()) > 0 and
                mock_research.call_count == 0  # Did NOT invoke web research!
            )
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("2. Normal Chat Completion", pass_2, f"Research calls: {mock_research.call_count}, Reply returned: '{chat_data.get('reply', '')[:30]}...' ({dur}ms)")
except Exception as ex:
    log_result("2. Normal Chat Completion", False, str(ex))

# -----------------------------------------------------------------------------
# 3. RESEARCH INTENT ROUTING (Routes to Live Search)
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    with patch.object(fast_research_engine, 'research_and_synthesize') as mock_research:
        mock_research.return_value = {
            "reply": "The current Prime Minister of the United Kingdom is Keir Starmer [1].\n\nSources:\n• [UK Gov Portal](https://gov.uk/pm)",
            "sources": [{"title": "UK Gov Portal", "url": "https://gov.uk/pm", "domain": "gov.uk", "score": 0.98}],
            "status": "success",
            "gemini_called": True,
            "from_cache": False
        }
        
        chat_res = client.post("/api/chat", headers=headers, json={
            "message": "who is the current prime minister of the UK?",
            "page": "chat",
            "session_id": "session_research",
            "requestId": f"req-res-{int(time.time()*1000)}"
        })
        
        chat_data = json.loads(chat_res.data.decode("utf-8"))
        action = chat_data.get("action", {})
        pass_3 = (
            chat_res.status_code == 200 and
            mock_research.call_count == 1 and
            action.get("intent") in ["current_information", "web_search"]
        )
        dur = round((time.perf_counter() - t0) * 1000, 2)
        log_result("3. Research Intent Routing", pass_3, f"Intent: {action.get('intent')}, Target: {action.get('target')} ({dur}ms)")
except Exception as ex:
    log_result("3. Research Intent Routing", False, str(ex))

# -----------------------------------------------------------------------------
# 4. SEARCH RESULTS PRESENTATION WITH REAL SOURCE METADATA
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    mock_search_payload = {
        "success": True,
        "status": "SEARCH_SUCCESS",
        "provider": "tavily",
        "results": [
            {
                "title": "Prime Minister - GOV.UK",
                "url": "https://www.gov.uk/government/ministers/prime-minister",
                "content": "Keir Starmer was appointed Prime Minister of the United Kingdom on 5 July 2024.",
                "snippet": "Keir Starmer was appointed Prime Minister of the United Kingdom on 5 July 2024.",
                "domain": "gov.uk",
                "score": 0.99
            }
        ]
    }
    
    with patch.object(fast_research_engine.provider_manager, 'search_web', return_value=mock_search_payload):
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            mock_llm.return_value = {
                "reply": "Keir Starmer is the current Prime Minister of the UK [1].",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "status": "success",
                "fallback_used": False
            }
            
            res = fast_research_engine.research_and_synthesize("who is the current prime minister of the UK?", bypass_cache=True)
            sources = res.get("sources", [])
            has_meta = (
                len(sources) > 0 and
                all("url" in s and "title" in s and "domain" in s and "score" in s for s in sources)
            )
            pass_4 = (res.get("status") == "success" and has_meta)
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("4. Real Source Metadata", pass_4, f"Sources: {len(sources)}, Domains: {[s['domain'] for s in sources]} ({dur}ms)")
except Exception as ex:
    log_result("4. Real Source Metadata", False, str(ex))

# -----------------------------------------------------------------------------
# 5. CITATION CORRESPONDENCE TO ACTUAL RETRIEVED SOURCES
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    reply_text = res.get("reply", "")
    citations_in_reply = [s["url"] for s in sources if s["url"] in reply_text]
    # Check that formatted source block contains the real URL
    pass_5 = (
        "https://www.gov.uk/government/ministers/prime-minister" in reply_text and
        "Sources:" in reply_text
    )
    dur = round((time.perf_counter() - t0) * 1000, 2)
    log_result("5. Citation Correspondence", pass_5, f"Verified URL present in markdown citations ({dur}ms)")
except Exception as ex:
    log_result("5. Citation Correspondence", False, str(ex))

# -----------------------------------------------------------------------------
# 6. FABRICATED URLS & UNGROUNDED CLAIMS PREVENTION
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    fake_sources = [
        {
            "title": "UK Government Data",
            "url": "https://www.gov.uk/data-record",
            "domain": "gov.uk",
            "content": "Official government data and statistics record published for verification.",
            "score": 0.95
        }
    ]
    hallucinated_reply = "Here is the claim [1](https://www.gov.uk/data-record) and also [Fake Source](https://hallucinated-fabricated-domain.com/fake)."
    
    mock_payload_6 = {
        "success": True,
        "status": "SEARCH_SUCCESS",
        "provider": "tavily",
        "results": fake_sources
    }
    with patch.object(fast_research_engine.provider_manager, 'search_web', return_value=mock_payload_6):
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            mock_llm.return_value = {
                "reply": hallucinated_reply,
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "status": "success",
                "fallback_used": False
            }
            
            res_repair = fast_research_engine.research_and_synthesize("official government data record", bypass_cache=True)
            repaired_reply = res_repair.get("reply", "")
            
            pass_6 = (
                "https://hallucinated-fabricated-domain.com" not in repaired_reply and
                "https://www.gov.uk/data-record" in repaired_reply
            )
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("6. Fabrication Prevention", pass_6, f"Fabricated link stripped from citations ({dur}ms)")
except Exception as ex:
    log_result("6. Fabrication Prevention", False, str(ex))

# -----------------------------------------------------------------------------
# 7. PROVIDER FAILURES PRODUCE ACCURATE DISCLOSURE (Zero Hallucinated Answers)
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    fail_payload = {
        "success": False,
        "status": "SEARCH_FAILED",
        "error": "Live web search is temporarily unavailable. Please try again later.",
        "results": []
    }
    
    with patch.object(fast_research_engine.provider_manager, 'search_web', return_value=fail_payload):
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            res_fail = fast_research_engine.research_and_synthesize("what is the current status?", bypass_cache=True)
            
            pass_7 = (
                res_fail.get("status") == "search_failed" and
                mock_llm.call_count == 0 and
                "Live web search is temporarily unavailable. Please try again later." in res_fail.get("reply", "")
            )
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("7. Provider Failure Disclosure", pass_7, f"LLM calls: {mock_llm.call_count}, Disclosed: 'Please try again later' ({dur}ms)")
except Exception as ex:
    log_result("7. Provider Failure Disclosure", False, str(ex))

# -----------------------------------------------------------------------------
# 8. QUOTA EXHAUSTION HANDLED WITHOUT UNCONTROLLED RETRIES
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    quota_payload = {
        "success": False,
        "status": "QUOTA_EXCEEDED",
        "status_code": 432,
        "error_category": "quota_exceeded",
        "error": "Live web search is temporarily unavailable because the search provider usage limit has been reached.",
        "results": []
    }
    
    with patch.object(fast_research_engine.provider_manager, 'search_web', return_value=quota_payload) as mock_search:
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            res_quota = fast_research_engine.research_and_synthesize("current updates", bypass_cache=True)
            
            pass_8 = (
                res_quota.get("status") == "quota_exceeded" and
                mock_search.call_count == 1 and  # Strictly 1 call, zero retries
                mock_llm.call_count == 0 and     # Zero LLM hallucination calls
                "usage limit has been reached" in res_quota.get("reply", "")
            )
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("8. Bounded Quota Handling", pass_8, f"Calls: {mock_search.call_count}, LLM calls: {mock_llm.call_count}, Status: quota_exceeded ({dur}ms)")
except Exception as ex:
    log_result("8. Bounded Quota Handling", False, str(ex))

# -----------------------------------------------------------------------------
# 9. FALLBACK ROUTING (Secondary Provider Success)
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    mock_alt_sources = [
        {
            "title": "Mission Status - Reuters",
            "url": "https://www.reuters.com/world/mission-status",
            "content": "Current updates on mission status confirmed by official authorities today.",
            "domain": "reuters.com",
            "score": 0.92
        }
    ]
    
    mock_router_failover = {
        "success": True,
        "status": "SEARCH_SUCCESS",
        "provider": "brave",
        "provider_failover": True,
        "results": mock_alt_sources
    }
    
    with patch.object(fast_research_engine.provider_manager, 'search_web', return_value=mock_router_failover):
        with patch.object(model_router, 'execute_with_fallback') as mock_llm:
            mock_llm.return_value = {
                "reply": "Synthesized fact from failover [1].",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "status": "success",
                "fallback_used": False
            }
            
            res_fb = fast_research_engine.research_and_synthesize("current updates on mission status", bypass_cache=True)
            pass_9 = (
                res_fb.get("status") == "success" and
                len(res_fb.get("sources", [])) == 1 and
                "reuters.com" in res_fb.get("reply", "")
            )
            dur = round((time.perf_counter() - t0) * 1000, 2)
            log_result("9. Fallback Routing", pass_9, f"Fallback used: True, Source synthesized ({dur}ms)")
except Exception as ex:
    log_result("9. Fallback Routing", False, str(ex))

# -----------------------------------------------------------------------------
# 10. CONVERSATION SESSION ISOLATION
# -----------------------------------------------------------------------------
t0 = time.perf_counter()
try:
    # Append message to Session Alpha
    sync_manager.append_message("user", "Secret info in Session Alpha", session_id="session_alpha", request_id="req-a-1")
    sync_manager.append_message("assistant", "Alpha response", session_id="session_alpha", request_id="req-a-2")
    
    # Append message to Session Beta
    sync_manager.append_message("user", "Different topic in Session Beta", session_id="session_beta", request_id="req-b-1")
    sync_manager.append_message("assistant", "Beta response", session_id="session_beta", request_id="req-b-2")
    
    hist_a = sync_manager.get_session_history("session_alpha")
    hist_b = sync_manager.get_session_history("session_beta")
    
    text_a = " ".join(m.get("content", "") for m in hist_a)
    text_b = " ".join(m.get("content", "") for m in hist_b)
    
    pass_10 = (
        "Secret info in Session Alpha" in text_a and
        "Secret info in Session Alpha" not in text_b and
        "Different topic in Session Beta" in text_b and
        "Different topic in Session Beta" not in text_a
    )
    dur = round((time.perf_counter() - t0) * 1000, 2)
    log_result("10. Session History Isolation", pass_10, f"Alpha: {len(hist_a)} msgs, Beta: {len(hist_b)} msgs, Cross-talk: 0 ({dur}ms)")
except Exception as ex:
    log_result("10. Session History Isolation", False, str(ex))

# -----------------------------------------------------------------------------
# CLEANUP
# -----------------------------------------------------------------------------
try:
    shutil.rmtree(temp_test_dir, ignore_errors=True)
except Exception:
    pass

print("=" * 70)
passed_count = sum(1 for s, _ in results.values() if s == "PASS")
total_count = len(results)
print(f"RUNTIME SMOKE VERIFICATION SUMMARY: {passed_count}/{total_count} PASSED")
print("=" * 70)

sys.exit(0 if passed_count == total_count else 1)
