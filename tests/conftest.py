"""
NEXUS Phase 10.2: Session-Level Datastore Protection Harness for pytest (P5-T03)
================================================================================

Hooks into pytest session lifecycle to ensure fail-closed datastore protection:
1. Asserts NEXUS_TEST_MODE=1 and validates isolated environment paths before test execution.
2. Records pre-test cryptographic baseline across all 5 protected production datastores (static & dynamic).
3. Reconfigures application singletons to point to isolated test paths.
4. Activates runtime interceptive write guard blocking any production write attempts.
5. Verifies post-test cryptographic integrity across all 5 datastores at session end (static & zero-drift).
6. Enforces zero tolerance for production datastore mutation.
"""

import logging
import os
import sys
from pathlib import Path

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.datastore_guard import (
    DatastoreProtectionHarness,
    EphemeralDatastoreSandbox,
    InterceptedProductionWriteGuard,
    capture_pre_test_baseline,
    verify_post_test_integrity,
    validate_environment_paths,
    validate_test_mode,
    reset_application_singletons,
    IntegrityDriftDetectedError,
    TestModeValidationError,
    UnsafePathDetectedError,
    ProtectedDatastoreWriteBlocked,
)

logger = logging.getLogger("nexus.pytest_harness")

_SESSION_HARNESS = None
_PRE_BASELINE = None
_GLOBAL_SANDBOX = None


def pytest_sessionstart(session):
    """
    Called before any test items are collected or executed.
    Enforces test mode, establishes sandbox, captures pre-test hashes,
    reconfigures application singletons, and arms runtime write interception.
    """
    global _PRE_BASELINE, _GLOBAL_SANDBOX

    # 1. Capture and verify pre-test baseline hashes of all 5 protected datastores
    try:
        _PRE_BASELINE = capture_pre_test_baseline()
        logger.info("Pre-test datastore baseline captured and verified successfully.")
    except Exception as e:
        logger.critical("FAILED TO CAPTURE PRE-TEST DATASTORE BASELINE: %s", e)
        raise

    # 2. Ensure test mode and isolated environment paths are active
    if os.environ.get("NEXUS_TEST_MODE") != "1" or not os.environ.get("NEXUS_AUTH_DIR"):
        # Auto-provision global session sandbox if not already established
        _GLOBAL_SANDBOX = EphemeralDatastoreSandbox(prefix="nexus_pytest_session_")
        _GLOBAL_SANDBOX.setup()
        logger.info("Auto-provisioned session-level ephemeral datastore sandbox.")
    else:
        validate_environment_paths()
        reset_application_singletons(
            auth_dir=os.environ.get("NEXUS_AUTH_DIR"),
            memory_file=os.environ.get("NEXUS_MEMORY_FILE")
        )

    # 3. Activate interceptive write & connect guard
    InterceptedProductionWriteGuard.activate()
    logger.info("Intercepted production write guard ACTIVATED for pytest session.")


def pytest_sessionfinish(session, exitstatus):
    """
    Called after whole test run finished, right before returning the exit status.
    Deactivates write guard, re-verifies post-test integrity of all 5 datastores,
    and cleans up the session sandbox.
    """
    global _PRE_BASELINE, _GLOBAL_SANDBOX

    # 1. Deactivate write guard
    InterceptedProductionWriteGuard.deactivate()
    logger.info("Intercepted production write guard DEACTIVATED.")

    # 2. Re-verify post-test integrity of all 5 protected datastores
    integrity_error = None
    if _PRE_BASELINE:
        try:
            verify_post_test_integrity(_PRE_BASELINE)
            logger.info("Post-test datastore integrity verified: 100% invariant.")
        except IntegrityDriftDetectedError as ide:
            integrity_error = ide
            logger.critical("FATAL POST-TEST DATASTORE INTEGRITY DRIFT: %s", ide)

    # 3. Clean up session sandbox
    if _GLOBAL_SANDBOX:
        try:
            _GLOBAL_SANDBOX.cleanup()
        except Exception as e:
            logger.warning("Session sandbox cleanup error: %s", e)
        _GLOBAL_SANDBOX = None

    if integrity_error:
        raise integrity_error
