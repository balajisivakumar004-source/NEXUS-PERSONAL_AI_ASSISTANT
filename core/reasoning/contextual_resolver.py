import re
from typing import Dict, Any, Optional, List, Tuple

class ContextualResolver:
    """
    Multi-turn contextual intelligence and coreference resolution engine for NEXUS AI Brain.
    Resolves pronouns, ordinal references, changing constraints, user corrections,
    and detects topic shifts across conversation turns.
    """

    PRONOUN_MAP = {
        'it': 'the subject of the previous discussion',
        'this': 'the topic just mentioned',
        'that': 'the topic just mentioned',
        'which one': 'the options compared previously',
        'both': 'both options discussed previously'
    }

    ORDINAL_MAP = {
        'first': 0, '1st': 0, 'one': 0,
        'second': 1, '2nd': 1, 'two': 1,
        'third': 2, '3rd': 2, 'three': 2,
        'fourth': 3, '4th': 3, 'four': 3,
        'fifth': 4, '5th': 4, 'five': 4,
        'former': 0, 'latter': -1, 'last': -1
    }

    CORRECTION_PATTERNS = [
        r'^(?:actually|no|wait|sorry|correction|i\s+meant|rather|instead)\b[,\s]*(?:i\s+meant\s+)?(.+)$',
        r'^(?:not\s+([a-zA-Z0-9_\-\.\s]+?)[,\s]+(?:but|use|rather|i\s+meant)\s+([a-zA-Z0-9_\-\.\s]+))$'
    ]

    TOPIC_SHIFT_INDICATORS = [
        r'^(?:by\s+the\s+way|on\s+another\s+note|switching\s+topics?|unrelated\s+question|different\s+topic|anyway)\b',
        r'^(?:what\s+is\s+the\s+weather|what\s+is\s+the\s+capital|who\s+was|who\s+is\s+the\s+current)\b'
    ]

    @classmethod
    def extract_numbered_items(cls, text: str) -> List[str]:
        """
        Extracts numbered or bulleted list items from an assistant message.
        e.g. '1. Quick sort\n2. Merge sort\n3. Heap sort' -> ['Quick sort', 'Merge sort', 'Heap sort']
        """
        items = []
        if not text:
            return items

        # Pattern 1: Numbered lines (1. ..., 2. ...)
        num_matches = re.findall(r'(?:^|\n)\s*(?:\d+[\.\)]|\-\s+)\s*([^\n]+)', text)
        if len(num_matches) >= 2:
            return [m.strip() for m in num_matches if m.strip()]

        # Pattern 2: Inline numbered list (1. Quick sort, 2. Merge sort)
        inline_matches = re.findall(r'(?:\b\d+[\.\)]\s*)([A-Za-z0-9_\-\s]+?)(?=[,\;]|\b\d+[\.\)]|$)', text)
        if len(inline_matches) >= 2:
            return [m.strip() for m in inline_matches if m.strip()]

        return items

    @classmethod
    def extract_entities_from_history(cls, history: List[Dict[str, str]]) -> Dict[str, Any]:
        """
        Extracts key entities, options, and topics discussed in recent history.
        """
        entities = {
            "last_user_query": "",
            "last_assistant_reply": "",
            "numbered_items": [],
            "compared_entities": [],
            "active_topic": ""
        }
        if not history:
            return entities

        for msg in reversed(history):
            role = msg.get("role")
            content = msg.get("content", "").strip()
            if role == "assistant" and not entities["last_assistant_reply"]:
                entities["last_assistant_reply"] = content
                entities["numbered_items"] = cls.extract_numbered_items(content)
            elif role == "user" and not entities["last_user_query"]:
                entities["last_user_query"] = content

            if entities["last_user_query"] and entities["last_assistant_reply"]:
                break

        # Check for comparison entities (e.g. 'Compare Gemini and Groq')
        last_u = entities["last_user_query"]
        comp_match = re.search(r'\b(?:compare|contrast|difference\s+between)\s+([a-zA-Z0-9_\-]+)\s+(?:and|vs|with)\s+([a-zA-Z0-9_\-]+)', last_u, re.I)
        if comp_match:
            entities["compared_entities"] = [comp_match.group(1).strip(), comp_match.group(2).strip()]

        return entities

    @classmethod
    def detect_topic_shift(cls, query: str, history: List[Dict[str, str]]) -> bool:
        """
        Returns True if the user has deliberately shifted away from the active topic.
        """
        clean = query.strip().lower()
        if any(re.search(pat, clean) for pat in cls.TOPIC_SHIFT_INDICATORS):
            return True

        if not history or len(history) < 2:
            return False

        # If user asks an independent factual lookup ("What is the capital of Japan?")
        # when previous conversation was about Python debugging
        independent_fact = bool(re.search(r'^(?:what|who|where|when)\s+(?:is|was|are)\s+(?:the\s+)?([a-zA-Z\s]+?)\??$', clean))
        if independent_fact and not any(w in clean for w in ['it', 'this', 'that', 'they', 'them', 'former', 'latter', 'again', 'previous']):
            # Verify if entities overlap
            last_msg = (history[-1].get("content") or "").lower()
            overlap = any(word in last_msg for word in clean.split() if len(word) > 4)
            if not overlap:
                return True

        return False

    @classmethod
    def resolve_context(cls, current_query: str, history: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        """
        Analyzes the current query in relation to prior conversation history.
        Returns:
        - resolved_query: augmented query with disambiguated entities/ordinals
        - constraints_delta: updated or corrected constraints
        - is_topic_shift: boolean flag
        - resolved_entities: list of referenced entities
        """
        if not history or len(history) == 0:
            return {
                "resolved_query": current_query,
                "is_topic_shift": False,
                "resolved_entities": [],
                "corrections": None,
                "context_injected": False
            }

        query_clean = current_query.strip()
        lower = query_clean.lower()
        is_shift = cls.detect_topic_shift(query_clean, history)
        if is_shift:
            return {
                "resolved_query": current_query,
                "is_topic_shift": True,
                "resolved_entities": [],
                "corrections": None,
                "context_injected": False
            }

        history_meta = cls.extract_entities_from_history(history)
        resolved_entities = []
        augmented_query = query_clean
        context_injected = False
        corrections = None

        # 1. Detect User Corrections (e.g. 'Actually, I meant Python 3.12, not 3.10')
        for pat in cls.CORRECTION_PATTERNS:
            cor_m = re.search(pat, lower)
            if cor_m:
                corrections = cor_m.group(1).strip()
                augmented_query = f"[Correction Note: User clarified: {corrections}] {current_query}"
                context_injected = True
                break

        # 2. Ordinal Resolution ('Now compare the second and third approach')
        ordinal_matches = re.findall(r'\b(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|former|latter)\b', lower)
        items = history_meta.get("numbered_items", [])
        if ordinal_matches and items:
            resolved_items = []
            for ord_word in ordinal_matches:
                idx = cls.ORDINAL_MAP.get(ord_word)
                if idx is not None and (0 <= idx < len(items) or idx == -1):
                    item_text = items[idx]
                    resolved_items.append(f"{ord_word} ({item_text})")
                    resolved_entities.append(item_text)

            if resolved_items:
                context_note = f"[Context Referents: {', '.join(resolved_items)}]"
                augmented_query = f"{context_note} {augmented_query}"
                context_injected = True

        # 3. Pronoun Resolution on Compared Entities ('Which one is better for my assistant?')
        comp_entities = history_meta.get("compared_entities", [])
        if comp_entities and ('which one' in lower or 'which is better' in lower or 'better for' in lower):
            context_note = f"[Context: Evaluating options {comp_entities[0]} vs {comp_entities[1]}]"
            augmented_query = f"{context_note} {augmented_query}"
            resolved_entities.extend(comp_entities)
            context_injected = True

        # 4. 'How to fix it' -> Resolve to last reported error/problem
        if re.search(r'\bhow\s+to\s+fix\s+it\b', lower) and history_meta.get("last_user_query"):
            last_u = history_meta["last_user_query"]
            err_m = re.search(r'\b([a-zA-Z0-9_\-]+(?:Error|Exception|bug|crash|issue))\b', last_u, re.I)
            if err_m:
                err_name = err_m.group(1)
                context_note = f"[Context: Resolving error '{err_name}']"
                augmented_query = f"{context_note} {augmented_query}"
                resolved_entities.append(err_name)
                context_injected = True

        return {
            "resolved_query": augmented_query,
            "is_topic_shift": False,
            "resolved_entities": resolved_entities,
            "corrections": corrections,
            "context_injected": context_injected
        }
