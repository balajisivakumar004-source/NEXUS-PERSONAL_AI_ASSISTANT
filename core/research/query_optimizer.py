import re
from typing import Dict, Any, Optional, List, Tuple


class QueryOptimizer:
    """
    Optimizes conversational and multi-turn user queries into high-precision,
    focused web search queries and extracts query intent.
    """

    BOILERPLATE_PATTERNS = [
        r'^(hey|hi|hello|nexus|yo|assistant|dear|please)\b[\s,.]*',
        r'^(can you|could you|please|kindly|i want to know|tell me|search for|find me|look up|check)\b[\s,.]*',
        r'^(what is the|what are the|who is the|who are the|where is the|how is the|which is the)\b[\s,.]*',
        r'^(what\'s the|who\'s the|where\'s the)\b[\s,.]*',
        r'^(can you tell me|can you check|tell me about|do you know)\b[\s,.]*',
        r'[\?\!\.]+$'
    ]

    FRESHNESS_TRIGGERS = [
        'latest', 'current', 'today', 'now', 'recent', 'recently', 'this week',
        'this month', 'this year', 'breaking', 'news', 'update', 'updated', 'currently',
        'who is the current', 'who is current', 'who\'s the current',
        'who won', 'what happened', 'search the web', 'look this up', 'search google',
        'current price', 'today price', 'gold price', 'silver price', 'petrol price', 'diesel price',
        'stock price', 'bitcoin price', 'share price', 'crypto price', 'recently released', 'latest update',
        'weather', 'temperature', 'forecast', 'aqi', 'stock', 'score', 'match', 'ipl', 'cricket', 'football',
        'election result', 'current ceo', 'current cm', 'current pm', 'current president',
        'chief minister', 'prime minister', 'governor', 'president of', 'mayor', 'minister of',
        '2025', '2026', '2027', 'live', 'release date', 'winner', 'standings', 'schedule', 'fixture'
    ]

    INTENT_KEYWORDS = {
        "CURRENT": ['latest', 'current', 'today', 'now', 'recent', 'live', 'score', 'weather', 'chief minister', 'prime minister', 'president', 'ceo', 'price', 'office holder', 'governor', 'mayor', 'minister'],
        "NEWS": ['news', 'breaking', 'headline', 'headlines', 'what happened', 'events'],
        "TECHNICAL": ['docs', 'documentation', 'api', 'syntax', 'github', 'library', 'sdk', 'framework', 'error code', 'version', 'bug', 'patch'],
        "PRODUCT": ['price', 'specs', 'specifications', 'buy', 'review', 'vs', 'comparison', 'release date', 'model'],
        "LOCATION": ['where is', 'near me', 'directions to', 'places in', 'restaurant', 'hospital', 'cafe', 'petrol bunk', 'atm']
    }

    @classmethod
    def is_freshness_required(cls, user_text: str, history: Optional[List[Dict[str, str]]] = None) -> bool:
        if not user_text:
            return False
        clean = user_text.lower().strip()

        # 0. Do NOT trigger web search for meta-conversational queries referring to the ongoing chat
        meta_chat_indicators = [
            'what i ask', 'what i asked', 'what you reply', 'what did i ask',
            'what did i say', 'why did you say', 'why did you reply',
            'read my previous', 'check what i', 'recheck what i', 'what did i just ask',
            'sry what i ask', 'sorry what i ask', 'sry what i asked',
            'how are you today', 'how r u today', 'how are you doing today',
            'how is your day today', 'how was your day today', 'how is it going today'
        ]
        if any(mc in clean for mc in meta_chat_indicators):
            return False

        # 1. Semantic Intent Classification Gate (Phase 3.3)
        try:
            from core.intent.semantic_intent_classifier import SemanticIntentClassifier
            semantic_res = SemanticIntentClassifier.classify_intent(user_text, history=history)
            if semantic_res.get('intent') in ['web_search', 'current_information', 'weather', 'news']:
                return True
            if semantic_res.get('sub_intent') in ['technical_coding', 'historical_knowledge', 'conversational_followup'] and not semantic_res.get('freshness_required'):
                return False
            if semantic_res.get('freshness_required') is False and semantic_res.get('confidence', 0) >= 0.90:
                return False
        except Exception:
            pass

        # Discourse marker check: 'now compare', 'now explain', 'now show' are conversational
        if re.search(r'^(?:now\s+)?(?:compare|contrast|explain|elaborate|show|describe)\s+(?:the|both|all|these|those)\b', clean):
            return False

        # 2. Refined Word-Boundary Freshness Triggers
        word_triggers = [
            r'\blatest\b', r'\bcurrent\b', r'\btoday\b', r'\brecently\b',
            r'\bthis\s+week\b', r'\bthis\s+month\b', r'\bthis\s+year\b', r'\bbreaking\b',
            r'\bwho\s+is\s+the\s+current\b', r'\bwho\s+is\s+current\b', r'\bwho\'s\s+the\s+current\b',
            r'\bwho\s+won\b', r'\bwhat\s+happened\b', r'\bsearch\s+the\s+web\b', r'\blook\s+this\s+up\b',
            r'\bsearch\s+google\b', r'\bcurrent\s+price\b', r'\btoday\s+price\b', r'\bgold\s+price\b',
            r'\bsilver\s+price\b', r'\bpetrol\s+price\b', r'\bdiesel\s+price\b', r'\bstock\s+price\b',
            r'\bbitcoin\s+price\b', r'\bshare\s+price\b', r'\bcrypto\s+price\b', r'\brecently\s+released\b',
            r'\blatest\s+update\b', r'\bweather\b', r'\btemperature\b', r'\bforecast\b', r'\baqi\b',
            r'\bcricket\s+score\b', r'\bmatch\s+score\b', r'\bipl\b', r'\belection\s+result\b',
            r'\bcurrent\s+ceo\b', r'\bcurrent\s+cm\b', r'\bcurrent\s+pm\b', r'\bcurrent\s+president\b',
            r'\bchief\s+minister\b', r'\bprime\s+minister\b', r'\bgovernor\b', r'\bpresident\s+of\b',
            r'\bmayor\b', r'\bminister\s+of\b', r'\b2025\b', r'\b2026\b', r'\b2027\b',
            r'\brelease\s+date\b', r'\bstandings\b', r'\bfixture\b'
        ]
        for wt in word_triggers:
            if re.search(wt, clean):
                if not re.search(r'\b(?:in|during)\s+(?:1[0-9]{3}|200[0-9]|201[0-9]|world\s+war)\b', clean):
                    return True

        if history:
            follow_ups = ['what about', 'how about', 'who is he', 'who is she', 'where is it', 'and chennai', 'and india', 'recheck', 'verify again']
            for fu in follow_ups:
                if fu in clean:
                    last_ast = ''
                    for h in reversed(history):
                        if h.get('role') == 'assistant':
                            last_ast = (h.get('content') or '').lower()
                            break
                    if any(w in last_ast for w in ['latest', 'current', 'today', 'news', 'price', 'verified', 'source']):
                        return True

        regex_patterns = [
            r'\b(who|what|where)(\'s|\s+is|\s+are)\s+(the\s+)?(current|present|serving|new|latest|incumbent)\b',
            r'\b(who|what)(\'s|\s+is|\s+are)\s+(the\s+)?(chief minister|cm|prime minister|pm|president|governor|ceo|cto|coo|mayor|minister|leader|chancellor|secretary)\b',
            r'\b(what|what\'s|how much)\s+(is|are)\s+(the\s+)?(price|cost|rate|value|score|weather|temperature)\b',
            r'\bwho\s+won\s+(the\s+)?\b',
            r'\blatest\s+(news|update|score|version|release|match|headline|story|price|weather)\b',
            r'\b(android|ios|python|iphone|macbook|windows)\s+(latest\s+)?version\b',
            r'\bwhat\s+(is\s+happening|happened)\s+(today|now|recently)\b',
            r'\bwhat\s+today\b',
            r'\b(current|present)\s+(office\s+holder|government\s+position|leadership|holder)\b'
        ]
        for pat in regex_patterns:
            if re.search(pat, clean):
                if not re.search(r'\b(?:in|during)\s+(?:1[0-9]{3}|200[0-9]|201[0-9]|world\s+war)\b', clean):
                    return True

        return False

    @classmethod
    def resolve_coreferences(cls, user_text: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        """
        Resolves ambiguous pronouns like 'he', 'that company', 'the latest one' from prior context.
        """
        if not history or len(history) == 0:
            return user_text

        clean = user_text.strip()
        lower = clean.lower()

        # Check for pronoun indicators
        needs_context = any(p in lower for p in [' he ', ' she ', ' it ', ' that company ', ' this company ', ' the latest one ', ' that model ', ' there ']) or lower.startswith(('he ', 'she ', 'it ', 'how about ', 'what about '))
        
        if not needs_context:
            return user_text

        # Extract last substantive user or assistant entity
        last_entities = []
        for m in reversed(history[-4:]):
            text = m.get('content', '')
            # Extract capitalized entities or key nouns
            matches = re.findall(r'\b[A-Z][a-zA-Z0-9_-]+\b', text)
            if matches:
                last_entities.extend([ent for ent in matches if ent.lower() not in ['nexus', 'i', 'the', 'a', 'an', 'what', 'who', 'how', 'why']])

        if last_entities:
            main_entity = last_entities[0]
            # Replace common pronouns with entity
            resolved = re.sub(r'\b(he|she|it|that company|this model)\b', main_entity, clean, flags=re.IGNORECASE)
            if lower.startswith(('how about', 'what about', 'and')):
                resolved = f"{main_entity} {clean}"
            return resolved

        return user_text

    @classmethod
    def optimize_query(cls, user_text: str, history: Optional[List[Dict[str, str]]] = None) -> Tuple[str, str, List[str]]:
        """
        Returns (primary_search_query, intent, sub_queries)
        """
        resolved_text = cls.resolve_coreferences(user_text, history)
        cleaned = resolved_text.strip()

        # Iteratively strip conversational fluff
        for _ in range(3):
            prev = cleaned
            for pat in cls.BOILERPLATE_PATTERNS:
                cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE).strip()
            if cleaned == prev:
                break

        # Normalize whitespace
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()

        # If query became too short, fallback to resolved_text
        if len(cleaned) < 3:
            cleaned = resolved_text.strip()

        # Classify intent
        intent = "GENERAL"
        lower_q = cleaned.lower()
        for int_name, kws in cls.INTENT_KEYWORDS.items():
            if any(kw in lower_q for kw in kws):
                intent = int_name
                break

        # Ground weather queries with resolved location if no city provided
        if any(w in lower_q for w in ['weather', 'temperature', 'forecast', 'rain']):
            has_city = bool(re.search(r'\b(in|at|for)\s+([a-zA-Z\s]+)', lower_q))
            if not has_city:
                try:
                    from core.location_service import location_service
                    cur_loc = location_service.get_current_location()
                    if cur_loc and cur_loc.get("city") and cur_loc.get("city") != "Current Area":
                        cleaned = f"{cleaned} in {cur_loc.get('city')}"
                        lower_q = cleaned.lower()
                except Exception:
                    pass

        # Generate sub-queries for deep/research mode
        sub_queries = [cleaned]
        if intent == "CURRENT" and "today" not in lower_q:
            sub_queries.append(f"{cleaned} today")
        elif intent == "PRODUCT" and "specs" not in lower_q:
            sub_queries.append(f"{cleaned} official specifications")
        elif intent == "NEWS" and "latest" not in lower_q:
            sub_queries.append(f"latest {cleaned}")

        return cleaned, intent, sub_queries[:2]

    @classmethod
    def is_search_required(cls, user_text: str, history: Optional[List[Dict[str, str]]] = None) -> bool:
        """Determines if search is required for the user text."""
        return cls.is_freshness_required(user_text, history=history)
