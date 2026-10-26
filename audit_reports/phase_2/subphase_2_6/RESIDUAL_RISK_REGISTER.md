# NEXUS Shield Sub-Phase 2.6: Residual Risk Register

## 1. Executive Summary
This document registers all identified residual risks, architectural limitations, and operational caveats associated with NEXUS Shield upon the completion of Phase 2. Each entry includes its risk rating, root cause, current compensating controls, and future recommendations.

---

## 2. Residual Risk Register

| Risk ID | Title & Vulnerability | Severity | Likelihood | Compensating Controls in Place | Recommended Future Treatment |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **RR-01** | **Unprivileged CIM/WMI Restriction**<br>Standard user or sandboxed execution restricts direct Windows Defender WMI queries (`Get-MpComputerStatus`). | Low | High | Shield falls back cleanly to registry inspection (`HKLM\SOFTWARE\Policies\...`), marks evidence as `CONFIGURATION_ONLY`, and sets badge to `COLLECTION_ERROR` without inventing false positive incidents. | Document prerequisite requirement for administrator elevation if authoritative live Defender CIM metrics are desired. |
| **RR-02** | **Task Scheduler Enumeration Policy Barrier**<br>`schtasks.exe` access denied in restricted group policy environments. | Low | Medium | Safeguard detects permission failure, flags status `UNAVAILABLE_DUE_TO_PERMISSIONS`, and renders prominent banner `#shield-tasks-perm-banner`. Never fabricates task deletions. | In enterprise deployments, configure appropriate service account DACLs for task inspection. |
| **RR-03** | **Dry-Run Enforcement vs. User Expectation**<br>Owner approves action expecting immediate physical process termination or file deletion. | Low | Low | HUD explicitly displays `"DRY-RUN SIMULATION COMPLETED"` with badge `"[SIMULATED DRY-RUN]"`. API returns simulation details. Zero live OS disruption. | Retain `dry_run` mode until explicit owner operational transition criteria are reviewed in subsequent operational phases. |
| **RR-04** | **Replay Protection on Stale Challenges**<br>Attacker intercepts or re-uses expired challenge tokens. | High | Low | Single-use challenge tokens with 300s TTL, SHA-256 hashing, session binding, and immediate burning upon initial consumption. Replays fail closed. | No change needed; control is verified and robust. |
| **RR-05** | **AI Hallucination in Security Advisories**<br>LLM attempts to invent non-existent malware or claim unverified protection. | Medium | Low | Evidence-grounded 4-part architecture enforces explicit separation of Observed Facts, Inferences, Uncertainties, and Recommendations. Pre-computed deterministic facts passed into context. | Continuous regression testing of prompt templates. |
| **RR-06** | **TOCTOU File Tampering Prior to Execution**<br>Target file is modified or replaced between detection and owner approval. | High | Low | Mandatory pre-execution TOCTOU check re-verifies file existence and SHA-256 hash. If hash mismatches, execution is cancelled with `TARGET_CHANGED`. | Control verified in automated tests and Playwright workflow. |

---

## 3. Operational Safety Attestation
All registered residual risks have effective compensating controls in place. There are **zero uncontained critical vulnerabilities** that could compromise host integrity, execute unauthorized commands, or bypass human owner approval.
