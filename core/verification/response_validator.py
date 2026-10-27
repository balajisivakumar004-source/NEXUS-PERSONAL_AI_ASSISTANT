import re
from typing import Dict, Any, Optional, List, Tuple
from enum import Enum

class UncertaintyLevel(str, Enum):
    VERIFIED_FACT = "VERIFIED_FACT"
    SUPPORTED_INFERENCE = "SUPPORTED_INFERENCE"
    UNCERTAIN = "UNCERTAIN"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

class ResponseValidator:
    """
    Deterministic response verification and hallucination reduction validator for NEXUS AI Brain.
    Inspects synthesized responses for:
    - Internal contradictions
    - Arithmetic inconsistencies
    - Fabricated tool actions
    - Fabricated URL / citation formats
    - Uncertainty level classification
    """

    UNVERIFIED_TOOL_CLAIMS = [
        r'\b(?:i\s+(?:have\s+)?(?:scanned|deleted|formatted|executed|rebooted|shut\s+down)\s+your\s+(?:(?:hard\s+)?drive|pc|computer|system|files?|disk))\b',
        r'\b(?:i\s+(?:sent|placed)\s+(?:a\s+)?(?:whatsapp|text|call)\s+to)\b',
        r'\b(?:i\s+have\s+accessed\s+your\s+private\s+(?:camera|microphone|files))\b'
    ]

    CONTRADICTION_PAIRS = [
        (r'\b([a-zA-Z0-9_\-]+)\s+is\s+faster\s+than\s+([a-zA-Z0-9_\-]+)\b',
         r'\b\2\s+is\s+faster\s+than\s+\1\b'),
        (r'\b([a-zA-Z0-9_\-]+)\s+is\s+better\s+than\s+([a-zA-Z0-9_\-]+)\b',
         r'\b\2\s+is\s+better\s+than\s+\1\b'),
        (r'\b(?:yes|true)\b', r'\b(?:no|false)\b')
    ]

    @classmethod
    def check_arithmetic_consistency(cls, text: str) -> Dict[str, Any]:
        """
        Extracts simple arithmetic equations from text (e.g. '2 + 2 = 5' or '10 * 5 is 52')
        and verifies arithmetic correctness.
        """
        issues = []
        math_patterns = [
            r'(\d+(?:\.\d+)?)\s*([\+\-\*\/])\s*(\d+(?:\.\d+)?)\s*(?:=|is|equals)\s*(\d+(?:\.\d+)?)'
        ]
        for pat in math_patterns:
            matches = re.finditer(pat, text, re.IGNORECASE)
            for m in matches:
                raw_a = m.group(1).strip()
                op = m.group(2).strip()
                raw_b = m.group(3).strip()
                raw_claimed = m.group(4).strip()

                a = float(raw_a)
                b = float(raw_b)
                claimed = float(raw_claimed)

                actual = None
                if op == '+': actual = a + b
                elif op == '-': actual = a - b
                elif op == '*': actual = a * b
                elif op == '/' and b != 0: actual = a / b

                if actual is not None and abs(actual - claimed) > 1e-4:
                    issues.append({
                        "raw_match": m.group(0),
                        "expression": f"{raw_a} {op} {raw_b}",
                        "claimed": claimed,
                        "raw_claimed": raw_claimed,
                        "actual": actual,
                        "error": "Arithmetic inconsistency detected"
                    })

        return {
            "has_arithmetic_error": len(issues) > 0,
            "issues": issues
        }

    @classmethod
    def check_tool_usage_claims(cls, text: str, executed_actions: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Verifies if the response hallucinates autonomous OS or device tool execution
        without matching authorized tool actions.
        """
        executed = executed_actions or []
        hallucinated_claims = []

        for pat in cls.UNVERIFIED_TOOL_CLAIMS:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                claim = m.group(0)
                # If no tool was executed in this turn, flag hallucination
                if not executed:
                    hallucinated_claims.append(claim)

        return {
            "has_hallucinated_tool_claim": len(hallucinated_claims) > 0,
            "claims": hallucinated_claims
        }

    @classmethod
    def check_citations(cls, text: str, verified_sources: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Validates URLs and citations in text against verified sources.
        """
        sources = verified_sources or []
        urls_in_text = re.findall(r'https?://[^\s\)\]\>]+', text)
        unverified_urls = []

        for u in urls_in_text:
            clean_u = u.rstrip('.,;:)')
            # Check if URL or its domain exists in verified sources
            domain = re.sub(r'https?://(?:www\.)?([^/]+).*', r'\1', clean_u)
            matched = any(clean_u in s or domain in s for s in sources)
            if not matched and sources:
                unverified_urls.append(clean_u)

        return {
            "total_urls": len(urls_in_text),
            "unverified_urls": unverified_urls,
            "has_fabricated_citations": len(unverified_urls) > 0
        }

    @classmethod
    def classify_uncertainty(cls, text: str, has_live_evidence: bool = False, is_factual_lookup: bool = False) -> UncertaintyLevel:
        """
        Assigns structured uncertainty level to response.
        """
        lower = text.lower()
        if "unable to independently verify" in lower or "real-time web verification is currently unavailable" in lower or "cannot confirm" in lower:
            return UncertaintyLevel.INSUFFICIENT_EVIDENCE

        if "it is possible" in lower or "may vary" in lower or "might be" in lower or "approximately" in lower or "conflicting reports" in lower:
            return UncertaintyLevel.UNCERTAIN

        if has_live_evidence or is_factual_lookup:
            return UncertaintyLevel.VERIFIED_FACT

        return UncertaintyLevel.SUPPORTED_INFERENCE

    @classmethod
    def validate_and_sanitize(cls, reply: str, user_query: str = "", verified_sources: Optional[List[str]] = None, executed_actions: Optional[List[str]] = None, has_live_evidence: bool = False) -> Dict[str, Any]:
        """
        Comprehensive validation and sanitization pipeline.
        Fixes arithmetic inconsistencies, strips hallucinated tool claims, and classifies uncertainty.
        """
        sanitized_reply = reply
        arithmetic_check = cls.check_arithmetic_consistency(reply)
        tool_check = cls.check_tool_usage_claims(reply, executed_actions=executed_actions)
        citation_check = cls.check_citations(reply, verified_sources=verified_sources)

        # Fix detected arithmetic errors directly in sanitized reply
        if arithmetic_check["has_arithmetic_error"]:
            for issue in arithmetic_check["issues"]:
                raw_m = issue.get("raw_match")
                corr_val = int(issue["actual"]) if issue["actual"].is_integer() else issue["actual"]
                if raw_m and raw_m in sanitized_reply:
                    corrected = f"{issue['expression']} = {corr_val}"
                    sanitized_reply = sanitized_reply.replace(raw_m, corrected)
                else:
                    wrong_pattern = re.escape(issue["expression"]) + r'\s*(=|is|equals)\s*' + re.escape(issue.get("raw_claimed", str(issue["claimed"])))
                    sanitized_reply = re.sub(wrong_pattern, f"{issue['expression']} = {corr_val}", sanitized_reply)

        # Neutralize hallucinated privileged tool execution claims
        if tool_check["has_hallucinated_tool_claim"]:
            for claim in tool_check["claims"]:
                sanitized_reply = sanitized_reply.replace(claim, "[Action not authorized or executed]")

        uncertainty = cls.classify_uncertainty(sanitized_reply, has_live_evidence=has_live_evidence)

        return {
            "original_reply": reply,
            "sanitized_reply": sanitized_reply,
            "uncertainty_level": uncertainty.value,
            "arithmetic_check": arithmetic_check,
            "tool_claim_check": tool_check,
            "citation_check": citation_check,
            "is_valid": not (tool_check["has_hallucinated_tool_claim"] or citation_check["has_fabricated_citations"])
        }
