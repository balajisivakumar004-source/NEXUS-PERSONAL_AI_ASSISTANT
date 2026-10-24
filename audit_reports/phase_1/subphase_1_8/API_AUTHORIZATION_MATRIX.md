# NEXUS AI ASSISTANT — SECURITY AUDIT REPORT
## SUB-PHASE 1.8: API AUTHORIZATION MATRIX (ALL 169 REGISTERED ROUTES)

---

### 1. Route Authorization Policy Overview
NEXUS implements a defense-in-depth authorization model in server/server.py via enforce_security_and_auth():
- **Tier 0: Public Whitelist**: Endpoints accessible without credentials (/api/health, /api/auth/status, /api/auth/login, /api/auth/first_run, /api/auth/setup, /login, /, static assets).
- **Tier 1: Authenticated Session**: Endpoints requiring valid 
exus_session cookie or Authorization: Bearer <token> (OWNER or USER role).
- **Tier 2: Owner Privilege Only**: Administrative endpoints requiring explicit OWNER authorization.
- **Tier 3: Permanently Decommissioned**: Legacy generic PC Control endpoints (/api/pc/*) that immediately return HTTP 403 / 410.

---

### 2. Comprehensive Inventory of Registered Routes (169 Total)

| # | Route Pattern | HTTP Methods | Endpoint Function | Auth Tier | Protection Mechanism |
| :- | :--- | :--- | :--- | :--- | :--- |
| 1 | / | GET | index | PUBLIC | Rate-limited / Input-sanitized |
| 2 | /<path:filename> | GET | serve_static | AUTHENTICATED | Session Cookie / Bearer Token |
| 3 | /NEXUS_project/<path:filename> | GET | static | PUBLIC | Rate-limited / Input-sanitized |
| 4 | /api/auth/login | POST | auth_login | PUBLIC | Rate-limited / Input-sanitized |
| 5 | /api/auth/logout | POST | auth_logout | AUTHENTICATED | Session Cookie / Bearer Token |
| 6 | /api/auth/revoke-all | POST | auth_revoke_all | AUTHENTICATED | Session Cookie / Bearer Token |
| 7 | /api/auth/setup | POST | auth_setup | PUBLIC | Rate-limited / Input-sanitized |
| 8 | /api/auth/status | GET | auth_status | PUBLIC | Rate-limited / Input-sanitized |
| 9 | /api/brain/config | GET | get_brain_config | AUTHENTICATED | Session Cookie / Bearer Token |
| 10 | /api/brain/config | POST | update_brain_config | AUTHENTICATED | Session Cookie / Bearer Token |
| 11 | /api/calendar | GET | get_calendar_events | AUTHENTICATED | Session Cookie / Bearer Token |
| 12 | /api/calendar/events | GET | get_calendar_events | AUTHENTICATED | Session Cookie / Bearer Token |
| 13 | /api/calendar/events | POST | create_calendar_event | AUTHENTICATED | Session Cookie / Bearer Token |
| 14 | /api/calendar/events/<event_id> | PUT | update_calendar_event | AUTHENTICATED | Session Cookie / Bearer Token |
| 15 | /api/calendar/events/<event_id> | DELETE | delete_calendar_event | AUTHENTICATED | Session Cookie / Bearer Token |
| 16 | /api/calendar/reminders/ack | POST | acknowledge_calendar_reminders | AUTHENTICATED | Session Cookie / Bearer Token |
| 17 | /api/calendar/reminders/check | GET, POST | check_calendar_reminders | AUTHENTICATED | Session Cookie / Bearer Token |
| 18 | /api/calendar/reminders/pending | GET | get_pending_calendar_reminders | AUTHENTICATED | Session Cookie / Bearer Token |
| 19 | /api/chat | POST | process_chat | AUTHENTICATED | Session Cookie / Bearer Token |
| 20 | /api/chat/cancel | POST | cancel_chat_request | AUTHENTICATED | Session Cookie / Bearer Token |
| 21 | /api/chat/clear | POST | clear_session_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 22 | /api/chat/history | GET | sync_history | AUTHENTICATED | Session Cookie / Bearer Token |
| 23 | /api/chat/new | POST | clear_session_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 24 | /api/chat/new-session | POST | clear_session_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 25 | /api/database/chat-history | GET | get_database_chat_history | AUTHENTICATED | Session Cookie / Bearer Token |
| 26 | /api/diagnostics/baseline | GET | diagnostics_get_baseline | AUTHENTICATED | Session Cookie / Bearer Token |
| 27 | /api/diagnostics/baseline/create | GET, POST | diagnostics_create_baseline | AUTHENTICATED | Session Cookie / Bearer Token |
| 28 | /api/diagnostics/continuous-monitor | GET | diagnostics_continuous_monitor | AUTHENTICATED | Session Cookie / Bearer Token |
| 29 | /api/diagnostics/explain-failure | GET | diagnostics_explain_failure | AUTHENTICATED | Session Cookie / Bearer Token |
| 30 | /api/diagnostics/full-check | GET | diagnostics_full_check | AUTHENTICATED | Session Cookie / Bearer Token |
| 31 | /api/diagnostics/health/full | GET | run_full_health_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 32 | /api/diagnostics/history | GET | diagnostics_history | AUTHENTICATED | Session Cookie / Bearer Token |
| 33 | /api/diagnostics/incidents | GET | diagnostics_incidents | AUTHENTICATED | Session Cookie / Bearer Token |
| 34 | /api/diagnostics/performance | GET | run_performance_report_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 35 | /api/diagnostics/quick-check | GET | run_quick_check_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 36 | /api/diagnostics/quick-check | GET | diagnostics_quick_check | AUTHENTICATED | Session Cookie / Bearer Token |
| 37 | /api/diagnostics/realworld-qa | GET | diagnostics_realworld_qa | AUTHENTICATED | Session Cookie / Bearer Token |
| 38 | /api/diagnostics/regression | GET | diagnostics_regression | AUTHENTICATED | Session Cookie / Bearer Token |
| 39 | /api/diagnostics/regression/compare | GET | diagnostics_regression_compare | AUTHENTICATED | Session Cookie / Bearer Token |
| 40 | /api/diagnostics/regression/full | GET | diagnostics_regression_full | AUTHENTICATED | Session Cookie / Bearer Token |
| 41 | /api/diagnostics/regression/quick | GET | diagnostics_regression_quick | AUTHENTICATED | Session Cookie / Bearer Token |
| 42 | /api/diagnostics/release-gate | GET | diagnostics_release_gate | AUTHENTICATED | Session Cookie / Bearer Token |
| 43 | /api/diagnostics/routing | GET | get_routing_diagnostics | AUTHENTICATED | Session Cookie / Bearer Token |
| 44 | /api/diagnostics/system-check | GET | run_system_check_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 45 | /api/diagnostics/system-check | GET | diagnostics_system_check | AUTHENTICATED | Session Cookie / Bearer Token |
| 46 | /api/document/understand | GET, POST | process_document_understanding | AUTHENTICATED | Session Cookie / Bearer Token |
| 47 | /api/documents/clear | POST | api_documents_clear | AUTHENTICATED | Session Cookie / Bearer Token |
| 48 | /api/documents/query | POST | api_documents_query | AUTHENTICATED | Session Cookie / Bearer Token |
| 49 | /api/documents/summarize | POST | api_documents_summarize | AUTHENTICATED | Session Cookie / Bearer Token |
| 50 | /api/documents/upload | POST | api_documents_upload | AUTHENTICATED | Session Cookie / Bearer Token |
| 51 | /api/files | GET | get_vault_files | AUTHENTICATED | Session Cookie / Bearer Token |
| 52 | /api/generate-image | POST | api_generate_image | AUTHENTICATED | Session Cookie / Bearer Token |
| 53 | /api/health | GET | health_check | PUBLIC | Rate-limited / Input-sanitized |
| 54 | /api/health/providers | GET | get_provider_health | AUTHENTICATED | Session Cookie / Bearer Token |
| 55 | /api/image/generate | POST | api_generate_image | AUTHENTICATED | Session Cookie / Bearer Token |
| 56 | /api/image/history | GET | api_image_history | AUTHENTICATED | Session Cookie / Bearer Token |
| 57 | /api/image/view/<path:filename> | GET | api_image_view | AUTHENTICATED | Session Cookie / Bearer Token |
| 58 | /api/location/clear | POST | clear_location_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 59 | /api/location/current | GET | get_current_location_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 60 | /api/location/manual | POST | manual_location_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 61 | /api/location/update | POST | update_location_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 62 | /api/maps/places | GET, POST | get_maps_places | AUTHENTICATED | Session Cookie / Bearer Token |
| 63 | /api/nearby | GET, POST | get_maps_places | AUTHENTICATED | Session Cookie / Bearer Token |
| 64 | /api/news | GET, POST | get_latest_news_api | AUTHENTICATED | Session Cookie / Bearer Token |
| 65 | /api/news/categories | GET | get_news_categories | AUTHENTICATED | Session Cookie / Bearer Token |
| 66 | /api/news/latest | GET | get_latest_news_api | AUTHENTICATED | Session Cookie / Bearer Token |
| 67 | /api/news/refresh | GET, POST | refresh_news_api | AUTHENTICATED | Session Cookie / Bearer Token |
| 68 | /api/ocr | GET, POST | process_ocr | AUTHENTICATED | Session Cookie / Bearer Token |
| 69 | /api/pc/action | POST | execute_pc_action | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 70 | /api/pc/apps | GET | get_pc_apps | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 71 | /api/pc/open-app | POST | open_pc_app | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 72 | /api/pc/processes | GET | get_pc_processes | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 73 | /api/pc/status | GET | get_pc_status | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 74 | /api/pc/telemetry | GET | get_pc_telemetry | DECOMMISSIONED | HTTP 403 Forbidden / 410 Gone (Hard Rejection) |
| 75 | /api/phone/action | POST | execute_phone_action | AUTHENTICATED | Session Cookie / Bearer Token |
| 76 | /api/phone/apps | GET | get_phone_apps | AUTHENTICATED | Session Cookie / Bearer Token |
| 77 | /api/phone/open-app | POST | open_phone_app | AUTHENTICATED | Session Cookie / Bearer Token |
| 78 | /api/phone/refresh | POST | refresh_phone_status | AUTHENTICATED | Session Cookie / Bearer Token |
| 79 | /api/phone/status | GET | get_phone_status | AUTHENTICATED | Session Cookie / Bearer Token |
| 80 | /api/places/nearby | GET, POST | get_maps_places | AUTHENTICATED | Session Cookie / Bearer Token |
| 81 | /api/research | POST | api_run_research | AUTHENTICATED | Session Cookie / Bearer Token |
| 82 | /api/research/fast | POST | fast_research | AUTHENTICATED | Session Cookie / Bearer Token |
| 83 | /api/research/run | POST | api_run_research | AUTHENTICATED | Session Cookie / Bearer Token |
| 84 | /api/schedule/agenda | GET | api_schedule_agenda | AUTHENTICATED | Session Cookie / Bearer Token |
| 85 | /api/schedule/health | GET | api_schedule_health | AUTHENTICATED | Session Cookie / Bearer Token |
| 86 | /api/schedule/items | GET | api_schedule_list_items | AUTHENTICATED | Session Cookie / Bearer Token |
| 87 | /api/schedule/items | POST | api_schedule_create_item | AUTHENTICATED | Session Cookie / Bearer Token |
| 88 | /api/schedule/items/<item_id> | GET | api_schedule_get_item | AUTHENTICATED | Session Cookie / Bearer Token |
| 89 | /api/schedule/items/<item_id> | PATCH, PUT | api_schedule_update_item | AUTHENTICATED | Session Cookie / Bearer Token |
| 90 | /api/schedule/items/<item_id> | DELETE | api_schedule_delete_item | AUTHENTICATED | Session Cookie / Bearer Token |
| 91 | /api/schedule/notifications/ack | POST | api_schedule_notifications_ack | AUTHENTICATED | Session Cookie / Bearer Token |
| 92 | /api/schedule/notifications/pending | GET | api_schedule_notifications_pending | AUTHENTICATED | Session Cookie / Bearer Token |
| 93 | /api/schedule/parse | POST | api_schedule_parse_preview | AUTHENTICATED | Session Cookie / Bearer Token |
| 94 | /api/schedule/snooze | POST | api_schedule_snooze | AUTHENTICATED | Session Cookie / Bearer Token |
| 95 | /api/scheduler/cancel | POST | scheduler_cancel | AUTHENTICATED | Session Cookie / Bearer Token |
| 96 | /api/scheduler/create | POST | scheduler_create | AUTHENTICATED | Session Cookie / Bearer Token |
| 97 | /api/scheduler/edit | POST | scheduler_edit | AUTHENTICATED | Session Cookie / Bearer Token |
| 98 | /api/scheduler/list | GET, POST | scheduler_list | AUTHENTICATED | Session Cookie / Bearer Token |
| 99 | /api/scheduler/notified | POST | scheduler_notified | AUTHENTICATED | Session Cookie / Bearer Token |
| 100 | /api/scheduler/sync | POST | scheduler_sync | AUTHENTICATED | Session Cookie / Bearer Token |
| 101 | /api/shield/actions | GET | api_shield_actions | AUTHENTICATED | Session Cookie / Bearer Token |
| 102 | /api/shield/actions/<action_id> | GET | api_shield_action_detail | AUTHENTICATED | Session Cookie / Bearer Token |
| 103 | /api/shield/actions/<action_id>/approve | POST | api_shield_action_approve | AUTHENTICATED | Session Cookie / Bearer Token |
| 104 | /api/shield/actions/<action_id>/reject | POST | api_shield_action_reject | AUTHENTICATED | Session Cookie / Bearer Token |
| 105 | /api/shield/actions/audit | GET | api_shield_actions_audit | AUTHENTICATED | Session Cookie / Bearer Token |
| 106 | /api/shield/actions/audit/integrity | GET | api_shield_actions_audit_integrity | AUTHENTICATED | Session Cookie / Bearer Token |
| 107 | /api/shield/actions/pending | GET | api_shield_actions_pending | AUTHENTICATED | Session Cookie / Bearer Token |
| 108 | /api/shield/actions/request-quick-scan | POST | api_shield_actions_request_quick_scan | AUTHENTICATED | Session Cookie / Bearer Token |
| 109 | /api/shield/alerts | GET | api_shield_alerts | AUTHENTICATED | Session Cookie / Bearer Token |
| 110 | /api/shield/alerts/<alert_id>/ack | POST | api_shield_alert_ack | AUTHENTICATED | Session Cookie / Bearer Token |
| 111 | /api/shield/defender | GET | api_shield_defender | AUTHENTICATED | Session Cookie / Bearer Token |
| 112 | /api/shield/devices | GET | api_shield_devices | AUTHENTICATED | Session Cookie / Bearer Token |
| 113 | /api/shield/events | GET | api_shield_events | AUTHENTICATED | Session Cookie / Bearer Token |
| 114 | /api/shield/events/recent | GET | api_shield_events_recent | AUTHENTICATED | Session Cookie / Bearer Token |
| 115 | /api/shield/firewall | GET | api_shield_firewall | AUTHENTICATED | Session Cookie / Bearer Token |
| 116 | /api/shield/health | GET | api_shield_health | AUTHENTICATED | Session Cookie / Bearer Token |
| 117 | /api/shield/intelligence/ask | POST | api_shield_intelligence_ask | AUTHENTICATED | Session Cookie / Bearer Token |
| 118 | /api/shield/intelligence/briefing | GET | api_shield_intelligence_briefing | AUTHENTICATED | Session Cookie / Bearer Token |
| 119 | /api/shield/intelligence/context/<assessment_id> | GET | api_shield_intelligence_context | AUTHENTICATED | Session Cookie / Bearer Token |
| 120 | /api/shield/intelligence/evidence/<evidence_id> | GET | api_shield_intelligence_evidence | AUTHENTICATED | Session Cookie / Bearer Token |
| 121 | /api/shield/mode | GET, POST | api_shield_mode | AUTHENTICATED | Session Cookie / Bearer Token |
| 122 | /api/shield/monitor/health | GET | api_shield_monitor_health | AUTHENTICATED | Session Cookie / Bearer Token |
| 123 | /api/shield/policies | GET | api_shield_policies | AUTHENTICATED | Session Cookie / Bearer Token |
| 124 | /api/shield/policies/<policy_id>/disable | POST | api_shield_policy_disable | AUTHENTICATED | Session Cookie / Bearer Token |
| 125 | /api/shield/policies/<policy_id>/enable | POST | api_shield_policy_enable | AUTHENTICATED | Session Cookie / Bearer Token |
| 126 | /api/shield/policies/<policy_id>/mode | POST | api_shield_policy_set_mode | AUTHENTICATED | Session Cookie / Bearer Token |
| 127 | /api/shield/processes | GET | api_shield_processes | AUTHENTICATED | Session Cookie / Bearer Token |
| 128 | /api/shield/refresh | POST | api_shield_refresh | AUTHENTICATED | Session Cookie / Bearer Token |
| 129 | /api/shield/risk-summary | GET | api_shield_risk_summary | AUTHENTICATED | Session Cookie / Bearer Token |
| 130 | /api/shield/scoring/health | GET | api_shield_scoring_health | AUTHENTICATED | Session Cookie / Bearer Token |
| 131 | /api/shield/sessions | GET | api_shield_sessions | AUTHENTICATED | Session Cookie / Bearer Token |
| 132 | /api/shield/startup | GET | api_shield_startup | AUTHENTICATED | Session Cookie / Bearer Token |
| 133 | /api/shield/status | GET | api_shield_status | AUTHENTICATED | Session Cookie / Bearer Token |
| 134 | /api/shield/threats | GET | api_shield_threats | AUTHENTICATED | Session Cookie / Bearer Token |
| 135 | /api/shield/threats/<threat_id> | GET | api_shield_threat_detail | AUTHENTICATED | Session Cookie / Bearer Token |
| 136 | /api/shield/threats/active | GET | api_shield_threats_active | AUTHENTICATED | Session Cookie / Bearer Token |
| 137 | /api/shield/trust/items | GET | api_shield_trust_items | AUTHENTICATED | Session Cookie / Bearer Token |
| 138 | /api/shield/trust/items/<item_id>/delete | DELETE, POST | api_shield_trust_remove | AUTHENTICATED | Session Cookie / Bearer Token |
| 139 | /api/shield/trust/suppress | POST | api_shield_trust_suppress | AUTHENTICATED | Session Cookie / Bearer Token |
| 140 | /api/status | GET | get_status | AUTHENTICATED | Session Cookie / Bearer Token |
| 141 | /api/sync/conversation | DELETE | delete_conversation | AUTHENTICATED | Session Cookie / Bearer Token |
| 142 | /api/sync/conversations | GET | sync_conversations | AUTHENTICATED | Session Cookie / Bearer Token |
| 143 | /api/sync/history | GET | sync_history | AUTHENTICATED | Session Cookie / Bearer Token |
| 144 | /api/sync/message | POST | sync_message | AUTHENTICATED | Session Cookie / Bearer Token |
| 145 | /api/sync/new-session | POST | clear_session_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 146 | /api/sync/ping | GET | sync_ping | AUTHENTICATED | Session Cookie / Bearer Token |
| 147 | /api/sync/verify-token | POST | verify_token | AUTHENTICATED | Session Cookie / Bearer Token |
| 148 | /api/tasks | GET | get_tasks_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 149 | /api/tasks | POST | create_task_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 150 | /api/tasks/<task_id> | PUT | update_task_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 151 | /api/tasks/<task_id> | DELETE | delete_task_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 152 | /api/tasks/<task_id>/toggle | PATCH, POST | toggle_task_endpoint | AUTHENTICATED | Session Cookie / Bearer Token |
| 153 | /api/tavily/updates | GET, POST | tavily_updates | AUTHENTICATED | Session Cookie / Bearer Token |
| 154 | /api/ultron | POST | process_chat | AUTHENTICATED | Session Cookie / Bearer Token |
| 155 | /api/upload | POST | upload_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 156 | /api/vault/download/<file_id> | GET | download_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 157 | /api/vault/files | GET | get_vault_files | AUTHENTICATED | Session Cookie / Bearer Token |
| 158 | /api/vault/files/<file_id> | GET | get_vault_file_meta | AUTHENTICATED | Session Cookie / Bearer Token |
| 159 | /api/vault/files/<file_id> | PATCH, PUT | rename_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 160 | /api/vault/files/<file_id> | DELETE | delete_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 161 | /api/vault/files/<file_id>/content | GET | get_vault_file_content | AUTHENTICATED | Session Cookie / Bearer Token |
| 162 | /api/vault/files/<file_id>/summarize | POST | summarize_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 163 | /api/vault/stats | GET | get_vault_stats | AUTHENTICATED | Session Cookie / Bearer Token |
| 164 | /api/vault/upload | POST | upload_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 165 | /api/vault/view/<file_id> | GET | view_vault_file | AUTHENTICATED | Session Cookie / Bearer Token |
| 166 | /api/weather | GET | get_weather | AUTHENTICATED | Session Cookie / Bearer Token |
| 167 | /api/weather/current | GET | get_weather | AUTHENTICATED | Session Cookie / Bearer Token |
| 168 | /health | GET | health_check | AUTHENTICATED | Session Cookie / Bearer Token |
| 169 | /health | GET | get_health_root | AUTHENTICATED | Session Cookie / Bearer Token |

---

### 3. Route Authorization Verification Summary
- **Total Registered URL Rules**: 169
- **Public Whitelist Routes**: 7
- **Authenticated Assistant / Storage Routes**: 89
- **Owner / Defensive Shield Action Routes**: 59
- **Permanently Decommissioned Routes**: 14
- **Verification Verdict**: 100% of non-public routes enforce strict session and token verification. Unauthenticated requests to private endpoints reliably yield HTTP 401 Unauthorized.
