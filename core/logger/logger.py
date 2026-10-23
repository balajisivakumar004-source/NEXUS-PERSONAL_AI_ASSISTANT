import os
import json
import datetime
import re
import sys

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


class Logger:
    def __init__(self):
        self.log_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../logs'))
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_file = os.path.join(self.log_dir, 'ultron_brain.log')
        self.structured_log_file = os.path.join(self.log_dir, 'nexus_structured.jsonl')

    @staticmethod
    def sanitize(text: Any) -> Any:
        if isinstance(text, str):
            # 1. API Keys (NVIDIA, Google, Tavily, Groq, OpenAI, Anthropic, GitHub)
            text = re.sub(r'(?:AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{20,}|gsk_[0-9A-Za-z]{30,}|nvapi-[0-9A-Za-z-_]{20,}|sk-[0-9A-Za-z-_]{20,}|ghp_[0-9A-Za-z]{30,})', '[REDACTED_API_KEY]', text)
            # 2. Bearer & JWT tokens
            text = re.sub(r'Bearer\s+[A-Za-z0-9-_\.]+', 'Bearer [REDACTED_TOKEN]', text, flags=re.IGNORECASE)
            text = re.sub(r'\beyJ[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?[A-Za-z0-9-_.+/=]*\b', '[REDACTED_JWT]', text)
            # 3. Session tokens and CSRF tokens
            text = re.sub(r'\b(?:sess|session|csrf)_[0-9a-fA-F]{16,}\b', '[REDACTED_SESSION_ID]', text)
            # 4. Key-value credentials and passwords
            text = re.sub(r'(api_key|apiKey|password|passwd|secret|token|csrf_token|authorization|auth_token)[\"\']?\s*[:=]\s*[\"\']?[^\"\',\s]+[\"\']?', r'\1: "[REDACTED]"', text, flags=re.IGNORECASE)
            return text
        elif isinstance(text, dict):
            sensitive_keys = {'api_key', 'apikey', 'authorization', 'password', 'passwd', 'secret', 'token', 'csrf_token', 'session_id', 'cookie', 'access_token'}
            return {k: Logger.sanitize(v) if str(k).lower() not in sensitive_keys else '[REDACTED]' for k, v in text.items()}
        elif isinstance(text, list):
            return [Logger.sanitize(item) for item in text]
        return text

    def log_structured(
        self,
        request_id: str,
        stage: str,
        provider: str,
        latency_ms: float,
        status: str,
        attempt: int = 1,
        details: Optional[Dict[str, Any]] = None
    ):
        """
        Emits structured JSON log entry for pipeline stages and provider interactions.
        Never logs credentials, full prompts with secrets, or sensitive user data.
        """
        entry = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "request_id": request_id,
            "stage": stage,
            "provider": provider.lower(),
            "latency_ms": round(float(latency_ms), 2),
            "status": status,
            "attempt": attempt
        }
        if details:
            entry["details"] = self.sanitize(details)

        try:
            json_line = json.dumps(entry, default=str) + "\n"
            with open(self.structured_log_file, 'a', encoding='utf-8') as f:
                f.write(json_line)
        except Exception:
            pass

        try:
            print(f"[NEXUS LOG] [{stage.upper()}] [{request_id}] provider={provider}, status={status}, latency={latency_ms:.2f}ms")
        except Exception:
            pass

    def log(self, level, category, message, data=None):
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        clean_msg = self.sanitize(str(message))
        clean_data = self.sanitize(data) if data else None
        data_str = f" | Data: {json.dumps(clean_data)}" if clean_data else ""
        log_line = f"[{timestamp}] [{level.upper()}] [{category}] {clean_msg}{data_str}\n"

        try:
            with open(self.log_file, 'a', encoding='utf-8') as f:
                f.write(log_line)
        except Exception:
            pass

        try:
            print(f"[ULTRON LOG] [{category}] {clean_msg}")
        except Exception:
            pass

    def info(self, category, message, data=None):
        self.log('info', category, message, data)

    def success(self, category, message, data=None):
        self.log('success', category, message, data)

    def warn(self, category, message, data=None):
        self.log('warn', category, message, data)

    def error(self, category, message, error_obj=None):
        err_data = None
        if error_obj:
            err_data = {
                "message": str(error_obj),
                "stack": getattr(error_obj, '__traceback__', str(error_obj))
            }
        self.log('error', category, message, err_data)


logger = Logger()
