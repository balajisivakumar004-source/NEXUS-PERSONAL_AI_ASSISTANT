# NEXUS SHIELD — SUB-PHASE 2.3 TECHNICAL REPORT
## WINDOWS SCHEDULED TASK PERSISTENCE MONITORING

### Executive Summary
Windows Scheduled Tasks (`schtasks.exe` / Task Scheduler service) represent a persistent attack vector capable of executing arbitrary binaries under SYSTEM or user contexts on timed schedules or system trigger events. Prior to Sub-Phase 2.3, NEXUS Shield had zero visibility into Scheduled Tasks.

Sub-Phase 2.3 introduced a dedicated, non-invasive module: `core/system_protection/task_monitor.py`.

---

### 1. Collector Architecture & Safe Query Protocol

1. **Read-Only Inventory**:
   - Executes standard Windows utility: `schtasks.exe /query /fo csv /v`.
   - Utilizes verbose CSV format (`/fo csv /v`) to capture rich task metadata in a machine-parseable stream.
   - Zero execution, modification, deletion, or creation of tasks (`/create`, `/change`, `/delete` are strictly absent).

2. **Attribute Extraction**:
   For each task in the schedule hierarchy:
   - `TaskName` (normalized full path in Task Scheduler hierarchy)
   - `Status` (Ready, Running, Disabled)
   - `Next Run Time`, `Triggers`
   - `Task To Run` (Action executable and arguments)
   - `Author`, `Run As User` (Principal)
   - `Scheduled Task State` (Enabled / Disabled)

3. **Command Line Redaction**:
   - `Task To Run` paths are sanitized using `_sanitize_cmdline()` to scrub any embedded authentication tokens or credentials passed in task arguments.

---

### 2. Drift Detection (`TASK_ADDED`, `TASK_REMOVED`, `TASK_CHANGED`)

1. **Baseline Tracking**:
   - On initialization or first tick, `TaskMonitor` registers all active tasks into `self._baseline`.
   - On subsequent polling intervals (default 30 seconds), it compares current tasks with the baseline:
     - `TASK_ADDED`: Generated when a new task is registered.
     - `TASK_REMOVED`: Generated when a task is deleted.
     - `TASK_CHANGED`: Generated when action executable, trigger configuration, run-as user, or enabled state is modified.

2. **Change Analysis & Severity**:
   - `TASK_ADDED` -> `EventSeverity.MEDIUM`
   - `TASK_CHANGED` -> `EventSeverity.MEDIUM`
   - `TASK_REMOVED` -> `EventSeverity.INFO`
   - Before/after evidence records the prior action executable and newly defined action executable.

---

### 3. Truthful Permission & Restricted RPC Handling

1. **Environment Isolation**:
   - In sandboxed execution contexts, Windows containers, or restricted service profiles where the Task Scheduler RPC endpoint is unreachable, `schtasks.exe` returns `ERROR: The network address is invalid.`
2. **Fail-Closed Truthful Telemetry**:
   - Instead of swallowing the error or raising a false alarm, `TaskMonitor` records `self._status = "UNAVAILABLE_DUE_TO_PERMISSIONS"`.
   - The REST endpoint `/api/shield/tasks` returns `200 OK` with `status: "UNAVAILABLE_DUE_TO_PERMISSIONS"` and an explicit error explanation.
   - Adheres strictly to the NEXUS Phase 2 telemetry truthfulness mandate.
