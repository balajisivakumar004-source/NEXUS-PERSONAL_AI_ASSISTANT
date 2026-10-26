# NEXUS Shield Sub-Phase 2.6: Endpoint Monitoring HUD Integration

## 1. Scope of Endpoint Monitoring Panels
The Ultron HUD exposes 13 comprehensive subtabs under the NEXUS Shield panel, providing visibility into the endpoint's defensive security posture:

1. **Overview**: Executive posture score, real-time metrics, quick scan trigger, active threat overview.
2. **Events Feed**: Normalized stream of system events with real-time severity filtering.
3. **Processes**: Active process inventory, PID, CPU/Memory consumption, path, and security flags.
4. **Startup**: Run registry keys and startup directories monitoring.
5. **Scheduled Tasks**: Inventory of registered Windows scheduled tasks, trigger schedules, and permissions status.
6. **Windows Services**: Running/Stopped service enumeration and binary paths.
7. **USB Devices**: Connected and historical removable media with redacted hardware identifiers.
8. **Logins & Sessions**: Interactive desktop and remote terminal sessions.
9. **Threats**: Correlated threat assessments, scoring factors, and affected subject paths.
10. **Alerts**: Active, acknowledged, and resolved security notifications.
11. **Policies**: Defensive action policy rules, cooldowns, and approval modes.
12. **Actions**: Proposed, awaiting approval, dry-run completed, and cancelled defensive actions.
13. **Audit**: Cryptographically chained SHA-256 action audit log and integrity verification.

---

## 2. Telemetry State Handling & Safeguards

### State Machine for All Panels
Every panel gracefully handles the full lifecycle of data fetching:
- **Loading**: Displays animated spinner with clean futuristic styling.
- **Populated Data**: Formats items with timestamps, icons, severity badges, and inspect buttons.
- **Empty Inventory**: Renders informative placeholder (e.g. "No suspicious events detected").
- **Monitoring Degraded / Unavailable**: Displays prominent caution banner explaining root cause.
- **Backend Error / Auth Expiry**: Suppresses crashes and presents retry controls.

### Scheduled Tasks Safeguard
- *Problem*: In standard user or containerized environments, `schtasks /query` may be blocked by host security policies. Showing 0 tasks might falsely imply all tasks were deleted or that no tasks exist.
- *Solution*: When `schtasks.exe` returns access denied or fails, the backend assigns status `UNAVAILABLE_DUE_TO_PERMISSIONS`.
- *HUD Presentation*: Displays banner `#shield-tasks-perm-banner`:
  > **SCHEDULED TASKS MONITORING UNAVAILABLE DUE TO PERMISSIONS**  
  > Access to the Windows Task Scheduler repository was restricted. No tasks were modified or removed.

### USB Device Privacy Safeguard
- Removable media hardware serial numbers are redacted at ingestion using SHA-256 (`id_hash`).
- Serial numbers are NEVER displayed in plain text in the HUD or logged to disk.
- Unrecognized USB devices are labelled `UNKNOWN`, NEVER assumed to be confirmed malware.

---

## 3. Automated & Browser Verification
- **Playwright Test 2 (`test_02_shield_subtabs_navigation_and_rendering`)**: Rapidly navigates all 13 subtabs, asserting that each content container is visible and loads its designated data feed without JavaScript console errors.
- **Playwright Test 3 (`test_03_scheduled_tasks_permission_failure_safeguard`)**: Directly verifies the appearance and text fidelity of `#shield-tasks-perm-banner` during simulated or real task scheduler access restriction.
