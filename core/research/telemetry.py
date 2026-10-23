import time
import uuid
import datetime
import threading
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field, asdict

_local = threading.local()

def generate_request_id() -> str:
    """Generates standardized request ID: NEXUS-YYYYMMDD-XXXXXXXX"""
    day_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    rand_suffix = uuid.uuid4().hex[:8].upper()
    return f"NEXUS-{day_str}-{rand_suffix}"

def get_current_trace() -> Optional['PerformanceTrace']:
    return getattr(_local, 'trace', None)

def set_current_trace(trace: Optional['PerformanceTrace']):
    _local.trace = trace

# Production Latency Budgets (Soft & Hard targets)
LATENCY_BUDGETS = {
    "intent_ms": 10.0,
    "tavily_ms": 3000.0,
    "verification_ms": 20.0,
    "evidence_ms": 20.0,
    "citation_ms": 20.0,
    "local_overhead_ms": 50.0
}

@dataclass
class PerformanceTrace:
    request_id: str = field(default_factory=generate_request_id)
    query: str = ''
    benchmark_type: str = 'FULL CURRENT INFORMATION'
    cache_status: str = 'MISS'

    # Monotonic high-res stage timings (ms)
    intent_ms: float = 0.0
    search_ms: float = 0.0
    verification_ms: float = 0.0
    evidence_ms: float = 0.0
    llm_ms: float = 0.0
    citation_ms: float = 0.0
    total_ms: float = 0.0

    # Real Provider Call Counters (incremented at transport boundary)
    tavily_calls: int = 0
    gemini_calls: int = 0
    tavily_real: bool = False
    gemini_real: bool = False

    # Provider & Model Metadata
    provider: str = ''
    model: str = ''
    fallback_used: bool = False
    fallback_provider: Optional[str] = None
    circuit_breaker_tripped: bool = False

    # Source & Verification Counts
    source_count: int = 0
    accepted_source_count: int = 0

    # Correctness & Validity
    grounding_pass: bool = False
    citation_integrity_pass: bool = False
    source_verification_pass: bool = False
    failover_pass: bool = True
    memory_pass: bool = True

    benchmark_valid: bool = False
    invalid_reasons: List[str] = field(default_factory=list)

    def calculate_integrity(self) -> Dict[str, Any]:
        stage_sum = round(
            self.intent_ms +
            self.search_ms +
            self.verification_ms +
            self.evidence_ms +
            self.llm_ms +
            self.citation_ms,
            2
        )
        diff_ms = round(abs(self.total_ms - stage_sum), 2)
        timing_pass = diff_ms <= max(50.0, self.total_ms * 0.05)
        local_overhead_ms = round(
            self.intent_ms + self.verification_ms + self.evidence_ms + self.citation_ms + diff_ms,
            2
        )
        return {
            'stage_sum_ms': stage_sum,
            'measured_total_ms': self.total_ms,
            'difference_ms': diff_ms,
            'timing_pass': timing_pass,
            'local_overhead_ms': local_overhead_ms
        }

    def evaluate_validity(self):
        self.invalid_reasons = []
        if self.benchmark_type == 'FULL CURRENT INFORMATION':
            if self.cache_status != 'MISS':
                self.invalid_reasons.append('Cache must be MISS for valid benchmark')
            if not self.tavily_real or self.tavily_calls < 1:
                self.invalid_reasons.append('Real Tavily call was not executed')
            if not self.gemini_real and not self.fallback_used:
                self.invalid_reasons.append('Real Gemini synthesis call was not executed')
            if not self.grounding_pass:
                self.invalid_reasons.append('Grounding test failed')
            if not self.citation_integrity_pass:
                self.invalid_reasons.append('Citation integrity test failed')
            if self.total_ms < 500:
                self.invalid_reasons.append('Total latency unrealistically low (<500ms)')

            self.benchmark_valid = (len(self.invalid_reasons) == 0)
        elif self.benchmark_type == 'SEARCH-ONLY':
            self.benchmark_valid = (self.tavily_real and self.tavily_calls >= 1)
        elif self.benchmark_type == 'GEMINI-ONLY':
            self.benchmark_valid = (self.gemini_real and self.gemini_calls >= 1)

    def check_latency_budgets(self) -> Dict[str, Any]:
        """Checks compliance against local overhead budgets."""
        integ = self.calculate_integrity()
        return {
            "intent_budget_pass": self.intent_ms <= LATENCY_BUDGETS["intent_ms"] * 2,
            "verification_budget_pass": self.verification_ms <= LATENCY_BUDGETS["verification_ms"],
            "evidence_budget_pass": self.evidence_ms <= LATENCY_BUDGETS["evidence_ms"],
            "citation_budget_pass": self.citation_ms <= LATENCY_BUDGETS["citation_ms"],
            "local_overhead_budget_pass": integ["local_overhead_ms"] <= LATENCY_BUDGETS["local_overhead_ms"]
        }

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d['real_tavily_call'] = bool(self.tavily_real and self.tavily_calls >= 1)
        d['real_gemini_call'] = bool(self.gemini_real and self.gemini_calls >= 1)
        d['cache_hit'] = bool(self.cache_status == 'HIT')
        d['timing_integrity'] = self.calculate_integrity()
        d['budget_compliance'] = self.check_latency_budgets()
        return d
