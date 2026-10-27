# NEXUS AI ASSISTANT — SUB-PHASE 3.5 AUDIT REPORT
## 4. SOURCE PROVENANCE EXTRACTION, CANONICALIZATION & RANKING

**Date**: October 27, 2026  
**Sub-Phase**: 3.5 — AI Research Intelligence, Source Verification, Citation Integrity & Prompt-Injection Hardening  
**Target Component**: `core/research/source_scorer.py`  

---

### 4.1 Overview & Architecture

Source provenance is the foundation of factual verification. Without deterministic provenance extraction, search results risk being credited to tracking wrappers, redirect pages, or misidentified domains.

Sub-Phase 3.5 introduced `SourceQualityScorer.extract_provenance()`, which normalizes and extracts:
- `source_id`: Deterministic, immutable hash `src_<sha256[:8]>` derived from the canonical URL.
- `canonical_url`: Normalized URL stripped of session tracking parameters (`utm_*`, `ref`, `fbclid`), fragment anchors (`#...`), protocol variations, and redundant trailing slashes.
- `domain`: Clean top-level host name without `www.` prefix.
- `tier`: Domain authority classification based on established institutional hierarchies.
- `publication_date`: Verified publication date extracted from metadata or URL date slugs (`/2026/03/`). If missing, strictly marked as `"UNKNOWN"`.
- `event_dates`: Years and dates mentioned in the body/title text, preventing conflation with the article publication date.
- `dedup_key`: Normalized domain and path used for duplicate suppression.

### 4.2 Domain Authority Tiers

NEXUS assigns domain tiers using a strict precedence rule:

```
OFFICIAL_GOV (Weight: 1.00)
    ↳ Official government portals (.gov, .gov.in, .nic.in, pib.gov.in, whitehouse.gov, isro.gov.in)
INSTITUTIONAL (Weight: 0.95)
    ↳ Universities, research centers, standards bodies (.edu, who.int, nasa.gov, un.org, w3.org, nih.gov)
PRIMARY (Weight: 0.90)
    ↳ Official company/product documentation (docs.python.org, developer.apple.com, github.com, flutter.dev)
REPUTABLE_NEWS (Weight: 0.85)
    ↳ Authoritative journalism (reuters.com, apnews.com, bbc.com, thehindu.com, nature.com, arxiv.org)
WIKIPEDIA (Weight: 0.72)
    ↳ General encyclopedia references (wikipedia.org)
GENERAL (Weight: 0.55)
    ↳ Standard indexed web pages with adequate content length
LOW_QUALITY (Weight: 0.00 / Filtered)
    ↳ Clickbait, coupon aggregators, piracy portals, and generic search engines
```

### 4.3 Search Engine & Navigation Filter

To prevent citing search engine result pages (SERPs) or navigation redirect links as authoritative sources, `SourceQualityScorer.is_search_engine_url()` filters out queries, category hubs, and search engines:
- DuckDuckGo (`duckduckgo.com`)
- Google (`google.com`, `search.google.com`)
- Bing (`bing.com`)
- Brave Search (`search.brave.com`)
- Yahoo (`search.yahoo.com`)
- URLs with `/search`, `/results`, `/l/` path segments

### 4.4 Date Separation: Publication Date vs Event Dates

Prior to Sub-Phase 3.5, search scorers frequently extracted any 4-digit year in the snippet text as the publication year. This created a critical vulnerability where an article published in 2026 analyzing a 2018 event was classified as a 2018 publication, or an undated opinion blog mentioning 2026 predictions was treated as an authoritative 2026 article.

Under Sub-Phase 3.5:
1. `extract_published_year(item)` strictly examines:
   - Direct item metadata (`published_at`, `date`, `published_date`).
   - Explicit URL date slugs (`/2026/03/`, `/2025-10/`).
2. Text body years are collected into `event_dates: List[int]`.
3. Sources lacking explicit publication metadata are flagged:
   `publication_date = "UNKNOWN"` and `is_undated = True`.

### 4.5 Validation Metrics

- **Adversarial Test 09**: Canonical URL stripped of tracking tags (`?utm_source=...`) and hash anchors. Verified.
- **Adversarial Test 10**: `.gov.in` domain accurately assigned `OFFICIAL_GOV` tier. Verified.
- **Adversarial Test 11**: Article published 2026-02-14 referencing 2018/2022 event dates properly distinguished. Verified.
- **Adversarial Test 12**: Undated blog explicitly marked `"UNKNOWN"` and `is_undated = True`. Verified.
- **Adversarial Tests 13–14**: Search engine URLs and low-quality domains filtered out. Verified.
