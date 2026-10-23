import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("EXA_API_KEY")

if not api_key:
    raise RuntimeError("EXA_API_KEY missing from .env")

headers = {
    "x-api-key": api_key,
    "Content-Type": "application/json"
}

payload = {
    "query": "latest solid state battery developments",
    "numResults": 3
}

response = requests.post(
    "https://api.exa.ai/search",
    headers=headers,
    json=payload,
    timeout=60
)

print("STATUS:", response.status_code)

try:
    print(response.json())
except Exception:
    print(response.text)