# NEXUS AI ASSISTANT — PHASE 3 | SUB-PHASE 3.4
## NON-DESTRUCTIVE DUPLICATE MEMORY HANDLING REPORT

**Document ID:** `audit_reports/phase_3/subphase_3_4/DUPLICATE_MEMORY_HANDLING.md`  
**Phase:** Phase 3 — AI Brain Improvements | Sub-Phase 3.4: Long-Term Memory & Semantic Retrieval Hardening  
**Date:** October 27, 2026  
**Status:** COMPLETE & VERIFIED  

---

### 1. Requirements & Core Principles

Sub-Phase 3.4 established strict requirements for duplicate handling:
- **No Destructive Database Cleanup:** Never run automatic batch jobs that delete stored owner records.
- **Stable Memory Identifiers:** Memory IDs (`mem_<hex12>`) must remain immutable across application restarts.
- **Prompt-Time Near-Duplicate Deduplication:** Near-duplicate memories must be filtered dynamically at retrieval time before prompt injection so the LLM context remains concise and unpolluted.
- **Preserve Source Provenance:** All distinct memory entries remain available for audit and inspection.

---

### 2. Retrieval-Time Deduplication Logic

In [`SemanticMemoryRetriever.rank_and_filter`](file:///c:/Users/balaj/Downloads/NEXUS_project/core/memory/semantic_retriever.py):
1. **Candidate Sorting:** All memories matching query relevance above threshold are sorted in descending order of their hybrid score ($S_{\text{total}}$).
2. **Pairwise Content Similarity:**
   For each candidate, the retriever computes the Jaccard similarity of its content tokens against already accepted candidates:
   $$\text{sim}(M_a, M_b) = \frac{|T(M_a) \cap T(M_b)|}{|T(M_a) \cup T(M_b)|}$$
3. **Threshold Filtering:**
   If $\text{sim} \ge 0.55$, or if both memories share identical concept clusters and $\text{sim} \ge 0.40$, the candidate is identified as a near-duplicate of a higher-ranking record.
4. **Non-Destructive Suppression:**
   The lower-ranking duplicate is omitted from the top-$K$ list injected into prompt context. The underlying record remains securely stored in `data/nexus_memory.json`.

---

### 3. Empirical Test Verification

In `tests/test_phase3_4_adversarial.py` (`test_08_nondestructive_duplicate_filtering`):
- Memory 1: *"User likes Python 3 for scripting."*
- Memory 2: *"User prefers Python 3 for all scripting."*
- Raw storage count: **2 records preserved**
- Query: *"What language do I use for scripts?"*
- Retrieved prompt count: **1 deduplicated memory returned**
- After-query raw storage count: **2 records remain fully preserved** (Zero destructive deletion).
