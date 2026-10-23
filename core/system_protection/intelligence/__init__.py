"""
NEXUS Shield Phase 5: Jarvis-Style Security Intelligence & Explanation Subsystem.

Combines intent classification, cross-phase evidence retrieval, grounding validation,
and deterministic/LLM synthesis into a calm, evidence-grounded security assistant.
"""

from .evidence_models import (
    SecurityEvidence,
    SecurityExplanation,
    ClaimCategory,
    EvidenceQuality,
    DetailMode,
)
from .security_intent import (
    SecurityIntentType,
    SecurityIntentClassifier,
    security_intent_classifier,
)
from .security_context import (
    SecurityContext,
    SecurityConversationContextManager,
    security_context_manager,
)
from .evidence_retriever import (
    EvidenceRetriever,
    evidence_retriever,
)
from .recommendation_engine import (
    SafeRecommendationId,
    RecommendationEngine,
    recommendation_engine,
)
from .grounding_validator import (
    GroundingValidator,
    grounding_validator,
)
from .explanation_engine import (
    ExplanationEngine,
    explanation_engine,
)


class ShieldIntelligenceService:
    """
    High-level facade for Phase 5 conversational security awareness.
    Exposes question answering, briefings, evidence lookup, and context binding.
    """

    def __init__(
        self,
        engine: ExplanationEngine = explanation_engine,
        retriever: EvidenceRetriever = evidence_retriever,
        context_mgr: SecurityConversationContextManager = security_context_manager
    ):
        self.engine = engine
        self.retriever = retriever
        self.context_mgr = context_mgr

    def ask(
        self,
        question: str,
        context: Optional[dict] = None,
        detail: str = "standard",
        session_id: str = "default",
        use_llm: bool = True,
        detail_mode: Optional[str] = None,
    ) -> SecurityExplanation:
        """Processes user security question through the evidence-first pipeline."""
        chosen_detail = detail_mode or detail or "standard"
        ctx_obj = self.context_mgr.update_context(session_id, question, context)
        return self.engine.explain(
            query=question,
            context=ctx_obj,
            detail_mode=chosen_detail,
            session_id=session_id,
            use_llm=use_llm
        )

    def get_briefing(
        self,
        window_minutes: int = 60,
        detail: str = "standard"
    ) -> SecurityExplanation:
        """Produces a recent security briefing across all 4 phases."""
        ctx = SecurityContext(time_window_minutes=window_minutes)
        return self.engine.explain(
            query=f"Give me a security briefing for the last {window_minutes} minutes",
            context=ctx,
            detail_mode=detail,
            use_llm=False
        )

    def get_assessment_context(self, assessment_id: str) -> dict:
        """Retrieves structured evidence pack and explanation context for a specific assessment."""
        ctx = SecurityContext(selected_assessment_id=assessment_id)
        evidence = self.retriever.retrieve(
            intent=SecurityIntentType.WHY_RISK_SCORE,
            context=ctx,
            query=f"Explain assessment {assessment_id}"
        )
        return {
            "assessment_id": assessment_id,
            "evidence_count": len(evidence),
            "evidence": [e.to_dict() for e in evidence]
        }

    def get_evidence_item(self, evidence_id: str) -> Optional[dict]:
        """Looks up a single evidence item by ID from recent telemetry."""
        ctx = SecurityContext()
        pack = self.retriever.retrieve(SecurityIntentType.RECENT_ACTIVITY, ctx, "recent activity")
        for item in pack:
            if item.evidence_id == evidence_id or item.raw_reference_id == evidence_id:
                return item.to_dict()
        return None


# Global singleton instance
shield_intelligence_service = ShieldIntelligenceService()

__all__ = [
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
