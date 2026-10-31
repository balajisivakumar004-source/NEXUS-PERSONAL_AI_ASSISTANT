# NEXUS Phase 4.1 Report 07: JavaScript Events, Timers & Background Polling Audit

**Audit Team**: Independent Senior Engineering Audit Team  
**Scope**: In-Depth Inventory of `setInterval`, `setTimeout`, Event Handlers & Background Polling  
**Date**: October 31, 2026  
**Status**: INVENTORIED & HIDDEN-TAB LEAKS IDENTIFIED  

---

## 1. Executive Summary

This report delivers a comprehensive audit of all JavaScript timers, intervals, event listeners, and recurring background network requests within [`ultron_hud.html`](file:///c:/Users/balaj/Downloads/NEXUS_project/ultron_hud.html).

### Critical Finding
The HUD runs an aggressive background polling loop that fires **~37 HTTP requests per minute** even when the user has minimized the window or switched to another browser tab. Although the frontend tracks `isTabVisible = !document.hidden;`, the polling callbacks fail to check this flag, resulting in unnecessary background CPU consumption, network traffic, and server log flooding.

---

## 2. Complete Inventory of Active Timers & Intervals

Scanning all 13,356 lines of JavaScript identified **7 `setInterval` invocations** and **17 `setTimeout` chains**:

| Timer Variable / Target | Interval (ms) | Frequency | Target Endpoint / Action | Active When Tab Hidden? | Assessment |
| :--- | :---: | :---: | :--- | :---: | :--- |
| `pcTelemetryPollTimer` | **4,000 ms** | 15 req/min | `GET /api/pc/telemetry` | **YES (LEAK)** | Aggressive polling; queries CPU/RAM every 4s. |
| `calendarReminderPollTimer` | **5,000 ms** | 12 req/min | `GET /api/calendar/reminders/pending` | **YES (LEAK)** | Excessive frequency for calendar reminders. |
| `phoneStatusPollTimer` | **6,000 ms** | 10 req/min | `GET /api/phone/status` | **YES (WASTED)**| **CRITICAL DEFECT**: Always returns HTTP 403 Forbidden because Phone Control is deferred! |
| `updateClock` | 1,000 ms | 60/min | Updates `#hud-clock` DOM text | YES | Harmless text update; negligible overhead. |
| `fetchLiveNewsUpdates` | 600,000 ms | 1 every 10m | `GET /api/news` | YES | Acceptable cadence for news feeds. |
| `loadLiveWeather` | 900,000 ms | 1 every 15m | `GET /api/weather` | YES | Acceptable cadence for weather forecasts. |
| `_activeResearchTimer` | Dynamic | Real-time | Stopwatch for active deep research | Conditional | Active only when research query is in flight. |

```
Background Request Rate While Tab is Minimized (37 requests/min):
  /api/pc/telemetry           : [==============] 15 / min
  /api/calendar/.../pending   : [============] 12 / min
  /api/phone/status (403)     : [==========] 10 / min
```

---

## 3. Root Cause: Broken Visibility Check Integration

In `ultron_hud.html`:
```javascript
let isTabVisible = true;
document.addEventListener('visibilitychange', () => {
    isTabVisible = !document.hidden;
});
```

However, examining the implementation of the polling functions:
```javascript
function pollPCTelemetry(force = false) {
    try {
        const res = await fetch('/api/pc/telemetry');
        ...
```
```javascript
function pollCalendarReminders() {
    if (isPollingReminders) return;
    isPollingReminders = true;
    try {
        const res = await fetch('/api/calendar/reminders/pending');
        ...
```
```javascript
function pollPhoneStatus(force = false) {
    try {
        const res = await fetch('/api/phone/status');
        ...
```

**None of these functions verify `isTabVisible` or `document.hidden`!**  
As a result, an open HUD window left in the background generates over **2,200 HTTP requests per hour** with zero user engagement.

---

## 4. The 403 Forbidden Polling Loop on Deferred Phone Feature

Because Android Phone Control / ADB is permanently deferred per security guidelines:
- Route `/api/phone/status` strictly enforces a security check and returns `HTTP 403 Forbidden`.
- Yet `phoneStatusPollTimer` continues to query `/api/phone/status` every 6 seconds, receiving a 403 response, failing silently, and repeating 6 seconds later.
- Over a 24-hour period, this single timer generates **14,400 failed HTTP 403 requests** that clutter server logs and consume process resources.

---

## 5. Event Listener Audit

Auditing all `addEventListener` bindings in `ultron_hud.html`:
- Total bindings: 11 static listeners.
- Distribution:
  - `resize`: 2 listeners (Three.js canvas resize + responsive layout adjustments).
  - `DOMContentLoaded`: 2 listeners (system initialization and auth barrier check).
  - `visibilitychange`: 1 listener.
  - `mousedown`, `mousemove`, `mouseup`: 3 listeners for 3D model orbit manipulation.
  - `input`, `focus`, `change`: 3 listeners on chat input and form elements.

### Assessment of Re-Attachment Risks
Because `ultron_hud.html` does not dynamically rebuild whole page templates (it merely toggles CSS `.active` classes), listeners are attached once at script execution time and are not duplicated during in-page navigation. There is zero evidence of runaway listener accumulation.

---

## 6. Targeted Recommendations for Phase 4.3

1. **Visibility Guards on Polling Loops**:
   - Immediately prepend `if (!isTabVisible) return;` to `pollPCTelemetry` and `pollCalendarReminders`.
2. **Decommission Deferred Phone Poller**:
   - Delete `phoneStatusPollTimer` entirely. Phone status should only be checked if and when the user navigates explicitly to `#page-phone`.
3. **Adaptive Backoff for Idle Telemetry**:
   - Reduce `/api/pc/telemetry` polling from 4 seconds to 15 seconds when the user has been inactive for > 2 minutes.
4. **Calendar Polling Frequency**:
   - Adjust `calendarReminderPollTimer` from 5 seconds to 60 seconds (calendar alarms do not require sub-second synchronization).

---

## 7. Sub-Phase Polling Verdict

**JAVASCRIPT POLLING EFFICIENCY**: `DEFECT IDENTIFIED (37 REQS/MIN HIDDEN LEAK)`  
**REMEDIATION COMPLEXITY**: `LOW (SIMPLE GUARD CLAUSES IN PHASE 4.3)`
