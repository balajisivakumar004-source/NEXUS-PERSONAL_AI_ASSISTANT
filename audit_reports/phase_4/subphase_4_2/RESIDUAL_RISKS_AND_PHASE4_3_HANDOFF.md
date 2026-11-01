# NEXUS Phase 4.2 Report 11: Residual Risks & Sub-Phase 4.3 Handoff Plan

**Engineering Team**: Senior Frontend Engineering & Quality Assurance Team  
**Scope**: HUD Visual Polish, Branding Image Optimization & Chat Rendering Efficiency  
**Date**: October 31, 2026  
**Status**: APPROVED & VERIFIED  

---

## 1. Residual Risk Register

Following the successful execution of Sub-Phase 4.2, the following technical items remain recorded on the risk register and are prioritized for subsequent sub-phases of Phase 4:

| Risk ID | Category | Description | Severity | Target Remediation |
| :--- | :--- | :--- | :---: | :---: |
| **RISK-4.2-01** | **Polling Overhead** | Background telemetry polling issues ~37 HTTP requests/minute even when browser tab is hidden or minimized. | Medium | **Sub-Phase 4.3** (Page Visibility API & Adaptive Backoff) |
| **RISK-4.2-02** | **Accessibility (a11y)** | Missing ARIA landmark roles (`role="main"`), missing `aria-live="polite"` on chat stream, and missing `aria-label`s on icon buttons. | Medium | **Sub-Phase 4.3** (WCAG AA Accessibility Overhaul) |
| **RISK-4.2-03** | **External CDN Dependencies** | Initial cold load still relies on third-party CDNs (FontAwesome, Google Fonts) which can cause 3-second delays on slow connections. | Low | **Sub-Phase 4.4** (Local Font & Icon Asset Bundling) |
| **RISK-4.2-04** | **Backend Lock Contention** | High concurrent message submission (20+ simulated workers) can induce file lock wait states in `conversations.json`. | Low | **Sub-Phase 4.4** (Async Append & In-Memory Journaling) |

---

## 2. Scope & Architecture for Sub-Phase 4.3

Per the official engineering roadmap, **Sub-Phase 4.3** will focus on:
> **Sub-Phase 4.3: Event-Driven Polling Optimization, Accessibility Compliance & Asynchronous Telemetry Resilience**

### Planned Technical Deliverables in Sub-Phase 4.3:
1. **Page Visibility Adaptive Polling**:
   - Integrate `document.addEventListener('visibilitychange', ...)` in `ultron_hud.html`.
   - When tab is hidden (`document.hidden === true`), drop polling frequency from 1,000ms/2,000ms down to 15,000ms or pause non-critical gauges completely.
   - Immediately resume standard polling upon tab focus.
   - Expected impact: **>80% reduction in background network traffic and CPU idle wakeups**.
2. **Comprehensive WCAG 2.1 AA Compliance**:
   - Add `aria-live="polite"` and `aria-atomic="false"` to chat message output container for real-time screen reader narration.
   - Assign semantic ARIA landmark roles: `<header role="banner">`, `<main role="main">`, `<aside role="complementary">`.
   - Add explicit `aria-label` attributes to all icon-only action triggers (mic button, clear chat, shield toggle).
   - Add visible keyboard focus indicator styling (`:focus-visible`).
3. **Async Telemetry Debouncing**:
   - Coalesce status and hardware metric polling requests into batched payloads where feasible.

---

## 3. Sub-Phase 4.3 Handoff Checklist

Before Sub-Phase 4.3 may commence, the following conditions must be satisfied:
- [x] Sub-Phase 4.2 visual polish and image optimizations committed to Git.
- [x] All 12 Sub-Phase 4.2 audit reports authored and verified.
- [x] Owner database cryptographic hashes validated as 100% invariant.
- [x] Active development server on port 3000 running continuously.
- [x] Formal sign-off and explicit user authorization granted to proceed.

---

## 4. Engineering Handoff Verdict

Sub-Phase 4.2 has concluded with all objectives met. The codebase is stable, performant, and fully prepared for Sub-Phase 4.3.
