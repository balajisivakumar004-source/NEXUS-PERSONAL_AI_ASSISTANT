import os
import time
import requests

from google import genai
from dotenv import load_dotenv

load_dotenv()

GEMINI_KEY = os.getenv("GEMINI_RESEARCH_API_KEY")
SERPER_KEY = os.getenv("SERPER_API_KEY")

if not GEMINI_KEY:
    raise RuntimeError("GEMINI_RESEARCH_API_KEY missing")

if not SERPER_KEY:
    raise RuntimeError("SERPER_API_KEY missing")

question = "What are the latest developments in solid-state battery technology?"

# ==========================================================
# 1. SERPER WEB SEARCH
# ==========================================================

total_start = time.perf_counter()
search_start = time.perf_counter()

response = requests.post(
    "https://google.serper.dev/search",
    headers={
        "X-API-KEY": SERPER_KEY,
        "Content-Type": "application/json",
    },
    json={
        "q": question,
        "num": 5,
    },
    timeout=10,
)

response.raise_for_status()

search_data = response.json()

search_seconds = time.perf_counter() - search_start

organic = search_data.get("organic", [])[:5]

if not organic:
    raise RuntimeError("Serper returned no organic results")

# ==========================================================
# 2. BUILD SMALL EVIDENCE PACK
# ==========================================================

sources = []

for i, result in enumerate(organic, start=1):
    source = {
        "id": f"S{i}",
        "title": result.get("title", ""),
        "url": result.get("link", ""),
        "snippet": result.get("snippet", ""),
        "date": result.get("date", ""),
    }

    sources.append(source)

evidence_text = ""

for source in sources:
    evidence_text += f"""
[{source['id']}]
Title: {source['title']}
URL: {source['url']}
Date: {source['date']}
Evidence: {source['snippet']}

"""

# ==========================================================
# 3. GEMINI FAST SYNTHESIS
# ==========================================================

client = genai.Client(api_key=GEMINI_KEY)

prompt = f"""
You are the fast research engine inside NEXUS.

QUESTION:
{question}

WEB SEARCH EVIDENCE:

{evidence_text}

RULES:

1. Answer using ONLY the supplied web evidence.
2. Do not invent facts.
3. Cite factual statements using [S1], [S2], etc.
4. Never cite a source ID that is not supplied.
5. If evidence is uncertain or conflicting, say so.
6. Clearly attribute company-reported claims.
7. Give a concise but useful answer.
8. Prefer approximately 300-600 words.
9. Do not mention that you are Gemini.
10. Do not claim that you personally searched the web.

FORMAT:

## Answer

## Key Findings

## Sources
"""

gemini_start = time.perf_counter()

gemini_response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)

gemini_seconds = time.perf_counter() - gemini_start
total_seconds = time.perf_counter() - total_start

# ==========================================================
# 4. OUTPUT
# ==========================================================

print("\n================================")
print("NEXUS QUICK HYBRID TEST")
print("================================")

print(f"\nSEARCH TIME : {search_seconds:.2f}s")
print(f"GEMINI TIME : {gemini_seconds:.2f}s")
print(f"TOTAL TIME  : {total_seconds:.2f}s")

print(f"\nSOURCES USED: {len(sources)}")

print("\n================================")
print("ANSWER")
print("================================\n")

print(gemini_response.text)

print("\n================================")
print("REAL SOURCE MAP")
print("================================")

for source in sources:
    print(f"\n[{source['id']}] {source['title']}")
    print(source["url"])