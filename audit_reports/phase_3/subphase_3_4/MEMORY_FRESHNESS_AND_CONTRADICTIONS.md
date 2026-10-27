# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.4
## MEMORY FRESHNESS, CONTRADICTION & OVERRIDE REPORT

**Document ID:** `audit_reports/phase_3/subphase_3_4/MEMORY_FRESHNESS_AND_CONTRADICTIONS.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.4: Long-Term Memory & Semantic Retrieval Hardening  
**Date:** October 27, 2026  
**Status:** COMPLETE & VERIFIED  

---

### 1. The Contradiction & Freshness Problem

In personal AI systems, user preferences naturally evolve:
- Earlier: *"User prefers Java for backend services"* (August 2026).
- Later: *"User prefers Python for backend services"* (October 2026).
- Current turn instruction: *"Use Java for this project"* (ad-hoc task instruction).

Prior to Sub-Phase 3.4, contradictions either resulted in silent overwriting of old data (destroying historical provenance), or both conflicting memories were injected blindly into the prompt, confusing the LLM.

---

### 2. Contradiction Architecture: [`ContradictionDetector`](file:///c:/Users/balaj/Downloads/NEXUS_project/core/memory/contradiction_detector.py)

1. **Semantic Slot Extraction:**
   Maps unstructured memory text and user queries into canonical semantic slots:
   - `code_language`: e.g., `python`, `java`, `javascript`, `typescript`, `rust`, `golang`, `c++`
   - `theme`: e.g., `dark`, `light`
   - `response_length`: e.g., `concise`, `detailed`
   - `speaking_language`: e.g., `tamil`, `english`
   - `diet`: e.g., `vegan`, `vegetarian`, `non_vegetarian`

2. **Non-Destructive Storage Retention:**
   Historical records are **never deleted or silently mutated** in the database. Both older and newer preferences remain in `data/nexus_memory.json` with distinct timestamps, provenance, and memory IDs.

3. **Current-Turn Instruction Precedence:**
   If the user's active query explicitly overrides a prior stored preference (e.g. Query: *"Use Java for this project"* when stored preference is Python), the system:
   - Identifies the slot collision.
   - Detects explicit directive markers (`use`, `write in`, `switch to`, `for this`).
   - Annotates the prompt context with an explainable override note:
     `[Active instruction overrides stored preference (python -> java) for this turn]`
   - Ensures current explicit user intent strictly outranks older memories without mutating storage.

4. **Pairwise Conflict Flagging:**
   When multiple memories on the same slot are retrieved:
   - Evaluates timestamps.
   - Retains the fresher memory as active.
   - Appends an explanatory note to older records:
     `[Note: Older preference superseded by more recent record]`
