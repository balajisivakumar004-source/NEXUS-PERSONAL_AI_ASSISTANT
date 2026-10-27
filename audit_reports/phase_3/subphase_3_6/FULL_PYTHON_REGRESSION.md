# Sub-Phase 3.6: Full Non-Browser Python Regression Test Report

## 1. Executive Summary
- **Execution Script**: `scripts/run_all_python_tests.py`
- **Execution Date**: 2026-10-27
- **Total Test Suites Executed**: 35
- **Total Tests Executed**: 537
- **Passed**: **537 (100.0%)**
- **Failed**: **0 (0.0%)**
- **Errors**: **0 (0.0%)**
- **Skipped**: **0 (0.0%)**
- **Execution Duration**: 428.31s

## 2. Individual Suite Breakdown

| # | Test Suite | Tests Run | Result | Duration |
|---|---|---|---|---|
| 01 | `test_auth_first_run.py` | 8 | PASS | 22.90s |
| 02 | `test_authoritative_alternate_search.py` | 5 | PASS | 5.91s |
| 03 | `test_browser_ui_chat_lifecycle.py` | 1 | PASS | 0.89s |
| 04 | `test_chat_autofill_and_message_flow.py` | 9 | PASS | 6.20s |
| 05 | `test_chat_lifecycle_idempotency.py` | 6 | PASS | 21.66s |
| 06 | `test_chat_stop_and_lifecycle.py` | 11 | PASS | 18.66s |
| 07 | `test_concurrent_conversation_storage.py` | 4 | PASS | 14.13s |
| 08 | `test_conversational_intelligence_and_context.py` | 11 | PASS | 8.35s |
| 09 | `test_current_info_freshness.py` | 4 | PASS | 2.88s |
| 10 | `test_final_search_acceptance.py` | 10 | PASS | 17.16s |
| 11 | `test_memory_system_acceptance.py` | 15 | PASS | 2.96s |
| 12 | `test_model_router_acceptance.py` | 10 | PASS | 6.71s |
| 13 | `test_ocr_acceptance.py` | 15 | PASS | 4.16s |
| 14 | `test_phase1_8_adversarial_security.py` | 12 | PASS | 19.00s |
| 15 | `test_phase3_2_adversarial.py` | 30 | PASS | 12.28s |
| 16 | `test_phase3_3_adversarial.py` | 26 | PASS | 12.81s |
| 17 | `test_phase3_4_adversarial.py` | 30 | PASS | 4.65s |
| 18 | `test_phase3_5_adversarial.py` | 32 | PASS | 3.69s |
| 19 | `test_phase3_6_integration.py` | 28 | PASS | 3.26s |
| 20 | `test_privacy_and_secure_storage.py` | 11 | PASS | 6.20s |
| 21 | `test_production_hardening.py` | 20 | PASS | 5.63s |
| 22 | `test_search_provider_failover.py` | 15 | PASS | 18.83s |
| 23 | `test_search_quality_latency_hardening.py` | 10 | PASS | 2.40s |
| 24 | `test_selective_data_recovery.py` | 3 | PASS | 2.07s |
| 25 | `test_shield_defender_firewall_hardening.py` | 25 | PASS | 45.87s |
| 26 | `test_shield_defensive_actions_and_policies.py` | 35 | PASS | 19.69s |
| 27 | `test_shield_endpoint_access_hardening.py` | 20 | PASS | 24.01s |
| 28 | `test_shield_intelligence_and_hud.py` | 20 | PASS | 23.29s |
| 29 | `test_shield_status_accuracy.py` | 10 | PASS | 10.25s |
| 30 | `test_shield_telemetry_truth.py` | 20 | PASS | 33.68s |
| 31 | `test_shield_threat_detection_and_safeguards.py` | 35 | PASS | 14.64s |
| 32 | `test_startup_and_dependency_hardening.py` | 10 | PASS | 9.18s |
| 33 | `test_startup_and_lifecycle_scenarios.py` | 9 | PASS | 6.08s |
| 34 | `test_tavily_quota_handling.py` | 6 | PASS | 4.85s |
| 35 | `test_test_environment_isolation.py` | 21 | PASS | 13.37s |

## 3. Grand Total Test Metrics
- Non-Browser Python Suite: 537 / 537 PASSED
- Browser Playwright Acceptance Suite: 16 / 16 PASSED
- **Total Combined Regression Suite**: **553 / 553 PASSED (100.0%)**
- Zero regressions across security, memory, intent routing, research grounding, and PC protection.
