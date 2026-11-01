# NEXUS Phase 4.3 Report 02: Polling Inventory & Lifecycle Governance

**Engineering Team**: Focused Senior Frontend Engineering Team  
**Scope**: Accessibility, Responsiveness, Smart Polling & HUD Interaction Reliability  
**Date**: November 1, 2026  
**Status**: APPROVED & VERIFIED  

---

## 1. Complete HUD Timer & Polling Inventory

A line-by-line audit of `ultron_hud.html` identified all periodic execution structures, their callbacks, targets, and operational characteristics:

| Timer Identifier | Creation Site | Callback Function | Target API Endpoint | Baseline Interval | Active in Hidden Tab? | Action in Phase 4.3 |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `phoneStatusPollTimer` | `DOMContentLoaded` | `pollPhoneStatus(false)` | `/api/phone/status` | 6,000 ms (10 req/min) | **YES (Defect)** | **REMOVED COMPLETELY** (Retired API, eliminated 403s) |
| `pcTelemetryPollTimer` | `DOMContentLoaded` | `pollPCTelemetry(false)` | `/api/pc/telemetry` | 4,000 ms (15 req/min) | **YES (Defect)** | **REMOVED COMPLETELY** (Decommissioned generic PC control) |
| `calendarReminderPollTimer` | `DOMContentLoaded` | `pollCalendarReminders()` | `/api/calendar/reminders/pending` | 5,000 ms (12 req/min) | **YES (Defect)** | **MANAGED VIA SMART POLLING** (Pauses when hidden, resumes on visible) |
| Weather Poller | `DOMContentLoaded` | `loadLiveWeather(false)` | `/api/weather` | 900,000 ms (15 min) | **YES** | **VISIBILITY GUARDED** (`if (isTabVisible && !document.hidden)`) |
| News Poller | `DOMContentLoaded` | `fetchLiveNewsUpdates(false)` | `/api/news` | 600,000 ms (10 min) | **YES** | **VISIBILITY GUARDED** (`if (isTabVisible && !document.hidden)`) |
| Clock Poller | Global Script | `updateClock()` | None (Local DOM) | 1,000 ms | **YES** | Maintained (Zero network traffic) |
| Active Research Timer | `startResearch()` | Anonymous updater | None (Local DOM elapsed) | 1,000 ms | Session-scoped | Maintained (Bounded to active user query) |

---

## 2. Root Cause Analysis: The 37 Requests/Minute Background Drain

In Sub-Phase 4.1 and early 4.2 profiling, the HUD issued approximately **37-38 HTTP requests every minute** even when minimized:
- `pollCalendarReminders()`: 12 requests / min (every 5s)
- `pollPhoneStatus()`: 10 requests / min (every 6s) -> **all returning 403 Forbidden**
- `pollPCTelemetry()`: 15 requests / min (every 4s) -> total 37 req/min

### Deficiencies Identified:
1. **Broken Visibility Gating**: `isTabVisible` was tracked via `document.addEventListener('visibilitychange')`, but none of the polling functions checked `if (!isTabVisible) return;`.
2. **Zombie Polling of Disabled Features**: Android phone control and generic PC control were retired/deferred in Phase 1 and 2, but their client-side polling loops remained hardcoded in the frontend.
3. **Timer Leak on Reconnection**: When auth or tab transitions occurred, multiple `setInterval` calls could accumulate without clearing previous handles.

---

## 3. Sub-Phase 4.3 Lifecycle Governance Model

Sub-Phase 4.3 deployed centralized lifecycle governance:

```
+-------------------------------------------------------------+
| Browser Tab State: VISIBLE (document.hidden === false)      |
+-------------------------------------------------------------+
                              |
                     startSmartPolling()
                              |
      +-----------------------+-----------------------+
      |                                               |
      v                                               v
[Calendar Reminders (5s)]               [Weather/News (Guarded)]
(12 req/min active)                     (Occasional background sync)
                              |
+-----------------------------v-------------------------------+
| User Minimizes Window / Switches Tab                        |
| Event: 'visibilitychange' -> document.hidden === true        |
+-------------------------------------------------------------+
                              |
                      stopSmartPolling()
                              |
      +-----------------------------------------------+
      | clearInterval(calendarReminderPollTimer)      |
      | calendarReminderPollTimer = null              |
      | Guard: (!isTabVisible || document.hidden)     |
      +-----------------------------------------------+
                              |
+-----------------------------v-------------------------------+
| Steady State While Hidden: 0 HTTP Requests / Minute (0.00)  |
+-------------------------------------------------------------+
```

---

## 4. Verification Verdict

All timers are cataloged, retired endpoint pollers eliminated, and essential timers governed by active lifecycle managers.
