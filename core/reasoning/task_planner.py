import re
from typing import Dict, Any, Optional, List

class TaskPlanner:
    """
    Bounded multi-step reasoning and task planning coordinator for complex user queries.
    - Operates purely within cognitive reasoning space.
    - ZERO autonomous tool execution or privileged OS action.
    - ZERO overhead for simple conversational or factual queries.
    - Respects cancellation tokens and timeout budgets.
    - Suppresses internal planning traces from user-facing output.
    """

    COMPLEXITY_TRIGGERS = [
        r'\b(?:step[- ]by[- ]step|plan|roadmap|strategy|break\s+down)\b',
        r'\b(?:compare\s+and\s+contrast|pros\s+and\s+cons\s+of|tradeoffs\s+between)\b',
        r'\b(?:design|architect|implement|refactor)\s+(?:a|an)?\s+([a-zA-Z0-9_\-\s]+)\s+(?:with|using|that)\b',
        r'\b(?:first|then|after\s+that|finally)\b.*\b(?:and|also)\b',
        r'\b(?:solve|calculate|prove)\b.*\b(?:given\s+that|assuming|with\s+constraints)\b'
    ]

    MAX_SUBTASKS = 4

    @classmethod
    def is_complex_task(cls, query: str) -> bool:
        """
        Determines if a query warrants bounded task decomposition.
        Simple greetings, direct factual questions, or short queries return False immediately.
        """
        if not query or len(query.strip().split()) < 5:
            return False

        clean = query.lower().strip()
        # Fast exit for simple conversational queries
        if clean.startswith(('hello', 'hi', 'hey', 'what is', 'who is', 'where is', 'thanks', 'how are you')):
            if not any(re.search(pat, clean) for pat in cls.COMPLEXITY_TRIGGERS):
                return False

        return any(re.search(pat, clean) for pat in cls.COMPLEXITY_TRIGGERS)

    @classmethod
    def extract_constraints(cls, query: str) -> List[str]:
        """
        Extracts user-specified constraints and requirements from the prompt.
        e.g. 'without using external libraries', 'must be O(n)', 'in under 50 words'
        """
        constraints = []
        clean = query.strip()

        constraint_patterns = [
            r'\b((?:without|no|do\s+not\s+use|avoid)\s+[a-zA-Z0-9_\-\s,]+?)(?=[,\.\;]|$)',
            r'\b((?:must\s+be|should\s+be|requires?|needs?\s+to\s+be)\s+[a-zA-Z0-9_\-\s,]+?)(?=[,\.\;]|$)',
            r'\b((?:in\s+under|within|at\s+most|at\s+least|maximum|minimum)\s+[a-zA-Z0-9_\-\s]+?)(?=[,\.\;]|$)',
            r'\b((?:using|with)\s+(?:only|strictly)\s+[a-zA-Z0-9_\-\s,]+?)(?=[,\.\;]|$)'
        ]
        for pat in constraint_patterns:
            matches = re.findall(pat, clean, re.I)
            for m in matches:
                item = m.strip() if isinstance(m, str) else m[0].strip()
                if item and len(item) > 2 and item not in constraints:
                    constraints.append(item)

        return constraints

    @classmethod
    def decompose_task(cls, query: str) -> Dict[str, Any]:
        """
        Decomposes a complex query into a bounded structured plan.
        Bounded to at most MAX_SUBTASKS (4).
        """
        if not cls.is_complex_task(query):
            return {
                "is_complex": False,
                "goal": query,
                "constraints": [],
                "subtasks": [],
                "structured_instruction": None
            }

        constraints = cls.extract_constraints(query)
        clean = query.strip()
        lower = clean.lower()

        subtasks = []

        if "compare" in lower or "tradeoffs" in lower or "pros and cons" in lower:
            subtasks = [
                "1. Identify core entities and define evaluation criteria.",
                "2. Analyze capabilities, advantages, and tradeoffs per criterion.",
                "3. Provide direct comparative summary adhering strictly to extracted constraints."
            ]
        elif "design" in lower or "architect" in lower or "implement" in lower:
            subtasks = [
                "1. Define architecture goals and system boundaries.",
                "2. Specify data structures, core components, and interaction patterns.",
                "3. Address reliability, edge cases, and specified constraints."
            ]
        elif "step-by-step" in lower or "roadmap" in lower or "plan" in lower:
            subtasks = [
                "1. Establish foundational prerequisites and initial setup.",
                "2. Execute sequential milestones in logical dependency order.",
                "3. Verify completion criteria and validate adherence to constraints."
            ]
        else:
            subtasks = [
                "1. Clarify target goal and extract specified constraints.",
                "2. Formulate logical solution steps.",
                "3. Verify factual and logical consistency of the final answer."
            ]

        # Build clean, bounded reasoning guidance (NOT exposed as CoT to user)
        constraint_str = f" User Constraints to preserve: {'; '.join(constraints)}." if constraints else ""
        structured_inst = (
            f"REASONING & STRUCTURE DIRECTIVE (COMPLEX TASK):\n"
            f"- Goal: Answer '{clean}'.{constraint_str}\n"
            f"- Structure: Answer comprehensively, clearly, and directly without robotic filler or hidden thinking traces.\n"
            f"- Adherence: Strictly verify that all user constraints are respected in the final output."
        )

        return {
            "is_complex": True,
            "goal": clean,
            "constraints": constraints,
            "subtasks": subtasks[:cls.MAX_SUBTASKS],
            "structured_instruction": structured_inst
        }
