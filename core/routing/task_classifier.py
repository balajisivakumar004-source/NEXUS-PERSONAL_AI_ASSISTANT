import re
from typing import Dict, Any, List, Optional, Tuple


class TaskClassifier:
    """
    Classifies requests into standard NEXUS task types and determines required capabilities.
    Task Types:
    - GENERAL_CHAT
    - CURRENT_INFORMATION
    - RESEARCH
    - CODING
    - REASONING
    - VISION
    - SUMMARIZATION
    - TRANSLATION
    - CREATIVE
    - SIMPLE_COMMAND
    - PHONE_ACTION
    - OFFLINE_TASK
    """

    CODING_KEYWORDS = [
        "code", "python", "javascript", "typescript", "flutter", "dart", "java", "c++", "c#",
        "sql", "function", "class", "algorithm", "debug", "refactor", "regex", "api endpoint",
        "html", "css", "git", "syntax error", "stack trace", "exception", "write a script", "write a function"
    ]

    REASONING_KEYWORDS = [
        "why", "solve", "step by step", "calculate", "math", "logical", "proof",
        "compare and contrast", "evaluate", "derivation", "explain deeply", "puzzle", "riddle"
    ]

    CREATIVE_KEYWORDS = [
        "story", "poem", "essay", "song", "lyrics", "script for", "compose", "write a letter", "creative"
    ]

    TRANSLATION_KEYWORDS = [
        "translate", "in spanish", "in french", "in tamil", "in hindi", "in german", "in japanese",
        "how do you say", "meaning of word", "tamil translation"
    ]

    SUMMARIZATION_KEYWORDS = [
        "summarize", "summary", "tldr", "tl;dr", "key takeaways", "bullet points of", "briefly summarize"
    ]

    PHONE_ACTION_KEYWORDS = [
        "open app", "open the", "open camera", "open youtube", "open settings", "open whatsapp", "open spotify",
        "launch app", "launch ", "call ", "send message", "send sms", "set alarm", "set timer",
        "take photo", "turn on flashlight", "turn off flashlight", "toggle wifi", "turn on bluetooth"
    ]

    @classmethod
    def classify(
        cls,
        user_text: str,
        history: Optional[List[Dict[str, str]]] = None,
        has_image: bool = False,
        is_offline: bool = False
    ) -> Tuple[str, List[str], str]:
        """
        Returns: (task_type, required_capabilities, speed_priority)
        Speed priorities: 'FAST', 'STANDARD', 'THOROUGH'
        """
        if not user_text and not has_image:
            return "GENERAL_CHAT", ["chat"], "FAST"

        lower = (user_text or "").lower().strip()

        # 1. Offline Mode Override
        if is_offline:
            return "OFFLINE_TASK", ["offline"], "STANDARD"

        # 2. Vision Task
        if has_image:
            return "VISION", ["chat", "vision"], "STANDARD"

        # 3. Phone Action / Device Command
        if any(lower.startswith(pa) or f" {pa} " in f" {lower} " for pa in cls.PHONE_ACTION_KEYWORDS):
            return "PHONE_ACTION", ["tools", "fast"], "FAST"

        # 4. Simple Short Commands / Greetings
        if len(lower.split()) <= 3 and any(w in lower for w in ["hi", "hello", "hey", "sup", "thanks", "ok", "okay", "bye", "good morning", "good night"]):
            return "GENERAL_CHAT", ["chat", "fast"], "FAST"

        # 5. Current Information / Live Web Queries
        from core.research.query_optimizer import QueryOptimizer
        if QueryOptimizer.is_freshness_required(user_text, history=history):
            return "CURRENT_INFORMATION", ["chat", "reasoning"], "STANDARD"

        # 6. Deep Research
        if any(w in lower for w in ["deep research", "full research", "comprehensive analysis", "investigate", "market study"]):
            return "RESEARCH", ["reasoning", "summarization"], "THOROUGH"

        # 7. Coding Task
        if any(w in lower for w in cls.CODING_KEYWORDS) or "```" in user_text or re.search(r'\b(def|class|import|function|const|let|var|return)\s+\w+', user_text):
            return "CODING", ["coding", "reasoning"], "STANDARD"

        # 8. Translation
        if any(w in lower for w in cls.TRANSLATION_KEYWORDS):
            return "TRANSLATION", ["translation", "fast"], "FAST"

        # 9. Summarization
        if any(w in lower for w in cls.SUMMARIZATION_KEYWORDS):
            return "SUMMARIZATION", ["summarization", "fast"], "STANDARD"

        # 10. Creative Writing
        if any(w in lower for w in cls.CREATIVE_KEYWORDS):
            return "CREATIVE", ["creative", "chat"], "STANDARD"

        # 11. Complex Reasoning
        if any(w in lower for w in cls.REASONING_KEYWORDS) or len(lower.split()) > 40:
            return "REASONING", ["reasoning", "chat"], "THOROUGH"

        # 12. Default General Chat
        return "GENERAL_CHAT", ["chat"], "STANDARD"
