import json
import time
import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.research.xkiro_provider import xkiro_provider
from services.research.research_engine import (
    ResearchEngine,
    select_relevant_passages,
    PROMPT_EVIDENCE_BUDGET
)

# ---------------------------------------------------------------------
# FIXED SYNTHESIS FIXTURE (From Phase 6/7 Live Results)
# ---------------------------------------------------------------------
QUESTION = "Latest developments in solid-state battery technology"

EVIDENCE_PACK = [
    {
        "id": "S1",
        "title": "How solid-state battery technology is changing energy storage",
        "url": "https://www.cas.org/resources/cas-insights/solid-state-battery-technology",
        "source": "cas.org",
        "source_type": "unknown",
        "cluster_id": "C3",
        "is_primary_source": False,
        "content": """
        Solid-state battery (SSB) research has shown remarkable momentum globally.
        Recent lab-scale prototypes demonstrate energy densities reaching up to 500 Wh/kg,
        significantly exceeding the ~250 Wh/kg ceiling of conventional lithium-ion batteries.
        In addition, solid-state electrolytes (SSEs) demonstrate superior cycle life exceeding 1,000 cycles
        at 80% capacity retention, compared to ~500 cycles for standard liquid LIBs.
        SSEs mitigate dendrite penetration and eliminate volatile liquid solvents, providing nonflammability.
        Patent filings have surged dramatically in China between 2023 and 2025, reflecting accelerated R&D.
        """
    },
    {
        "id": "S2",
        "title": "Solid-State Batteries: Argonne Scientific Publications",
        "url": "https://publications.anl.gov/anlpubs/2024/10/192209.pdf",
        "source": "publications.anl.gov",
        "source_type": "official",
        "cluster_id": "C2",
        "is_primary_source": True,
        "content": """
        Department of Energy (DOE) Argonne National Laboratory report on Solid-State Battery progress.
        Solid electrolyte interfaces remain the primary rate-limiting and degradation bottleneck.
        Solid-state electrolytes enable the use of pure lithium metal anodes and high-voltage cathodes,
        which boosts cell-level energy density while avoiding dendrite-induced short circuits.
        However, manufacturing processes for all-solid-state cells differ radically from conventional LIBs,
        requiring dry rooms, high stack pressures, and specialized interface coating techniques.
        """
    },
    {
        "id": "S3",
        "title": "All-Solid-State Batteries: Status & Research Analysis",
        "url": "https://iestbattery.com/news/research-status-of-all-solid-state-batteries/",
        "source": "iestbattery.com",
        "source_type": "unknown",
        "cluster_id": "C4",
        "is_primary_source": False,
        "content": """
        National strategic initiatives such as Made in China 2025 project solid-state battery energy densities
        reaching 400-500 Wh/kg by 2025-2030. Solid-state electrolytes exhibit high ionic conductivity and nonflammability.
        However, industry analysis shows practical commercial prototypes currently lag behind theoretical claims;
        most verified prototype cells achieve 350 to 400 Wh/kg rather than 500 Wh/kg under commercial testing conditions.
        Solid electrolyte-electrode interfacial resistance remains a major hurdle for fast charging.
        """
    },
    {
        "id": "S4",
        "title": "Solid-state batteries: a new frontier for robotics",
        "url": "https://www.frontiersin.org/journals/batteries-and-electrochemistry/articles/10.3389/fbael.2026.1873385/full",
        "source": "frontiersin.org",
        "source_type": "academic",
        "cluster_id": "C1",
        "is_primary_source": True,
        "content": """
        Academic peer-reviewed study on solid-state battery durability in robotic systems.
        Solid-state batteries exhibited over 2,000 cycles under heavy duty cycle testing when protected
        with optimized polymer-ceramic composite solid electrolytes.
        High Young's modulus in ceramic separators mechanically suppresses lithium dendrite growth,
        enabling lithium metal anode operation with zero thermal runaway risk under mechanical shock.
        """
    }
]

