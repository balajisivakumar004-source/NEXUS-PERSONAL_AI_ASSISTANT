import os
import time
import json
import threading
import urllib.request
import urllib.error

class BrainManager:
    def __init__(self):
        self.provider = os.environ.get('LLM_PROVIDER', 'gemini').lower()
        self.api_key = os.environ.get('GEMINI_API_KEY') or os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('LLM_API_KEY')
        self.ollama_online = False
        self.start_ollama_check()

    def start_ollama_check(self):
        def check():
            while True:
                try:
                    req = urllib.request.Request('http://127.0.0.1:11434/', method='GET')
                    with urllib.request.urlopen(req, timeout=1) as res:
                        self.ollama_online = (res.status == 200)
                except Exception:
                    self.ollama_online = False
                time.sleep(4)

        t = threading.Thread(target=check, daemon=True)
        t.start()

    def is_online(self):
        return bool(self.api_key) or self.ollama_online

    def generate_chat_response(self, messages, on_chunk=None, on_thought=None, force_gemini=True):
        if force_gemini or self.api_key or self.provider == 'gemini':
            return self.generate_gemini_response(messages, on_chunk)
        elif self.provider == 'ollama':
            return self.generate_ollama_response(messages, on_chunk)
        return self.generate_gemini_response(messages, on_chunk)

    def generate_gemini_response(self, messages, on_chunk=None):
        api_key = os.environ.get('GEMINI_API_KEY') or os.environ.get('LLM_API_KEY') or ""
        if not api_key:
            return "Google Gemini API Key is missing. Please set GEMINI_API_KEY in your settings."

        models_to_try = [
            os.environ.get('GEMINI_MODEL', 'gemini-3.5-flash'),
            'gemini-3.6-flash',
            'gemini-2.0-flash',
            'gemini-1.5-flash'
        ]
        
        contents = []
        system_instruction = "You are NEXUS AI, an advanced AI core. You have full access to real-time internet updates, live web search, and news powered by Tavily Search API. Never state that you lack real-time data or internet access."
        
        # Check if latest user message asks for real-time / web data
        last_user_msg = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), '')
        search_keywords = ['news', 'real time', 'realtime', 'latest', 'today', 'update', 'current', 'weather', 'search', 'who is', 'what is', 'score', 'match', 'ipl', 'cricket', 'football', 'stock', 'price']
        
        lower_msg = last_user_msg.lower()
        is_score_query = any(kw in lower_msg for kw in ['score', 'match score', 'cricket score', 'ipl score', 'football score', 'live score'])

        if any(kw in lower_msg for kw in search_keywords):
            tavily_key = os.environ.get("TAVILY_API_KEY")
            if tavily_key:
                try:
                    import urllib.request
                    t_query = f"live match score {last_user_msg}" if is_score_query else last_user_msg
                    t_payload = {"api_key": tavily_key, "query": t_query, "search_depth": "basic", "max_results": 3}
                    t_req = urllib.request.Request("https://api.tavily.com/search", data=json.dumps(t_payload).encode('utf-8'), headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(t_req, timeout=5) as t_res:
                        t_data = json.loads(t_res.read().decode('utf-8'))
                        t_results = t_data.get('results', [])
                        if t_results:
                            snippets = "\n".join([f"- {r.get('title')}: {r.get('content')}" for r in t_results])
                            system_instruction += f"\n\n[LIVE REAL-TIME TAVILY SEARCH RESULTS]:\n{snippets}"
                            if is_score_query:
                                system_instruction += "\n\nCRITICAL INSTRUCTION: The user is asking for a match score. Provide ONLY the concise live score details (teams, scores, overs/time, and match result/status) in 1 or 2 short lines. Do NOT include extra long articles or paragraphs."
                            else:
                                system_instruction += "\nUse these real-time search results to answer the user's prompt accurately."
                except Exception as ex:
                    print(f"[brain_manager.py] Tavily live search error: {ex}")

        for msg in messages:
            if msg.get('role') == 'system':
                system_instruction += "\n" + msg.get('content', '')
            else:
                contents.append({
                    "role": "model" if msg.get('role') == 'assistant' else "user",
                    "parts": [{"text": msg.get('content', '')}]
                })

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0.5,
                "maxOutputTokens": 512
            }
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        data_bytes = json.dumps(payload).encode('utf-8')
        last_error = None

        for model in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            try:
                req = urllib.request.Request(url, data=data_bytes, headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=12) as res:
                    body = json.loads(res.read().decode('utf-8'))
                    candidates = body.get('candidates', [])
                    if candidates:
                        parts = candidates[0].get('content', {}).get('parts', [])
                        text = "".join([p.get('text', '') for p in parts if 'text' in p])
                        if on_chunk and text:
                            on_chunk(text)
                        if text.strip():
                            return text.strip()
            except Exception as e:
                last_error = e

        return f"Google Gemini API error: {last_error}"

    def generate_ollama_response(self, messages, on_chunk=None):
        model = os.environ.get('OLLAMA_MODEL', 'qwen3:4b')
        payload = {
            "model": model,
            "messages": [{"role": m.get("role", "user"), "content": m.get("content", "")} for m in messages],
            "stream": False
        }
        url = "http://127.0.0.1:11434/api/chat"
        data_bytes = json.dumps(payload).encode('utf-8')
        try:
            req = urllib.request.Request(url, data=data_bytes, headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=10) as res:
                body = json.loads(res.read().decode('utf-8'))
                text = body.get('message', {}).get('content', '')
                if on_chunk and text:
                    on_chunk(text)
                return text.strip()
        except Exception as e:
            return f"Ollama engine error: {e}"

brain_manager = BrainManager()
