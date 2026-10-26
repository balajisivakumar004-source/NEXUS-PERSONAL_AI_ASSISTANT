"""
NEXUS Shield — Defensive Protection Subsystem.
Phase 1: Read-Only Security Posture Snapshot & Assessment.
Phase 2: Continuous Security Monitoring, Event Store, and Signals.

Rules:
- OBSERVE, DETECT, RECORD, CLASSIFY, DISPLAY
- NO CONTROL, NO REMEDIATION, NO AUTOMATIC ACTION
"""

from .models import (
    ShieldHealthState,
    DefenderStatus,
    FirewallProfileStatus,
    FirewallStatus,
    ThreatRecord,
    HealthDeduction,
    ShieldHealthEvaluation,
    SecuritySnapshot,
)
from .defender_monitor import DefenderMonitor
from .firewall_monitor import FirewallMonitor
from .threat_history import ThreatHistoryMonitor
from .security_health import SecurityHealthEvaluator
from .service import SystemProtectionService, system_protection_service

# Phase 2 Exports
from .events import (
    SecurityEvent,
    EventType,
    EventSeverity,
    ProcessRecord,
    StartupRecord,
    UsbDeviceRecord,
    SessionRecord,
    TaskRecord,
    ServiceRecord,
    TrustedDeviceRecord,
)
from .event_store import ShieldEventStore, shield_event_store
from .process_monitor import ProcessMonitor
from .startup_monitor import StartupMonitor
from .task_monitor import TaskMonitor
from .service_monitor import ServiceMonitor
from .usb_monitor import UsbMonitor
from .trusted_devices import TrustedDeviceManager, trusted_device_manager
from .login_monitor import LoginMonitor
from .monitor_service import ShieldMonitorService, shield_monitor_service

__all__ = [
    # Phase 1
    "ShieldHealthState",
    "DefenderStatus",
    "FirewallProfileStatus",
    "FirewallStatus",
    "ThreatRecord",
    "HealthDeduction",
    "ShieldHealthEvaluation",
    "SecuritySnapshot",
    "DefenderMonitor",
    "FirewallMonitor",
    "ThreatHistoryMonitor",
    "SecurityHealthEvaluator",
    "SystemProtectionService",
    "system_protection_service",
    # Phase 2
    "SecurityEvent",
    "EventType",
    "EventSeverity",
    "ProcessRecord",
    "StartupRecord",
    "TaskRecord",
    "ServiceRecord",
    "TrustedDeviceRecord",
    "UsbDeviceRecord",
    "SessionRecord",
    "ShieldEventStore",
    "ProcessMonitor",
    "StartupMonitor",
    "TaskMonitor",
    "ServiceMonitor",
    "UsbMonitor",
    "TrustedDeviceManager",
    "trusted_device_manager",
    "LoginMonitor",
    "ShieldMonitorService",
    "shield_monitor_service",
    # Phase 3
    "SecuritySignal",
    "SignalType",
    "ThreatAssessment",
    "ThreatLevel",
    "ThreatStatus",
    "ThreatConfidence",
    "SecurityAlert",
    "SignalEngine",
    "CorrelationEngine",
    "ThreatScoringEngine",
    "ThreatStore",
    "AlertEngine",
    "ThreatMonitoringService",
    "threat_monitoring_service",
    # Phase 4
    "SecurityPolicy",
    "DefensiveActionRequest",
    "ActionAuditEntry",
    "TrustedItem",
    "ChallengeToken",
    "DefensiveActionType",
    "ActionAuthorizationLevel",
    "ActionStatus",
    "is_valid_transition",
    "TrustScope",
    "USBTrustLevel",
    "ShieldActionStore",
    "shield_action_store",
    "PolicyEngine",
    "policy_engine",
    "SecurityActionProvider",
    "MockSecurityActionProvider",
    "WindowsSecurityActionProvider",
    "ActionExecutor",
    "action_executor",
    "ApprovalService",
    "approval_service",
    "ChallengeManager",
    "challenge_manager",
    # Phase 5
    "SecurityEvidence",
    "SecurityExplanation",
    "ClaimCategory",
    "EvidenceQuality",
    "DetailMode",
    "SecurityIntentType",
    "SecurityIntentClassifier",
    "security_intent_classifier",
    "SecurityContext",
    "SecurityConversationContextManager",
    "security_context_manager",
    "EvidenceRetriever",
    "evidence_retriever",
    "SafeRecommendationId",
    "RecommendationEngine",
    "recommendation_engine",
    "GroundingValidator",
    "grounding_validator",
    "ExplanationEngine",
    "explanation_engine",
    "ShieldIntelligenceService",
    "shield_intelligence_service",
]

# Phase 3 Exports
from .threat_models import (
    SecuritySignal,
    SignalType,
    ThreatAssessment,
    ThreatLevel,
    ThreatStatus,
    ThreatConfidence,
    SecurityAlert,
)
from .signal_engine import SignalEngine
from .correlation_engine import CorrelationEngine
from .threat_scoring import ThreatScoringEngine
from .threat_store import ThreatStore
from .alert_engine import AlertEngine
from .threat_service import ThreatMonitoringService, threat_monitoring_service

# Phase 4 Exports
from .policy_models import (
    SecurityPolicy,
    DefensiveActionRequest,
    ActionAuditEntry,
    TrustedItem,
    ChallengeToken,
    DefensiveActionType,
    ActionAuthorizationLevel,
    ActionStatus,
    is_valid_transition,
    TrustScope,
    USBTrustLevel,
)
from .action_store import ShieldActionStore, shield_action_store
from .policy_engine import PolicyEngine, policy_engine
from .action_executor import (
    SecurityActionProvider,
    MockSecurityActionProvider,
    WindowsSecurityActionProvider,
    ActionExecutor,
    action_executor,
)
from .approval_service import ApprovalService, approval_service
from .challenge_manager import ChallengeManager, challenge_manager

# Phase 5 Exports
from .intelligence import (
    SecurityEvidence,
    SecurityExplanation,
    ClaimCategory,
    EvidenceQuality,
    DetailMode,
    SecurityIntentType,
    SecurityIntentClassifier,
    security_intent_classifier,
    SecurityContext,
    SecurityConversationContextManager,
    security_context_manager,
    EvidenceRetriever,
    evidence_retriever,
    SafeRecommendationId,
    RecommendationEngine,
    recommendation_engine,
    GroundingValidator,
    grounding_validator,
    ExplanationEngine,
    explanation_engine,
    ShieldIntelligenceService,
    shield_intelligence_service,
)


