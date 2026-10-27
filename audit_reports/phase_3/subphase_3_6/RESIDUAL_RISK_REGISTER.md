# Sub-Phase 3.6: Residual Risk Register & Operational Mitigations

## 1. Overview
In accordance with professional engineering standards, this register identifies residual operational risks, evaluates their severity and likelihood, and documents active runtime mitigations and monitoring strategies.

## 2. Residual Risk Assessment Table

| Risk ID | Description | Severity | Likelihood | Active Mitigation | Residual Impact |
|---|---|---|---|---|---|
| **RR-3.6-01** | Upstream Search Provider Quota Exhaustion | Medium | Low | `MultiProviderSearch` automatically falls back across Tavily, SearXNG, and internal caches. Circuit breakers prevent cascading retries. | Low |
| **RR-3.6-02** | Extreme Conversation Context Lengths (>100k tokens) | Low | Low | `ContextBudgetManager` dynamically allocates tokens across system prompt, memory, research, and rolling chat turns, trimming oldest turns safely. | Negligible |
| **RR-3.6-03** | Novel Regional Slang Outside Concept Clusters | Low | Medium | Lexical overlap and Brain Manager fallback handle queries gracefully; system provides clear, humble clarification rather than hallucinating. | Low |
| **RR-3.6-04** | Web Source Format Variance Breaking Date Parsers | Low | Low | `SourceQualityScorer` explicitly marks unparsed dates as `UNKNOWN` (`is_undated=True`), refusing to guess or hallucinate publication years. | Negligible |
| **RR-3.6-05** | Operating System Network Suspension During Idle Sleep | Low | Low | Playwright test suites utilize fast mock routes for auxiliary APIs and `domcontentloaded` navigation, completing in <50s before OS sleep triggers. | Negligible |

## 3. Maintenance & Monitoring Guidelines
- Monitor daily API quotas for upstream LLM and search providers.
- Periodically review `data/nexus_memory.json` backup archives (`backups/`).
- Enforce clean test isolation on all future regression runs.
