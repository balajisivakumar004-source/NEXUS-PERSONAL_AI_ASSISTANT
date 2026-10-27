import re
from typing import Dict, Any, Optional, List, Tuple

class SemanticIntentClassifier:
    """
    Advanced context-aware semantic intent classifier for NEXUS AI Brain.
    Replaces brittle keyword heuristics with structured syntactic, temporal,
    domain-aware, and conversational multi-turn analysis.
    """

    TECHNICAL_PATTERNS = [
        r'\b(?:python|javascript|typescript|c\+\+|java|rust|golang|sql|html|css|php|ruby)\b',
        r'\b(?:go\s+language|go\s+code|go\s+compiler|go\s+struct)\b',
        r'\b(?:regex|regular\s+expression|pattern\s+matching|substring|string\s+match)\b',
        r'\b(?:dictionary|dict|array|list|tuple|set|hashmap|json|object|class|struct)\b',
        r'\b(?:threading|multithreading|concurrency|mutex|semaphore|deadlock|live\s*lock|race\s*condition)\b',
        r'\b(?:function|method|recursion|recursive|algorithm|sorting|loop|variable)\b',
        r'\b(?:git|docker|kubernetes|linux|bash|powershell|pip|npm|compiler)\b',
        r'\b(?:database|schema|query|table|index|foreign\s+key|primary\s+key)\b'
    ]

    CULINARY_PATTERNS = [
        r'\b(?:soup|chicken|beef|vegetable|broth|gravy|stew)\s+(?:stock|stocks|base)\b',
        r'\b(?:stock|stocks)\s+(?:recipe|preparation|ingredients?|cube|cubes|pot)\b',
        r'\b(?:chicken|beef|vegetable|mutton|fish)\s+stock\b'
    ]

    HISTORICAL_INDICATORS = [
        r'\b(?:in|during|around|before|after)\s+(?:1[0-9]{3}|200[0-9]|201[0-9])\b',
        r'\b(?:world\s+war\s+(?:i|ii|1|2)|wwi|wwii|civil\s+war|cold\s+war)\b',
        r'\b(?:ancient|medieval|renaissance|century|historical|first\s+emperor|dynasty)\b',
        r'\bwho\s+was\s+(?:the\s+)?(?:president|prime\s+minister|king|queen|emperor|chancellor|leader|general)\s+(?:of|in)\s+([a-zA-Z\s]+?)\s+(?:in|during)\b',
        r'\bwhen\s+was\s+(?:the\s+)?([a-zA-Z\s]+?)\s+(?:signed|founded|built|invented|discovered|fought|created)\b'
    ]

    CONVERSATIONAL_FOLLOWUP_PATTERNS = [
        r'^(?:what\s+about|how\s+about)\s+(?:\d+[\s\+\-\*\/]\d+|[a-zA-Z0-9_\-\.\s]+)$',
        r'^(?:now\s+)?(?:compare|contrast|explain|elaborate\s+on|show|describe)\s+(?:the|both|all|each|these|those)\b',
        r'^(?:show\s+me\s+)?how\s+to\s+(?:fix|resolve|implement|do)\s+(?:it|this|that)[\s\.\?]*$',
        r'^(?:can\s+you\s+)?(?:elaborate|explain\s+more|tell\s+me\s+more)(?:\s+on\s+that)?[\s\.\?]*$',
        r'^(?:what\s+were\s+the\s+)?(?:advantages|disadvantages|pros|cons)\s+of\s+(?:the\s+)?(?:first|second|third|latter|former)[\s\.\?]*$'
    ]

    EXPLICIT_SEARCH_COMMANDS = [
        r'^(?:search(?:\s+the\s+web)?\s+for|search\s+google\s+for|google|web\s+search)\s+(.*)',
        r'^(?:look\s+up(?:\s+information)?(?:\s+online)?\s+(?:about|for|on)|look\s+this\s+up)\s+(.*)',
        r'^(?:find\s+out(?:\s+online)?\s+about|check\s+online\s+for)\s+(.*)',
        r'^(?:browse\s+the\s+web\s+for|search\s+the\s+internet\s+for)\s+(.*)'
    ]

    CURRENT_FRESHNESS_REGEX = [
        r'\bwho\s+is\s+(?:the\s+)?(?:current|present|incumbent)\s+(?:president|prime\s+minister|chief\s+minister|pm|cm|ceo|cto|governor|mayor)\b',
        r'\bwho\s+is\s+(?:the\s+)?(?:chief\s+minister|prime\s+minister|president)\s+of\s+([a-zA-Z\s]+?)(?:\s+today|\s+now)?$',
        r'\b(?:stock\s+price|market\s+price|share\s+price|crypto\s+price|bitcoin\s+price|gold\s+price)\b',
        r'\b(?:what\s+is\s+the\s+price\s+of|how\s+much\s+is)\s+([a-zA-Z0-9\s]+?)\s+(?:today|now|currently)\b',
        r'\b(?:did|is|has)\b.*\b(?:stock|shares?)\b.*\b(?:up|down|gain|loss|rise|fall|drop|crash|today|now)\b',
        r'\b(?:stock|shares?)\s+(?:price|market|performance|movement)\b',
        r'\b(?:breaking\s+news|latest\s+news|today\'?s?\s+news|news\s+headlines?|top\s+news)\b',
        r'\b(?:who\s+won\s+the\s+match|match\s+score|cricket\s+score|football\s+score|live\s+score)\b',
        r'\b(?:latest|newest)\s+(?:version|release|features|models?)\s+(?:of|in)\s+([a-zA-Z0-9_\-\s]+)\s+(?:in\s+202[5-9]|recently|today|now)\b',
        r'\bcheck\s+(?:the\s+)?latest\s+([a-zA-Z0-9_\-\s]+?)\s+models?\b'
    ]

    @classmethod
    def classify_intent(cls, message: str, history: Optional[List[Dict[str, str]]] = None, workspace: Optional[str] = None) -> Dict[str, Any]:
        raw_msg = (message or "").strip()
        lower = raw_msg.lower()

        # 1. Explicit search commands
        for pat in cls.EXPLICIT_SEARCH_COMMANDS:
            m = re.search(pat, raw_msg, re.IGNORECASE)
            if m:
                extracted = m.group(1).strip() if m.groups() and m.group(1) else raw_msg
                return {
                    "intent": "web_search",
                    "sub_intent": "explicit_search",
                    "freshness_required": True,
                    "confidence": 0.98,
                    "target": "live_search",
                    "reasoning": "Explicit user request to search the web/online.",
                    "parameters": {"query": extracted or raw_msg}
                }

        # 2. Check for technical / coding domain
        is_technical = any(re.search(pat, lower) for pat in cls.TECHNICAL_PATTERNS)
        is_culinary = any(re.search(pat, lower) for pat in cls.CULINARY_PATTERNS)

        # 3. Check for historical events
        is_historical = any(re.search(pat, lower) for pat in cls.HISTORICAL_INDICATORS)
        if is_historical and not any(kw in lower for kw in ["current", "today", "now", "latest"]):
            return {
                "intent": "general_ai",
                "sub_intent": "historical_knowledge",
                "freshness_required": False,
                "confidence": 0.95,
                "target": "knowledge_synthesis",
                "reasoning": "Detected historical past event inquiry with past date/era marker."
            }

        # 4. Check for multi-turn conversational follow-up
        is_conv_followup = any(re.search(pat, lower) for pat in cls.CONVERSATIONAL_FOLLOWUP_PATTERNS)
        if is_conv_followup:
            last_assistant_msg = ""
            if history:
                for h in reversed(history):
                    if h.get("role") == "assistant":
                        last_assistant_msg = (h.get("content") or "").lower()
                        break
            prior_was_live = any(w in last_assistant_msg for w in ["breaking news", "live price", "stock price", "as of today"])
            if not prior_was_live:
                return {
                    "intent": "general_ai",
                    "sub_intent": "conversational_followup",
                    "freshness_required": False,
                    "confidence": 0.95,
                    "target": "context_resolution",
                    "reasoning": "Detected multi-turn conversational follow-up or constraint clarification."
                }

        # 5. Technical / coding query
        if is_technical:
            explicit_tech_fresh = bool(re.search(r'\b(?:latest\s+version\s+released|newest\s+release|released\s+in\s+202[5-9]|release\s+date\s+of\s+upcoming)\b', lower))
            return {
                "intent": "general_ai" if not explicit_tech_fresh else "current_information",
                "sub_intent": "technical_coding",
                "freshness_required": explicit_tech_fresh,
                "confidence": 0.94,
                "target": "code_reasoning" if not explicit_tech_fresh else "live_search",
                "reasoning": "Detected technical programming query; keywords like 'update', 'match', or 'live' are code constructs."
            }

        # 6. Culinary query
        if is_culinary:
            return {
                "intent": "general_ai",
                "sub_intent": "general_knowledge",
                "freshness_required": False,
                "confidence": 0.95,
                "target": "knowledge_synthesis",
                "reasoning": "Detected culinary preparation query; 'stock' refers to food broth, not financial equity."
            }

        # 7. Current freshness triggers
        for pat in cls.CURRENT_FRESHNESS_REGEX:
            if re.search(pat, lower):
                return {
                    "intent": "current_information",
                    "sub_intent": "real_time_freshness",
                    "freshness_required": True,
                    "confidence": 0.96,
                    "target": "live_search",
                    "reasoning": "Detected query matching verified real-time event, market, leadership, or product pattern."
                }

        # 8. Weather & News specific intents
        if re.search(r'\b(?:weather\s+today|current\s+weather|temperature\s+in|weather\s+forecast)\b', lower):
            return {
                "intent": "weather",
                "sub_intent": "live_weather",
                "freshness_required": True,
                "confidence": 0.95,
                "target": "get_weather",
                "reasoning": "Detected live weather forecasting intent."
            }

        if re.search(r'\b(?:breaking\s+news|latest\s+news|today\'?s?\s+news)\b', lower):
            return {
                "intent": "news",
                "sub_intent": "breaking_news",
                "freshness_required": True,
                "confidence": 0.95,
                "target": "get_news",
                "reasoning": "Detected live breaking news intent."
            }

        # 9. Math Calculation
        if re.search(r'^(?:calculate|what\s+is|compute)?\s*[\d\.\s\+\-\*\/\^\(\)\%\=\?]+$', lower) and any(op in lower for op in ['+', '-', '*', '/', '^', '%']):
            return {
                "intent": "calculation",
                "sub_intent": "math_evaluation",
                "freshness_required": False,
                "confidence": 0.98,
                "target": "math_evaluator",
                "reasoning": "Detected pure arithmetic expression."
            }

        # 10. Default General Conversation / Knowledge
        return {
            "intent": "general_conversation",
            "sub_intent": "general_knowledge",
            "freshness_required": False,
            "confidence": 0.85,
            "target": "conversational_ai",
            "reasoning": "General conversation, conversational knowledge, or personal inquiry."
        }
