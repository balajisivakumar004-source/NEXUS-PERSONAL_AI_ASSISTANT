import re
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple


class ContradictionDetector:
    """
    Detects and manages contradictions, stale preferences, and current-turn overrides
    within NEXUS long-term memory.
    
    Guarantees:
    - Never deletes or silently mutates stored memories.
    - Explicit user turn instructions outrank prior stored memories.
    - Differentiates current-turn corrections, project-specific preferences, and persistent preferences.
    - Provides explainable, reversible conflict annotations for prompt context.
    """

    SLOT_DEFINITIONS: Dict[str, Dict[str, Any]] = {
        "code_language": {
            "patterns": [
                r'\b(python(?:3)?|golang|rust|javascript|typescript|java|c\+\+|c#|ruby|php|kotlin|swift)\b'
            ],
            "values": {
                "python": ["python", "python3", "py"],
                "java": ["java"],
                "javascript": ["javascript", "js", "node"],
                "typescript": ["typescript", "ts"],
                "rust": ["rust"],
                "c++": ["c++", "cpp"],
                "golang": ["go", "golang"]
            }
        },
        "theme": {
            "patterns": [
                r'\b(dark\s+mode|light\s+mode|dark\s+theme|light\s+theme|dark|light)\b'
            ],
            "values": {
                "dark": ["dark", "dark mode", "dark theme"],
                "light": ["light", "light mode", "light theme"]
            }
        },
        "response_length": {
            "patterns": [
                r'\b(concise|brief|short|detailed|in-depth|exhaustive|bullet\s+points|comprehensive)\b'
            ],
            "values": {
                "concise": ["concise", "brief", "short", "compact", "quick"],
                "detailed": ["detailed", "in-depth", "exhaustive", "comprehensive", "long"]
            }
        },
        "speaking_language": {
            "patterns": [
                r'\b(tamil|tanglish|tamizh|english|hindi|spanish|french|german)\b'
            ],
            "values": {
                "tamil": ["tamil", "tamizh", "tanglish"],
                "english": ["english"]
            }
        },
        "diet": {
            "patterns": [
                r'\b(vegan|vegetarian|non-vegetarian|keto|dairy-free|gluten-free)\b'
            ],
            "values": {
                "vegan": ["vegan"],
                "vegetarian": ["vegetarian"],
                "non_vegetarian": ["non-vegetarian", "meat"]
            }
        }
    }

    @classmethod
    def identify_slot(cls, text: str) -> Optional[Tuple[str, str]]:
        """
        Extracts semantic (slot_name, canonical_value) from text if recognized.
        e.g. 'User prefers Python' -> ('code_language', 'python')
        """
        if not text:
            return None
        lower = text.lower().strip()
        for slot, defn in cls.SLOT_DEFINITIONS.items():
            for pat in defn["patterns"]:
                m = re.search(pat, lower)
                if m:
                    matched_term = m.group(1).lower()
                    for canon, aliases in defn["values"].items():
                        if matched_term in aliases:
                            return slot, canon
        return None

    @classmethod
    def detect_instruction_override(cls, current_query: str, stored_memory: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Checks if the current user request explicitly overrides a stored memory.
        e.g. Memory: 'prefers Java' vs Query: 'Use Python for this project'
        Returns override metadata dict if an override is detected, None otherwise.
        """
        mem_text = f"{stored_memory.get('key', '')} {stored_memory.get('content', '')}".strip()
        mem_slot = cls.identify_slot(mem_text)
        if not mem_slot:
            return None

        slot_name, mem_val = mem_slot

        # Check if current query targets the same slot with a different value
        query_slot = cls.identify_slot(current_query)
        if not query_slot:
            return None

        q_slot_name, q_val = query_slot
        if slot_name == q_slot_name and mem_val != q_val:
            # Explicit instruction markers in query
            is_explicit = bool(re.search(
                r'\b(?:use|write\s+(?:in|using)|switch\s+to|change\s+to|actually|prefer|for\s+this|in)\b',
                current_query,
                re.IGNORECASE
            ))
            return {
                "slot": slot_name,
                "stored_value": mem_val,
                "current_value": q_val,
                "is_explicit_override": is_explicit,
                "resolution": "current_instruction_precedence",
                "annotation": f"[Active instruction overrides stored preference ({mem_val} -> {q_val}) for this turn]"
            }

        return None

    @classmethod
    def detect_memory_conflicts(cls, memories: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Scans a list of memories for pairwise contradictions on the same semantic slot.
        Does not mutate memories. Returns list of conflict descriptors.
        """
        conflicts = []
        slot_map: Dict[str, List[Dict[str, Any]]] = {}

        for m in memories:
            text = f"{m.get('key', '')} {m.get('content', '')}"
            slot_info = cls.identify_slot(text)
            if slot_info:
                slot, canon_val = slot_info
                if slot not in slot_map:
                    slot_map[slot] = []
                slot_map[slot].append({
                    "memory": m,
                    "slot": slot,
                    "value": canon_val,
                    "timestamp": m.get("updated_at") or m.get("created_at") or ""
                })

        for slot, entries in slot_map.items():
            if len(entries) > 1:
                # Group by value
                distinct_vals = set(e["value"] for e in entries)
                if len(distinct_vals) > 1:
                    # Contradiction detected
                    # Sort by timestamp descending (newest first)
                    sorted_entries = sorted(entries, key=lambda x: str(x["timestamp"]), reverse=True)
                    newest = sorted_entries[0]
                    older = sorted_entries[1:]
                    conflicts.append({
                        "slot": slot,
                        "active_memory_id": newest["memory"].get("memory_id"),
                        "active_value": newest["value"],
                        "superseded_records": [
                            {
                                "memory_id": old["memory"].get("memory_id"),
                                "value": old["value"],
                                "timestamp": old["timestamp"]
                            }
                            for old in older if old["value"] != newest["value"]
                        ],
                        "has_conflict": True,
                        "resolution": "prefer_newest_timestamp"
                    })

        return conflicts
