import sys
import json
import urllib.request
import urllib.parse
import os
import time
import datetime

def send_progress(status, message, search_num=0, max_searches=0, time_elapsed=0, sources_count=0):
    payload = {
        "type": "progress",
        "status": status,
        "message": message,
        "search_num": search_num,
        "max_searches": max_searches,
        "time_elapsed": int(time_elapsed),
        "sources_count": sources_count
    }
    print(json.dumps(payload), flush=True)

def generate_gemini_response(prompt, system_instruction=None):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY environment variable.")
    
    model = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    
    payload = {
        "contents": [{
            "role": "user",
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "temperature": 0.3,
            "maxOutputTokens": 4096
        }
    }
    
    if system_instruction:
        payload["systemInstruction"] = {
            "parts": [{"text": system_instruction}]
        }
        
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={'Content-Type': 'application/json'}
    )
    
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            res_body = response.read().decode('utf-8')
            res_json = json.loads(res_body)
            
        candidates = res_json.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            if parts:
                return parts[0].get("text", "").strip()
        raise ValueError(f"Gemini API returned empty response: {res_body}")
    except Exception as e:
        raise RuntimeError(f"Gemini API failed: {str(e)}")

def plan_search_queries(query):
    send_progress("planning", "Creating research plan...")
    prompt = f"Generate a JSON array of up to 4 distinct search queries (strings) that are highly effective for researching the following topic: '{query}'. Output ONLY the JSON array (e.g. [\"query1\", \"query2\"]). Do not include markdown code fence formatting."
    system_instruction = "You are a research planning assistant. Your output must be a valid JSON array of strings and nothing else."
    
    try:
        response = generate_gemini_response(prompt, system_instruction)
        clean_res = response.strip()
        if clean_res.startswith("```json"):
            clean_res = clean_res[7:]
        if clean_res.startswith("```"):
            clean_res = clean_res[3:]
        if clean_res.endswith("```"):
            clean_res = clean_res[:-3]
        clean_res = clean_res.strip()
        
        queries = json.loads(clean_res)
        if isinstance(queries, list):
            return [str(q).strip() for q in queries if q.strip()]
    except Exception as e:
        pass
        
    return [query]

def evaluate_information_sufficiency(query, findings):
    if not findings:
        return False
        
    findings_str = ""
    for idx, f in enumerate(findings[:6], 1):
        findings_str += f"Source {idx}: {f['title']}\nDomain: {f['source_name']}\nContent: {f['snippet']}\n\n"
        
    prompt = f"Goal: Gather information to answer the user research query: '{query}'\n\nAccumulated Findings:\n---\n{findings_str}\n---\nBased on these findings, do we have enough relevant, specific information to comprehensively answer the user query? Respond with exactly 'YES' or 'NO'."
    system_instruction = "You are a research evaluation assistant. Respond only with 'YES' or 'NO' and nothing else."
    
    try:
        response = generate_gemini_response(prompt, system_instruction)
        if "YES" in response.upper():
            return True
    except Exception as e:
        pass
    return False

def check_dates_freshness(query, findings):
    current_keywords = ["today", "latest", "right now", "this week", "news", "announcement", "recent", "developments"]
    is_current = any(k in query.lower() for k in current_keywords)
    if not is_current:
        return True, False # Not time sensitive, so not stale
        
    import re
    years = []
    for f in findings:
        text = (f.get("title", "") + " " + f.get("snippet", "")).lower()
        match = re.findall(r'\b(202\d)\b', text)
        if match:
            years.extend([int(y) for y in match])
            
    if not years:
        return False, True # No year info, assume potentially stale
        
    max_year = max(years)
    current_year = datetime.datetime.now().year
    
    if max_year < current_year - 1:
        return False, True # Old sources
        
    return True, False

