# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 8. PRIVACY-SAFE RESEARCH QUERY CONSTRUCTION & CREDENTIAL SCRUBBING

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Target Component**: `core/research/query_optimizer.py`  

---

### 8.1 Threat Vector: Accidental External Secret Exfiltration

In desktop AI assistants with access to local development environments, users may ask questions containing local configuration details, file paths, or copied code containing live credentials:
- E.g. *"Why is my search failing with tvly-abc1234567890..."*
- E.g. *"Debug OpenAI key sk-abcdef123..."*
- E.g. *"Read C:\Users\balaji\Documents\nexus_secrets.txt"*

If these queries are forwarded directly to external third-party search APIs (Tavily, Google, Serper, DuckDuckGo), owner credentials and private directory paths are permanently logged on external provider infrastructure.

### 8.2 Privacy Scrubbing Engine (`QueryOptimizer.sanitize_query_privacy`)

Sub-Phase 3.5 introduced mandatory, upstream privacy scrubbing applied before any search query leaves the NEXUS process boundary:

```python
SENSITIVE_PATTERNS = [
    # Tavily API key
    (r'\btvly-[a-zA-Z0-9_\-]{20,}\b', '[REDACTED_API_KEY]'),
    # OpenAI / Standard secret keys
    (r'\bsk-[a-zA-Z0-9_\-]{20,}\b', '[REDACTED_API_KEY]'),
    # OpenRouter keys
    (r'\bsk-or-v1-[a-zA-Z0-9]{32,}\b', '[REDACTED_API_KEY]'),
    # GitHub Personal Access Tokens
    (r'\b(ghp|gho|ghu|ghs|ghr)_[a-zA-Z0-9]{30,}\b', '[REDACTED_API_KEY]'),
    (r'\bgithub_pat_[a-zA-Z0-9_]{30,}\b', '[REDACTED_API_KEY]'),
    # Google AI / Gemini API keys
    (r'\bAIza[0-9A-Za-z\-_]{35}\b', '[REDACTED_API_KEY]'),
    # Groq API keys
    (r'\bgsk_[a-zA-Z0-9]{30,}\b', '[REDACTED_API_KEY]'),
    # NVIDIA NIM API keys
    (r'\bnvapi-[a-zA-Z0-9_\-]{20,}\b', '[REDACTED_API_KEY]'),
    # Bearer tokens
    (r'\bBearer\s+[a-zA-Z0-9\._\-]{20,}\b', 'Bearer [REDACTED_TOKEN]'),
    # Password / secret assignments
    (r'\b(?:password|passwd|pwd|secret)\s*[:=]\s*[\'"]?[^\s\'"]+[\'"]?', 'password=[REDACTED_PASSWORD]'),
    # Windows file system private paths (e.g. C:\Users\Username\...)
    (r'[a-zA-Z]:\\(?:Users|users)\\[^\s\\\/]+(?:[^\s]*)?', '[REDACTED_USER_PATH]'),
    # Unix home directories (/home/username/...)
    (r'/(?:home|Users)/[^\s/]+(?:[^\s]*)?', '[REDACTED_USER_PATH]')
]
```

### 8.3 Query Length Bounding

In addition to credential redaction, queries are bounded to `MAX_QUERY_LENGTH = 250` characters (`sanitized[:250].rstrip()`). This prevents:
- Large conversational transcripts or code blocks being accidentally broadcast to web search providers.
- External search API HTTP 414 (Request-URI Too Large) errors.
- Search provider rate limiting and billing spikes from bloated queries.

### 8.4 Verification Results

- **Adversarial Test 05**: Tavily secret key successfully scrubbed to `[REDACTED_API_KEY]`.
- **Adversarial Test 06**: OpenAI secret key scrubbed to `[REDACTED_API_KEY]`.
- **Adversarial Test 07**: Windows path `C:\Users\balaji\Documents\nexus_secrets.txt` scrubbed to `[REDACTED_USER_PATH]`.
- **Adversarial Test 08**: 600-character repetitive query strictly bounded to $\le 250$ characters.
- **Benchmark TC-10–TC-12**: All privacy and length bounding benchmark cases passed.
