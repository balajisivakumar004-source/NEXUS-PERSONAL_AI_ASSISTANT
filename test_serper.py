import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("SERPER_API_KEY")

if not api_key:
    raise RuntimeError("SERPER_API_KEY missing from .env")

url = "https://google.serper.dev/search"

headers = {
    "X-API-KEY": api_key,
    "Content-Type": "application/json"
}

payload = {
    "q": "latest solid state battery developments",
    "num": 3
}

response = requests.post(
    url,
    headers=headers,
    json=payload,
    timeout=60
)

print("STATUS:", response.status_code)

try:
    data = response.json()
    print(data)
except Exception:
    print(response.text)