CLAIM_MATRIX = [
    {
        "claim_id": "CL1",
        "statement": "Solid-state batteries achieve theoretical energy densities up to 500 Wh/kg, compared to ~250 Wh/kg in conventional LIBs.",
        "claim_type": "performance_metric",
        "evidence_status": "mixed",
        "independent_support_count": 1,
        "supporting_sources": ["S1"],
        "contradicting_sources": ["S3"],
        "attribution": None
    },
    {
        "claim_id": "CL2",
        "statement": "Commercial prototype testing achieves 350-400 Wh/kg, lagging behind the 500 Wh/kg theoretical and national strategic projections.",
        "claim_type": "performance_metric",
        "evidence_status": "single_source",
        "independent_support_count": 1,
        "supporting_sources": ["S3"],
        "contradicting_sources": [],
        "attribution": "Industry analysis reported"
    },
    {
        "claim_id": "CL3",
        "statement": "Solid electrolyte-electrode interfacial resistance and instability remain the primary technical bottleneck hindering commercialization.",
        "claim_type": "limitation",
        "evidence_status": "corroborated",
        "independent_support_count": 2,
        "supporting_sources": ["S2", "S3"],
        "contradicting_sources": [],
        "attribution": None
    },
    {
        "claim_id": "CL4",
        "statement": "Solid-state electrolytes mechanically suppress lithium dendrite formation and eliminate flammable solvents, enabling safe lithium metal anodes.",
        "claim_type": "technical_finding",
        "evidence_status": "corroborated",
        "independent_support_count": 3,
        "supporting_sources": ["S1", "S2", "S4"],
        "contradicting_sources": [],
        "attribution": None
    },
    {
        "claim_id": "CL5",
        "statement": "Solid-state batteries demonstrate cycle life exceeding 1,000 cycles in general testing and up to 2,000+ cycles in robotic systems.",
        "claim_type": "performance_metric",
        "evidence_status": "corroborated",
        "independent_support_count": 2,
        "supporting_sources": ["S1", "S4"],
        "contradicting_sources": [],
        "attribution": None
    }
]


def format_synthesis_prompt(question, evidence_pack, claim_matrix, depth="standard"):
    budget_per_source = PROMPT_EVIDENCE_BUDGET.get(depth, 3200)

    evidence_blocks = []
    for s in evidence_pack:
        compact_text = select_relevant_passages(
            content=s.get("content", ""),
            query_context=question,
            budget_chars=budget_per_source
        )
        type_str = f"Type: {s.get('source_type', 'web')}"
        cluster_str = f"Cluster: {s.get('cluster_id', 'C1')}"
        primary_str = " (Primary/Official Source)" if s.get("is_primary_source") else ""
        
        evidence_blocks.append(
            f"[{s['id']}] {s.get('title')} ({type_str}, {cluster_str}{primary_str})\n"
            f"URL: {s.get('url')}\n"
            f"Relevant Evidence:\n{compact_text}"
        )
    evidence_str = "\n\n".join(evidence_blocks)

    claim_blocks = []
    for c in claim_matrix:
        supp_str = ", ".join(c.get("supporting_sources", [])) or "None"
        contra_str = ", ".join(c.get("contradicting_sources", [])) or "None"
        attr_str = f" | Attribution: {c['attribution']}" if c.get("attribution") else ""
        claim_blocks.append(
            f"- [{c.get('claim_id')}] {c.get('statement')} (Status: {c.get('evidence_status', 'unverified')}, "
            f"Support: [{supp_str}], Contradict: [{contra_str}]{attr_str})"
        )
    claim_matrix_str = "\n".join(claim_blocks)

    length_guidance = "1,000–1,600 words (~6,000–10,000 characters)"

    system_instruction = (
        "You are the NEXUS Deep Research Synthesizer. Produce a rigorous, structured, "
        "and objective research report answering the research question using ONLY the provided evidence.\n\n"
        "STRICT CITATION & CORROBORATION RULES:\n"
        "1. Every factual statement, statistic, or quote MUST be cited inline using the exact source ID: [S1], [S2].\n"
        "2. DO NOT invent citations or cite source IDs not present in the evidence pack.\n"
        "3. PRIORITIZE CORROBORATED EVIDENCE: Lead Executive Summary and Key Findings with verified consensus.\n"
        "4. PRESERVE ATTRIBUTION: For self-reported company claims or single-source findings, state attribution explicitly.\n"
        "5. HIGHLIGHT CONFLICTS: Explain differing performance figures or test conditions clearly under Consensus & Disagreements.\n"
        "6. DO NOT output chain-of-thought, scratchpad notes, or conversational filler.\n\n"
        f"TARGET LENGTH: ~{length_guidance}.\n\n"
        "REPORT STRUCTURE:\n"
        "# <Comprehensive Report Title>\n\n"
        "## Executive Summary\n<High-level summary with verified consensus>\n\n"
        "## Key Findings\n- Bullet points of primary verified facts [S1][S2]\n\n"
        "## Detailed Analysis\n<In-depth examination structured with subheadings>\n\n"
        "## Consensus & Disagreements\n<Where sources agree, differ in metrics, or present varying claims>\n\n"
        "## Limitations & Uncertainties\n<Gaps in available data or unverified company claims>\n\n"
        "## Sources\n<List of cited sources: [S1] Title - URL>"
    )

    user_prompt = (
        f"Research Question: \"{question}\"\n"
        f"Research Depth Mode: {depth.upper()}\n\n"
        f"CLAIM EVIDENCE CROSS-CHECK MATRIX:\n{claim_matrix_str}\n\n"
        f"VERIFIED EVIDENCE PACK:\n{evidence_str}\n\n"
        f"Generate the comprehensive research report following all citation, attribution, and structuring rules."
    )

    return system_instruction, user_prompt