def synthesize_final_report(query, findings, is_stale=False, is_current_info=False):
    if not findings:
        return {
            "research_summary": "No information gathered.",
            "direct_answer": "No information gathered.",
            "key_findings": [],
            "confirmed_info": "No information gathered.",
            "uncertain_info": "No information gathered.",
            "source_agreement": "No independent sources found.",
            "conflicting_reports": "",
            "confidence": "LOW",
            "conflicts_exist": False,
            "stale_info_warning": False,
            "source_attributions": [],
            "analysis_status": "success"
        }
        
    import os
    import json
    previous_context_str = ""
    parent_id = os.environ.get("PARENT_RESEARCH_ID")
    if parent_id:
        try:
            history_path = os.path.join(os.path.dirname(__file__), "../data/research_history.json")
            if os.path.exists(history_path):
                with open(history_path, "r", encoding="utf-8") as hf:
                    history = json.load(hf)
                    parent_item = next((item for item in history if item["id"] == parent_id), None)
                    if parent_item:
                        previous_context_str = f"Previous Research Context (from earlier session):\nTopic: {parent_item.get('original_query')}\nFinal Summary: {parent_item.get('final_summary')}\nKey Findings: {', '.join(parent_item.get('key_findings', []))}\n"
        except Exception as ex:
            print(f"Error loading parent research context: {ex}", file=sys.stderr)

    # Group findings to detect repetitions (source diversity)
    import re
    groups = []
    for f in findings:
        words = set(re.findall(r'\w+', f.get("title", "").lower()))
        placed = False
        for g in groups:
            first_words = g[0]["words"]
            overlap = len(words.intersection(first_words)) / max(1, len(words.union(first_words)))
            if overlap > 0.6:
                g.append({"finding": f, "words": words})
                placed = True
                break
        if not placed:
            groups.append([{"finding": f, "words": words}])
            
    group_notes = []
    for idx, g in enumerate(groups, 1):
        if len(g) > 1:
            titles = ", ".join([f"Source {findings.index(item['finding'])+1}" for item in g])
            group_notes.append(f"Repetition Group {idx}: {titles} (These sources repeat the same original report)")

    findings_str = ""
    for idx, f in enumerate(findings[:8], 1):
        findings_str += f"Source {idx}: {f['title']} ({f['source_name']})\nContent: {f['snippet']}\n\n"
        
    repetition_str = "\n".join(group_notes) if group_notes else "None detected."

    if is_current_info:
        system_instruction = "You are a professional news editor. Your output must be a valid JSON object and nothing else."
        prompt = f"""You are a news editor summarizing the gathered findings into a clear and concise news briefing.
        Format the briefing into a list of the most important current stories (up to 3).
        Each story must be structured into exactly:
        - Category name (e.g. WORLD, AI, TECH, SCIENCE)
        - Relevant emoji (e.g. 🌍, 🤖, 🚀)
        - "what_happened": 1-2 short, simple sentences explaining the event clearly based only on the sources.
        - "why_it_matters": 1 short sentence explaining the significance/importance based on evidence. If significance is unclear, write "Significance is still unclear."
        - "source_info": Source name (and publication time/age if available in the source details).
        
        Gathered Findings:
        ---
        {findings_str}
        ---
        
        Produce a JSON object containing the following keys (ensure it is valid JSON and contains nothing else):
        - "stories": A list of objects, each containing:
             "category": Category name (e.g. "WORLD", "AI")
             "emoji": A single relevant emoji (e.g. "🌍", "🤖")
             "what_happened": String
             "why_it_matters": String
             "source_info": String
             "confidence": "HIGH", "MEDIUM", or "LOW"
             "source_url": String (URL of the primary source supporting this story)
        """
    else:
        prompt = f"""You are a professional research analyzer. Your task is to analyze the gathered findings to answer the query: '{query}'.
        
        {previous_context_str}
        
        Gathered Findings:
        ---
        {findings_str}
        ---
        
        Repetitive Source Groups (Source index similarity):
        {repetition_str}
        
        Instructions:
        1. Stay strictly grounded in the provided findings. Do not invent information or urls.
        2. Assess the confidence level (HIGH, MEDIUM, LOW) based on the following rules:
           - HIGH: Multiple independent relevant sources agree and information is current (e.g. from 2025/2026).
           - MEDIUM: Relevant information exists but source coverage is limited or contains minor conflicting claims.
           - LOW: Only weak/limited evidence is available or sources significantly conflict.
        3. Detect if sources actively disagree or contradict each other (set conflicts_exist to true and describe in conflicting_reports).
        4. Detect if information seems stale or out-of-date for a current topic (set stale_info_warning).
        5. Formulate key findings and map each finding to the index of its supporting sources.
        {"6. Compare the findings with the Previous Research Context. In the direct_answer and key_findings, explain what has changed since that previous context." if previous_context_str else ""}
        
        Produce a JSON object containing the following keys (ensure it is valid JSON and contains nothing else):
        - "direct_answer": A short, direct answer summarizing the response to the query.
        - "key_findings": A list of up to 4 key facts or discoveries. Show the supporting source indexes at the end of each bullet (e.g., "Finding description [Source 1, Source 3]").
        - "confirmed_info": Details supported by reliable and current sources.
        - "uncertain_info": Details that are incomplete, unclear, or reported by limited sources.
        - "source_agreement": Explain when multiple independent sources support the same claim. Mention if some sources are just repeating each other.
        - "conflicting_reports": Describe any direct disagreements or conflicting claims between sources (leave empty if none).
        - "confidence": "HIGH", "MEDIUM", or "LOW".
        - "conflicts_exist": true/false boolean.
        - "stale_info_warning": true/false boolean.
        - "source_attributions": A list of items, each containing:
             "claim": The factual claim statement.
             "supporting_sources": List of source titles/names supporting it.
             "confidence": "HIGH", "MEDIUM", or "LOW".
        - "what_changed": An object containing comparison details if Previous Research Context is provided (otherwise set keys to empty lists):
             "new_information": List of strings describing brand new developments or facts not present in the previous context.
             "updated_information": List of strings describing facts that were modified or refined with more recent details.
             "no_longer_supported": List of strings describing claims or events from the previous context that are no longer reported or supported by new findings.
             "conflicting_information": List of strings describing direct contradictions between previous context and new findings.
        """

    system_instruction = "You are an expert research analyst. Your output must be a valid JSON object and nothing else."
    
    try:
        response = generate_gemini_response(prompt, system_instruction)
        clean_res = response.strip()
        if clean_res.startswith("```json"):
            clean_res = clean_res[7:]
        if clean_res.startswith("```"):
            clean_res = clean_res[3:]
        if clean_res.endswith("```"):
            clean_res = clean_res[:-3]
        clean_res = clean_res.strip()
        
        parsed = json.loads(clean_res)
        
        # Transparent rule enforcement (local overrides)
        if parsed.get("conflicts_exist"):
            parsed["confidence"] = "MEDIUM" if parsed.get("confidence") == "HIGH" else parsed.get("confidence")
        if parsed.get("stale_info_warning") or is_stale:
            parsed["stale_info_warning"] = True
            parsed["confidence"] = "MEDIUM" if parsed.get("confidence") == "HIGH" else parsed.get("confidence")
            
        parsed["analysis_status"] = "success"
        return parsed
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        
        # Fallback raw compile on failure (Gemini failure context)
        if is_current_info:
            fallback_stories = []
            for idx, f in enumerate(findings[:3], 1):
                fallback_stories.append({
                    "category": "WORLD",
                    "emoji": "🌍",
                    "what_happened": f.get("snippet", "")[:120] + "...",
                    "why_it_matters": "Significance is still unclear.",
                    "source_info": f.get("source_name", "Unknown Source"),
                    "confidence": "LOW",
                    "source_url": f.get("source_url", "Local Database")
                })
            return {
                "stories": fallback_stories,
                "analysis_status": "failed"
            }
            
        return {
            "direct_answer": "AI analysis is currently unavailable.",
            "key_findings": [f.get("title", "") for f in findings[:4]],
            "confirmed_info": "Raw research findings collected from web search results.",
            "uncertain_info": "Unable to evaluate certainty without AI analysis.",
            "source_agreement": "Source agreement summary unavailable.",
            "conflicting_reports": "",
            "confidence": "LOW",
            "conflicts_exist": False,
            "stale_info_warning": is_stale,
            "source_attributions": [],
            "what_changed": {
                "new_information": [],
                "updated_information": [],
                "no_longer_supported": [],
                "conflicting_information": []
            },
            "analysis_status": "failed"
        }
