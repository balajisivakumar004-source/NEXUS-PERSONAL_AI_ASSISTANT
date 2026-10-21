# NEXUS ENTERPRISE SECURITY HARDENING — SUB-PHASE 1.5
## REPORT 04: BACKEND ROUTE MIGRATION & ENDPOINT CONTRACTS

---

### 1. HTTP Route Migration Matrix

Every endpoint under the `/api/pc/` namespace was audited and aligned with the defensive-only architecture. The table below outlines the exact legacy behavior vs. the hardened Sub-Phase 1.5 implementation:

| HTTP Method & Route | Legacy Behavior | Sub-Phase 1.5 Contract | Status Code | Auth Required |
| :--- | :--- | :--- | :--- | :--- |
| `POST /api/pc/action` | Executed lock, sleep, volume, and screenshot commands on host PC. | Fails closed with structured decommissioned payload. Zero OS execution. | **403 Forbidden** / **410 Gone** | Handled at `before_request` hook |
| `POST /api/pc/open-app` | Launched arbitrary allowlisted executables (`cmd`, `powershell`, `calc`). | Fails closed with structured decommissioned payload. Zero processes spawned. | **403 Forbidden** / **410 Gone** | Handled at `before_request` hook |
| `GET /api/pc/apps` | Returned JSON array of allowlisted application objects. | Returns decommissioned message and empty array `apps: []`. | **200 OK** | **YES** (Session Cookie or Bearer Token) |
| `GET /api/pc/telemetry` | Returned live CPU, RAM, Disk, and hardware metrics. | **PRESERVED.** Returns genuine host telemetry for HUD dashboard gauges. | **200 OK** | **YES** (Session Cookie or Bearer Token) |
| `GET /api/pc/status` | Returned host PC connectivity and status. | **PRESERVED.** Returns `status: "ONLINE"`, `connected: true`. | **200 OK** | **YES** (Session Cookie or Bearer Token) |
| `GET /api/pc/processes` | Returned top memory-consuming host processes. | **PRESERVED.** Returns top active processes without cmdline disclosure. | **200 OK** | **YES** (Session Cookie or Bearer Token) |
| `POST /api/phone/*` | Dispatched ADB commands to Android device. | Fails closed with deferred advisory. Zero ADB commands executed. | **403 Forbidden** | Handled at `before_request` hook |

---

### 2. Detailed Response Schemas

#### A. Decommissioned Action Response (`POST /api/pc/action`):
```json
{
  "code": 403,
  "contained": true,
  "error": "Forbidden: Generic PC control and phone actions are permanently contained and decommissioned.",
  "status": "decommissioned",
  "success": false
}
```

#### B. Decommissioned App Launch Response (`POST /api/pc/open-app`):
```json
{
  "code": 403,
  "contained": true,
  "error": "Forbidden: Generic PC control and phone actions are permanently contained and decommissioned.",
  "status": "decommissioned",
  "success": false
}
```

#### C. Decommissioned App Catalog Response (`GET /api/pc/apps`):
```json
{
  "apps": [],
  "count": 0,
  "message": "Generic PC application launching is decommissioned in favor of NEXUS Shield.",
  "status": "decommissioned",
  "success": true
}
```

#### D. Preserved Defensive Telemetry Response (`GET /api/pc/telemetry`):
```json
{
  "connected": true,
  "status": "ONLINE",
  "hostname": "BALAJI-LAPTOP",
  "os": "Windows 11",
  "cpu": {
    "percent": 14.2,
    "cores_physical": 8,
    "cores_logical": 16
  },
  "ram": {
    "used_gb": 12.4,
    "total_gb": 31.8,
    "percent": 39.0,
    "display": "12.4 GB / 31.8 GB"
  },
  "storage": {
    "used_gb": 412.0,
    "total_gb": 952.0,
    "percent": 43.3,
    "display": "412 GB / 952 GB"
  },
  "uptime": {
    "seconds": 84210,
    "display": "23h 23m"
  },
  "battery": {
    "percent": 98,
    "plugged": true,
    "status": "Charging"
  }
}
```

---

### 3. Fail-Closed Verification

Live endpoint verification demonstrates that even if an authenticated administrator session submits a request to `POST /api/pc/action` or `POST /api/pc/open-app`, the server strictly rejects the request with HTTP 403 / 410. There is no administrative bypass or override for generic workstation manipulation.
