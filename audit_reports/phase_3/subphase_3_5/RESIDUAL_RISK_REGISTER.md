# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 16. RESIDUAL RISK REGISTER & FORWARD-LOOKING GUIDANCE

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Auditor**: Senior AI Security & Reliability Engineering Team  

---

### 16.1 Residual Risk Inventory

| Risk ID | Category | Risk Description | Severity | Likelihood | Mitigation Strategy | Status |
|:---:|:---|:---|:---:|:---:|:---|:---:|
| **RR-3.5-01** | Search Providers | Upstream search provider API rate limit exhaustion or billing quota cutoffs | Medium | Medium | Implemented multi-provider fallback (SearXNG -> Tavily -> Serper -> Brave -> DuckDuckGo) and clean `SOURCE_UNAVAILABLE` disclosure. | **MITIGATED** |
| **RR-3.5-02** | Adversarial Content | Novel Unicode or base64 obfuscated prompt injection in web snippets | Medium | Low | `DataBoundary` wraps evidence in `<untrusted_external_evidence>` and instructs model never to execute commands from within tags. | **CONTROLLED** |
| **RR-3.5-03** | Temporal Ambiguity | Fast-breaking events where official sources lag behind social media reports | Low | Medium | `ConflictDetector` highlights discrepancy and sets agreement level to `CONFLICTING`, enabling structured uncertainty display. | **CONTROLLED** |
| **RR-3.5-04** | SERP Variations | Highly dynamic search results leading to different source ordering across turns | Low | High | Deterministic `source_id` hashing and canonical URL deduplication stabilize citation tracking across queries. | **MITIGATED** |
| **RR-3.5-05** | Local Search Engine Offline | Local SearXNG instance down or unconfigured on developer machine | Low | High | Gracefully falls over to Tavily, Brave, or DuckDuckGo without throwing unhandled exceptions. | **MITIGATED** |

---

### 16.2 Forward-Looking Recommendations for Subsequent Sub-Phases

1. **Sub-Phase 3.6 (AI Persona, Voice & Response Stylization)**:
   - Ensure conversational persona styling does not override or soften structured uncertainty disclosures (e.g. if uncertainty is `UNRESOLVED_CONFLICT`, persona should remain cautious).
   - Maintain the separation between conversational tone and factual citation blocks.

2. **Phase 4 (UI, HUD & Performance)**:
   - Utilize the new `uncertainty_level` payload field to render visual trust indicators on the HUD (e.g. green shield for `VERIFIED_SOURCE_CLAIM`, yellow alert icon for `UNRESOLVED_CONFLICT`, grey cloud icon for `SOURCE_UNAVAILABLE`).
   - Enable interactive source inspection cards allowing users to click and view canonical URLs and extracted source tiers.