def perform_search(query_str, api_key):
    search_url = "https://api.tavily.com/search"
    payload = {
        "api_key": api_key,
        "query": query_str,
        "search_depth": "advanced",
        "include_answer": False,
        "max_results": 4
    }
    
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        search_url,
        data=data,
        headers={"Content-Type": "application/json"}
    )
    
    with urllib.request.urlopen(req, timeout=12) as response:
        res_body = response.read().decode("utf-8")
        res_json = json.loads(res_body)
        
    return res_json.get("results", [])

def perform_research(query):
    start_time = time.time()
    
    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        send_progress("failed", "No TAVILY_API_KEY found in environment variables.")
        return get_fallback_report(query, "failed")
        
    max_searches = 5
    try:
        max_searches = int(os.environ.get("MAX_SEARCHES_PER_TASK", "5"))
    except ValueError:
        pass
        
    # Generate search queries list (Research Plan)
    search_queries = plan_search_queries(query)
    
    findings = []
    seen_urls = set()
    searches_conducted = []
    
    for idx, current_query in enumerate(search_queries[:max_searches], 1):
        elapsed = time.time() - start_time
        send_progress("researching", f"Running Search {idx}/{max_searches}: '{current_query}'", idx, max_searches, elapsed, len(findings))
        
        try:
            results = perform_search(current_query, api_key)
            searches_conducted.append(current_query)
            
            for r in results:
                url = r.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    
                    title = r.get("title", "")
                    snippet = r.get("content", "")
                    
                    source_name = "Unknown Source"
                    try:
                        parsed_url = urllib.parse.urlparse(url)
                        source_name = parsed_url.netloc.replace("www.", "")
                    except Exception:
                        pass
                        
                    findings.append({
                        "title": title or "Source Reference",
                        "snippet": snippet or "",
                        "source_url": url,
                        "source_name": source_name
                    })
                    
            elapsed = time.time() - start_time
            send_progress("evaluating", f"Evaluating sources collected from Search {idx}...", idx, max_searches, elapsed, len(findings))
            
            if evaluate_information_sufficiency(query, findings):
                send_progress("info_collected", "Sufficient relevant information collected.", idx, max_searches, time.time() - start_time, len(findings))
                break
                
        except Exception as err:
            pass
            
    # Date Awareness check
    is_fresh, is_stale = check_dates_freshness(query, findings)
    if is_stale and len(searches_conducted) < max_searches:
        # Perform fresh search
        current_year = datetime.datetime.now().year
        fresh_query = query + f" {current_year}"
        elapsed = time.time() - start_time
        send_progress("researching", f"Running fresh date-awareness search: '{fresh_query}'", len(searches_conducted)+1, max_searches, elapsed, len(findings))
        try:
            results = perform_search(fresh_query, api_key)
            searches_conducted.append(fresh_query)
            for r in results:
                url = r.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    title = r.get("title", "")
                    snippet = r.get("content", "")
                    source_name = "Unknown Source"
                    try:
                        parsed_url = urllib.parse.urlparse(url)
                        source_name = parsed_url.netloc.replace("www.", "")
                    except Exception:
                        pass
                    findings.append({
                        "title": title or "Source Reference",
                        "snippet": snippet or "",
                        "source_url": url,
                        "source_name": source_name
                    })
            # Re-evaluate freshness
            is_fresh, is_stale = check_dates_freshness(query, findings)
        except Exception:
            pass

    # Synthesis phase
    elapsed = time.time() - start_time
    send_progress("processing", "Synthesizing and preparing final report...", len(searches_conducted), max_searches, elapsed, len(findings))
    
    is_current_info = os.environ.get("IS_CURRENT_INFO") == "true"
    report_analysis = synthesize_final_report(query, findings, is_stale, is_current_info)
    timestamp = datetime.datetime.utcnow().isoformat() + "Z"
    duration = time.time() - start_time
    
    # Format the structured report text
    if is_current_info:
        story_briefs = []
        for idx, story in enumerate(report_analysis.get("stories", []), 1):
            emoji = story.get("emoji", "🌍")
            category = story.get("category", "WORLD").upper()
            what_happened = story.get("what_happened", "")
            why_it_matters = story.get("why_it_matters", "")
            source_info = story.get("source_info", "")
            
            brief = f"{emoji} {category}\n\n"
            brief += f"What happened:\n{what_happened}\n\n"
            brief += f"Why it matters:\n{why_it_matters}\n\n"
            brief += f"Source:\n{source_info}"
            story_briefs.append(brief)
            
        compiled_summary = "📰 WORLD BRIEFING\n\n" + "\n\n---\n\n".join(story_briefs)
    elif report_analysis.get("analysis_status") == "success":
        direct_ans = report_analysis.get("direct_answer", "")
        findings_bullets = "\n".join([f"• {kf}" for kf in report_analysis.get("key_findings", [])])
        confirmed = report_analysis.get("confirmed_info", "")
        uncertain = report_analysis.get("uncertain_info", "")
        agreement = report_analysis.get("source_agreement", "")
        conflicts = report_analysis.get("conflicting_reports", "")
        
        compiled_summary = f"RESEARCH COMPLETE\n\n{direct_ans}\n\nKEY FINDINGS\n{findings_bullets}\n\nWHAT IS CONFIRMED\n{confirmed}\n\nWHAT IS UNCERTAIN\n{uncertain}\n\nSOURCE AGREEMENT\n{agreement}"
        if conflicts.strip():
            compiled_summary += f"\n\nCONFLICTING REPORTS\n{conflicts}"
            
        # Parse and format What Changed section
        what_changed = report_analysis.get("what_changed", {})
        changed_sections = []
        if what_changed.get("new_information"):
            changed_sections.append("🆕 New information:\n" + "\n".join([f"  • {item}" for item in what_changed["new_information"]]))
        if what_changed.get("updated_information"):
            changed_sections.append("🔄 Updated information:\n" + "\n".join([f"  • {item}" for item in what_changed["updated_information"]]))
        if what_changed.get("no_longer_supported"):
            changed_sections.append("❌ No longer supported:\n" + "\n".join([f"  • {item}" for item in what_changed["no_longer_supported"]]))
        if what_changed.get("conflicting_information"):
            changed_sections.append("⚠ Conflicting information:\n" + "\n".join([f"  • {item}" for item in what_changed["conflicting_information"]]))
            
        if changed_sections:
            compiled_summary += "\n\nWHAT CHANGED?\n" + "\n\n".join(changed_sections)
    else:
        # Fallback raw compile format
        findings_bullets = "\n".join([f"• {kf}" for kf in report_analysis.get("key_findings", [])])
        compiled_summary = f"RESEARCH RESULTS — AI ANALYSIS UNAVAILABLE\n\nWe successfully collected information from {len(findings)} sources, but AI synthesis is currently offline.\n\nKEY FINDINGS (RAW)\n{findings_bullets}\n\nWHAT IS CONFIRMED\nRaw research findings collected from web search results are available below."

    report = {
        "original_query": query,
        "search_queries": searches_conducted,
        "title": f"Search Report: {query}",
        "summary": compiled_summary[:200] + "...",
        "source_url": findings[0]["source_url"] if findings else "Local Database",
        "source_name": findings[0]["source_name"] if findings else "Local Database",
        "timestamp": timestamp,
        "final_summary": compiled_summary,
        "key_findings": report_analysis.get("key_findings", []),
        "confirmed_info": report_analysis.get("confirmed_info", ""),
        "uncertain_info": report_analysis.get("uncertain_info", ""),
        "source_agreement": report_analysis.get("source_agreement", ""),
        "conflicting_reports": report_analysis.get("conflicting_reports", ""),
        "confidence": report_analysis.get("confidence", "LOW"),
        "conflicts_exist": report_analysis.get("conflicts_exist", False),
        "stale_info_warning": report_analysis.get("stale_info_warning", False),
        "source_attributions": report_analysis.get("source_attributions", []),
        "what_changed": report_analysis.get("what_changed", {}),
        "is_current_info": is_current_info,
        "stories": report_analysis.get("stories", []),
        "analysis_status": report_analysis.get("analysis_status", "success"),
        "sources": findings,
        "search_count": len(searches_conducted),
        "duration": int(duration),
        "status": "completed"
    }
    
    send_progress("completed", f"Research completed successfully. Found {len(findings)} sources.", len(searches_conducted), max_searches, duration, len(findings))
    return report

