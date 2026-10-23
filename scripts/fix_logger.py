import os

path = os.path.abspath('core/logger/logger.py')
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

start_marker = "    @staticmethod\n    def sanitize(text: Any) -> Any:"
end_marker = "    def log_structured("

idx1 = content.find(start_marker)
idx2 = content.find(end_marker)

clean_sanitize = '''    @staticmethod
    def sanitize(text: Any) -> Any:
        if isinstance(text, str):
            # 1. API Keys (NVIDIA, Google, Tavily, Groq, OpenAI, Anthropic, GitHub)
            text = re.sub(r'(?:AIza[0-9A-Za-z-_]{35}|tvly-[0-9A-Za-z-_]{20,}|gsk_[0-9A-Za-z]{30,}|nvapi-[0-9A-Za-z-_]{20,}|sk-[0-9A-Za-z-_]{20,}|ghp_[0-9A-Za-z]{30,})', '[REDACTED_API_KEY]', text)
            # 2. Bearer & JWT tokens
            text = re.sub(r'Bearer\\s+[A-Za-z0-9-_\\.]+', 'Bearer [REDACTED_TOKEN]', text, flags=re.IGNORECASE)
            text = re.sub(r'\\beyJ[A-Za-z0-9-_=]+\\.[A-Za-z0-9-_=]+\\.?[A-Za-z0-9-_.+/=]*\\b', '[REDACTED_JWT]', text)
            # 3. Session tokens and CSRF tokens
            text = re.sub(r'\\b(?:sess|session|csrf)_[0-9a-fA-F]{16,}\\b', '[REDACTED_SESSION_ID]', text)
            # 4. Key-value credentials and passwords
            text = re.sub(r'(api_key|apiKey|password|passwd|secret|token|csrf_token|authorization|auth_token)[\\"\\\']?\\s*[:=]\\s*[\\"\\\']?[^\\"\\\',\\s]+[\\"\\\']?', r'\\1: "[REDACTED]"', text, flags=re.IGNORECASE)
            return text
        elif isinstance(text, dict):
            sensitive_keys = {'api_key', 'apikey', 'authorization', 'password', 'passwd', 'secret', 'token', 'csrf_token', 'session_id', 'cookie', 'access_token'}
            return {k: Logger.sanitize(v) if str(k).lower() not in sensitive_keys else '[REDACTED]' for k, v in text.items()}
        elif isinstance(text, list):
            return [Logger.sanitize(item) for item in text]
        return text

'''

content = content[:idx1] + clean_sanitize + content[idx2:]
with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Updated Logger.sanitize successfully")
