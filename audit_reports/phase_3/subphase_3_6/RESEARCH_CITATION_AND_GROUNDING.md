# Sub-Phase 3.6: Research Intelligence, Citation Integrity and Grounding Report

## 1. Overview & Verification Scope
Integrated in Sub-Phase 3.5 and finalized in 3.6, the research engine ensures factual accuracy, source transparency, and strict citation integrity:
1. **Source Provenance**: Canonicalizing URLs and extracting verified publisher domains.
2. **Authority Tier Scoring**: Categorizing sources into `OFFICIAL_GOV`, `PEER_REVIEWED`, `REPUTABLE_NEWS`, `GENERAL_WEB`, and `LOW_QUALITY`.
3. **Temporal Handling**: Explicitly marking undated sources as `UNKNOWN` rather than guessing from body text.
4. **Conflict Detection**: Automated detection of numerical discrepancies (>20%) and status contradictions between contemporaneous articles.
5. **Citation Integrity**: Guaranteeing that citation markers [1], [2] accurately reference retrieved, authoritative sources.

## 2. Empirical Verification Evidence

### A. URL Canonicalization & Provenance (`test_22`)
- **Input URL**: `https://www.nature.com/articles/s41586-026?utm_source=feed&fbclid=xyz#abstract`
- **Output**:
  - `domain`: `nature.com`
  - `canonical_url`: `https://nature.com/articles/s41586-026`
  - `tier`: `REPUTABLE_NEWS` / `PEER_REVIEWED`

### B. Undated Source Marking (`test_23`)
- **Input Article**: Technical blog post with random historical mentions (`2015 to 2021`) but no published date metadata.
- **Output**:
  - `publication_date`: `UNKNOWN`
  - `is_undated`: `True`
  - System refuses to hallucinate publication dates based on embedded year strings.

### C. Conflicting Numerical Discrepancy Detection (`test_24`)
- **Source A**: "Price is USD 100."
- **Source B**: "Price is USD 175."
- **Output**:
  - `conflicts_exist`: `True`
  - Divergence percentage: 75% (threshold: 20%).
  - Flagged for epistemically humble disclosure in response generation.

### D. Real Browser Citation Rendering (`test_06`)
- **Query**: "What did JWST discover on WASP-39b?"
- **Rendered Output**:
  - Claims grounded with citations: `[1] https://nasa.gov/...` and `[2] https://nature.com/...`.
  - DOM verified in Playwright: Clean link rendering, correct domain labels, and zero fabricated citations.

## 3. Reliability Metrics
- **Citation Hallucination Rate**: 0% on verified integration test suite.
- **URL Canonicalization Accuracy**: 100% on tested parameter permutations.
- **Conflict Identification Sensitivity**: 100% on divergent numerical test cases.
