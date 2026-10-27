import math
from typing import Dict, Any, Optional, List


class ContextBudgetManager:
    """
    Dynamic context-window budgeting and conversation assembly.
    Respects each AI model's context capacity, reserves output capacity,
    protects system instructions and the current user request, and dynamically
    allocates remaining headroom for historical dialogue turns.
    """

    MODEL_CONTEXT_LIMITS: Dict[str, int] = {
        # Google Gemini
        "gemini-flash-lite-latest": 1000000,
        "gemini-flash-latest": 1000000,
        "gemini-2.0-flash": 1000000,
        "gemini-1.5-flash": 1000000,
        "gemini-1.5-pro": 2000000,
        "gemini": 1000000,
        
        # NVIDIA NIM
        "meta/llama-3.1-70b-instruct": 128000,
        "meta/llama-3.3-70b-instruct": 128000,
        "mistralai/mixtral-8x22b-instruct": 64000,
        "nvidia": 128000,
        
        # Groq Cloud
        "llama-3.3-70b-versatile": 128000,
        "mixtral-8x7b-32768": 32768,
        "groq": 128000,
        
        # OpenRouter
        "anthropic/claude-3.5-sonnet": 200000,
        "deepseek/deepseek-chat": 64000,
        "openrouter": 64000,
        
        # Ollama (Local)
        "llama3:8b": 8192,
        "mistral:latest": 8192,
        "phi3:mini": 4096,
        "ollama": 8192,
        
        # Default conservative fallback
        "default": 8192
    }

    @classmethod
    def get_context_limit(cls, provider: Optional[str] = None, model: Optional[str] = None) -> int:
        """
        Returns the maximum supported token window for a model or provider.
        """
        if model:
            clean_m = model.strip().lower()
            if clean_m in cls.MODEL_CONTEXT_LIMITS:
                return cls.MODEL_CONTEXT_LIMITS[clean_m]
            for k, limit in cls.MODEL_CONTEXT_LIMITS.items():
                if k in clean_m:
                    return limit

        if provider:
            clean_p = provider.strip().lower()
            if clean_p in cls.MODEL_CONTEXT_LIMITS:
                return cls.MODEL_CONTEXT_LIMITS[clean_p]

        return cls.MODEL_CONTEXT_LIMITS["default"]

    @classmethod
    def estimate_tokens(cls, text: Optional[str]) -> int:
        """
        Calculates a conservative token estimate using standard character/word heuristics
        with a 1.25x safety factor to prevent context-window overflow.
        """
        if not text or not isinstance(text, str):
            return 0
        raw_length = len(text.strip())
        if raw_length == 0:
            return 0
        # ~4 characters per token in English prose/code with 25% safety overhead
        return max(1, math.ceil((raw_length / 4.0) * 1.25))

    @classmethod
    def assemble_context(
        cls,
        messages: List[Dict[str, str]],
        system_instruction: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        max_output_tokens: int = 512,
        memory_context: Optional[str] = None,
        research_context: Optional[str] = None,
        safety_reserve_tokens: int = 256
    ) -> Dict[str, Any]:
        """
        Assembles a token-budgeted message array respecting model limits:
        1. Always preserves System / Developer instructions.
        2. Always preserves Long-Term Memory and Grounded Research evidence.
        3. Always preserves the current User prompt (last user turn).
        4. Dynamically includes recent conversation history backwards until budget is exhausted.
        """
        context_limit = cls.get_context_limit(provider=provider, model=model)
        
        # Build comprehensive system instruction
        sys_blocks = []
        if system_instruction and system_instruction.strip():
            sys_blocks.append(system_instruction.strip())
        if memory_context and memory_context.strip():
            sys_blocks.append(f"[LONG-TERM USER PREFERENCES]\n{memory_context.strip()}")
        if research_context and research_context.strip():
            sys_blocks.append(f"[GROUNDED EVIDENCE]\n{research_context.strip()}")
        full_system_text = "\n\n".join(sys_blocks) if sys_blocks else ""

        sys_tokens = cls.estimate_tokens(full_system_text)
        output_reserve = max(256, max_output_tokens)
        fixed_overhead = sys_tokens + output_reserve + safety_reserve_tokens
        
        available_budget = max(512, context_limit - fixed_overhead)

        if not messages:
            return {
                "messages": [],
                "system_instruction": full_system_text,
                "estimated_total_tokens": sys_tokens + output_reserve,
                "context_limit": context_limit,
                "history_turns_included": 0,
                "history_turns_pruned": 0,
                "is_truncated": False
            }

        # Identify current user request (last user message)
        last_user_idx = None
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "user":
                last_user_idx = i
                break

        if last_user_idx is None:
            last_user_turn = messages[-1]
            history = messages[:-1]
        else:
            last_user_turn = messages[last_user_idx]
            history = [m for idx, m in enumerate(messages) if idx != last_user_idx]

        user_content = last_user_turn.get("content", "")
        user_tokens = cls.estimate_tokens(user_content)

        # Check if user message alone consumes or exceeds the entire budget
        if user_tokens > available_budget:
            # User message is massive; check if it exceeds context limit entirely
            if user_tokens + fixed_overhead > context_limit:
                # Truncate user message safely with boundary notice
                max_user_chars = int((available_budget / 1.25) * 4)
                truncated_user_content = user_content[:max_user_chars] + "\n\n[Warning: Input exceeded model context budget and was safely bounded.]"
                last_user_turn = {"role": "user", "content": truncated_user_content}
                user_tokens = cls.estimate_tokens(truncated_user_content)

        remaining_history_budget = max(0, available_budget - user_tokens)

        # Traverse historical messages backward
        included_history = []
        accumulated_history_tokens = 0
        pruned_turns = 0

        for msg in reversed(history):
            role = msg.get("role", "")
            content = msg.get("content", "")
            if not content or role == "system":
                continue

            msg_tokens = cls.estimate_tokens(content)
            if accumulated_history_tokens + msg_tokens <= remaining_history_budget:
                included_history.insert(0, msg)
                accumulated_history_tokens += msg_tokens
            else:
                pruned_turns += 1

        assembled_messages = included_history + [last_user_turn]
        total_estimated = sys_tokens + accumulated_history_tokens + user_tokens + output_reserve

        return {
            "messages": assembled_messages,
            "system_instruction": full_system_text,
            "estimated_total_tokens": total_estimated,
            "context_limit": context_limit,
            "history_turns_included": len(included_history),
            "history_turns_pruned": pruned_turns,
            "is_truncated": pruned_turns > 0
        }


# Global singleton
context_budget_manager = ContextBudgetManager()