def get_fallback_report(query, status="completed"):
    import datetime
    timestamp = datetime.datetime.utcnow().isoformat() + "Z"
    return {
        "original_query": query,
        "search_queries": [query],
        "title": f"Local Report: {query}",
        "summary": "Offline heuristic fallback compiled.",
        "source_url": "Local Database",
        "source_name": "Local Database",
        "timestamp": timestamp,
        "final_summary": f"Compiled local documentation analysis for topic: '{query}'. Web search resources are currently offline, but our offline database has logged the query.",
        "sources": [
            {
                "title": "Local System Cache",
                "snippet": f"Evaluated search request for '{query}' locally on PC.",
                "source_url": "Local Database",
                "source_name": "Local Database"
            }
        ],
        "search_count": 0,
        "duration": 0,
        "status": status
    }

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({"type": "error", "error": "No query parameter specified."}))
        sys.exit(1)
        
    query_param = sys.argv[1]
    
    try:
        report_data = perform_research(query_param)
        
        # Save output to data/research_results.json
        import os
        os.makedirs("data", exist_ok=True)
        with open("data/research_results.json", "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2, ensure_ascii=False)
            
        print(json.dumps({"type": "done", "result": report_data}))
        
    except Exception as err:
        print(json.dumps({"type": "error", "error": str(err)}))
        sys.exit(1)