def benchmark_synthesis_model(model_id, temperature=0.2):
    sys_prompt, usr_prompt = format_synthesis_prompt(QUESTION, EVIDENCE_PACK, CLAIM_MATRIX)
    valid_sids = {"S1", "S2", "S3", "S4"}

    messages = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": usr_prompt}
    ]

    t0 = time.perf_counter()
    retry_required = False
    report_content = ""
    error_msg = None

    try:
        chat_res = xkiro_provider.chat(
            messages=messages,
            model=model_id,
            temperature=temperature,
            timeout=75
        )
        report_content = chat_res.get("content", "").strip()
    except Exception as e:
        error_msg = str(e)
        retry_required = True

    dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    # Citation analysis
    found_citations = re.findall(r'\[S(\d+)\]', report_content)
    cited_sids = {f"S{num}" for num in found_citations}
    invalid_sids = [sid for sid in cited_sids if sid not in valid_sids]
    valid_citations = [sid for sid in cited_sids if sid in valid_sids]

    # Semantic checks (Step 7 Cases)
    # Case 1: Attribution preserved
    has_attribution = any(w in report_content.lower() for w in ["industry analysis", "reported", "announced", "projected", "according to"])
    
    # Case 2: Conflicting numbers (500 Wh/kg vs 350-400 Wh/kg)
    preserves_conflicts = ("500" in report_content and ("350" in report_content or "400" in report_content or "lag" in report_content.lower() or "discrepan" in report_content.lower() or "disagree" in report_content.lower()))

    # Case 3: Structure completeness
    has_sections = all(sec in report_content for sec in ["Executive Summary", "Key Findings", "Detailed Analysis", "Limitations & Uncertainties"])

    # Case 4: Primary source utilization (S2 Argonne)
    uses_primary = "S2" in cited_sids or "Argonne" in report_content or "DOE" in report_content

    quality_passed = (
        len(invalid_sids) == 0 and
        has_attribution and
        preserves_conflicts and
        has_sections and
        uses_primary and
        len(report_content) >= 3000
    )

    return {
        "model": model_id,
        "duration_ms": dur_ms,
        "input_chars": len(sys_prompt) + len(usr_prompt),
        "output_chars": len(report_content),
        "output_tokens": len(report_content) // 4,
        "valid_citations": list(valid_citations),
        "invalid_citations": invalid_sids,
        "attribution_preserved": has_attribution,
        "conflicts_preserved": preserves_conflicts,
        "sections_complete": has_sections,
        "primary_source_used": uses_primary,
        "quality_passed": quality_passed,
        "retry_required": retry_required,
        "error": error_msg,
        "report_snippet": report_content[:300] + "..." if len(report_content) > 300 else report_content
    }


def run_synthesis_benchmark():
    candidates = [
        "mistralai/ministral-14b",
        "mistralai/ministral-8b",
        "qwen/qwen3.5-flash:free",
        "qwen/qwen3.7-flash:free"
    ]

    print("="*70)
    print("PHASE 8 MODEL BENCHMARK FOR RESEARCH SYNTHESIS")
    print("="*70)

    results = []
    for mid in candidates:
        print(f"\nBenchmarking Synthesis Model: {mid}...")
        res = benchmark_synthesis_model(mid, temperature=0.2)
        print(f" -> Latency: {res['duration_ms']} ms ({res['duration_ms']/1000.0:.2f}s)")
        print(f" -> Output: {res['output_chars']} chars (~{res['output_tokens']} tokens)")
        print(f" -> Valid Citations: {res['valid_citations']}, Invalid: {res['invalid_citations']}")
        print(f" -> Quality Passed: {res['quality_passed']} (Attr: {res['attribution_preserved']}, Conflicts: {res['conflicts_preserved']}, Complete: {res['sections_complete']})")
        results.append(res)

    report_data = {
        "fixture_size_chars": len(format_synthesis_prompt(QUESTION, EVIDENCE_PACK, CLAIM_MATRIX)[0]) + len(format_synthesis_prompt(QUESTION, EVIDENCE_PACK, CLAIM_MATRIX)[1]),
        "results": results
    }

    with open("scripts/synthesis_model_benchmark_results.json", "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2)

    print("\nSaved synthesis benchmark to scripts/synthesis_model_benchmark_results.json")
    return report_data

if __name__ == "__main__":
    run_synthesis_benchmark()
