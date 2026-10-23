import json
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.research.research_engine import ResearchEngine, select_relevant_passages, PROMPT_EVIDENCE_BUDGET

def run_prompt_size_benchmark():
    engine = ResearchEngine()
    
    # Representative benchmark source articles (~50,000 characters total)
    sources = [
        {
            "id": "S1",
            "title": "Breakthrough in Solid-State Battery Energy Density and Oxide Electrolytes",
            "url": "https://example.com/ssb-advancements",
            "source_type": "academic",
            "cluster_id": "C1",
            "content": """
            Cookie Policy: We use cookies to improve your browsing experience. Accept all cookies.
            Subscribe to our newsletter for daily engineering updates. Contact us | Privacy Policy | Terms of Service.
            
            Solid-state battery research has accelerated rapidly in 2024. Researchers at the National Laboratory
            have successfully demonstrated a novel garnet-type solid electrolyte reaching an ionic conductivity
            of 1.2 x 10^-3 S/cm at 25 °C. The full-cell prototype demonstrated a record energy density of 480 Wh/kg
            at the cell level, with over 1,200 charge-discharge cycles while retaining 88% capacity at C/3 rate.
            
            The high energy density is enabled by pairing a thin lithium metal anode (20 µm) with a high-nickel
            NMC811 cathode. The critical current density before dendrite penetration exceeded 15 mA/cm^2 under
            an applied stack pressure of 5 MPa.
            
            Navigation Menu: Home > Technologies > Batteries > Solid State.
            Related Articles: Electric Vehicle Trends 2024, Hydrogen Fuel Cell Innovations, Lithium Market Dynamics.
            Copyright 2024 Academic Press. All rights reserved.
            """ * 4
        },
        {
            "id": "S2",
            "title": "QuantumVolt Announces 500 Wh/kg Commercial Solid-State Pilot Line",
            "url": "https://quantumvolt.com/press-release-2024",
            "source_type": "official",
            "cluster_id": "C2",
            "content": """
            [Sign in to your account] [View Cart] [Careers at QuantumVolt]
            
            QuantumVolt today announced the commissioning of its first automated pilot manufacturing line
            capable of producing 10 MWh annually of next-generation solid-state battery cells. QuantumVolt claimed
            its proprietary sulfide-based electrolyte achieves an industry-leading 500 Wh/kg energy density
            with fast-charging capability of 10% to 80% state-of-charge in under 12 minutes.
            
            According to the company, commercial deliveries to automotive OEM partners are scheduled for late 2025.
            However, independent third-party laboratory verification of the 500 Wh/kg specification remains pending,
            and initial automotive validation cells operate under elevated pressure requirements of 8 MPa.
            
            Follow QuantumVolt on Twitter, LinkedIn, and YouTube.
            Investor Relations Contact: ir@quantumvolt.com | Legal Disclaimer: Forward-looking statements.
            """ * 5
        },
        {
            "id": "S3",
            "title": "Independent Evaluation of Automotive Solid-State Battery Commercialization Timelines",
            "url": "https://batterytechreview.com/industry-analysis",
            "source_type": "industry",
            "cluster_id": "C3",
            "content": """
            Advertisement: Best EV Chargers for 2024. Click here to learn more.
            GDPR Notice: Manage your tracking preferences here.
            
            A comprehensive survey of automotive OEMs reveals significant discrepancies between prototype
            claims and commercial readiness. While startup press releases tout 500 Wh/kg and commercial delivery
            by 2025, automotive tier-1 suppliers project realistic volume manufacturing of all-solid-state batteries
            will not occur before 2028-2030 due to roll-to-roll manufacturing yield and interfacial impedance growth.
            
            Current state-of-the-art semi-solid (hybrid liquid-solid) cells achieve 360 Wh/kg in production vehicles,
            whereas true all-solid-state cells tested in automotive temperature ranges (-20 °C to 60 °C) continue
            to experience interfacial void formation and cycle life degradation below 600 cycles.
            
            Subscribe for $9.99/mo to read the full report.
            Share this article on Facebook, Twitter, WhatsApp.
            """ * 5
        },
        {
            "id": "S4",
            "title": "DOE Battery500 Consortium 2024 Progress Report",
            "url": "https://energy.gov/eere/vehicles/battery500-progress",
            "source_type": "official",
            "cluster_id": "C4",
            "content": """
            An official website of the United States government. Here's how you know.
            Department of Energy - Office of Energy Efficiency & Renewable Energy.
            
            The Battery500 Consortium has released its 2024 progress summary focusing on 500 Wh/kg pouch cells.
            Key achievements include demonstrated 450 Wh/kg pouch cells with 400 cycles under realistic EV testing
            protocols. The team identified that sulfide electrolyte chemical stability against lithium metal anodes
            can be dramatically enhanced using atomic layer deposition (ALD) of protective interlayers.
            
            Principal investigators emphasized that interfacial resistance at the solid-solid boundary remains
            the primary rate-limiting step during high-rate discharge and fast-charging conditions.
            
            Accessibility | FOIA | Privacy Policy | USA.gov
            """ * 4
        }
    ]

    query = "Latest developments in solid-state battery technology"
    depth = "standard"
    budget = PROMPT_EVIDENCE_BUDGET[depth]

    # 1. UNCOMPRESSED / OLD APPROACH:
    # Full raw content without passage selection or boilerplate stripping
    old_claim_evidence = "\n\n".join([
        f"Source [{s['id']}] (Type: {s['source_type']}, Cluster: {s['cluster_id']}):\nTitle: {s['title']}\nURL: {s['url']}\nContent:\n{s['content']}"
        for s in sources
    ])
    old_claim_prompt = f"""
Analyze the following extracted source evidence for the research query: "{query}"

SOURCES:
{old_claim_evidence}

Extract all key claims, findings, statistics, and assertions with supporting/contradicting source citations.
"""
    old_claim_chars = len(old_claim_prompt)
    old_claim_tokens = old_claim_chars // 4

    # 2. OPTIMIZED PHASE 6 CLAIM PROMPT:
    opt_evidence_blocks = []
    for s in sources:
        compact_text = select_relevant_passages(s["content"], query, budget_chars=budget)
        opt_evidence_blocks.append(
            f"[{s['id']}] {s['title']} (Type: {s['source_type']}, Cluster: {s['cluster_id']})\n{compact_text}"
        )
    opt_claim_prompt = f"""Extract up to 8 core empirical findings, performance metrics, and technological claims for: "{query}"

SOURCES:
{"\n\n".join(opt_evidence_blocks)}

Return JSON with schema:
{{"claims": [{{"claim_id": "CL1", "statement": "...", "claim_type": "performance_metric", "supporting_sources": ["S1"], "contradicting_sources": [], "supporting_clusters": ["C1"], "evidence_status": "single_source", "independent_support_count": 1, "attribution": "..."}}]}}
"""
    opt_claim_chars = len(opt_claim_prompt)
    opt_claim_tokens = opt_claim_chars // 4

    # 3. UNCOMPRESSED / OLD SYNTHESIS PROMPT:
    old_synth_evidence = "\n\n".join([f"[{s['id']}] {s['title']}:\n{s['content']}" for s in sources])
    old_synth_prompt = f"""Synthesize a comprehensive research report for: "{query}"

EVIDENCE:
{old_synth_evidence}
"""
    old_synth_chars = len(old_synth_prompt)
    old_synth_tokens = old_synth_chars // 4

    # 4. OPTIMIZED PHASE 6 SYNTHESIS PROMPT:
    opt_synth_evidence = "\n\n".join(opt_evidence_blocks)
    opt_synth_prompt = f"""Synthesize a comprehensive research report for: "{query}"

EVIDENCE:
{opt_synth_evidence}

Format in Markdown with sections: Executive Summary, Key Findings, Detailed Analysis, Consensus & Disagreements, Limitations & Uncertainties, Sources.
"""
    opt_synth_chars = len(opt_synth_prompt)
    opt_synth_tokens = opt_synth_chars // 4

    claim_reduction_chars = old_claim_chars - opt_claim_chars
    claim_reduction_pct = (claim_reduction_chars / old_claim_chars) * 100

    synth_reduction_chars = old_synth_chars - opt_synth_chars
    synth_reduction_pct = (synth_reduction_chars / old_synth_chars) * 100

    results = {
        "depth": depth,
        "character_budget_per_source": budget,
        "claim_analysis": {
            "uncompressed_chars": old_claim_chars,
            "uncompressed_approx_tokens": old_claim_tokens,
            "optimized_chars": opt_claim_chars,
            "optimized_approx_tokens": opt_claim_tokens,
            "char_reduction": claim_reduction_chars,
            "reduction_percentage": round(claim_reduction_pct, 2)
        },
        "synthesis": {
            "uncompressed_chars": old_synth_chars,
            "uncompressed_approx_tokens": old_synth_tokens,
            "optimized_chars": opt_synth_chars,
            "optimized_approx_tokens": opt_synth_tokens,
            "char_reduction": synth_reduction_chars,
            "reduction_percentage": round(synth_reduction_pct, 2)
        }
    }

    print("\n" + "="*60)
    print("PROMPT SIZE BENCHMARK & COMPARISON")
    print("="*60)
    print(json.dumps(results, indent=2))
    return results

if __name__ == "__main__":
    run_prompt_size_benchmark()
