# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 6. CONFLICTING SOURCE DETECTION & TEMPORAL PROGRESSION

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Target Component**: `core/research/conflict_detector.py`  

---

### 6.1 Problem Analysis

In real-world web research, sources often present conflicting facts:
- **Numerical Discrepancies**: Different outlets report widely diverging prices, damages, counts, or statistics.
- **Date Mismatches**: Sources claim different release dates, launch windows, or event dates.
- **Status Contradictions**: Sources report conflicting statuses (e.g. "approved" vs "rejected", "alive" vs "deceased", "won" vs "lost").

However, naive conflict detectors frequently flag two false alarms:
1. **Temporal Progression**: When an older report (e.g. 2024 tariff = $50) is superseded by a newer report (e.g. 2026 tariff = $75). This is evolutionary change over time, not a contradiction.
2. **Non-Conflicting Paraphrasing**: When different outlets express the same core fact using synonyms (e.g. "NEXUS launched in 2025" vs "NEXUS was introduced in 2025").

### 6.2 Conflict Detection Engine Implementation

`ConflictDetector` was upgraded with multi-attribute extraction and heuristic differentiation:

#### A. Status Contradiction Analysis
Maintains opposing state sets:
```python
CONTRADICTION_PAIRS = [
    ({"approved", "passed", "authorized", "permitted", "allowed"},
     {"rejected", "denied", "disapproved", "banned", "prohibited"}),
    ({"won", "victorious", "champion"}, {"lost", "defeated", "runner-up"}),
    ({"alive", "survived", "living"}, {"dead", "deceased", "died", "killed"}),
    ({"canceled", "cancelled", "scrapped"}, {"active", "ongoing", "confirmed", "scheduled"}),
    ({"guilty", "convicted"}, {"acquitted", "not guilty", "innocent"}),
    ({"released", "launched", "available"}, {"delayed", "postponed", "unreleased"})
]
```
If two contemporaneous sources exhibit opposing status words regarding the topic, a `STATUS_CONTRADICTION` is flagged.

#### B. Numerical Discrepancy Detection
Extracts numeric quantities with context (currency prefixes `$, €, £, ₹, USD, INR`, percentage signs, or words `price, cost, revenue, sales`).
For contemporaneous sources discussing the same metric, if the relative difference exceeds 20%:
$$\text{Relative Discrepancy} = \frac{|V_1 - V_2|}{\max(V_1, V_2)} > 0.20$$
a `NUMERICAL_DISCREPANCY` is recorded.

#### C. Date Mismatch Detection
Extracts explicit month/year or ISO date mentions. If contemporaneous sources declare disjoint months or dates for the same event, a `DATE_MISMATCH` is recorded.

#### D. Temporal Progression Guard
If sources differ in verified publication years by $\ge 2$ years (e.g. 2024 vs 2026), the system applies **Date Precedence**:
- `conflicts_exist = False`
- `temporal_progression_detected = True`
- Notes: *"Sources reference both recent (2026) and older (2024) dates. Prioritizing 2026 data as temporal progression."*

### 6.3 Agreement Level Output

When analysis finishes, `ConflictDetector.analyze_claims()` produces:
```python
{
    "conflicts_exist": bool,
    "agreement_level": "HIGH" | "MEDIUM" | "LOW" | "CONFLICTING" | "SINGLE_SOURCE" | "NO_SOURCES",
    "unique_sources_count": int,
    "verified_claims": list,
    "conflicts": list,
    "temporal_progression_detected": bool,
    "conflict_notes": str
}
```

### 6.4 Verification Evidence

- **Adversarial Test 15**: USD 100 vs USD 160 triggered `conflicts_exist=True` and `agreement_level="CONFLICTING"`.
- **Adversarial Test 16**: March 2026 vs November 2026 release dates triggered `DATE_MISMATCH`.
- **Adversarial Test 17**: "approved" vs "rejected" merger update triggered `STATUS_CONTRADICTION`.
- **Adversarial Test 18**: 2024 vs 2026 reports triggered temporal progression without false alarm.
- **Adversarial Test 19**: "launched" vs "introduced" paraphrase triggered no conflict.
- **Adversarial Test 20**: Single source returned `SINGLE_SOURCE` agreement level.
